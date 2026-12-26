#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <limits.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/epoll.h>
#include <sys/types.h>
#include <time.h>
#include <unistd.h>

enum { MAX_THREADS = 128, SIZE_BINS = 9, THREAD_NAME_SIZE = 16 };

typedef int (*epoll_wait_fn)(int, struct epoll_event *, int, int);

struct stats {
    uint64_t calls, ready, empty, errors, interrupted;
    uint64_t events, full, requested_total, invalid_size;
    uint64_t timed, untimed, wait_ns, peak_wait_ns;
    unsigned peak_events, min_request, max_request;
    uint64_t asked[SIZE_BINS], returned[SIZE_BINS];
    pid_t tid;
    char name[THREAD_NAME_SIZE];
};

struct slot {
    _Alignas(64) struct stats data;
    _Atomic bool sealed;
};

static struct slot slots[MAX_THREADS];
static _Atomic unsigned slot_count, dropped_threads;
static _Atomic bool enabled;
static _Atomic(epoll_wait_fn) real_wait;
static pthread_once_t init_once = PTHREAD_ONCE_INIT;
static pthread_key_t stats_key;
static _Thread_local struct slot *thread_slot;
static _Thread_local bool thread_skipped;
static pid_t owner;
static char output_path[PATH_MAX];

static void child_after_fork(void)
{
    atomic_store_explicit(&enabled, false, memory_order_relaxed);
}

static void seal_slot(void *arg)
{
    struct slot *slot = arg;
    thread_skipped = true;
    thread_slot = NULL;
    atomic_store_explicit(&slot->sealed, true, memory_order_release);
}

static void initialize(void)
{
    epoll_wait_fn implementation = NULL;
    void *symbol = dlsym(RTLD_NEXT, "epoll_wait");
    _Static_assert(sizeof implementation == sizeof symbol, "Linux function pointer size");
    memcpy(&implementation, &symbol, sizeof implementation);

    const char *path = getenv("LUMINOR_EPOLL_OBSERVER_OUTPUT");
    const char *target = getenv("LUMINOR_EPOLL_OBSERVER_EXE");
    char executable[PATH_MAX];
    ssize_t size = -1;
    if (path && target && path[0] == '/' && target[0] == '/' && strlen(path) < sizeof output_path)
        size = readlink("/proc/self/exe", executable, sizeof executable - 1);
    if (size > 0 && size < (ssize_t)sizeof executable - 1 && implementation) {
        executable[size] = '\0';
        if (strcmp(executable, target) == 0 && pthread_key_create(&stats_key, seal_slot) == 0) {
            if (pthread_atfork(NULL, NULL, child_after_fork) == 0) {
                owner = getpid();
                memcpy(output_path, path, strlen(path) + 1);
                atomic_store_explicit(&enabled, true, memory_order_relaxed);
            } else {
                pthread_key_delete(stats_key);
            }
        }
    }
    atomic_store_explicit(&real_wait, implementation, memory_order_release);
}

static void __attribute__((constructor)) observer_start(void)
{
    int saved = errno;
    pthread_once(&init_once, initialize);
    errno = saved;
}

static struct slot *register_thread(void)
{
    unsigned index = atomic_fetch_add_explicit(&slot_count, 1, memory_order_relaxed);
    if (index < MAX_THREADS) {
        struct slot *slot = &slots[index];
        if (pthread_setspecific(stats_key, slot) == 0) {
            struct stats *stats = &slot->data;
            stats->tid = gettid();
            if (pthread_getname_np(pthread_self(), stats->name, sizeof stats->name) != 0)
                memcpy(stats->name, "unknown", sizeof "unknown");
            for (size_t i = 0; stats->name[i]; ++i) {
                unsigned char c = (unsigned char)stats->name[i];
                if (c < 32 || c > 126)
                    stats->name[i] = '_';
            }
            thread_slot = slot;
            return slot;
        }
    }
    thread_skipped = true;
    atomic_fetch_add_explicit(&dropped_threads, 1, memory_order_relaxed);
    return NULL;
}

static unsigned size_bin(unsigned value)
{
    if (value <= 1)
        return 0;
    if (value > 128)
        return SIZE_BINS - 1;
    return sizeof(unsigned) * CHAR_BIT - (unsigned)__builtin_clz(value - 1);
}

static uint64_t time_ns(const struct timespec *stamp)
{
    return (uint64_t)stamp->tv_sec * UINT64_C(1000000000) + (uint64_t)stamp->tv_nsec;
}

