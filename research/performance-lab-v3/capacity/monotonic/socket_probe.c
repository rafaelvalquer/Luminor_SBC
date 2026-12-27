#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <inttypes.h>
#include <linux/bpf.h>
#include <linux/if_ether.h>
#include <linux/if_packet.h>
#include <net/if.h>
#include <poll.h>
#include <signal.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <sys/syscall.h>
#include <unistd.h>

#define SNAP 64
#define PORT 39027
#define MAP_FD(reg, fd) \
    { .code = BPF_LD | BPF_DW | BPF_IMM, .dst_reg = reg, .src_reg = BPF_PSEUDO_MAP_FD, .imm = fd }, {}
#define MOV(dst, src) \
    { .code = BPF_ALU64 | BPF_MOV | BPF_X, .dst_reg = dst, .src_reg = src }
#define IMM(dst, value) \
    { .code = BPF_ALU64 | BPF_MOV | BPF_K, .dst_reg = dst, .imm = value }
#define ADD(dst, value) \
    { .code = BPF_ALU64 | BPF_ADD | BPF_K, .dst_reg = dst, .imm = value }
#define CALL(helper) { .code = BPF_JMP | BPF_CALL, .imm = BPF_FUNC_ ## helper }
#define CHECK(op, reg, value) \
    { .code = BPF_JMP | op | BPF_K, .dst_reg = reg, .imm = value }
#define LOAD(size, offset) \
    { .code = BPF_LDX | size | BPF_MEM, .dst_reg = BPF_REG_1, .src_reg = BPF_REG_10, .off = offset }

struct sample {
    uint64_t monotonic_ns;
    unsigned char prefix[SNAP];
};

_Static_assert(sizeof(struct sample) == 72, "unexpected record size");

struct ring {
    uint64_t *consumer;
    const uint64_t *producer;
    const unsigned char *data;
    size_t capacity;
};

static volatile sig_atomic_t stopping;

static void stop(int signum)
{
    (void)signum;
    stopping = 1;
}

static int create_map(unsigned type, unsigned key, unsigned value, unsigned count)
{
    union bpf_attr attr = {.map_type = type, .key_size = key, .value_size = value, .max_entries = count};
    return syscall(SYS_bpf, BPF_MAP_CREATE, &attr, sizeof(attr));
}

static int load_probe(int events, int losses)
{
    const char license[] = "GPL";
    char log[16384] = {0};
    struct bpf_insn program[] = {
        /* Read the synthetic Ethernet/IPv4/UDP prefix. All rejects jump to return 0. */
        IMM(BPF_REG_2, 0),
        MOV(BPF_REG_3, BPF_REG_10), ADD(BPF_REG_3, -SNAP), IMM(BPF_REG_4, SNAP),
        CALL(skb_load_bytes), CHECK(BPF_JNE, BPF_REG_0, 0),
        LOAD(BPF_H, -SNAP + 12), CHECK(BPF_JNE, BPF_REG_1, htons(ETH_P_IP)),
        LOAD(BPF_B, -SNAP + 14), CHECK(BPF_JNE, BPF_REG_1, 0x45),
        LOAD(BPF_B, -SNAP + 23), CHECK(BPF_JNE, BPF_REG_1, IPPROTO_UDP),
        LOAD(BPF_H, -SNAP + 36), CHECK(BPF_JNE, BPF_REG_1, htons(PORT)),

        CALL(ktime_get_ns),
        { .code = BPF_STX | BPF_DW | BPF_MEM, .dst_reg = BPF_REG_10, .src_reg = BPF_REG_0,
          .off = -(int)sizeof(struct sample) },
        MAP_FD(BPF_REG_1, events),
        MOV(BPF_REG_2, BPF_REG_10), ADD(BPF_REG_2, -(int)sizeof(struct sample)),
        IMM(BPF_REG_3, sizeof(struct sample)), IMM(BPF_REG_4, 0),
        CALL(ringbuf_output), CHECK(BPF_JEQ, BPF_REG_0, 0),

        /* Record failed ringbuf writes separately. */
        MAP_FD(BPF_REG_1, losses),
        { .code = BPF_ST | BPF_W | BPF_MEM, .dst_reg = BPF_REG_10, .off = -76 },
        MOV(BPF_REG_2, BPF_REG_10), ADD(BPF_REG_2, -76),
        CALL(map_lookup_elem), CHECK(BPF_JEQ, BPF_REG_0, 0),
        IMM(BPF_REG_1, 1),
        { .code = BPF_STX | BPF_DW | BPF_ATOMIC, .dst_reg = BPF_REG_0, .src_reg = BPF_REG_1,
          .imm = BPF_ADD },

        IMM(BPF_REG_0, 0), { .code = BPF_JMP | BPF_EXIT },
    };
    const size_t count = sizeof(program) / sizeof(program[0]);
    for (size_t index = 0; index < count - 2; index++) {
        unsigned code = program[index].code;
        if (code == (BPF_JMP | BPF_JNE | BPF_K) || code == (BPF_JMP | BPF_JEQ | BPF_K))
            program[index].off = count - index - 3;
    }
    union bpf_attr attr = {
        .prog_type = BPF_PROG_TYPE_SOCKET_FILTER, .insn_cnt = count,
        .insns = (uintptr_t)program, .license = (uintptr_t)license,
        .log_buf = (uintptr_t)log, .log_size = sizeof(log), .log_level = 1,
    };
    int fd = syscall(SYS_bpf, BPF_PROG_LOAD, &attr, sizeof(attr));
    if (fd < 0) {
        perror("BPF_PROG_LOAD");
        fputs(log, stderr);
    }
    return fd;
}

