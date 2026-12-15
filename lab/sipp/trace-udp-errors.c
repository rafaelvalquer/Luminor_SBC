#define _GNU_SOURCE
#include <arpa/inet.h>
#include <dlfcn.h>
#include <errno.h>
#include <inttypes.h>
#include <netinet/in.h>
#include <pthread.h>
#include <stdio.h>
#include <sys/socket.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

static pthread_once_t symbols_once = PTHREAD_ONCE_INIT;
static ssize_t (*next_send)(int, const void *, size_t, int);
static int (*next_connect)(int, const struct sockaddr *, socklen_t);

static void resolve_symbols(void)
{
    next_send = dlsym(RTLD_NEXT, "send");
    next_connect = dlsym(RTLD_NEXT, "connect");
    if (next_send == NULL || next_connect == NULL)
        _exit(125);
}

/* Initialize on load and also support calls from earlier ELF constructors. */
__attribute__((constructor)) static void initialize_probe(void)
{
    int saved = errno;
    pthread_once(&symbols_once, resolve_symbols);
    errno = saved;
}

static void describe_endpoint(int fd, int peer, char *text, size_t capacity)
{
    struct sockaddr_storage storage;
    socklen_t length = sizeof(storage);
    struct sockaddr *sa = (struct sockaddr *)&storage;
    int rc = peer ? getpeername(fd, sa, &length) : getsockname(fd, sa, &length);
    char address[INET6_ADDRSTRLEN];
    unsigned port;
    const void *binary;

    if (rc != 0)
        return;
    if (storage.ss_family == AF_INET) {
        const struct sockaddr_in *ipv4 = (const struct sockaddr_in *)&storage;
        binary = &ipv4->sin_addr;
        port = ntohs(ipv4->sin_port);
    } else if (storage.ss_family == AF_INET6) {
        const struct sockaddr_in6 *ipv6 = (const struct sockaddr_in6 *)&storage;
        binary = &ipv6->sin6_addr;
        port = ntohs(ipv6->sin6_port);
    } else {
        return;
    }
    if (inet_ntop(storage.ss_family, binary, address, sizeof(address)) != NULL)
        snprintf(text, capacity, storage.ss_family == AF_INET6 ? "[%s]:%u" : "%s:%u", address, port);
}

static void record_failure(const char *operation, int fd, int failure)
{
    struct timespec observed;
    int protocol;
    socklen_t length = sizeof(protocol);
    char local[64] = "-", peer[64] = "-", line[320];

    if (clock_gettime(CLOCK_REALTIME, &observed) != 0 ||
        getsockopt(fd, SOL_SOCKET, SO_PROTOCOL, &protocol, &length) != 0 ||
        protocol != IPPROTO_UDP)
        return;
    describe_endpoint(fd, 0, local, sizeof(local));
    describe_endpoint(fd, 1, peer, sizeof(peer));
    int count = snprintf(line, sizeof(line),
                         "SIPP_UDP_ERROR epoch=%" PRIdMAX ".%09ld pid=%ld tid=%ld op=%s fd=%d errno=%d local=%s peer=%s\n",
                         (intmax_t)observed.tv_sec, observed.tv_nsec, (long)getpid(),
                         syscall(SYS_gettid), operation, fd, failure, local, peer);
    if (count > 0 && (size_t)count < sizeof(line))
        (void)syscall(SYS_write, STDERR_FILENO, line, (size_t)count);
}

ssize_t send(int fd, const void *buffer, size_t length, int flags)
{
    initialize_probe();
    ssize_t result = next_send(fd, buffer, length, flags);
    if (result < 0) {
        int failure = errno;
        if (failure != EAGAIN && failure != EWOULDBLOCK && failure != EINTR)
            record_failure("send", fd, failure);
        errno = failure;
    }
    return result;
}

int connect(int fd, const struct sockaddr *destination, socklen_t length)
{
    initialize_probe();
    int result = next_connect(fd, destination, length);
    if (result < 0) {
        int failure = errno;
        record_failure("connect", fd, failure);
        errno = failure;
    }
    return result;
}