static void account(struct stats *stats, int requested, int result, int call_errno,
                    bool timed, uint64_t duration)
{
    ++stats->calls;
    if (requested > 0) {
        unsigned count = (unsigned)requested;
        stats->requested_total += count;
        ++stats->asked[size_bin(count)];
        if (stats->min_request == 0 || count < stats->min_request)
            stats->min_request = count;
        if (count > stats->max_request)
            stats->max_request = count;
    } else {
        ++stats->invalid_size;
    }

    if (result > 0) {
        unsigned count = (unsigned)result;
        ++stats->ready;
        ++stats->returned[size_bin(count)];
        stats->events += count;
        if (count > stats->peak_events)
            stats->peak_events = count;
        if (result == requested)
            ++stats->full;
    } else if (result == 0) {
        ++stats->empty;
    } else {
        ++stats->errors;
        if (call_errno == EINTR)
            ++stats->interrupted;
    }

    if (timed) {
        ++stats->timed;
        stats->wait_ns += duration;
        if (duration > stats->peak_wait_ns)
            stats->peak_wait_ns = duration;
    } else {
        ++stats->untimed;
    }
}

int epoll_wait(int fd, struct epoll_event *events, int maxevents, int timeout)
{
    int previous_errno = errno;
    epoll_wait_fn implementation = atomic_load_explicit(&real_wait, memory_order_acquire);
    if (!implementation) {
        pthread_once(&init_once, initialize);
        implementation = atomic_load_explicit(&real_wait, memory_order_acquire);
        if (!implementation) {
            errno = ENOSYS;
            return -1;
        }
    }

    if (thread_skipped || !atomic_load_explicit(&enabled, memory_order_relaxed)) {
        errno = previous_errno;
        return implementation(fd, events, maxevents, timeout);
    }

    struct slot *slot = thread_slot ? thread_slot : register_thread();
    if (!slot) {
        errno = previous_errno;
        return implementation(fd, events, maxevents, timeout);
    }

    struct timespec before, after;
    bool have_before = clock_gettime(CLOCK_MONOTONIC, &before) == 0;
    errno = previous_errno;
    int result = implementation(fd, events, maxevents, timeout);
    int call_errno = errno;

    bool timed = clock_gettime(CLOCK_MONOTONIC, &after) == 0 && have_before;
    uint64_t end = timed ? time_ns(&after) : 0;
    uint64_t start = timed ? time_ns(&before) : 0;
    account(&slot->data, maxevents, result, call_errno, timed && end >= start,
            end >= start ? end - start : 0);
    errno = call_errno;
    return result;
}

static void print_bins(FILE *report, const uint64_t bins[SIZE_BINS])
{
    for (unsigned i = 0; i < SIZE_BINS; ++i)
        fprintf(report, "%s%" PRIu64, i ? "," : "", bins[i]);
}

static void print_thread(FILE *report, const struct stats *s)
{
    fprintf(report, "%ld\t%s\t%" PRIu64 "\t%" PRIu64 "\t%" PRIu64 "\t%" PRIu64
            "\t%" PRIu64 "\t%" PRIu64 "\t%u\t%" PRIu64 "\t%" PRIu64 "\t%u\t%u"
            "\t%" PRIu64 "\t%" PRIu64 "\t%" PRIu64 "\t%" PRIu64 "\t%" PRIu64 "\t",
            (long)s->tid, s->name, s->calls, s->ready, s->empty, s->errors, s->interrupted,
            s->events, s->peak_events, s->full, s->requested_total, s->min_request, s->max_request,
            s->invalid_size, s->timed, s->untimed, s->wait_ns, s->peak_wait_ns);
    print_bins(report, s->asked);
    fputc('\t', report);
    print_bins(report, s->returned);
    fputc('\n', report);
}

static void __attribute__((destructor)) observer_finish(void)
{
    if (owner != getpid() || !atomic_exchange_explicit(&enabled, false, memory_order_relaxed))
        return;
    if (thread_slot)
        seal_slot(thread_slot);

    int fd = open(output_path, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC | O_NOFOLLOW, 0600);
    if (fd < 0)
        return;
    FILE *report = fdopen(fd, "w");
    if (!report) {
        close(fd);
        return;
    }

    unsigned claimed = atomic_load_explicit(&slot_count, memory_order_relaxed);
    unsigned count = claimed < MAX_THREADS ? claimed : MAX_THREADS;
    unsigned dropped = atomic_load_explicit(&dropped_threads, memory_order_relaxed);
    fprintf(report, "schema\tepoll-wait-summary-v1\tpid\t%ld\n", (long)owner);
    fputs("tid\tname\tcalls\tready\tempty\terrors\teintr\tevents\tpeak_events\tfull"
          "\trequested_total\tmin_request\tmax_request\tinvalid_size\ttimed\tuntimed"
          "\twait_ns\tpeak_wait_ns\trequested_bins\treturned_bins\n", report);
    unsigned reported = 0;
    for (unsigned i = 0; i < count; ++i) {
        if (atomic_load_explicit(&slots[i].sealed, memory_order_acquire)) {
            print_thread(report, &slots[i].data);
            ++reported;
        }
    }
    if (!ferror(report))
        fprintf(report, "end\treported\t%u\tomitted\t%u\tdropped\t%u\n",
                reported, claimed - reported, dropped);
    fclose(report);
}
