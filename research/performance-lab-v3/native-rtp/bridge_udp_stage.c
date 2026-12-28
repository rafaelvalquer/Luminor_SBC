#define _GNU_SOURCE
#include <arpa/inet.h>
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <limits.h>
#include <stddef.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

/* Sonda de diagnóstico nas bancadas autorizadas. FRAME_SIZE é o tamanho do slot v1. */
enum { FRAME_SIZE = 172, FIRST_MEDIA = 30000, LAST_MEDIA = 30099, MAX_RECORDS = 4096 };
enum { PCMA_PT = 8, G729_PT = 18, G729_FRAME_SIZE = 32 };
enum { BUFFER_RECORDS = 8192, MAX_BUFFER_RECORDS = 131072, RECV_STAGE = 1, SEND_STAGE = 2 };
enum { TRACKED_FDS = 8192, FD_PORT_MASK = 0xffff, FD_BUSY = 0x10000,
       FD_QUARANTINED = 0x20000, FD_NEXT = 0x40000 };
struct buffered_record {
    uint64_t start, end, wall;
    uint32_t tid, fd;
    _Atomic uint32_t published;
    uint8_t stage, reserved;
    uint16_t port;
    unsigned char packet[FRAME_SIZE];
    unsigned char padding[4];
};

struct buffered_log {
    char magic[8];
    uint32_t version, record_size, capacity;
    _Atomic uint32_t slots, overflow;
    uint32_t reserved;
    struct buffered_record records[];
};

struct capture_window {
    _Atomic uint64_t start_ns;
    _Atomic uint64_t end_ns;
};

_Static_assert(__BYTE_ORDER__ == __ORDER_LITTLE_ENDIAN__, "little-endian required");
_Static_assert(ATOMIC_INT_LOCK_FREE == 2, "lock-free uint32 required");
_Static_assert(ATOMIC_LONG_LOCK_FREE == 2, "lock-free uint64 required");
_Static_assert(offsetof(struct buffered_log, records) == 32, "wire header stride");
_Static_assert(sizeof(struct buffered_record) == 216, "wire record stride");
_Static_assert(offsetof(struct buffered_record, packet) == 40, "wire payload offset");
_Static_assert(sizeof(struct capture_window) == 16, "capture control stride");
_Static_assert((offsetof(struct buffered_log, records) % _Alignof(struct capture_window) == 0 &&
                sizeof(struct buffered_record) % _Alignof(struct capture_window) == 0), "capture control alignment");

static ssize_t (*next_recvmsg)(int, struct msghdr *, int);
static ssize_t (*next_sendmsg)(int, const struct msghdr *, int);
static int (*next_bind)(int, const struct sockaddr *, socklen_t);
static int (*next_close)(int);
static int (*next_dup2)(int, int);
static int (*next_dup3)(int, int, int);
static int output = -1;
static atomic_uint record_count;
static struct buffered_log *buffer;
static uint32_t buffer_capacity;
static const struct capture_window *window;
static uint32_t media_address = INADDR_LOOPBACK;
static uint16_t media_first = FIRST_MEDIA, media_last = LAST_MEDIA;
static int track_ports;
static size_t frame_size = FRAME_SIZE;
static uint8_t payload_type = PCMA_PT;
static _Atomic uint64_t port_by_fd[TRACKED_FDS];

static void fail(const char *message)
{
    (void)write(STDERR_FILENO, message, strlen(message));
    _exit(126);
}

static void p4_scope(const char *ports)
{
    char *delimiter, *end;
    errno = 0;
    unsigned long first = strtoul(ports, &delimiter, 10);
    if (errno || delimiter == ports || *delimiter != ':' || first < 32000 || first > UINT16_MAX)
        fail("bridge-udp-stage: início de faixa P4 inválido\n");
    unsigned long last = strtoul(delimiter + 1, &end, 10);
    if (errno || end == delimiter + 1 || *end || last < first || last > UINT16_MAX)
        fail("bridge-udp-stage: fim de faixa P4 inválido\n");
    media_address = UINT32_C(0xc0a83814);
    media_first = (uint16_t)first;
    media_last = (uint16_t)last;
}

