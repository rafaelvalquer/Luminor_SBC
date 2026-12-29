#define _GNU_SOURCE
#include <errno.h>
#include <inttypes.h>
#include <linux/perf_event.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

struct start_sample {
    uint32_t pid;
    uint32_t tid;
    uint64_t monotonic_ns;
};

static void copy_record(const char *ring, size_t mask, uint64_t start, void *out, size_t size) {
    for (size_t i = 0; i < size; ++i)
        ((char *)out)[i] = ring[(start + i) & mask];
}

static int drain(struct perf_event_mmap_page *metadata, size_t mapping_size) {
    uint64_t head = __atomic_load_n(&metadata->data_head, __ATOMIC_ACQUIRE);
    uint64_t tail = metadata->data_tail;
    size_t size = metadata->data_size;
    size_t offset = metadata->data_offset;
    if (!size || (size & (size - 1)) || offset > mapping_size ||
        size > mapping_size - offset || head < tail || head - tail > size)
        return -1;

    const char *ring = (const char *)metadata + offset;
    while (tail < head) {
        struct perf_event_header header;
        if (head - tail < sizeof(header))
            return -1;
        copy_record(ring, size - 1, tail, &header, sizeof(header));
        struct start_sample sample;
        if (header.type != PERF_RECORD_SAMPLE ||
            header.size != sizeof(header) + sizeof(sample) ||
            header.size > head - tail)
            return -1;
        copy_record(ring, size - 1, tail + sizeof(header), &sample, sizeof(sample));
        if (printf("%" PRIu32 "\t%" PRIu32 "\t%" PRIu64 "\n",
                   sample.pid, sample.tid, sample.monotonic_ns) < 0)
            return -1;
        tail += header.size;
    }
    __atomic_store_n(&metadata->data_tail, tail, __ATOMIC_RELEASE);
    return fflush(stdout);
}

static int parse_number(const char *text, int base, uint64_t maximum, uint64_t *value) {
    char *end;
    if (!*text || *text == '-')
        return -1;
    errno = 0;
    *value = strtoull(text, &end, base);
    return errno || *end || *value > maximum ? -1 : 0;
}

int main(int argc, char **argv) {
    uint64_t pid, type, offset;
    if (argc != 5 || parse_number(argv[1], 10, INT32_MAX, &pid) || !pid ||
        parse_number(argv[2], 10, UINT32_MAX, &type) ||
        parse_number(argv[4], 16, UINT64_MAX, &offset)) {
        fputs("Uso: sipp_start_trace PID TIPO_PMU ELF OFFSET_HEX\n", stderr);
        return 2;
    }

    struct perf_event_attr attr = {
        .type = type,
        .size = sizeof(attr),
        .sample_period = 1,
        .sample_type = PERF_SAMPLE_TID | PERF_SAMPLE_TIME,
        .disabled = 1,
        .exclude_kernel = 1,
        .use_clockid = 1,
        .clockid = CLOCK_MONOTONIC,
        .wakeup_events = 1,
        .config1 = (uintptr_t)argv[3],
        .config2 = offset,
    };
    int fd = syscall(SYS_perf_event_open, &attr, (pid_t)pid, -1, -1, PERF_FLAG_FD_CLOEXEC);
    if (fd < 0) {
        perror("perf_event_open SIPp");
        return 1;
    }
    long page_size = sysconf(_SC_PAGESIZE);
    if (page_size <= 0)
        return 1;
    size_t mapping_size = 9 * (size_t)page_size;
    struct perf_event_mmap_page *metadata = mmap(NULL, mapping_size, PROT_READ | PROT_WRITE,
                                                 MAP_SHARED, fd, 0);
    if (metadata == MAP_FAILED) {
        perror("mmap SIPp");
        return 1;
    }
    if (ioctl(fd, PERF_EVENT_IOC_ENABLE, 0) || puts("ready") < 0 || fflush(stdout)) {
        perror("ativação da sonda SIPp");
        return 1;
    }
    struct pollfd events[] = {
        { .fd = STDIN_FILENO, .events = POLLIN },
        { .fd = fd, .events = POLLIN },
    };
    for (;;) {
        if (poll(events, 2, -1) < 0) {
            if (errno == EINTR)
                continue;
            perror("poll SIPp");
            return 1;
        }
        if (events[0].revents || (events[1].revents & POLLHUP))
            break;
        if ((events[1].revents & (POLLERR | POLLNVAL)) || drain(metadata, mapping_size)) {
            fputs("anéis perf inválidos ou com perdas\n", stderr);
            return 1;
        }
    }
    if (ioctl(fd, PERF_EVENT_IOC_DISABLE, 0) || drain(metadata, mapping_size)) {
        fputs("coleta SIPp incompleta\n", stderr);
        return 1;
    }
    munmap(metadata, mapping_size);
    close(fd);
    return 0;
}
