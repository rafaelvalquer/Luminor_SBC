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

enum { FIXTURE_SESSIONS = 3, FIXTURE_LEGS = 2, FIXTURE_FRAMES = 4 };
static const struct {
    uint64_t id;
    uint16_t sequence[FIXTURE_LEGS];
} sessions[FIXTURE_SESSIONS] = {
    {0, {UINT16_MAX - 1, 179}},
    {80350, {1997, UINT16_MAX}},
    {1, {801, 1997}},
};

typedef struct {
    unsigned seen;
    unsigned next_offset;
} fixture_stream_t;

typedef struct {
    fixture_stream_t stream[FIXTURE_SESSIONS][FIXTURE_LEGS];
    unsigned duplicates, reordered, invalid_payload, unexpected, missing;
} fixture_audit_t;

typedef enum {
    CLEAN, DUPLICATE, MISSING_TAIL, MISSING_LEG, REORDERED, CORRUPTED,
} fixture_fault_t;

static void audit_frame(fixture_audit_t *audit, int worker, int leg, pkt_t frame,
                        const unsigned char payload[UDP_PKT])
{
    uint64_t id;
    if (!read_udp_payload(payload, UDP_PKT, &id) || id != frame.call_id) {
        audit->invalid_payload++;
        return;
    }
    int session = 0;
    while (session < FIXTURE_SESSIONS && sessions[session].id != id)
        session++;
    if (session == FIXTURE_SESSIONS || frame.seq > UINT16_MAX
        || worker != worker_for(id, MAX_WORKERS)) {
        audit->unexpected++;
        return;
    }
    /* A sequência fornecida pela fixture é de 16 bits e pode dar a volta. */
    unsigned offset = (uint16_t)(frame.seq - sessions[session].sequence[leg]);
    if (offset >= FIXTURE_FRAMES) {
        audit->unexpected++;
        return;
    }
    fixture_stream_t *stream = &audit->stream[session][leg];
    unsigned bit = 1u << offset;
    if (stream->seen & bit) {
        audit->duplicates++;
        return;
    }
    if (offset < stream->next_offset)
        audit->reordered++;
    else
        stream->next_offset = offset + 1;
    stream->seen |= bit;
}

static fixture_audit_t run_session_fixture(fixture_fault_t fault)
{
    const unsigned shard_capacity = SESS_CAP / MAX_WORKERS;
    const unsigned mask = shard_capacity - 1;
    assert(worker_for(sessions[0].id, MAX_WORKERS) == worker_for(sessions[1].id, MAX_WORKERS));
    assert((mix64(sessions[0].id) & mask) == (mix64(sessions[1].id) & mask));
    assert(worker_for(sessions[0].id, MAX_WORKERS) != worker_for(sessions[2].id, MAX_WORKERS));

    ring_t (*routes)[MAX_WORKERS] = malloc(sizeof(*routes) * FIXTURE_LEGS);
    shard_t *shards = malloc(sizeof(*shards) * MAX_WORKERS);
    assert(routes && shards);
    for (int worker = 0; worker < MAX_WORKERS; worker++) {
        shard_init(&shards[worker], shard_capacity);
        for (int leg = 0; leg < FIXTURE_LEGS; leg++)
            ring_init(&routes[leg][worker]);
    }
    for (unsigned n = 0; n < FIXTURE_FRAMES; n++) {
        for (int session = 0; session < FIXTURE_SESSIONS; session++) {
            const uint64_t id = sessions[session].id;
            int worker = worker_for(id, MAX_WORKERS);
            for (int leg = 0; leg < FIXTURE_LEGS; leg++) {
                if (session == 0 && leg == 1
                    && (fault == MISSING_LEG || (fault == MISSING_TAIL && n == FIXTURE_FRAMES - 1)))
                    continue;
                unsigned seq = fault == REORDERED && session == 0 && leg == 0 && n < 2 ? 1 - n : n;
                pkt_t frame = {id, (uint16_t)(sessions[session].sequence[leg] + seq)};
                assert(ring_push(&routes[leg][worker], frame));
                if (fault == DUPLICATE && session == 0 && leg == 0 && n == 1)
                    assert(ring_push(&routes[leg][worker], frame));
            }
        }
    }

    fixture_audit_t audit = {0};
    /* Drena as duas pernas em ordem alternada. A sequência é um marcador
     * do teste em pkt_t e fica fora do formato UDP usado pelo benchmark. */
    bool pending;
    do {
        pending = false;
        for (int worker = 0; worker < MAX_WORKERS; worker++) {
            for (int leg = FIXTURE_LEGS - 1; leg >= 0; leg--) {
                pkt_t frame;
                if (!ring_pop(&routes[leg][worker], &frame))
                    continue;
                pending = true;
                assert(!shard_process(&shards[worker], frame));
                unsigned char payload[UDP_PKT];
                write_udp_payload(payload, frame.call_id);
                if (fault == CORRUPTED && frame.call_id == sessions[0].id && leg == 0
                    && frame.seq == sessions[0].sequence[0])
                    payload[UDP_PKT - 1] ^= 1;
                audit_frame(&audit, worker, leg, frame, payload);
            }
        }
    } while (pending);

    for (int session = 0; session < FIXTURE_SESSIONS; session++)
        for (int leg = 0; leg < FIXTURE_LEGS; leg++)
            for (unsigned offset = 0; offset < FIXTURE_FRAMES; offset++)
                audit.missing += !(audit.stream[session][leg].seen & (1u << offset));
    free(shards);
    free(routes);
    return audit;
}

