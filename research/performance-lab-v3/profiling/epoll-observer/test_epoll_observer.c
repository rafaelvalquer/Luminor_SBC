#define _GNU_SOURCE
#include <assert.h>
#include <errno.h>
#include <pthread.h>
#include <signal.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <sys/epoll.h>
#include <sys/eventfd.h>
#include <sys/time.h>
#include <sys/wait.h>
#include <unistd.h>

struct worker_case {
    const char *name;
    int size;
};

static pthread_key_t late_key;

static void wait_and_consume(int fd, struct epoll_event *events, int size, int expected)
{
    errno = EDOM;
    assert(epoll_wait(fd, events, size, 0) == expected);
    assert(errno == EDOM);
    for (int i = 0; i < expected; ++i) {
        uint64_t value;
        assert(read(events[i].data.fd, &value, sizeof value) == sizeof value);
        assert(value == 1);
        assert(events[i].events & EPOLLIN);
    }
}

static void late_wait(void *arg)
{
    static _Thread_local bool second_pass;
    if (!second_pass) {
        second_pass = true;
        assert(pthread_setspecific(late_key, arg) == 0);
        return;
    }
    int fd = epoll_create1(EPOLL_CLOEXEC);
    assert(fd >= 0);
    struct epoll_event event;
    wait_and_consume(fd, &event, 1, 0);
    assert(close(fd) == 0);
    *(bool *)arg = true;
}

struct exit_case {
    const char *name;
    int ready_fd;
};

static void *waiting_worker(void *arg)
{
    const struct exit_case *test = arg;
    assert(pthread_setname_np(pthread_self(), test->name) == 0);
    int fd = epoll_create1(EPOLL_CLOEXEC);
    assert(fd >= 0);
    struct epoll_event event;
    wait_and_consume(fd, &event, 1, 0);
    assert(write(test->ready_fd, "r", 1) == 1);
    assert(epoll_wait(fd, &event, 1, -1) == -1);
    assert(errno == EINTR);
    return NULL;
}

static pthread_t start_waiter(struct exit_case *test, int read_fd)
{
    pthread_t thread;
    assert(pthread_create(&thread, NULL, waiting_worker, test) == 0);
    char ready;
    assert(read(read_fd, &ready, 1) == 1 && ready == 'r');
    return thread;
}

static void *worker(void *arg)
{
    const struct worker_case *test = arg;
    assert(pthread_setname_np(pthread_self(), test->name) == 0);
    int fd = epoll_create1(EPOLL_CLOEXEC);
    assert(fd >= 0);
    int sources[3];
    for (unsigned i = 0; i < sizeof sources / sizeof sources[0]; ++i) {
        sources[i] = eventfd(0, EFD_CLOEXEC | EFD_NONBLOCK);
        assert(sources[i] >= 0);
        struct epoll_event event = {.events = EPOLLIN, .data.fd = sources[i]};
        assert(epoll_ctl(fd, EPOLL_CTL_ADD, sources[i], &event) == 0);
    }

    struct epoll_event events[4];
    wait_and_consume(fd, events, test->size, 0);
    for (unsigned i = 0; i < sizeof sources / sizeof sources[0]; ++i) {
        uint64_t value = 1;
        assert(write(sources[i], &value, sizeof value) == sizeof value);
    }
    if (test->size == 2) {
        wait_and_consume(fd, events, 2, 2);
        wait_and_consume(fd, events, 4, 1);
    } else {
        wait_and_consume(fd, events, 4, 3);
    }
    assert(epoll_wait(fd, events, 0, 0) == -1);
    assert(errno == EINVAL);
    assert(epoll_wait(-1, events, test->size, 0) == -1);
    assert(errno == EBADF);

    for (unsigned i = 0; i < sizeof sources / sizeof sources[0]; ++i)
        assert(close(sources[i]) == 0);
    assert(close(fd) == 0);
    return NULL;
}

static void *late_worker(void *arg)
{
    assert(pthread_setspecific(late_key, arg) == 0);
    struct worker_case test = {"p1-ep-a", 2};
    return worker(&test);
}

static void alarm_handler(int signo)
{
    (void)signo;
}

int main(void)
{
    assert(pthread_setname_np(pthread_self(), "p1-ep-main") == 0);
    pid_t child = fork();
    assert(child >= 0);
    if (child == 0) {
        const struct worker_case unused = {"p1-ep-child", 2};
        worker((void *)&unused);
        exit(0);
    }
    int child_status;
    assert(waitpid(child, &child_status, 0) == child);
    assert(WIFEXITED(child_status) && WEXITSTATUS(child_status) == 0);

    struct worker_case second = {"p1-ep-b", 4};
    pthread_t workers[2];
    bool late_wait_completed = false;
    assert(pthread_key_create(&late_key, late_wait) == 0);
    assert(pthread_create(&workers[0], NULL, late_worker, &late_wait_completed) == 0);
    assert(pthread_create(&workers[1], NULL, worker, &second) == 0);
    for (unsigned i = 0; i < sizeof workers / sizeof workers[0]; ++i)
        assert(pthread_join(workers[i], NULL) == 0);
    assert(late_wait_completed);
    assert(pthread_key_delete(late_key) == 0);

    struct epoll_event event;
    int fd = epoll_create1(EPOLL_CLOEXEC);
    assert(fd >= 0);
    wait_and_consume(fd, &event, 1, 0);
    struct sigaction action = {.sa_handler = alarm_handler};
    assert(sigemptyset(&action.sa_mask) == 0);
    assert(sigaction(SIGALRM, &action, NULL) == 0);
    const struct itimerval timer = {
        .it_interval = {.tv_usec = 30000}, .it_value = {.tv_usec = 30000}
    };
    assert(setitimer(ITIMER_REAL, &timer, NULL) == 0);
    assert(epoll_wait(fd, &event, 1, 500) == -1);
    assert(errno == EINTR);
    const struct itimerval stop = {0};
    assert(setitimer(ITIMER_REAL, &stop, NULL) == 0);
    assert(close(fd) == 0);

    int ready_pipe[2];
    assert(pipe(ready_pipe) == 0);
    struct exit_case canceled = {"p1-ep-cancel", ready_pipe[1]};
    pthread_t canceled_thread = start_waiter(&canceled, ready_pipe[0]);
    assert(pthread_cancel(canceled_thread) == 0);
    void *status;
    assert(pthread_join(canceled_thread, &status) == 0 && status == PTHREAD_CANCELED);

    static struct exit_case live;
    live = (struct exit_case){"p1-ep-live", ready_pipe[1]};
    start_waiter(&live, ready_pipe[0]);
    return 0;
}
