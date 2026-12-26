/* Teste focal off-line. gcc -std=c11 -O1 -pthread test_fastpath_invariants.c */
#ifdef NDEBUG
#error "Execute os testes de invariantes com assert habilitado"
#endif
#ifdef __linux__
#define main fastpath_prototype_main
#define sendmmsg fake_sendmmsg
#else
#define FASTPATH_CORE_ONLY
#endif
#include "../../performance-lab-v2/rtp-fastpath/hybrid-dataplane/src/fastpath.c"
#undef main
#undef sendmmsg
#include <assert.h>

static void test_hash_bits(void)
{
    unsigned occupied[MAX_WORKERS] = {0};
    for (uint64_t id = 0; id < 1024; id++) {
        int worker = worker_for(id, MAX_WORKERS);
        unsigned slot = (unsigned)(mix64(id) & SESS_MASK);
        occupied[worker] |= 1u << (slot % MAX_WORKERS);
    }
    for (int worker = 0; worker < MAX_WORKERS; worker++)
        assert(occupied[worker] == (1u << MAX_WORKERS) - 1);
}

static void test_collisions(void)
{
    shard_t *shard = malloc(sizeof(*shard));
    assert(shard);
    shard_init(shard, SESS_CAP);
    pkt_t packet = {0};
    uint32_t home = (uint32_t)(mix64(0) & SESS_MASK);
    for (unsigned n = 0; n < STATS_EVERY; n++)
        assert(!shard_process(shard, packet));
    uint32_t previous_cold = shard->hot[home].cold_slot;
    assert(previous_cold);
    assert(shard->cold[previous_cold - 1].pkts == 1);

    unsigned collisions = 0;
    for (uint64_t id = 1; collisions < SESS_WAYS; id++) {
        if ((mix64(id) & SESS_MASK) == home) {
            packet.call_id = id;
            collisions++;
            assert(shard_process(shard, packet) == (collisions == SESS_WAYS));
            assert(shard->hot[home].key == (collisions == SESS_WAYS ? id : 0));
            assert(shard->hot[home].cold_slot == previous_cold);
        }
    }
    assert(shard->pool.n_free == POOL_CAP - SESS_WAYS);
    assert(shard->hot[home].seq == 1);
    cold_t cold = shard->cold[previous_cold - 1];
    assert(!cold.pkts && !cold.bytes && !cold.jitter && !cold.last_ts);
    uint32_t spare = pool_alloc(&shard->pool);
    pool_free(&shard->pool, spare);
    assert(shard->pool.n_free == POOL_CAP - SESS_WAYS);
    shard_init(shard, SESS_CAP / MAX_WORKERS);
    assert(shard->pool.n_free * MAX_WORKERS == SESS_CAP);
    assert(shard->mask == SESS_CAP / MAX_WORKERS - 1);
    free(shard);
}

enum { UPDATES = 1024 };

static void *update_control(void *value)
{
    naive_table_t *table = value;
    pkt_t packet = {0};
    for (int i = 0; i < UPDATES; i++)
        assert(!naive_process(table, packet));
    return NULL;
}

static void test_control_concurrency(void)
{
    naive_table_t *table = malloc(sizeof(*table));
    assert(table);
    naive_init(table);
    pthread_t threads[MAX_WORKERS];
    for (int i = 0; i < MAX_WORKERS; i++)
        assert(pthread_create(&threads[i], NULL, update_control, table) == 0);
    for (int i = 0; i < MAX_WORKERS; i++)
        assert(pthread_join(threads[i], NULL) == 0);
    const aos_t *entry = &table->slots[mix64(0) & SESS_MASK];
    assert(entry->occupied);
    assert(entry->seq == MAX_WORKERS * UPDATES);
    assert(entry->pkts == MAX_WORKERS * UPDATES / STATS_EVERY);
    naive_destroy(table);
    naive_init(table);
    assert(!entry->occupied);
    naive_destroy(table);
    free(table);
}