static void open_buffer(const char *fd_text, int bounded)
{
    char *tail;
    errno = 0;
    long fd_value = strtol(fd_text, &tail, 10);
    if (errno || tail == fd_text || *tail || fd_value < 3 || fd_value > INT_MAX)
        fail("bridge-udp-stage: descritor de memória inválido\n");
    int fd = (int)fd_value;
    struct stat info;
    int seals = fcntl(fd, F_GET_SEALS);
    const int required = F_SEAL_GROW | F_SEAL_SHRINK;
    const size_t header = offsetof(struct buffered_log, records);
    const size_t trailer = bounded ? sizeof(*window) : 0;
    const size_t stride = sizeof(struct buffered_record);
    const size_t min_length = header + trailer + BUFFER_RECORDS * stride;
    const size_t max_length = header + trailer + (bounded ? MAX_BUFFER_RECORDS : BUFFER_RECORDS) * stride;
    if (seals < 0 || (seals & required) != required || fstat(fd, &info) != 0 ||
            !S_ISREG(info.st_mode) || info.st_size < (off_t)min_length || info.st_size > (off_t)max_length ||
            ((size_t)info.st_size - header - trailer) % stride != 0)
        fail("bridge-udp-stage: buffer sem tamanho fixo\n");
    const size_t length = (size_t)info.st_size;
    const size_t data_length = length - trailer;
    buffer_capacity = (uint32_t)((data_length - header) / stride);
    void *mapped = mmap(NULL, length, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    if (mapped == MAP_FAILED)
        fail("bridge-udp-stage: mmap falhou\n");
    close(fd);
    buffer = mapped;
    memset(buffer, 0, data_length);
    memcpy(buffer->magic, "LURTPB1", sizeof(buffer->magic));
    buffer->version = 1;
    buffer->record_size = sizeof(struct buffered_record);
    buffer->capacity = buffer_capacity;
    if (bounded)
        window = (const struct capture_window *)((unsigned char *)mapped + data_length);
}

__attribute__((constructor)) static void initialize(void)
{
    next_recvmsg = dlsym(RTLD_NEXT, "recvmsg");
    next_sendmsg = dlsym(RTLD_NEXT, "sendmsg");
    next_bind = dlsym(RTLD_NEXT, "bind");
    next_close = dlsym(RTLD_NEXT, "close");
    next_dup2 = dlsym(RTLD_NEXT, "dup2");
    next_dup3 = dlsym(RTLD_NEXT, "dup3");
    if (!next_recvmsg || !next_sendmsg || !next_bind || !next_close || !next_dup2 || !next_dup3)
        fail("bridge-udp-stage: símbolos indisponíveis\n");

    const char *expected = getenv("LUMINOR_UDP_STAGE_EXE");
    const char *path = getenv("LUMINOR_UDP_STAGE_LOG");
    const char *fd_text = getenv("LUMINOR_UDP_STAGE_MEMFD");
    if (!expected || (!path && !fd_text))
        return;

    char executable[PATH_MAX];
    ssize_t size = readlink("/proc/self/exe", executable, sizeof(executable) - 1);
    if (size < 0 || size >= (ssize_t)sizeof(executable) - 1)
        fail("bridge-udp-stage: executável indeterminado\n");
    executable[size] = '\0';
    if (strcmp(executable, expected) != 0)
        return;
    const char *tracking = getenv("LUMINOR_UDP_STAGE_TRACK_PORTS");
    if (tracking && strcmp(tracking, "1") != 0)
        fail("bridge-udp-stage: seleção de portas inválida\n");
    track_ports = tracking != NULL;
    const char *p4_ports = getenv("LUMINOR_UDP_STAGE_P4_PORTS");
    if (p4_ports) {
        if (!fd_text || !track_ports)
            fail("bridge-udp-stage: coleta P4 exige buffer e registro de portas\n");
        p4_scope(p4_ports);
    }
    const char *codec = getenv("LUMINOR_UDP_STAGE_CODEC");
    if (codec && strcmp(codec, "PCMA") != 0) {
        if (strcmp(codec, "G729") != 0)
            fail("bridge-udp-stage: codec de coleta inválido\n");
        if (!p4_ports)
            fail("bridge-udp-stage: coleta G729 exige buffer P4\n");
        frame_size = G729_FRAME_SIZE;
        payload_type = G729_PT;
    }
    if (fd_text) {
        if (path)
            fail("bridge-udp-stage: destinos de evidência incompatíveis\n");
        open_buffer(fd_text, p4_ports != NULL);
        return;
    }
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
    if (output < 0 && !buffer)
        return 0;
    uint64_t first = window ? atomic_load_explicit(&window->start_ns, memory_order_acquire) : 0;
    if (window && !first)
        return 0;
    int saved = errno;
    uint64_t start = timestamp(CLOCK_MONOTONIC);
    errno = saved;
    if (window && (start < first || start >= atomic_load_explicit(&window->end_ns, memory_order_relaxed)))
        return 0;
    return start;
}

static uint16_t local_media_port(const struct sockaddr *address, socklen_t length)
{
    if (!address || length != sizeof(struct sockaddr_in) || address->sa_family != AF_INET)
        return 0;
    struct sockaddr_in local;
    memcpy(&local, address, sizeof(local));
    uint16_t port = ntohs(local.sin_port);
    if (ntohl(local.sin_addr.s_addr) != media_address || port < media_first || port > media_last)
        return 0;
    return port;
}

static uint16_t scope_port(int fd)
{
    struct sockaddr_in local;
    socklen_t length = sizeof(local);
    if (getsockname(fd, (struct sockaddr *)&local, &length) != 0)
        return 0;
    return local_media_port((const struct sockaddr *)&local, length);
}

static _Atomic uint64_t *port_slot(int fd)
{
    return track_ports && fd >= 0 && fd < TRACKED_FDS ? &port_by_fd[fd] : NULL;
}

static uint64_t next_tag(uint64_t prior)
{
    return (prior & ~(uint64_t)(FD_PORT_MASK | FD_BUSY | FD_QUARANTINED)) + FD_NEXT;
}

/* Operações concorrentes de ciclo de vida no mesmo FD tornam a coleta daquele FD ambígua. */
static uint64_t begin_fd_change(_Atomic uint64_t *slot, uint16_t *prior_port)
{
    if (!slot)
        return 0;
    uint64_t prior = atomic_load_explicit(slot, memory_order_relaxed);
    uint64_t marker;
    do {
        if (prior & FD_QUARANTINED)
            return 0;
        marker = next_tag(prior) | (prior & FD_BUSY ? FD_QUARANTINED : FD_BUSY);
    } while (!atomic_compare_exchange_weak_explicit(slot, &prior, marker, memory_order_acq_rel, memory_order_relaxed));
    if (marker & FD_QUARANTINED)
        return 0;
    if (prior_port)
        *prior_port = prior & FD_PORT_MASK;
    return marker;
}

static void finish_fd_change(_Atomic uint64_t *slot, uint64_t busy, uint16_t port)
{
    if (busy)
        atomic_compare_exchange_strong_explicit(slot, &busy, (busy & ~(uint64_t)FD_BUSY) | port,
                                                memory_order_release, memory_order_relaxed);
}

int bind(int fd, const struct sockaddr *address, socklen_t length)
{
    if (!next_bind)
        return (int)syscall(SYS_bind, fd, address, length);
    _Atomic uint64_t *slot = port_slot(fd);
    uint16_t port = 0;
    uint64_t busy = begin_fd_change(slot, &port);
    int rc = next_bind(fd, address, length);
    if (rc == 0 && busy) {
        int saved = errno;
        port = scope_port(fd);
        errno = saved;
    }
    finish_fd_change(slot, busy, port);
    return rc;
}

int close(int fd)
{
    if (!next_close)
        return (int)syscall(SYS_close, fd);
    _Atomic uint64_t *slot = port_slot(fd);
    uint64_t busy = begin_fd_change(slot, NULL);
    int rc = next_close(fd);
    finish_fd_change(slot, busy, 0);
    return rc;
}

int dup2(int old_fd, int new_fd)
{
    if (!next_dup2)
        return (int)syscall(SYS_dup2, old_fd, new_fd);
    _Atomic uint64_t *slot = old_fd == new_fd ? NULL : port_slot(new_fd);
    uint64_t busy = begin_fd_change(slot, NULL);
    int rc = next_dup2(old_fd, new_fd);
    finish_fd_change(slot, busy, 0);
    return rc;
}

int dup3(int old_fd, int new_fd, int flags)
{
    if (!next_dup3)
        return (int)syscall(SYS_dup3, old_fd, new_fd, flags);
    _Atomic uint64_t *slot = old_fd == new_fd ? NULL : port_slot(new_fd);
    uint64_t busy = begin_fd_change(slot, NULL);
    int rc = next_dup3(old_fd, new_fd, flags);
    finish_fd_change(slot, busy, 0);
    return rc;
}

static uint16_t observed_port(int fd, _Atomic uint64_t *slot, uint64_t before)
{
    if (!slot)
        return scope_port(fd);
    if (before & (FD_BUSY | FD_QUARANTINED))
        return 0;
    uint16_t port = before & FD_PORT_MASK;
    if (!port)
        port = scope_port(fd);
    return atomic_load_explicit(slot, memory_order_acquire) == before ? port : 0;
}

static int gather_rtp(const struct msghdr *message, unsigned char packet[FRAME_SIZE])
{
    size_t position = 0;
    for (size_t index = 0; index < message->msg_iovlen && position < frame_size; index++) {
        const struct iovec *vec = &message->msg_iov[index];
        size_t remaining = frame_size - position;
        size_t length = vec->iov_len < remaining ? vec->iov_len : remaining;
        if (length == 0)
            continue;
        memcpy(packet + position, vec->iov_base, length);
        position += length;
    }
    return position == frame_size && packet[0] == 0x80 && (packet[1] & 0x7f) == payload_type;
}

static void record_buffered(uint8_t stage, int fd, uint16_t port, const unsigned char packet[FRAME_SIZE],
                            uint64_t start, uint64_t end, uint64_t wall)
{
    if (atomic_load_explicit(&buffer->overflow, memory_order_relaxed))
        return;
    uint32_t slot = atomic_fetch_add_explicit(&buffer->slots, 1, memory_order_relaxed);
    if (slot >= buffer_capacity) {
        atomic_store_explicit(&buffer->overflow, 1, memory_order_relaxed);
        return;
    }
    struct buffered_record *row = &buffer->records[slot];
    row->start = start;
    row->end = end;
    row->wall = wall;
    row->tid = (uint32_t)syscall(SYS_gettid);
    row->fd = (uint32_t)fd;
    row->stage = stage;
    row->port = port;
    memcpy(row->packet, packet, frame_size);
    if (frame_size < FRAME_SIZE)
        memset(row->packet + frame_size, 0, FRAME_SIZE - frame_size);
    atomic_store_explicit(&row->published, 1, memory_order_release);
}

static void observe(uint8_t stage, int fd, const struct msghdr *message,
                    ssize_t result, uint64_t start, _Atomic uint64_t *slot, uint64_t before)
{
    if (!start || result != (ssize_t)frame_size)
        return;
    int saved = errno;
    uint64_t end = timestamp(CLOCK_MONOTONIC);
    if (window && end > atomic_load_explicit(&window->end_ns, memory_order_relaxed)) {
        errno = saved;
        return;
    }
    uint64_t wall = timestamp(CLOCK_REALTIME);
    unsigned char packet[FRAME_SIZE];
    uint16_t port = observed_port(fd, slot, before);
    if (port && gather_rtp(message, packet)) {
        if (buffer) {
            record_buffered(stage, fd, port, packet, start, end, wall);
            errno = saved;
            return;
        }
        if (atomic_fetch_add_explicit(&record_count, 1, memory_order_relaxed) >= MAX_RECORDS)
            fail("bridge-udp-stage: limite de registros atingido\n");
        static const char hex[] = "0123456789abcdef";
        char line[128 + FRAME_SIZE * 2 + 1];
        int prefix = snprintf(line, sizeof(line), "%s\t%" PRIu64 "\t%" PRIu64 "\t%" PRIu64 "\t%ld\t%d\t",
                              stage == RECV_STAGE ? "recv" : "send", start, end, wall, syscall(SYS_gettid), fd);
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
    _Atomic uint64_t *slot = port_slot(fd);
    uint64_t before = slot ? atomic_load_explicit(slot, memory_order_acquire) : 0;
    uint64_t start = start_observation();
    ssize_t result = next_recvmsg(fd, message, flags);
    if (result == (ssize_t)frame_size && !(message->msg_flags & MSG_TRUNC) && !(flags & (MSG_PEEK | MSG_TRUNC)))
        observe(RECV_STAGE, fd, message, result, start, slot, before);
    return result;
}

ssize_t sendmsg(int fd, const struct msghdr *message, int flags)
{
    _Atomic uint64_t *slot = port_slot(fd);
    uint64_t before = slot ? atomic_load_explicit(slot, memory_order_acquire) : 0;
    uint64_t start = start_observation();
    ssize_t result = next_sendmsg(fd, message, flags);
    observe(SEND_STAGE, fd, message, result, start, slot, before);
    return result;
}
