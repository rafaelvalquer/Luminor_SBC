#define _GNU_SOURCE
#include <arpa/inet.h>
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/syscall.h>
#include <sys/uio.h>
#include <time.h>
#include <unistd.h>

#define MAX_PAYLOAD 8192

static const char *output_path;
static ssize_t (*original_recv)(int, void *, size_t, int);
static ssize_t (*original_recvfrom)(int, void *, size_t, int, struct sockaddr *, socklen_t *);
static ssize_t (*original_writev)(int, const struct iovec *, int);
static ssize_t (*original_sendto)(int, const void *, size_t, int, const struct sockaddr *, socklen_t);

static void fail(const char *message)
{
    syscall(SYS_write, STDERR_FILENO, message, strlen(message));
    _exit(126);
}

__attribute__((constructor)) static void initialize(void)
{
    original_recv = dlsym(RTLD_NEXT, "recv");
    original_recvfrom = dlsym(RTLD_NEXT, "recvfrom");
    original_writev = dlsym(RTLD_NEXT, "writev");
    original_sendto = dlsym(RTLD_NEXT, "sendto");
    if (!original_recv || !original_recvfrom || !original_writev || !original_sendto)
        fail("sip-process-order: símbolos libc indisponíveis\n");

    const char *expected = getenv("LUMINOR_SIP_ORDER_EXE");
    const char *path = getenv("LUMINOR_SIP_ORDER_LOG");
    char executable[PATH_MAX];
    ssize_t length = readlink("/proc/self/exe", executable, sizeof(executable) - 1);
    if (!expected || !path || length < 0)
        return;
    executable[length] = '\0';
    if (strcmp(expected, executable) != 0)
        return;
    output_path = path;
}

static unsigned long long timestamp(void)
{
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0)
        fail("sip-process-order: relógio indisponível\n");
    return (unsigned long long)ts.tv_sec * 1000000000ULL + (unsigned long long)ts.tv_nsec;
}

static unsigned long long begin_observation(void)
{
    if (!output_path)
        return 0;
    int saved = errno;
    unsigned long long now = timestamp();
    errno = saved;
    return now;
}

static int ng_peer(int fd, struct sockaddr_in *peer)
{
    socklen_t size = sizeof(*peer);
    if (getpeername(fd, (struct sockaddr *)peer, &size) != 0 ||
        size != sizeof(*peer) || peer->sin_family != AF_INET ||
        peer->sin_addr.s_addr != htonl(INADDR_LOOPBACK))
        return 0;
    unsigned port = ntohs(peer->sin_port);
    return port >= 22250 && port <= 22253;
}

static void emit(int fd, const struct sockaddr_in *peer, const char *kind,
                 const void *payload, size_t size, unsigned long long start,
                 unsigned long long end)
{
    struct sockaddr_in local;
    socklen_t local_size = sizeof(local);
    char ip[INET_ADDRSTRLEN];
    if (size > MAX_PAYLOAD || getsockname(fd, (struct sockaddr *)&local, &local_size) != 0 ||
        local_size != sizeof(local) || local.sin_family != AF_INET ||
        !inet_ntop(AF_INET, &peer->sin_addr, ip, sizeof(ip)))
        fail("sip-process-order: datagrama fora do escopo de captura\n");
    unsigned local_port = ntohs(local.sin_port);
    if (strcmp(kind, "sip_send") == 0 && local_port != 5060)
        return;

    static const char hex[] = "0123456789abcdef";
    char record[256 + MAX_PAYLOAD * 2];
    int prefix = snprintf(record, sizeof(record),
        "{\"kind\":\"%s\",\"pid\":%ld,\"tid\":%ld,\"start_ns\":%llu,\"end_ns\":%llu,"
        "\"local_port\":%u,\"peer_port\":%u,\"peer_ip\":\"%s\",\"payload_hex\":\"",
        kind, (long)getpid(), syscall(SYS_gettid), start, end, local_port, ntohs(peer->sin_port), ip);
    if (prefix < 0 || (size_t)prefix + size * 2 + 3 > sizeof(record))
        fail("sip-process-order: registro excedeu o limite\n");
    const unsigned char *bytes = payload;
    size_t offset = (size_t)prefix;
    for (size_t i = 0; i < size; i++) {
        record[offset++] = hex[bytes[i] >> 4];
        record[offset++] = hex[bytes[i] & 15];
    }
    record[offset++] = '"';
    record[offset++] = '}';
    record[offset++] = '\n';
    int output = open(output_path, O_WRONLY | O_APPEND | O_CLOEXEC | O_NOFOLLOW);
    if (output < 0 || syscall(SYS_write, output, record, offset) != (ssize_t)offset)
        fail("sip-process-order: gravação incompleta\n");
    close(output);
}

