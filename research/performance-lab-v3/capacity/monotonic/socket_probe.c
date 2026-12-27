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
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <sys/syscall.h>
#include <unistd.h>

#define PORT 39027
#ifdef FULL_DATAGRAM
#define SNAP 8192
#define RING_PAGES 1024
#define PREFIX 42
#define TO_DONE (-1)
#define TO_LOSS (-2)
#define TO_DISCARD (-3)
#define BRANCH(op, reg, value, label) \
    { .code = BPF_JMP | op | BPF_K, .dst_reg = reg, .imm = value, .off = label }
#define SIZE(array) (sizeof(array) / sizeof((array)[0]))
#else
#define SNAP 64
#define RING_PAGES 16
#endif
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
#ifdef FULL_DATAGRAM
    uint32_t length;
    uint32_t reserved;
#endif
    unsigned char prefix[SNAP];
};

#ifdef FULL_DATAGRAM
_Static_assert(offsetof(struct sample, prefix) == 16, "unexpected datagram header size");
#else
_Static_assert(sizeof(struct sample) == 72, "unexpected record size");
#endif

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
#ifdef FULL_DATAGRAM
    const struct bpf_insn capture[] = {
        MOV(BPF_REG_6, BPF_REG_1),
        IMM(BPF_REG_2, 0),
        MOV(BPF_REG_3, BPF_REG_10), ADD(BPF_REG_3, -48), IMM(BPF_REG_4, PREFIX),
        CALL(skb_load_bytes), BRANCH(BPF_JNE, BPF_REG_0, 0, TO_DONE),
        LOAD(BPF_H, -48 + 12), BRANCH(BPF_JNE, BPF_REG_1, htons(ETH_P_IP), TO_DONE),
        LOAD(BPF_B, -48 + 23), BRANCH(BPF_JNE, BPF_REG_1, IPPROTO_UDP, TO_DONE),
        { .code = BPF_LDX | BPF_W | BPF_MEM, .dst_reg = BPF_REG_7, .src_reg = BPF_REG_6,
          .off = offsetof(struct __sk_buff, len) },
        BRANCH(BPF_JLT, BPF_REG_7, PREFIX, TO_LOSS),
        BRANCH(BPF_JGT, BPF_REG_7, SNAP, TO_LOSS),
        CALL(ktime_get_ns),
        { .code = BPF_STX | BPF_DW | BPF_MEM, .dst_reg = BPF_REG_10, .src_reg = BPF_REG_0,
          .off = -56 },
        MAP_FD(BPF_REG_1, events),
        IMM(BPF_REG_2, sizeof(struct sample)), IMM(BPF_REG_3, 0),
        CALL(ringbuf_reserve), BRANCH(BPF_JEQ, BPF_REG_0, 0, TO_LOSS),
        MOV(BPF_REG_8, BPF_REG_0),
        LOAD(BPF_DW, -56),
        { .code = BPF_STX | BPF_DW | BPF_MEM, .dst_reg = BPF_REG_8, .src_reg = BPF_REG_1 },
        { .code = BPF_STX | BPF_W | BPF_MEM, .dst_reg = BPF_REG_8, .src_reg = BPF_REG_7,
          .off = offsetof(struct sample, length) },
        MOV(BPF_REG_1, BPF_REG_6), IMM(BPF_REG_2, 0),
        MOV(BPF_REG_3, BPF_REG_8), ADD(BPF_REG_3, offsetof(struct sample, prefix)),
        MOV(BPF_REG_4, BPF_REG_7), CALL(skb_load_bytes),
        BRANCH(BPF_JNE, BPF_REG_0, 0, TO_DISCARD),
        MOV(BPF_REG_1, BPF_REG_8), IMM(BPF_REG_2, 0), CALL(ringbuf_submit),
        { .code = BPF_JMP | BPF_JA, .off = TO_DONE },
    };
    const struct bpf_insn discard[] = {MOV(BPF_REG_1, BPF_REG_8), IMM(BPF_REG_2, 0), CALL(ringbuf_discard)};
    const struct bpf_insn lost[] = {
        MAP_FD(BPF_REG_1, losses),
        { .code = BPF_ST | BPF_W | BPF_MEM, .dst_reg = BPF_REG_10, .off = -60 },
        MOV(BPF_REG_2, BPF_REG_10), ADD(BPF_REG_2, -60),
        CALL(map_lookup_elem), BRANCH(BPF_JEQ, BPF_REG_0, 0, TO_DONE),
        IMM(BPF_REG_1, 1),
        { .code = BPF_STX | BPF_DW | BPF_ATOMIC, .dst_reg = BPF_REG_0, .src_reg = BPF_REG_1,
          .imm = BPF_ADD },
    };
    const struct bpf_insn finish[] = {IMM(BPF_REG_0, 0), { .code = BPF_JMP | BPF_EXIT }};
    const size_t discard_at = SIZE(capture), lost_at = discard_at + SIZE(discard),
                 finish_at = lost_at + SIZE(lost);
    struct bpf_insn program[SIZE(capture) + SIZE(discard) + SIZE(lost) + SIZE(finish)];
    const size_t count = SIZE(program);
    memcpy(program, capture, sizeof(capture));
    memcpy(program + discard_at, discard, sizeof(discard));
    memcpy(program + lost_at, lost, sizeof(lost));
    memcpy(program + finish_at, finish, sizeof(finish));
    for (size_t index = 0; index < count; index++) {
        switch (program[index].off) {
        case TO_DONE: program[index].off = finish_at - index - 1; break;
        case TO_LOSS: program[index].off = lost_at - index - 1; break;
        case TO_DISCARD: program[index].off = discard_at - index - 1; break;
        }
    }
#else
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
#endif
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
        uint32_t flags = __atomic_load_n((const uint32_t *)record, __ATOMIC_ACQUIRE);
        if (flags & BPF_RINGBUF_BUSY_BIT)
            break;
        uint32_t length = flags & ~BPF_RINGBUF_DISCARD_BIT;
        if (length != sizeof(struct sample)) {
            fprintf(stderr, "Registro ringbuf inesperado: %" PRIu32 "\n", length);
            return false;
        }
        if (!(flags & BPF_RINGBUF_DISCARD_BIT)) {
            struct sample sample;
            memcpy(&sample, record + BPF_RINGBUF_HDR_SZ, sizeof(sample));
            size_t captured = sizeof(sample.prefix);
#ifdef FULL_DATAGRAM
            captured = sample.length;
            if (captured < PREFIX || captured > sizeof(sample.prefix)) {
                fprintf(stderr, "Datagrama ringbuf com tamanho inesperado: %zu\n", captured);
                return false;
            }
#endif
            printf("%" PRIu64 ",", sample.monotonic_ns);
            for (size_t byte = 0; byte < captured; byte++)
                printf("%02x", (unsigned)sample.prefix[byte]);
            putchar('\n');
        }
        read += (BPF_RINGBUF_HDR_SZ + length + 7) & ~7u;
        __atomic_store_n(ring->consumer, read, __ATOMIC_RELEASE);
    }
    return !ferror(stdout);
}

int main(void)
{
#ifdef FULL_DATAGRAM
    struct if_nameindex *links = if_nameindex();
    bool isolated = links && links[0].if_index && strcmp(links[0].if_name, "lo") == 0 && !links[1].if_index;
    if (links)
        if_freenameindex(links);
    if (!isolated) {
        fprintf(stderr, "O perfil de datagramas completos exige somente a interface lo.\n");
        return 1;
    }
#endif
    size_t page = (size_t)sysconf(_SC_PAGESIZE);
    size_t capacity = RING_PAGES * page;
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