static void test_batches_and_ring(void)
{
    assert(next_batch(31, 31) == 32);
    assert(next_batch(32, 32) == 32);
    assert(next_batch(31, 15) == 29);
    assert(next_batch(2, 0) == 1);
    assert(next_batch(1, 0) == 1);
    batch_stats_t stats = {0};
    record_batch(&stats, 0);
    record_batch(&stats, 7);
    record_batch(&stats, 1);
    record_batch(&stats, 0);
    assert(stats.packets == 8 && stats.batches == 2 && mean_batch(stats) == 4.0);

    ring_t ring;
    ring_init(&ring);
    atomic_store(&ring.head, UINT32_MAX - 1);
    atomic_store(&ring.tail, UINT32_MAX - 1);
    for (uint32_t i = 0; i < 3; i++)
        assert(ring_push(&ring, (pkt_t){i, 0}));
    pkt_t out;
    for (uint64_t i = 0; i < 3; i++) {
        assert(ring_pop(&ring, &out));
        assert(out.call_id == i);
    }
    assert(!ring_pop(&ring, &out));

    mring_t control = {0};
    assert(pthread_mutex_init(&control.m, NULL) == 0);
    assert(mring_push(&control, (pkt_t){19, 0}));
    assert(mring_pop(&control, &out) && out.call_id == 19);
    assert(!mring_pop(&control, &out));
    assert(pthread_mutex_destroy(&control.m) == 0);
}

static void test_udp_payload(void)
{
    unsigned char packet[UDP_PKT];
    uint64_t id = UINT64_C(0x8877665544332211);
    uint64_t decoded = 0;
    write_udp_payload(packet, id);
    assert(read_udp_payload(packet, sizeof(packet), &decoded) && decoded == id);
    assert(!read_udp_payload(packet, sizeof(packet) - 1, &decoded));
    packet[5] ^= 1;
    assert(!read_udp_payload(packet, sizeof(packet), &decoded));
    packet[5] ^= 1;
    packet[UDP_PKT - 1] ^= 1;
    assert(!read_udp_payload(packet, sizeof(packet), &decoded));
}

#ifdef __linux__
typedef struct {
    start_gate_t *gate;
    bool ready, released;
} gate_fixture_t;

static void *arrive(void *argument)
{
    gate_fixture_t *fixture = argument;
    fixture->released = wait_gate(fixture->gate, fixture->ready);
    return NULL;
}

static void test_start_gate(void)
{
    for (int fail = 0; fail <= 1; fail++) {
        start_gate_t gate;
        gate_init(&gate);
        gate_fixture_t a = {.gate = &gate, .ready = true};
        gate_fixture_t b = {.gate = &gate, .ready = !fail};
        pthread_t first, second;
        assert(pthread_create(&first, NULL, arrive, &a) == 0);
        assert(pthread_create(&second, NULL, arrive, &b) == 0);
        assert((gate_release(&gate, 2) != 0) == !fail);
        assert(pthread_join(first, NULL) == 0);
        assert(pthread_join(second, NULL) == 0);
        assert(a.released == !fail && b.released == !fail);
        gate_destroy(&gate);
    }
}

static struct mmsghdr synthetic_messages[4];
static unsigned send_attempt;

int fake_sendmmsg(int fd, struct mmsghdr *messages, unsigned count, int flags)
{
    const unsigned offsets[] = {0, 2, 2, 3};
    const int results[] = {2, -1, 1, -1};
    assert(fd == 99 && flags == MSG_DONTWAIT);
    assert(send_attempt < sizeof(offsets) / sizeof(*offsets));
    assert(messages == synthetic_messages + offsets[send_attempt]);
    assert(count == 4 - offsets[send_attempt]);
    errno = send_attempt == 1 ? EINTR : EAGAIN;
    return results[send_attempt++];
}

static void test_partial_udp_send(void)
{
    static uctx_t context;
    atomic_init(&context.stop, false);
    u = &context;
    assert(udp_send_batch(99, synthetic_messages, 4, &context.stop) == 3);
    assert(send_attempt == 4);
    atomic_store(&context.stop, true);
    assert(udp_send_batch(99, synthetic_messages, 4, &context.stop) == 0);
    assert(send_attempt == 4);
}
#endif

int main(void)
{
    test_hash_bits();
    test_collisions();
    test_control_concurrency();
    test_batches_and_ring();
    test_udp_payload();
#ifdef __linux__
    test_start_gate();
    test_partial_udp_send();
#endif
    puts("invariantes fastpath verificadas");
    return 0;
}