static bool drain(struct ring *ring)
{
    uint64_t read = __atomic_load_n(ring->consumer, __ATOMIC_RELAXED);
    uint64_t published = __atomic_load_n(ring->producer, __ATOMIC_ACQUIRE);
    while (read < published) {
        const unsigned char *record = ring->data + (read & (ring->capacity - 1));
        uint32_t length = __atomic_load_n((const uint32_t *)record, __ATOMIC_ACQUIRE);
        if (length & BPF_RINGBUF_BUSY_BIT)
            break;
        if (length != sizeof(struct sample)) {
            fprintf(stderr, "Registro ringbuf inesperado: %" PRIu32 "\n", length);
            return false;
        }
        struct sample sample;
        memcpy(&sample, record + BPF_RINGBUF_HDR_SZ, sizeof(sample));
        printf("%" PRIu64 ",", sample.monotonic_ns);
        for (size_t byte = 0; byte < sizeof(sample.prefix); byte++)
            printf("%02x", (unsigned)sample.prefix[byte]);
        putchar('\n');
        read += (BPF_RINGBUF_HDR_SZ + length + 7) & ~7u;
        __atomic_store_n(ring->consumer, read, __ATOMIC_RELEASE);
    }
    return !ferror(stdout);
}

int main(void)
{
    size_t page = (size_t)sysconf(_SC_PAGESIZE);
    size_t capacity = 16 * page;
    int events = create_map(BPF_MAP_TYPE_RINGBUF, 0, 0, capacity);
    int losses = create_map(BPF_MAP_TYPE_ARRAY, sizeof(uint32_t), sizeof(uint64_t), 1);
    if (events < 0 || losses < 0) {
        perror("BPF_MAP_CREATE");
        return 1;
    }
    uint64_t *consumer = mmap(NULL, page, PROT_READ | PROT_WRITE, MAP_SHARED, events, 0);
    const void *producer = mmap(NULL, page + 2 * capacity, PROT_READ, MAP_SHARED, events, page);
    if (consumer == MAP_FAILED || producer == MAP_FAILED) {
        perror("mmap(ringbuf)");
        return 1;
    }
    struct ring ring = {consumer, producer, (const unsigned char *)producer + page, capacity};
    int filter = load_probe(events, losses);
    if (filter < 0)
        return 1;
    unsigned index = if_nametoindex("lo");
    int packet = socket(AF_PACKET, SOCK_RAW | SOCK_CLOEXEC, 0);
    if (!index || packet < 0) {
        perror("socket(AF_PACKET)/if_nametoindex(lo)");
        return 1;
    }
    int ignore = 1;
    struct sockaddr_ll address = {.sll_family = AF_PACKET, .sll_protocol = htons(ETH_P_IP), .sll_ifindex = index};
    if (setsockopt(packet, SOL_PACKET, PACKET_IGNORE_OUTGOING, &ignore, sizeof(ignore)) < 0 ||
        setsockopt(packet, SOL_SOCKET, SO_ATTACH_BPF, &filter, sizeof(filter)) < 0 ||
        bind(packet, (const struct sockaddr *)&address, sizeof(address)) < 0) {
        perror("PACKET_IGNORE_OUTGOING/SO_ATTACH_BPF/bind(lo)");
        return 1;
    }
    struct sigaction action = {.sa_handler = stop};
    if (sigaction(SIGINT, &action, NULL) < 0) {
        perror("sigaction");
        return 1;
    }
    puts("ready");
    fflush(stdout);
    struct pollfd poller = {.fd = events, .events = POLLIN};
    while (!stopping) {
        if (poll(&poller, 1, 100) < 0 && errno != EINTR) {
            perror("poll(ringbuf)");
            return 1;
        }
        if (!drain(&ring))
            return 1;
    }
    close(packet);
    if (!drain(&ring))
        return 1;
    uint32_t key = 0;
    uint64_t dropped = 0;
    union bpf_attr attr = {.map_fd = losses, .key = (uintptr_t)&key, .value = (uintptr_t)&dropped};
    if (syscall(SYS_bpf, BPF_MAP_LOOKUP_ELEM, &attr, sizeof(attr)) < 0) {
        perror("BPF_MAP_LOOKUP_ELEM");
        return 1;
    }
    printf("dropped,%" PRIu64 "\n", dropped);
    return fflush(stdout) == EOF;
}