static void test_session_integrity(void)
{
    for (fixture_fault_t fault = CLEAN; fault <= CORRUPTED; fault++) {
        fixture_audit_t audit = run_session_fixture(fault);
        assert(!audit.unexpected);
        assert(audit.duplicates == (unsigned)(fault == DUPLICATE));
        assert(audit.reordered == (unsigned)(fault == REORDERED));
        assert(audit.invalid_payload == (unsigned)(fault == CORRUPTED));
        unsigned missing = fault == MISSING_LEG ? FIXTURE_FRAMES : fault == MISSING_TAIL || fault == CORRUPTED;
        assert(audit.missing == missing);
        const unsigned all_frames = (1u << FIXTURE_FRAMES) - 1;
        for (int session = 0; session < FIXTURE_SESSIONS; session++) {
            for (int leg = 0; leg < FIXTURE_LEGS; leg++) {
                unsigned expected = all_frames;
                if (session == 0 && leg == 1 && fault == MISSING_LEG)
                    expected = 0;
                if (session == 0 && leg == 1 && fault == MISSING_TAIL)
                    expected &= ~(1u << (FIXTURE_FRAMES - 1));
                if (session == 0 && leg == 0 && fault == CORRUPTED)
                    expected &= ~1u;
                assert(audit.stream[session][leg].seen == expected);
            }
        }
    }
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

static void test_paced_inventory(void)
{
    udp_pace_t pace;
    assert(udp_pace_args("1", "10000", &pace));
    assert(pace.expected == UDP_SENDERS * BATCH_MAX);
    assert(!udp_pace_args("0", "10000", &pace));
    assert(!udp_pace_args("20000", "100000", &pace));
    assert(!udp_pace_args("1", "99", &pace));
    assert(!udp_pace_args("-18446744073709551615", "10000", &pace));
    unsigned char ingress[UDP_SENDERS * BATCH_MAX / 8] = {0};
    unsigned char sink[sizeof(ingress)] = {0};
    udp_inventory_t dispatcher = {.seen = ingress};
    udp_inventory_t receiver = {.seen = sink};
    unsigned char bytes[UDP_PKT];
    pkt_t packet;
    for (uint32_t ordinal = pace.expected; ordinal-- > 0;) {
        pkt_t expected = {.call_id = paced_call_id(ordinal), .seq = ordinal};
        write_datagram(bytes, expected, true);
        assert(observe_datagram(bytes, sizeof(bytes), &pace, &dispatcher, &packet));
        assert(packet.call_id == expected.call_id && packet.seq == ordinal);
        assert(observe_datagram(bytes, sizeof(bytes), &pace, &receiver, &packet));
    }
    assert(!observe_datagram(bytes, sizeof(bytes), &pace, &dispatcher, &packet));
    assert(!observe_datagram(bytes, sizeof(bytes), &pace, &receiver, &packet));
    assert(dispatcher.duplicates == 1 && receiver.duplicates == 1);
    write_datagram(bytes, (pkt_t){.call_id = paced_call_id(0) ^ 1u, .seq = 0}, true);
    assert(!observe_datagram(bytes, sizeof(bytes), &pace, &receiver, &packet));
    write_datagram(bytes, (pkt_t){.call_id = paced_call_id(pace.expected), .seq = pace.expected}, true);
    assert(!observe_datagram(bytes, sizeof(bytes), &pace, &receiver, &packet));
    assert(receiver.duplicates == 1);
}

static void test_udp_timestamps(void)
{
    const unsigned batches = 3;
    for (unsigned batch = 0; batch < batches; batch++) {
        for (unsigned producer = 0; producer < UDP_SENDERS; producer++) {
            uint32_t ordinal = (batch * UDP_SENDERS + producer) * BATCH_MAX;
            size_t index = producer * batches + batch;
            assert(batch_timing_index(batches, ordinal) == index);
            assert(batch_timing_index(batches, ordinal + BATCH_MAX - 1) == index);
        }
    }
    assert(valid_datagram_timing(110, 123));
    assert(valid_datagram_timing(110, 110));
    assert(!valid_datagram_timing(0, 123));
    assert(!valid_datagram_timing(110, 0));
    assert(!valid_datagram_timing(110, 109));
}
#endif

int main(void)
{
    test_hash_bits();
    test_collisions();
    test_control_concurrency();
    test_batches_and_ring();
    test_udp_payload();
    test_session_integrity();
#ifdef __linux__
    test_start_gate();
    test_partial_udp_send();
    test_paced_inventory();
    test_udp_timestamps();
#endif
    puts("invariantes fastpath verificadas");
    return 0;
}
