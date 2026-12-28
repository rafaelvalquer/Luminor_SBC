#define _GNU_SOURCE
#include <arpa/inet.h>
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <limits.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

/* Exclusivo para a fixture PCMA em loopback de verify_bridge_udp_stage.py. */
enum { FRAME_SIZE = 172, FIRST_MEDIA = 30000, LAST_MEDIA = 30099, MAX_RECORDS = 4096 };
static ssize_t (*next_recvmsg)(int, struct msghdr *, int);
static ssize_t (*next_sendmsg)(int, const struct msghdr *, int);
static int output = -1;
static atomic_uint record_count;

static void fail(const char *message)
{
    (void)write(STDERR_FILENO, message, strlen(message));
    _exit(126);
}

__attribute__((constructor)) static void initialize(void)
{
    next_recvmsg = dlsym(RTLD_NEXT, "recvmsg");
    next_sendmsg = dlsym(RTLD_NEXT, "sendmsg");
    if (!next_recvmsg || !next_sendmsg)
        fail("bridge-udp-stage: símbolos indisponíveis\n");

    const char *expected = getenv("LUMINOR_UDP_STAGE_EXE");
    const char *path = getenv("LUMINOR_UDP_STAGE_LOG");
    if (!expected || !path)
        return;

    char executable[PATH_MAX];
    ssize_t size = readlink("/proc/self/exe", executable, sizeof(executable) - 1);
    if (size < 0 || size >= (ssize_t)sizeof(executable) - 1)
        fail("bridge-udp-stage: executável indeterminado\n");
    executable[size] = '\0';
    if (strcmp(executable, expected) != 0)
        return;
    if (path[0] != '/')
        fail("bridge-udp-stage: caminho relativo recusado\n");
    output = open(path, O_WRONLY | O_CREAT | O_EXCL | O_APPEND | O_CLOEXEC | O_NOFOLLOW, 0600);
    if (output < 0)
        fail("bridge-udp-stage: arquivo de evidência indisponível\n");
}

static uint64_t timestamp(clockid_t clock)
{
    struct timespec value;
    if (clock_gettime(clock, &value) != 0)
        fail("bridge-udp-stage: relógio indisponível\n");
    return (uint64_t)value.tv_sec * UINT64_C(1000000000) + (uint64_t)value.tv_nsec;
}

static uint64_t start_observation(void)
{
    if (output < 0)
        return 0;
    int saved = errno;
    uint64_t start = timestamp(CLOCK_MONOTONIC);
    errno = saved;
    return start;
}

static int in_scope(int fd)
{
    struct sockaddr_in local;
    socklen_t length = sizeof(local);
    if (getsockname(fd, (struct sockaddr *)&local, &length) != 0 ||
            length != sizeof(local) || local.sin_family != AF_INET)
        return 0;
    unsigned port = ntohs(local.sin_port);
    return local.sin_addr.s_addr == htonl(INADDR_LOOPBACK) &&
            port >= FIRST_MEDIA && port <= LAST_MEDIA;
}

static int gather_pcma(const struct msghdr *message, unsigned char packet[FRAME_SIZE])
{
    size_t position = 0;
    for (size_t index = 0; index < message->msg_iovlen && position < FRAME_SIZE; index++) {
        const struct iovec *vec = &message->msg_iov[index];
        size_t length = vec->iov_len < FRAME_SIZE - position ? vec->iov_len : FRAME_SIZE - position;
        if (length == 0)
            continue;
        memcpy(packet + position, vec->iov_base, length);
        position += length;
    }
    return position == FRAME_SIZE && packet[0] == 0x80 && (packet[1] & 0x7f) == 8;
}

static void observe(const char *stage, int fd, const struct msghdr *message,
                    ssize_t result, uint64_t start)
{
    if (!start || result != FRAME_SIZE)
        return;
    int saved = errno;
    uint64_t end = timestamp(CLOCK_MONOTONIC);
    uint64_t wall = timestamp(CLOCK_REALTIME);
    unsigned char packet[FRAME_SIZE];
    if (in_scope(fd) && gather_pcma(message, packet)) {
        if (atomic_fetch_add_explicit(&record_count, 1, memory_order_relaxed) >= MAX_RECORDS)
            fail("bridge-udp-stage: limite de registros atingido\n");
        static const char hex[] = "0123456789abcdef";
        char line[128 + FRAME_SIZE * 2 + 1];
        int prefix = snprintf(line, sizeof(line), "%s\t%" PRIu64 "\t%" PRIu64 "\t%" PRIu64 "\t%ld\t%d\t",
                              stage, start, end, wall, syscall(SYS_gettid), fd);
        if (prefix < 0 || (size_t)prefix + FRAME_SIZE * 2 >= sizeof(line))
            fail("bridge-udp-stage: registro excedeu o limite\n");
        size_t offset = (size_t)prefix;
        for (size_t i = 0; i < FRAME_SIZE; i++) {
            line[offset++] = hex[packet[i] >> 4];
            line[offset++] = hex[packet[i] & 15];
        }
        line[offset++] = '\n';
        if (write(output, line, offset) != (ssize_t)offset)
            fail("bridge-udp-stage: gravação incompleta\n");
    }
    errno = saved;
}

ssize_t recvmsg(int fd, struct msghdr *message, int flags)
{
    uint64_t start = start_observation();
    ssize_t result = next_recvmsg(fd, message, flags);
    if (result == FRAME_SIZE && !(message->msg_flags & MSG_TRUNC) && !(flags & (MSG_PEEK | MSG_TRUNC)))
        observe("recv", fd, message, result, start);
    return result;
}

ssize_t sendmsg(int fd, const struct msghdr *message, int flags)
{
    uint64_t start = start_observation();
    ssize_t result = next_sendmsg(fd, message, flags);
    observe("send", fd, message, result, start);
    return result;
}