static void observe_recv(int fd, const void *buffer, size_t capacity, ssize_t result,
                         unsigned long long start)
{
    if (!start || result <= 0)
        return;
    int saved = errno;
    unsigned long long end = timestamp();
    struct sockaddr_in peer;
    if (ng_peer(fd, &peer)) {
        if ((size_t)result > capacity)
            fail("sip-process-order: recepção NG truncada\n");
        emit(fd, &peer, "ng_recv", buffer, (size_t)result, start, end);
    }
    errno = saved;
}

ssize_t recv(int fd, void *buffer, size_t size, int flags)
{
    unsigned long long start = begin_observation();
    ssize_t result = original_recv(fd, buffer, size, flags);
    observe_recv(fd, buffer, size, result, start);
    return result;
}

ssize_t recvfrom(int fd, void *buffer, size_t size, int flags, struct sockaddr *address, socklen_t *length)
{
    unsigned long long start = begin_observation();
    ssize_t result = original_recvfrom(fd, buffer, size, flags, address, length);
    observe_recv(fd, buffer, size, result, start);
    return result;
}

ssize_t writev(int fd, const struct iovec *vectors, int count)
{
    unsigned long long start = begin_observation();
    ssize_t result = original_writev(fd, vectors, count);
    if (start && result > 0) {
        int saved = errno;
        unsigned long long end = timestamp();
        struct sockaddr_in peer;
        if (ng_peer(fd, &peer)) {
            unsigned char bytes[MAX_PAYLOAD];
            if (result > MAX_PAYLOAD)
                fail("sip-process-order: envio NG excedeu o limite\n");
            size_t used = 0;
            for (int i = 0; i < count && used < (size_t)result; i++) {
                size_t size = vectors[i].iov_len;
                if (size > (size_t)result - used)
                    fail("sip-process-order: envio NG parcial\n");
                memcpy(bytes + used, vectors[i].iov_base, size);
                used += size;
            }
            if (used != (size_t)result)
                fail("sip-process-order: tamanho NG divergente\n");
            emit(fd, &peer, "ng_send", bytes, used, start, end);
        }
        errno = saved;
    }
    return result;
}

ssize_t sendto(int fd, const void *buffer, size_t size, int flags,
               const struct sockaddr *address, socklen_t length)
{
    unsigned long long start = begin_observation();
    ssize_t result = original_sendto(fd, buffer, size, flags, address, length);
    if (start && result > 0 && length == sizeof(struct sockaddr_in) && address &&
        address->sa_family == AF_INET &&
        ((result >= 7 && memcmp(buffer, "INVITE ", 7) == 0) ||
         (result >= 12 && memcmp(buffer, "SIP/2.0 200 ", 12) == 0))) {
        int saved = errno;
        unsigned long long end = timestamp();
        if ((size_t)result != size)
            fail("sip-process-order: envio SIP parcial\n");
        emit(fd, (const struct sockaddr_in *)address, "sip_send", buffer, size, start, end);
        errno = saved;
    }
    return result;
}
