/*
 * fastpath.c - Prototipo do nucleo do Luminor Media Fast Path (EXP-RTP-015)
 *
 * Integra os componentes com evidencia experimental:
 *   EXP-RTP-006: shard por identidade de sessao (Call-ID)
 *   EXP-RTP-007: fila SPSC por par produtor/worker
 *   EXP-RTP-004: pool de buffers por worker
 *   EXP-RTP-005: tabela de sessoes hot/cold
 *   EXP-RTP-014: batching adaptativo (AIMD simples)
 *
 * Compara com uma implementacao de controle (fila com mutex, tabela AoS
 * compartilhada com locks por grupo de slots, lote fixo).
 *
 * Subcomandos:
 *   fastpath test   - testes de correcao
 *   fastpath bench  - benchmark comparativo (CSV)
 *   fastpath udp-paced LOTES_POR_PRODUTOR PERIODO_US - inventario UDP finito
 *   fastpath udp-measure LOTES_POR_PRODUTOR PERIODO_US AMOSTRAS.csv - CPU e latencia
 *
 * Compilar: gcc -O2 -pthread -o fastpath fastpath.c
 */
#define _GNU_SOURCE
#ifndef FASTPATH_CORE_ONLY
#include <arpa/inet.h>
#include <linux/io_uring.h>
#include <netinet/in.h>
#include <poll.h>
#include <sched.h>
#include <semaphore.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <sys/syscall.h>
#include <sys/types.h>
#include <time.h>
#include <unistd.h>
#endif
#include <errno.h>
#include <pthread.h>
#include <stdbool.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define RING_CAP 4096
#define RING_MASK (RING_CAP - 1)
#define SESS_CAP 65536
#define SESS_MASK (SESS_CAP - 1)
#define SESS_WAYS 4
#define SESS_LOCKS 256
#define MAX_WORKERS 4
#define MAX_PRODS 2
#define STATS_EVERY 64
#define POOL_CAP SESS_CAP /* invariante: 1 entrada cold por slot ocupado */
#define HOT_SET 1024
#define BATCH_MAX 32
#define UDP_PKT 172

typedef struct {
    uint64_t call_id;
    uint32_t seq;
} pkt_t;

static const unsigned char udp_padding[UDP_PKT - 2 * sizeof(uint64_t)];

static void write_udp_payload(void *bytes, uint64_t call_id)
{
    uint64_t identity[2] = {call_id, ~call_id};
    memcpy(bytes, identity, sizeof(identity));
    memcpy((unsigned char *)bytes + sizeof(identity), udp_padding, sizeof(udp_padding));
}

static bool read_udp_payload(const void *bytes, size_t len, uint64_t *call_id)
{
    uint64_t identity[2];
    if (len != UDP_PKT)
        return false;
    memcpy(identity, bytes, sizeof(identity));
    if (identity[1] != ~identity[0]
        || memcmp((const unsigned char *)bytes + sizeof(identity), udp_padding, sizeof(udp_padding)))
        return false;
    *call_id = identity[0];
    return true;
}

static inline uint64_t mix64(uint64_t x)
{
    x += 0x9E3779B97F4A7C15ull;
    x = (x ^ (x >> 30)) * 0xBF58476D1CE4E5B9ull;
    x = (x ^ (x >> 27)) * 0x94D049BB133111EBull;
    return x ^ (x >> 31);
}

static inline int worker_for(uint64_t call_id, int workers)
{
    /* O slot usa os 16 bits baixos. O shard usa outra porção do hash. */
    return (int)((mix64(call_id) >> 32) % (uint64_t)workers);
}

static inline uint32_t session_slot(uint32_t home, unsigned probe)
{
    return (home & ~(SESS_WAYS - 1u)) | ((home + probe) & (SESS_WAYS - 1u));
}

static inline int next_batch(int limit, int received)
{
    if (received >= limit)
        return limit >= BATCH_MAX - 1 ? BATCH_MAX : limit + 2;
    if (received * 2 < limit)
        return limit <= 2 ? 1 : limit - 2;
    return limit;
}

typedef struct {
    uint64_t packets;
    uint64_t batches;
} batch_stats_t;

static inline void record_batch(batch_stats_t *stats, unsigned packets)
{
    if (packets) {
        stats->packets += packets;
        stats->batches++;
    }
}

static inline double mean_batch(batch_stats_t stats)
{
    return stats.batches ? (double)stats.packets / (double)stats.batches : 0;
}

/* ================= SPSC ring (EXP-RTP-007) ================= */

typedef struct {
    _Atomic uint32_t head, tail;
    pkt_t slots[RING_CAP];
} ring_t;

static void ring_init(ring_t *r)
{
    atomic_init(&r->head, 0);
    atomic_init(&r->tail, 0);
}

static int ring_push(ring_t *r, pkt_t p)
{
    uint32_t t = atomic_load_explicit(&r->tail, memory_order_relaxed);
    uint32_t h = atomic_load_explicit(&r->head, memory_order_acquire);
    if (t - h >= RING_CAP)
        return 0;
    r->slots[t & RING_MASK] = p;
    atomic_store_explicit(&r->tail, t + 1, memory_order_release);
    return 1;
}

static int ring_pop(ring_t *r, pkt_t *out)
{
    uint32_t h = atomic_load_explicit(&r->head, memory_order_relaxed);
    uint32_t t = atomic_load_explicit(&r->tail, memory_order_acquire);
    if (h == t)
        return 0;
    *out = r->slots[h & RING_MASK];
    atomic_store_explicit(&r->head, h + 1, memory_order_release);
    return 1;
}

/* ================= pool por worker (EXP-RTP-004) ================= */

typedef struct {
    uint32_t free_list[POOL_CAP];
    uint32_t n_free;
} pool_t;

static void pool_init(pool_t *p, uint32_t capacity)
{
    for (uint32_t i = 0; i < capacity; i++)
        p->free_list[i] = i;
    p->n_free = capacity;
}

static uint32_t pool_alloc(pool_t *p)
{
    return p->free_list[--p->n_free];
}

static void pool_free(pool_t *p, uint32_t idx)
{
    p->free_list[p->n_free++] = idx;
}

/* ================= tabela hot/cold por shard (EXP-RTP-005) ================= */

typedef struct {
    uint64_t key;
    uint32_t seq, ts, ssrc;
    uint32_t cold_slot; /* índice + 1. Zero denota slot vazio. */
} hot_t; /* 24 bytes */

typedef struct {
    uint64_t pkts, bytes;
    uint32_t jitter, last_ts;
} cold_t; /* 24 bytes */

typedef struct {
    hot_t hot[SESS_CAP];
    cold_t cold[POOL_CAP];
    pool_t pool;
    uint32_t mask;
} shard_t;

static void shard_init(shard_t *s, uint32_t capacity)
{
    memset(s->hot, 0, capacity * sizeof(*s->hot));
    pool_init(&s->pool, capacity);
    s->mask = capacity - 1;
}

static inline bool shard_process(shard_t *s, pkt_t p)
{
    uint32_t home = (uint32_t)(mix64(p.call_id) & s->mask);
    hot_t *h = &s->hot[home];
    for (unsigned probe = 0; probe < SESS_WAYS; probe++) {
        hot_t *slot = &s->hot[session_slot(home, probe)];
        if (!slot->cold_slot || slot->key == p.call_id) {
            h = slot;
            break;
        }
    }
    /* Um worker é o único proprietário do shard. Com o conjunto cheio, a
     * entrada inicial é substituída e mantém seu slot cold, já reiniciado. */
    bool evicted = h->cold_slot && h->key != p.call_id;
    if (!h->cold_slot || evicted) {
        uint32_t cold_slot = h->cold_slot ? h->cold_slot : pool_alloc(&s->pool) + 1;
        *h = (hot_t){.key = p.call_id, .ssrc = (uint32_t)p.call_id, .cold_slot = cold_slot};
        s->cold[cold_slot - 1] = (cold_t){0};
    }
    h->seq++;
    h->ts += 160;
    if ((h->seq & (STATS_EVERY - 1)) == 0) {
        cold_t *c = &s->cold[h->cold_slot - 1];
        c->pkts++;
        c->bytes += 172;
        c->jitter += h->ts - c->last_ts;
        c->last_ts = h->ts;
    }
    return evicted;
}

/* ================= implementacao ingenua ================= */

typedef struct {
    pthread_mutex_t m;
    uint32_t head, tail;
    pkt_t slots[RING_CAP];
} mring_t;

static int mring_push(mring_t *r, pkt_t p)
{
    int ok = 0;
    pthread_mutex_lock(&r->m);
    if (r->tail - r->head < RING_CAP) {
        r->slots[r->tail & RING_MASK] = p;
        r->tail++;
        ok = 1;
    }
    pthread_mutex_unlock(&r->m);
    return ok;
}

static int mring_pop(mring_t *r, pkt_t *out)
{
    int ok = 0;
    pthread_mutex_lock(&r->m);
    if (r->head != r->tail) {
        *out = r->slots[r->head & RING_MASK];
        r->head++;
        ok = 1;
    }
    pthread_mutex_unlock(&r->m);
    return ok;
}

typedef struct {
    uint64_t key;
    uint32_t seq, ts, ssrc;
    bool occupied;
    uint64_t pkts, bytes;
    uint32_t jitter, last_ts;
} aos_t; /* 48 bytes */

typedef struct {
    aos_t slots[SESS_CAP];
    pthread_mutex_t locks[SESS_LOCKS];
} naive_table_t;

static void mutex_checked(int rc)
{
    if (rc) {
        fprintf(stderr, "pthread: %s\n", strerror(rc));
        exit(EXIT_FAILURE);
    }
}

static void naive_init(naive_table_t *table)
{
    memset(table->slots, 0, sizeof(table->slots));
    for (unsigned i = 0; i < SESS_LOCKS; i++)
        mutex_checked(pthread_mutex_init(&table->locks[i], NULL));
}

static void naive_destroy(naive_table_t *table)
{
    for (unsigned i = 0; i < SESS_LOCKS; i++)
        mutex_checked(pthread_mutex_destroy(&table->locks[i]));
}

static inline bool naive_process(naive_table_t *table, pkt_t p)
{
    uint32_t home = (uint32_t)(mix64(p.call_id) & SESS_MASK);
    pthread_mutex_t *lock = &table->locks[(home / SESS_WAYS) % SESS_LOCKS];
    /* Todos os slots de um conjunto são protegidos pelo mesmo lock. */
    mutex_checked(pthread_mutex_lock(lock));
    aos_t *s = &table->slots[home];
    for (unsigned probe = 0; probe < SESS_WAYS; probe++) {
        aos_t *slot = &table->slots[session_slot(home, probe)];
        if (!slot->occupied || slot->key == p.call_id) {
            s = slot;
            break;
        }
    }
    bool evicted = s->occupied && s->key != p.call_id;
    if (!s->occupied || evicted)
        *s = (aos_t){.key = p.call_id, .ssrc = (uint32_t)p.call_id, .occupied = true};
    s->seq++;
    s->ts += 160;
    if ((s->seq & (STATS_EVERY - 1)) == 0) {
        s->pkts++;
        s->bytes += 172;
        s->jitter += s->ts - s->last_ts;
        s->last_ts = s->ts;
    }
    mutex_checked(pthread_mutex_unlock(lock));
    return evicted;
}

#ifndef FASTPATH_CORE_ONLY

static uint64_t clock_ns(clockid_t clock)
{
    struct timespec ts;
    if (clock_gettime(clock, &ts) != 0) {
        perror("clock_gettime");
        exit(EXIT_FAILURE);
    }
    return (uint64_t)ts.tv_sec * 1000000000ull + (uint64_t)ts.tv_nsec;
}

static uint64_t now_ns(void)
{
    return clock_ns(CLOCK_MONOTONIC);
}

typedef struct {
    pthread_mutex_t mutex;
    pthread_cond_t condition;
    unsigned ready;
    uint64_t start_ns;
    bool released, failed;
} start_gate_t;

static void gate_init(start_gate_t *gate)
{
    gate->ready = 0;
    gate->start_ns = 0;
    gate->released = gate->failed = false;
    mutex_checked(pthread_mutex_init(&gate->mutex, NULL));
    mutex_checked(pthread_cond_init(&gate->condition, NULL));
}

static bool wait_gate(start_gate_t *gate, bool ready)
{
    mutex_checked(pthread_mutex_lock(&gate->mutex));
    gate->failed |= !ready;
    gate->ready++;
    mutex_checked(pthread_cond_broadcast(&gate->condition));
    while (!gate->released)
        mutex_checked(pthread_cond_wait(&gate->condition, &gate->mutex));
    bool start = !gate->failed;
    mutex_checked(pthread_mutex_unlock(&gate->mutex));
    return start;
}

static bool worker_ready(start_gate_t *gate, int cpu)
{
    cpu_set_t expected, actual;
    CPU_ZERO(&expected);
    CPU_SET(cpu, &expected);
    bool pinned = sched_setaffinity(0, sizeof(expected), &expected) == 0
                  && sched_getaffinity(0, sizeof(actual), &actual) == 0;
    if (!pinned)
        fprintf(stderr, "afinidade CPU %d: %s\n", cpu, strerror(errno));
    else if (!CPU_EQUAL(&actual, &expected)) {
        fprintf(stderr, "afinidade CPU %d: máscara efetiva divergente\n", cpu);
        pinned = false;
    }
    return wait_gate(gate, pinned);
}

static uint64_t gate_release(start_gate_t *gate, unsigned expected)
{
    mutex_checked(pthread_mutex_lock(&gate->mutex));
    while (gate->ready != expected)
        mutex_checked(pthread_cond_wait(&gate->condition, &gate->mutex));
    uint64_t start = gate->failed ? 0 : now_ns();
    gate->start_ns = start;
    gate->released = true;
    mutex_checked(pthread_cond_broadcast(&gate->condition));
    mutex_checked(pthread_mutex_unlock(&gate->mutex));
    return start;
}

static void gate_destroy(start_gate_t *gate)
{
    mutex_checked(pthread_cond_destroy(&gate->condition));
    mutex_checked(pthread_mutex_destroy(&gate->mutex));
}

static void sleep_until(uint64_t end)
{
    struct timespec deadline = {(time_t)(end / 1000000000ull), (long)(end % 1000000000ull)};
    int rc;
    while ((rc = clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &deadline, NULL)) == EINTR) {
    }
    mutex_checked(rc);
}

static double stop_after(atomic_bool *stop, uint64_t start, int seconds)
{
    if (!start)
        return 0;
    sleep_until(start + (uint64_t)seconds * 1000000000ull);
    atomic_store_explicit(stop, true, memory_order_release);
    return (now_ns() - start) / 1e9;
}

/* ================= harness de benchmark ================= */

typedef struct {
    int workers, prods, seconds, impl;
    atomic_bool stop, producers_done;
    start_gate_t gate;
    ring_t rings[MAX_PRODS][MAX_WORKERS]; /* fastpath: SPSC por par */
    mring_t naive_ring;
    naive_table_t naive;
    shard_t shards[MAX_WORKERS];
    _Atomic uint64_t processed;
    _Atomic uint64_t timed_processed;
    _Atomic uint64_t batch_cnt;
    _Atomic uint64_t evictions;
} ctx_t;

static ctx_t *g;

typedef struct {
    int idx;
} targ_t;

static void *producer_main(void *arg)
{
    targ_t *a = (targ_t *)arg;
    if (!worker_ready(&g->gate, 20 + 2 * a->idx))
        return NULL;
    uint64_t seed = 0xABCDEF ^ (uint64_t)a->idx;
    uint32_t seq = 0;
    while (!atomic_load_explicit(&g->stop, memory_order_relaxed)) {
        seed = mix64(seed);
        pkt_t p;
        if ((seed & 7) != 0)
            p.call_id = (mix64(seed) % HOT_SET) + 1;
        else
            p.call_id = mix64(seed + 1) + HOT_SET + 1;
        p.seq = seq++;
        if (g->impl == 0) {
            while (!atomic_load_explicit(&g->stop, memory_order_relaxed)
                   && !mring_push(&g->naive_ring, p)) {
            }
        } else {
            int w = worker_for(p.call_id, g->workers);
            while (!atomic_load_explicit(&g->stop, memory_order_relaxed)
                   && !ring_push(&g->rings[a->idx][w], p)) {
            }
        }
    }
    return NULL;
}

static void *worker_main(void *arg)
{
    targ_t *a = (targ_t *)arg;
    if (!worker_ready(&g->gate, 2 + 2 * a->idx))
        return NULL;
    uint64_t evictions = 0;
    int batch_fp = 8;
    batch_stats_t timed = {0};
    uint64_t total_packets = 0;
    int first = 0;

    for (;;) {
        bool producers_done = atomic_load_explicit(&g->producers_done, memory_order_acquire);
        int n = 0;
        int limit = g->impl == 0 ? 16 : batch_fp; /* naive: lote fixo 16 */
        if (g->impl == 0) {
            pkt_t p;
            while (n < limit && mring_pop(&g->naive_ring, &p)) {
                evictions += naive_process(&g->naive, p);
                n++;
            }
        } else {
            for (int offset = 0; offset < g->prods && n < limit; offset++) {
                int pr = (first + offset) % g->prods;
                pkt_t p;
                while (n < limit && ring_pop(&g->rings[pr][a->idx], &p)) {
                    evictions += shard_process(&g->shards[a->idx], p);
                    n++;
                }
            }
            first = (first + 1) % g->prods;
            /* AIMD simples: backlog -> sobe; ocioso -> desce (EXP-RTP-014) */
            batch_fp = next_batch(batch_fp, n);
        }
        total_packets += (unsigned)n;
        if (!atomic_load_explicit(&g->stop, memory_order_acquire))
            record_batch(&timed, (unsigned)n);
        if (n == 0) {
            if (producers_done)
                break;
            sched_yield();
        }
    }
    atomic_fetch_add_explicit(&g->processed, total_packets, memory_order_relaxed);
    atomic_fetch_add_explicit(&g->timed_processed, timed.packets, memory_order_relaxed);
    atomic_fetch_add_explicit(&g->batch_cnt, timed.batches, memory_order_relaxed);
    atomic_fetch_add_explicit(&g->evictions, evictions, memory_order_relaxed);
    return NULL;
}

static void bench_one(int impl, int workers, int rep)
{
    static ctx_t c;
    c.workers = workers;
    c.prods = 2;
    c.seconds = 2;
    c.impl = impl;
    g = &c;

    atomic_init(&c.stop, false);
    atomic_init(&c.producers_done, false);
    atomic_init(&c.processed, 0);
    atomic_init(&c.timed_processed, 0);
    atomic_init(&c.batch_cnt, 0);
    atomic_init(&c.evictions, 0);
    gate_init(&c.gate);
    if (impl == 0) {
        c.naive_ring.head = c.naive_ring.tail = 0;
        mutex_checked(pthread_mutex_init(&c.naive_ring.m, NULL));
        naive_init(&c.naive);
    } else {
        for (int w = 0; w < workers; w++) {
            shard_init(&c.shards[w], SESS_CAP / (uint32_t)c.workers);
            for (int p = 0; p < c.prods; p++)
                ring_init(&c.rings[p][w]);
        }
    }

    pthread_t th_w[MAX_WORKERS], th_p[MAX_PRODS];
    targ_t aw[MAX_WORKERS], ap[MAX_PRODS];
    for (int w = 0; w < workers; w++) {
        aw[w].idx = w;
        mutex_checked(pthread_create(&th_w[w], NULL, worker_main, &aw[w]));
    }
    for (int p = 0; p < c.prods; p++) {
        ap[p].idx = p;
        mutex_checked(pthread_create(&th_p[p], NULL, producer_main, &ap[p]));
    }

    uint64_t start = gate_release(&c.gate, (unsigned)(workers + c.prods));
    double elapsed = stop_after(&c.stop, start, c.seconds);
    for (int p = 0; p < c.prods; p++)
        mutex_checked(pthread_join(th_p[p], NULL));
    atomic_store_explicit(&c.producers_done, true, memory_order_release);
    for (int w = 0; w < workers; w++)
        mutex_checked(pthread_join(th_w[w], NULL));
    gate_destroy(&c.gate);
    if (!start)
        exit(EXIT_FAILURE);

    uint64_t proc = atomic_load(&c.processed);
    uint64_t timed = atomic_load(&c.timed_processed);
    double pps = (double)timed / elapsed;
    double mean_b = mean_batch((batch_stats_t){timed, atomic_load(&c.batch_cnt)});
    printf("%s,%d,%d,%llu,%.0f,%.2f,%llu,%llu,%.6f\n", impl == 0 ? "naive" : "fastpath", workers, rep,
           (unsigned long long)timed, pps, mean_b, (unsigned long long)atomic_load(&c.evictions),
           (unsigned long long)(proc - timed), elapsed);
    fflush(stdout);
    if (impl == 0) {
        naive_destroy(&c.naive);
        mutex_checked(pthread_mutex_destroy(&c.naive_ring.m));
    }
}

/* ================= modo UDP real (I/O + pipeline) ================= */

#define UDP_SENDERS 4
#define UDP_LEAD_NS 20000000ull
#define UDP_LATE_DIVISOR 8

typedef struct {
    unsigned batches;
    uint64_t period_ns;
    uint32_t expected;
} udp_pace_t;

typedef struct {
    unsigned char *seen;
    uint32_t duplicates;
} udp_inventory_t;

typedef struct {
    uint64_t deadline_ns, wake_ns, tx_ns, done_ns;
} udp_batch_timing_t;

typedef struct {
    udp_batch_timing_t *batches;
    uint64_t *packet_rx_ns;
    uint64_t first_cpu_ns, last_cpu_ns;
} udp_timing_t;

typedef struct {
    int ingest_fd, egress_fd, sink_fd, send_fd;
    struct sockaddr_in ingest_addr;
    int workers, seconds, impl, senders;
    atomic_bool stop, senders_done, dispatch_done, workers_done;
    start_gate_t gate;
    ring_t rings[MAX_WORKERS];
    mring_t nring;
    naive_table_t naive;
    shard_t *shards;
    _Atomic uint64_t forwarded, timed_forwarded;
    _Atomic uint64_t ingress_sent, ingress_unsent, egress_unsent, evictions;
    uint64_t ingress_valid, ingress_invalid; /* escritos só pelo dispatcher */
    uint64_t sink_received, sink_invalid;    /* escritos só pelo sink */
    const udp_pace_t *pace;
    udp_timing_t timing; /* main só lê após os joins */
    udp_inventory_t ingress_inventory, sink_inventory;
    uint64_t sender_late_ns[UDP_SENDERS];    /* uma posição por produtor */
    uint64_t last_sink_ns, sink_after_offer; /* escritos só pelo sink */
    int dispatcher_error;  /* lido apenas depois do join */
} uctx_t;

static uctx_t *u;

static size_t batch_timing_index(unsigned batches, uint32_t ordinal)
{
    unsigned group = ordinal / BATCH_MAX;
    return (size_t)(group % UDP_SENDERS) * batches + group / UDP_SENDERS;
}

static bool valid_datagram_timing(uint64_t tx_ns, uint64_t rx_ns)
{
    return tx_ns && rx_ns >= tx_ns;
}

static unsigned dump_udp_timing(FILE *output, const char *impl, int rep, const uctx_t *c)
{
    unsigned errors = 0;
    for (uint32_t ordinal = 0; ordinal < c->pace->expected; ordinal++) {
        const udp_batch_timing_t *batch = &c->timing.batches[batch_timing_index(c->pace->batches, ordinal)];
        uint64_t tx = batch->tx_ns;
        uint64_t rx = c->timing.packet_rx_ns[ordinal];
        errors += !valid_datagram_timing(tx, rx);
        if (fprintf(output, "%s,%d,%u,%llu,%llu,%llu,%llu,%llu\n", impl, rep, ordinal,
                    (unsigned long long)tx, (unsigned long long)rx,
                    (unsigned long long)batch->deadline_ns, (unsigned long long)batch->wake_ns,
                    (unsigned long long)batch->done_ns) < 0)
            break;
    }
    if (ferror(output) || fflush(output) != 0) {
        perror("amostras UDP");
        exit(EXIT_FAILURE);
    }
    return errors;
}

static uint64_t paced_call_id(uint32_t ordinal)
{
    uint64_t seed = mix64(0x1234 + (uint64_t)ordinal);
    return (seed & 7) ? (mix64(seed) % HOT_SET) + 1 : mix64(seed + 1) + HOT_SET + 1;
}

static void write_datagram(void *bytes, pkt_t packet, bool paced)
{
    write_udp_payload(bytes, packet.call_id);
    if (paced) {
        uint32_t ordinal[2] = {packet.seq, ~packet.seq};
        memcpy((unsigned char *)bytes + 2 * sizeof(uint64_t), ordinal, sizeof(ordinal));
    }
}

/* Cada inventário tem um escritor e só é lido pela main após o join. */
static bool observe_datagram(const void *bytes, size_t len, const udp_pace_t *pace,
                             udp_inventory_t *inventory, pkt_t *packet)
{
    if (!pace)
        return read_udp_payload(bytes, len, &packet->call_id);
    if (len != UDP_PKT)
        return false;
    uint32_t ordinal[2];
    memcpy(ordinal, (const unsigned char *)bytes + 2 * sizeof(uint64_t), sizeof(ordinal));
    if (ordinal[0] >= pace->expected || ordinal[1] != ~ordinal[0])
        return false;
    pkt_t expected = {.call_id = paced_call_id(ordinal[0]), .seq = ordinal[0]};
    unsigned char reference[UDP_PKT];
    write_datagram(reference, expected, true);
    if (memcmp(bytes, reference, sizeof(reference)))
        return false;
    unsigned char mask = (unsigned char)(1u << (ordinal[0] % 8));
    unsigned char *cell = &inventory->seen[ordinal[0] / 8];
    if (*cell & mask) {
        inventory->duplicates++;
        return false;
    }
    *cell |= mask;
    *packet = expected;
    return true;
}

static unsigned udp_send_batch(int fd, struct mmsghdr *messages, unsigned count,
                               const atomic_bool *stop)
{
    unsigned sent = 0;
    while (sent < count && (!stop || !atomic_load_explicit(stop, memory_order_relaxed))) {
        int rc = sendmmsg(fd, messages + sent, count - sent, MSG_DONTWAIT);
        if (rc > 0)
            sent += (unsigned)rc;
        else if (rc == 0 || errno != EINTR)
            break; /* O sufixo não enviado é contabilizado pelo chamador. */
    }
    return sent;
}

static void *udp_sender(void *arg)
{
    int idx = ((targ_t *)arg)->idx;
    struct mmsghdr msgs[BATCH_MAX];
    struct iovec iov[BATCH_MAX];
    char payload[BATCH_MAX][UDP_PKT];
    memset(msgs, 0, sizeof(msgs));
    for (int i = 0; i < BATCH_MAX; i++) {
        iov[i].iov_base = payload[i];
        iov[i].iov_len = UDP_PKT;
        msgs[i].msg_hdr.msg_iov = &iov[i];
        msgs[i].msg_hdr.msg_iovlen = 1;
        msgs[i].msg_hdr.msg_name = &u->ingest_addr;
        msgs[i].msg_hdr.msg_namelen = sizeof(u->ingest_addr);
    }
    uint64_t seed = 0x1234 + (uint64_t)idx;
    uint64_t sent = 0, unsent = 0;
    if (!worker_ready(&u->gate, 20 + 2 * idx))
        return NULL;
    const udp_pace_t *pace = u->pace;
    uint64_t deadline = pace ? u->gate.start_ns + UDP_LEAD_NS + pace->period_ns * idx / UDP_SENDERS : 0;
    uint64_t max_late = 0;
    for (unsigned batch = 0; pace ? batch < pace->batches : !atomic_load_explicit(&u->stop, memory_order_relaxed); batch++) {
        for (unsigned i = 0; i < BATCH_MAX; i++) {
            if (pace) {
                uint32_t ordinal = (batch * UDP_SENDERS + (unsigned)idx) * BATCH_MAX + i;
                pkt_t packet = {.call_id = paced_call_id(ordinal), .seq = ordinal};
                write_datagram(payload[i], packet, true);
            } else {
                seed = mix64(seed);
                uint64_t cid = (seed & 7) ? (mix64(seed) % HOT_SET) + 1 : mix64(seed + 1) + HOT_SET + 1;
                write_udp_payload(payload[i], cid);
            }
        }
        if (pace)
            sleep_until(deadline);
        udp_batch_timing_t *timing = NULL;
        if (u->timing.batches) {
            timing = &u->timing.batches[(size_t)idx * pace->batches + batch];
            timing->wake_ns = now_ns();
            timing->deadline_ns = deadline;
            if (idx == 0 && batch == 0)
                u->timing.first_cpu_ns = clock_ns(CLOCK_PROCESS_CPUTIME_ID);
            timing->tx_ns = now_ns();
        }
        unsigned count = udp_send_batch(u->send_fd, msgs, BATCH_MAX, pace ? NULL : &u->stop);
        if (pace) {
            uint64_t done = now_ns();
            if (timing)
                timing->done_ns = done;
            uint64_t late = done - deadline;
            if (late > max_late)
                max_late = late;
            deadline += pace->period_ns;
        }
        sent += count;
        unsent += BATCH_MAX - count;
    }
    u->sender_late_ns[idx] = max_late;
    atomic_fetch_add_explicit(&u->ingress_sent, sent, memory_order_relaxed);
    atomic_fetch_add_explicit(&u->ingress_unsent, unsent, memory_order_relaxed);
    return NULL;
}

static void enqueue_datagram(const void *bytes, size_t len)
{
    pkt_t p = {0};
    if (!observe_datagram(bytes, len, u->pace, &u->ingress_inventory, &p)) {
        u->ingress_invalid++;
        return;
    }
    u->ingress_valid++;
    if (u->impl == 0) {
        while (!mring_push(&u->nring, p)) {
        }
    } else {
        int worker = worker_for(p.call_id, u->workers);
        while (!ring_push(&u->rings[worker], p)) {
        }
    }
}

static void *udp_dispatcher(void *arg)
{
    (void)arg;
    struct mmsghdr msgs[16];
    struct iovec iov[16];
    char bufs[16][2048];
    memset(msgs, 0, sizeof(msgs));
    for (int i = 0; i < 16; i++) {
        iov[i].iov_base = bufs[i];
        iov[i].iov_len = sizeof(bufs[i]);
        msgs[i].msg_hdr.msg_iov = &iov[i];
        msgs[i].msg_hdr.msg_iovlen = 1;
    }
    struct pollfd ready = {.fd = u->ingest_fd, .events = POLLIN};
    if (!worker_ready(&u->gate, 0))
        return NULL;
    for (;;) {
        bool senders_done = atomic_load_explicit(&u->senders_done, memory_order_acquire);
        int n = recvmmsg(u->ingest_fd, msgs, 16, MSG_DONTWAIT, NULL);
        if (n > 0) {
            for (int j = 0; j < n; j++)
                enqueue_datagram(bufs[j], msgs[j].msg_hdr.msg_flags & MSG_TRUNC ? 0 : msgs[j].msg_len);
        } else if (n < 0 && errno == EINTR) {
            continue;
        } else if (n == 0 || errno == EAGAIN) {
            if (senders_done)
                break;
            if (poll(&ready, 1, 25) < 0 && errno != EINTR) {
                u->dispatcher_error = errno;
                break;
            }
        } else {
            u->dispatcher_error = errno;
            break;
        }
    }
    return NULL;
}

static void *udp_worker(void *arg)
{
    int idx = ((targ_t *)arg)->idx;
    struct mmsghdr out[BATCH_MAX];
    struct iovec oiov[BATCH_MAX];
    unsigned char scratch[BATCH_MAX][UDP_PKT];
    memset(out, 0, sizeof(out));
    uint64_t fwd = 0, timed = 0, unsent = 0, evictions = 0;
    int ab = 8;
    if (!worker_ready(&u->gate, 2 + 2 * idx))
        return NULL;

    for (;;) {
        bool drained = atomic_load_explicit(&u->dispatch_done, memory_order_acquire);
        int n = 0;
        int limit = u->impl == 0 ? 16 : ab;
        while (n < limit) {
            pkt_t p;
            int r = u->impl == 0 ? mring_pop(&u->nring, &p) : ring_pop(&u->rings[idx], &p);
            if (!r)
                break;
            if (u->impl == 0)
                evictions += naive_process(&u->naive, p);
            else
                evictions += shard_process(&u->shards[idx], p);
            write_datagram(scratch[n], p, u->pace != NULL);
            oiov[n].iov_base = scratch[n];
            oiov[n].iov_len = UDP_PKT;
            out[n].msg_hdr.msg_iov = &oiov[n];
            out[n].msg_hdr.msg_iovlen = 1;
            n++;
        }
        if (n > 0) {
            unsigned sent = udp_send_batch(u->egress_fd, out, (unsigned)n, NULL);
            fwd += sent;
            if (!u->pace && !atomic_load_explicit(&u->stop, memory_order_acquire))
                timed += sent;
            unsent += (unsigned)n - sent;
        }
        if (u->impl != 0)
            ab = next_batch(ab, n);
        if (n == 0) {
            if (drained)
                break;
            sched_yield();
        }
    }
    atomic_fetch_add_explicit(&u->forwarded, fwd, memory_order_relaxed);
    atomic_fetch_add_explicit(&u->timed_forwarded, timed, memory_order_relaxed);
    atomic_fetch_add_explicit(&u->egress_unsent, unsent, memory_order_relaxed);
    atomic_fetch_add_explicit(&u->evictions, evictions, memory_order_relaxed);
    return NULL;
}

static int bind_udp_sock(int *fd, struct sockaddr_in *addr)
{
    *fd = socket(AF_INET, SOCK_DGRAM, 0);
    if (*fd < 0)
        return -1;
    int buf = 4 * 1024 * 1024;
    setsockopt(*fd, SOL_SOCKET, SO_RCVBUF, &buf, sizeof(buf));
    setsockopt(*fd, SOL_SOCKET, SO_SNDBUF, &buf, sizeof(buf));
    memset(addr, 0, sizeof(*addr));
    addr->sin_family = AF_INET;
    addr->sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    addr->sin_port = 0;
    if (bind(*fd, (struct sockaddr *)addr, sizeof(*addr)) != 0)
        return -1;
    socklen_t len = sizeof(*addr);
    return getsockname(*fd, (struct sockaddr *)addr, &len);
}

static void *udp_sink(void *arg)
{
    (void)arg;
    if (!worker_ready(&u->gate, 30))
        return NULL;
    uint64_t offer_end = u->pace ? u->gate.start_ns + UDP_LEAD_NS + u->pace->batches * u->pace->period_ns : 0;
    char buf[2048];
    struct pollfd ready = {.fd = u->sink_fd, .events = POLLIN};
    for (;;) {
        bool workers_done = atomic_load_explicit(&u->workers_done, memory_order_acquire);
        ssize_t len = recv(u->sink_fd, buf, sizeof(buf), MSG_DONTWAIT);
        if (len >= 0) {
            pkt_t packet;
            if (observe_datagram(buf, (size_t)len, u->pace, &u->sink_inventory, &packet)) {
                u->sink_received++;
                if (u->pace) {
                    u->last_sink_ns = now_ns();
                    u->sink_after_offer += u->last_sink_ns > offer_end;
                    if (u->timing.packet_rx_ns) {
                        u->timing.packet_rx_ns[packet.seq] = u->last_sink_ns;
                        if (u->sink_received == u->pace->expected)
                            u->timing.last_cpu_ns = clock_ns(CLOCK_PROCESS_CPUTIME_ID);
                    }
                }
            } else {
                u->sink_invalid++;
            }
        } else if (errno == EINTR) {
            continue;
        } else if (errno == EAGAIN) {
            if (workers_done)
                break;
            if (poll(&ready, 1, 25) < 0 && errno != EINTR) {
                perror("poll sink");
                exit(EXIT_FAILURE);
            }
        } else {
            perror("recv sink");
            exit(EXIT_FAILURE);
        }
    }
    return NULL;
}

/* ---- io_uring minimo para o dispatcher (EXP-RTP-009/015) ---- */

struct fp_uring {
    int fd;
    unsigned *sq_head, *sq_tail, *sq_mask, *sq_entries, *sq_array;
    struct io_uring_sqe *sqes;
    unsigned *cq_head, *cq_tail, *cq_mask;
    struct io_uring_cqe *cqes;
    void *sq_ptr, *cq_ptr;
    size_t sq_size, cq_size, sqes_size;
    unsigned to_submit;
};

static void uring_destroy2(struct fp_uring *r)
{
    if (r->sqes != MAP_FAILED)
        munmap(r->sqes, r->sqes_size);
    if (r->cq_ptr != MAP_FAILED && r->cq_ptr != r->sq_ptr)
        munmap(r->cq_ptr, r->cq_size);
    if (r->sq_ptr != MAP_FAILED)
        munmap(r->sq_ptr, r->sq_size);
    if (r->fd >= 0)
        close(r->fd);
}

static int uring_setup2(struct fp_uring *r, unsigned entries)
{
    struct io_uring_params p;
    memset(&p, 0, sizeof(p));
    r->fd = (int)syscall(__NR_io_uring_setup, entries, &p);
    if (r->fd < 0)
        return -1;
    r->sq_size = p.sq_off.array + p.sq_entries * sizeof(unsigned);
    r->cq_size = p.cq_off.cqes + p.cq_entries * sizeof(struct io_uring_cqe);
    if (p.features & IORING_FEAT_SINGLE_MMAP) {
        if (r->cq_size > r->sq_size)
            r->sq_size = r->cq_size;
        r->sq_ptr = mmap(0, r->sq_size, PROT_READ | PROT_WRITE, MAP_SHARED | MAP_POPULATE,
                         r->fd, IORING_OFF_SQ_RING);
        if (r->sq_ptr == MAP_FAILED)
            return -1;
        r->cq_ptr = r->sq_ptr;
    } else {
        r->sq_ptr = mmap(0, r->sq_size, PROT_READ | PROT_WRITE, MAP_SHARED | MAP_POPULATE,
                         r->fd, IORING_OFF_SQ_RING);
        if (r->sq_ptr == MAP_FAILED)
            return -1;
        r->cq_ptr = mmap(0, r->cq_size, PROT_READ | PROT_WRITE, MAP_SHARED | MAP_POPULATE,
                        r->fd, IORING_OFF_CQ_RING);
        if (r->cq_ptr == MAP_FAILED)
            return -1;
    }
    r->sqes_size = p.sq_entries * sizeof(struct io_uring_sqe);
    r->sqes = mmap(0, r->sqes_size, PROT_READ | PROT_WRITE,
                   MAP_SHARED | MAP_POPULATE, r->fd, IORING_OFF_SQES);
    if (r->sqes == MAP_FAILED)
        return -1;
    r->sq_head = (unsigned *)((char *)r->sq_ptr + p.sq_off.head);
    r->sq_tail = (unsigned *)((char *)r->sq_ptr + p.sq_off.tail);
    r->sq_mask = (unsigned *)((char *)r->sq_ptr + p.sq_off.ring_mask);
    r->sq_entries = (unsigned *)((char *)r->sq_ptr + p.sq_off.ring_entries);
    r->sq_array = (unsigned *)((char *)r->sq_ptr + p.sq_off.array);
    r->cq_head = (unsigned *)((char *)r->cq_ptr + p.cq_off.head);
    r->cq_tail = (unsigned *)((char *)r->cq_ptr + p.cq_off.tail);
    r->cq_mask = (unsigned *)((char *)r->cq_ptr + p.cq_off.ring_mask);
    r->cqes = (struct io_uring_cqe *)((char *)r->cq_ptr + p.cq_off.cqes);
    r->to_submit = 0;
    return 0;
}

static int uring_post2(struct fp_uring *r, struct io_uring_sqe request)
{
    unsigned tail = __atomic_load_n(r->sq_tail, __ATOMIC_RELAXED);
    unsigned head = __atomic_load_n(r->sq_head, __ATOMIC_ACQUIRE);
    if (tail - head >= *r->sq_entries) {
        errno = ENOBUFS;
        return -1;
    }
    unsigned idx = tail & *r->sq_mask;
    r->sqes[idx] = request;
    r->sq_array[idx] = idx;
    __atomic_store_n(r->sq_tail, tail + 1, __ATOMIC_RELEASE);
    r->to_submit++;
    return 0;
}

static int uring_post_recv2(struct fp_uring *r, int fd, void *buf, size_t len, uint64_t tag)
{
    return uring_post2(r, (struct io_uring_sqe){
        .opcode = IORING_OP_RECV, .fd = fd, .addr = (uint64_t)(uintptr_t)buf,
        .len = (uint32_t)len, .user_data = tag,
    });
}

static int uring_submit2(struct fp_uring *r)
{
    while (r->to_submit) {
        int ret = (int)syscall(__NR_io_uring_enter, r->fd, r->to_submit, 0, 0, NULL, 0);
        if (ret > 0)
            r->to_submit -= (unsigned)ret;
        else if (ret == 0) {
            errno = EIO;
            return -1;
        } else if (errno != EINTR)
            return -1;
    }
    return 0;
}

enum { URING_RECVS = 32, URING_BUF_SIZE = 2048 };
_Static_assert(2 * URING_RECVS == 64, "máscara de drenagem de CQE");

static int uring_drain2(struct fp_uring *r, char bufs[URING_RECVS][URING_BUF_SIZE])
{
    /* Não reutilize os buffers até observar tanto o resultado do cancelamento
     * quanto a CQE terminal de cada receive. */
    for (unsigned i = 0; i < URING_RECVS; i++) {
        struct io_uring_sqe cancel = {.opcode = IORING_OP_ASYNC_CANCEL, .fd = -1,
                                      .addr = i, .user_data = URING_RECVS + i};
        if (uring_post2(r, cancel) != 0)
            return -1;
    }
    if (uring_submit2(r) != 0)
        return -1;
    struct pollfd ready = {.fd = r->fd, .events = POLLIN};
    uint64_t until = now_ns() + 1000000000ull;
    uint64_t completions = 0;
    while (completions != UINT64_MAX) {
        if (now_ns() >= until) {
            errno = ETIMEDOUT;
            return -1;
        }
        int ret = poll(&ready, 1, 100);
        if (ret == 0 || (ret < 0 && errno == EINTR))
            continue;
        if (ret < 0)
            return -1;
        if (!(ready.revents & POLLIN)) {
            errno = EIO;
            return -1;
        }
        unsigned head = __atomic_load_n(r->cq_head, __ATOMIC_RELAXED);
        unsigned tail = __atomic_load_n(r->cq_tail, __ATOMIC_ACQUIRE);
        while (head != tail) {
            struct io_uring_cqe *cqe = &r->cqes[head++ & *r->cq_mask];
            if (cqe->user_data >= 2u * URING_RECVS
                || (completions & (UINT64_C(1) << cqe->user_data))) {
                errno = EIO;
                return -1;
            }
            completions |= UINT64_C(1) << cqe->user_data;
            int n = cqe->res;
            if (cqe->user_data < URING_RECVS) {
                if (n >= 0)
                    enqueue_datagram(bufs[cqe->user_data], (size_t)n);
                else if (n != -ECANCELED && n != -EINTR && n != -EAGAIN) {
                    errno = -n;
                    return -1;
                }
            } else if (n != 0 && n != -ENOENT && n != -EALREADY) {
                errno = -n;
                return -1;
            }
        }
        __atomic_store_n(r->cq_head, head, __ATOMIC_RELEASE);
    }
    return 0;
}

static void *udp_dispatcher_uring(void *arg)
{
    (void)arg;
    struct fp_uring ring = {.fd = -1, .sq_ptr = MAP_FAILED, .cq_ptr = MAP_FAILED, .sqes = MAP_FAILED};
    struct fp_uring *r = &ring;
    if (uring_setup2(r, 128) != 0)
        goto setup_fail;
    static char bufs[URING_RECVS][URING_BUF_SIZE];
    for (unsigned i = 0; i < URING_RECVS; i++) {
        if (uring_post_recv2(r, u->ingest_fd, bufs[i], sizeof(bufs[i]), (uint64_t)i) != 0)
            goto setup_fail;
    }
    if (u->pace && uring_submit2(r) != 0)
        goto setup_fail;
    struct pollfd ready = {.fd = r->fd, .events = POLLIN};
    if (!worker_ready(&u->gate, 0)) {
        uring_destroy2(r);
        return NULL;
    }

    for (;;) {
        if (uring_submit2(r) != 0)
            goto fail;
        bool senders_done = atomic_load_explicit(&u->senders_done, memory_order_acquire);
        int ret = poll(&ready, 1, 100);
        if (ret == 0 && senders_done)
            break;
        if (ret == 0 || (ret < 0 && errno == EINTR))
            continue;
        if (ret < 0)
            goto fail;
        if (!(ready.revents & POLLIN)) {
            errno = EIO;
            goto fail;
        }
        unsigned head = __atomic_load_n(r->cq_head, __ATOMIC_RELAXED);
        unsigned tail = __atomic_load_n(r->cq_tail, __ATOMIC_ACQUIRE);
        while (head != tail) {
            struct io_uring_cqe *cqe = &r->cqes[head & *r->cq_mask];
            if (cqe->user_data >= URING_RECVS) {
                errno = EIO;
                goto fail;
            }
            int idx = (int)cqe->user_data;
            int n = cqe->res;
            head++;
            if (n >= 0)
                enqueue_datagram(bufs[idx], (size_t)n);
            else if (n != -EAGAIN && n != -EINTR) {
                errno = -n;
                goto fail;
            }
            if (uring_post_recv2(r, u->ingest_fd, bufs[idx], sizeof(bufs[idx]), (uint64_t)idx) != 0)
                goto fail;
        }
        __atomic_store_n(r->cq_head, head, __ATOMIC_RELEASE);
    }
    if (uring_drain2(r, bufs) != 0)
        goto fail;
    uring_destroy2(r);
    return NULL;

fail:
    u->dispatcher_error = errno;
    uring_destroy2(r);
    return NULL;

setup_fail:
    u->dispatcher_error = errno;
    wait_gate(&u->gate, false);
    uring_destroy2(r);
    return NULL;
}

static bool udp_one(int impl, int rep, const udp_pace_t *pace, FILE *samples)
{
    static uctx_t c;
    c.shards = NULL;
    c.ingress_valid = c.ingress_invalid = 0;
    c.sink_received = c.sink_invalid = 0;
    c.last_sink_ns = c.sink_after_offer = 0;
    c.pace = pace;
    c.timing = (udp_timing_t){0};
    c.ingress_inventory = (udp_inventory_t){0};
    c.sink_inventory = (udp_inventory_t){0};
    memset(c.sender_late_ns, 0, sizeof(c.sender_late_ns));
    if (pace) {
        size_t bytes = (pace->expected + 7u) / 8u;
        c.ingress_inventory.seen = calloc(bytes, 1);
        c.sink_inventory.seen = calloc(bytes, 1);
        if (!c.ingress_inventory.seen || !c.sink_inventory.seen) {
            perror("calloc UDP inventory");
            exit(EXIT_FAILURE);
        }
    }
    size_t timing_bytes = 0;
    if (samples) {
        size_t batch_count = (size_t)pace->batches * UDP_SENDERS;
        timing_bytes = batch_count * sizeof(*c.timing.batches) + pace->expected * sizeof(uint64_t);
        c.timing.batches = mmap(NULL, timing_bytes, PROT_READ | PROT_WRITE,
                                   MAP_PRIVATE | MAP_ANONYMOUS | MAP_POPULATE, -1, 0);
        if (c.timing.batches == MAP_FAILED) {
            perror("mmap amostras UDP");
            exit(EXIT_FAILURE);
        }
        c.timing.packet_rx_ns = (uint64_t *)(c.timing.batches + batch_count);
    }
    c.dispatcher_error = 0;
    c.impl = impl;
    c.workers = 4;
    c.senders = UDP_SENDERS;
    c.seconds = 3;
    u = &c;

    int ingest_fd, sink_fd;
    struct sockaddr_in ingest_addr, sink_addr;
    if (bind_udp_sock(&ingest_fd, &ingest_addr) || bind_udp_sock(&sink_fd, &sink_addr)) {
        perror("bind");
        exit(1);
    }
    c.ingest_fd = ingest_fd;
    c.sink_fd = sink_fd;
    c.ingest_addr = ingest_addr;
    c.send_fd = socket(AF_INET, SOCK_DGRAM, 0);
    c.egress_fd = socket(AF_INET, SOCK_DGRAM, 0);
    if (c.send_fd < 0 || c.egress_fd < 0
        || connect(c.egress_fd, (struct sockaddr *)&sink_addr, sizeof(sink_addr)) != 0) {
        perror("socket/connect");
        exit(EXIT_FAILURE);
    }
    atomic_init(&c.stop, false);
    atomic_init(&c.senders_done, false);
    atomic_init(&c.dispatch_done, false);
    atomic_init(&c.workers_done, false);
    atomic_init(&c.forwarded, 0);
    atomic_init(&c.timed_forwarded, 0);
    atomic_init(&c.ingress_sent, 0);
    atomic_init(&c.ingress_unsent, 0);
    atomic_init(&c.egress_unsent, 0);
    atomic_init(&c.evictions, 0);
    gate_init(&c.gate);
    if (impl == 0) {
        c.nring.head = c.nring.tail = 0;
        mutex_checked(pthread_mutex_init(&c.nring.m, NULL));
        naive_init(&c.naive);
    } else {
        c.shards = malloc(sizeof(shard_t) * (size_t)c.workers);
        if (!c.shards) {
            perror("malloc shards");
            exit(EXIT_FAILURE);
        }
        for (int w = 0; w < c.workers; w++) {
            ring_init(&c.rings[w]);
            shard_init(&c.shards[w], SESS_CAP / (uint32_t)c.workers);
        }
    }

    pthread_t th_w[MAX_WORKERS], th_snd[UDP_SENDERS], th_disp, th_sink;
    targ_t aw[MAX_WORKERS], as[UDP_SENDERS];

    mutex_checked(pthread_create(&th_sink, NULL, udp_sink, NULL));
    mutex_checked(pthread_create(&th_disp, NULL,
                                 impl == 2 ? udp_dispatcher_uring : udp_dispatcher, NULL));
    for (int w = 0; w < c.workers; w++) {
        aw[w].idx = w;
        mutex_checked(pthread_create(&th_w[w], NULL, udp_worker, &aw[w]));
    }
    for (int s = 0; s < c.senders; s++) {
        as[s].idx = s;
        mutex_checked(pthread_create(&th_snd[s], NULL, udp_sender, &as[s]));
    }

    uint64_t start = gate_release(&c.gate, (unsigned)(2 + c.workers + c.senders));
    uint64_t offer_start = start;
    uint64_t offer_end = start + (uint64_t)c.seconds * 1000000000ull;
    double elapsed = 0;
    if (pace && start) {
        offer_start += UDP_LEAD_NS;
        offer_end = offer_start + pace->batches * pace->period_ns;
        elapsed = (offer_end - offer_start) / 1e9;
    } else {
        elapsed = stop_after(&c.stop, start, c.seconds);
    }
    for (int s = 0; s < c.senders; s++)
        mutex_checked(pthread_join(th_snd[s], NULL));
    atomic_store_explicit(&c.senders_done, true, memory_order_release);
    mutex_checked(pthread_join(th_disp, NULL));
    atomic_store_explicit(&c.dispatch_done, true, memory_order_release);
    for (int w = 0; w < c.workers; w++)
        mutex_checked(pthread_join(th_w[w], NULL));
    atomic_store_explicit(&c.workers_done, true, memory_order_release);
    mutex_checked(pthread_join(th_sink, NULL));
    uint64_t finished = samples ? now_ns() : 0;
    gate_destroy(&c.gate);

    uint64_t fwd = atomic_load(&c.forwarded);
    uint64_t timed = atomic_load(&c.timed_forwarded);
    uint64_t sent = atomic_load(&c.ingress_sent);
    uint64_t ingress_unsent = atomic_load(&c.ingress_unsent);
    uint64_t unsent = atomic_load(&c.egress_unsent);
    uint64_t ingress_observed = c.ingress_valid + c.ingress_invalid;
    uint64_t sink_observed = c.sink_received + c.sink_invalid;
    bool accounting_ok = sent >= ingress_observed && fwd >= sink_observed
                         && fwd + unsent == c.ingress_valid;
    bool media_ok = timed && c.sink_received && !c.ingress_invalid && !c.sink_invalid;
    bool paced_ok = true;
    uint64_t sink_drain_ns = c.last_sink_ns > offer_end ? c.last_sink_ns - offer_end : 0;
    if (pace) {
        paced_ok = accounting_ok && sent == pace->expected && c.ingress_valid == pace->expected
                   && c.sink_received == pace->expected && fwd == pace->expected
                   && !ingress_unsent && !unsent && !c.ingress_invalid && !c.sink_invalid
                   && sink_drain_ns <= pace->period_ns;
        for (int s = 0; s < c.senders; s++)
            paced_ok &= c.sender_late_ns[s] <= pace->period_ns / UDP_LATE_DIVISOR;
    }
    const char *name = impl == 0 ? "naive" : impl == 1 ? "fastpath-mmsg" : "fastpath-uring";
    unsigned timing_errors = 0;
    if (samples) {
        timing_errors = dump_udp_timing(samples, name, rep, &c);
        paced_ok &= !timing_errors && c.timing.first_cpu_ns && c.timing.last_cpu_ns > c.timing.first_cpu_ns;
    }
    if (start && !c.dispatcher_error && (pace || (accounting_ok && media_ok))) {
        if (!samples)
            finished = now_ns();
        double drain = pace ? (finished > offer_end ? (finished - offer_end) / 1e9 : 0)
                            : (finished - start) / 1e9 - elapsed;
        printf("%s,4,%d,%llu,%.0f,%llu,%llu,%llu,%llu,%llu,%llu,%llu,%llu,%llu,%llu,%.6f,%.6f",
               name, rep, (unsigned long long)(pace ? fwd : timed), (pace ? pace->expected : timed) / elapsed,
               (unsigned long long)sent,
               (unsigned long long)ingress_unsent,
               (unsigned long long)unsent,
               (unsigned long long)c.sink_received,
               (unsigned long long)atomic_load(&c.evictions),
               (unsigned long long)(pace ? c.sink_after_offer : fwd - timed),
               (unsigned long long)c.ingress_invalid, (unsigned long long)c.sink_invalid,
               (unsigned long long)(sent >= ingress_observed ? sent - ingress_observed : 0),
               (unsigned long long)(fwd >= sink_observed ? fwd - sink_observed : 0),
               elapsed, drain);
        if (pace) {
            printf(",%u,%u,%u", pace->expected, c.ingress_inventory.duplicates, c.sink_inventory.duplicates);
            for (int s = 0; s < c.senders; s++)
                printf(",%.3f", c.sender_late_ns[s] / 1e3);
            printf(",%.3f,%s", sink_drain_ns / 1e3, paced_ok ? "PASS" : "FAIL");
        }
        if (samples) {
            printf(",%u,", timing_errors);
            if (paced_ok)
                printf("%llu,%llu", (unsigned long long)(c.timing.last_cpu_ns - c.timing.first_cpu_ns),
                       (unsigned long long)(c.last_sink_ns - c.timing.batches[0].tx_ns));
            else
                putchar(',');
        }
        putchar('\n');
    }
    if ((fflush(stdout) == EOF || ferror(stdout)) && samples) {
        perror("resumo UDP");
        exit(EXIT_FAILURE);
    }

    free(c.shards);
    free(c.ingress_inventory.seen);
    free(c.sink_inventory.seen);
    if (samples)
        munmap(c.timing.batches, timing_bytes);
    if (impl == 0) {
        naive_destroy(&c.naive);
        mutex_checked(pthread_mutex_destroy(&c.nring.m));
    }
    close(ingest_fd);
    close(sink_fd);
    close(c.send_fd);
    close(c.egress_fd);
    if (c.dispatcher_error) {
        fprintf(stderr, "%s rep=%d: dispatcher falhou: %s\n", name, rep, strerror(c.dispatcher_error));
        exit(EXIT_FAILURE);
    }
    if (!start || (!pace && !accounting_ok)) {
        fprintf(stderr, "%s rep=%d: configuração inválida ou contagem UDP inconsistente\n", name, rep);
        exit(EXIT_FAILURE);
    }
    if (!media_ok && !pace) {
        fprintf(stderr, "%s: sem tráfego válido sustentado ou datagrama sintético inválido\n", name);
        exit(EXIT_FAILURE);
    }
    return paced_ok;
}

static bool fastpath_udp(int reps, const udp_pace_t *pace, FILE *samples)
{
    printf("impl,workers,rep,forwarded,%s,ingress_sent,ingress_unsent,egress_unsent,"
           "sink_received,evictions,%s,ingress_invalid,sink_invalid,"
           "ingress_unobserved,egress_unobserved,offer_seconds,drain_seconds",
           pace ? "nominal_offered_pps" : "pps", pace ? "sink_after_offer" : "drained_forwarded");
    if (pace)
        printf(",expected,ingress_duplicates,sink_duplicates,max_late_sender0_us,max_late_sender1_us,"
               "max_late_sender2_us,max_late_sender3_us,sink_drain_us,gate");
    if (samples) {
        printf(",timing_errors,process_cpu_ns,completion_wall_ns");
        fputs("impl,rep,ordinal,tx_ns,rx_ns,deadline_ns,wake_ns,done_ns\n", samples);
    }
    putchar('\n');
    static const int balanced[6][3] = {{0, 1, 2}, {0, 2, 1}, {1, 0, 2}, {1, 2, 0}, {2, 0, 1}, {2, 1, 0}};
    bool ok = true;
    for (int rep = 0; rep < reps; rep++) {
        for (int variant = 0; variant < 3; variant++) {
            int impl = pace ? balanced[rep][variant] : (rep + variant) % 3;
            ok &= udp_one(impl, rep, pace, samples);
        }
    }
    return ok;
}

static unsigned udp_number(const char *argument, unsigned maximum)
{
    if (*argument < '0' || *argument > '9')
        return 0;
    char *end;
    errno = 0;
    unsigned long value = strtoul(argument, &end, 10);
    if (errno || *end || value > maximum)
        return 0;
    return (unsigned)value;
}

static bool udp_pace_args(const char *batches, const char *period, udp_pace_t *pace)
{
    unsigned count = udp_number(batches, 20000);
    unsigned period_us = udp_number(period, 100000);
    if (!count || period_us < 100 || (uint64_t)count * period_us > 60000000ull)
        return false;
    *pace = (udp_pace_t){count, (uint64_t)period_us * 1000, count * UDP_SENDERS * BATCH_MAX};
    return true;
}

/* ================= testes de correcao ================= */

#define CHECK(cond, msg)                                                       \
    do {                                                                       \
        if (!(cond)) {                                                         \
            fprintf(stderr, "FAIL: %s (%s:%d)\n", msg, __FILE__, __LINE__);     \
            return 1;                                                          \
        }                                                                      \
    } while (0)

static int run_tests(void)
{
    /* 1. ring wrap-around */
    ring_t *r = calloc(1, sizeof(*r));
    CHECK(r != NULL, "alocação do ring");
    ring_init(r);
    for (int round = 0; round < 3; round++) {
        for (uint32_t i = 0; i < RING_CAP; i++) {
            pkt_t p = {i + 1, i};
            CHECK(ring_push(r, p) == 1, "push dentro da capacidade");
        }
        {
            pkt_t p = {99, 99};
            CHECK(ring_push(r, p) == 0, "push cheio deve falhar");
        }
        for (uint32_t i = 0; i < RING_CAP; i++) {
            pkt_t p;
            CHECK(ring_pop(r, &p) == 1, "pop dentro da capacidade");
            CHECK(p.call_id == i + 1, "ordem FIFO preservada");
        }
        {
            pkt_t p;
            CHECK(ring_pop(r, &p) == 0, "pop vazio deve falhar");
        }
    }

    /* 2. sharding: as duas pernas da mesma chamada no mesmo worker */
    {
        int workers = 4;
        for (uint64_t cid = 1; cid <= 10000; cid++) {
            int leg_a = worker_for(cid, workers);
            int leg_b = worker_for(cid, workers); /* mesma identidade */
            CHECK(leg_a == leg_b, "duas pernas no mesmo worker");
        }
    }

    /* 3. pool: aloca tudo, libera tudo, reutiliza */
    {
        pool_t p;
        pool_init(&p, POOL_CAP);
        uint32_t idx[POOL_CAP];
        for (int i = 0; i < POOL_CAP; i++)
            idx[i] = pool_alloc(&p);
        CHECK(p.n_free == 0, "pool esgotado");
        for (int i = 0; i < POOL_CAP; i++)
            pool_free(&p, idx[i]);
        CHECK(p.n_free == POOL_CAP, "pool restaurado");
    }

    /* 4. hot/cold: seq/ts e estatisticas consistentes */
    {
        shard_t *s = calloc(1, sizeof(*s));
        CHECK(s != NULL, "alocação do shard");
        shard_init(s, SESS_CAP);
        pkt_t pk = {12345, 0};
        for (int i = 0; i < 640; i++)
            shard_process(s, pk);
        uint32_t slot = (uint32_t)(mix64(pk.call_id) & SESS_MASK);
        CHECK(s->hot[slot].seq == 640, "seq contabilizado");
        CHECK(s->hot[slot].ts == 640 * 160, "ts incrementado");
        cold_t *c = &s->cold[s->hot[slot].cold_slot - 1];
        CHECK(c->pkts == 10, "estatisticas a cada 64 pacotes");
        CHECK(c->bytes == 10 * 172, "bytes contabilizados");
        free(s);
    }

    /* 5. lote adaptativo dentro dos limites */
    {
        int b = 1;
        for (int i = 0; i < 100; i++) {
            b = next_batch(b, b);
            CHECK(b <= BATCH_MAX, "teto do lote");
        }
        for (int i = 0; i < 100; i++) {
            b = next_batch(b, 0);
            CHECK(b >= 1, "piso do lote");
        }
    }

    free(r);
    printf("todos os testes passaram\n");
    return 0;
}

#include "rtp_wire.inc"

int main(int argc, char **argv)
{
    if (argc == 4 && !strcmp(argv[1], "rtp-wire")) {
        unsigned control = udp_number(argv[2], INT32_MAX);
        if (control >= 3 && (!strcmp(argv[3], "direct") || !strcmp(argv[3], "sharded")))
            return rtp_wire((int)control, !strcmp(argv[3], "sharded"));
        return 2;
    }
    if (argc > 1 && !strcmp(argv[1], "test"))
        return wire_test_generation() || run_tests();

    if (argc > 1 && !strcmp(argv[1], "bench")) {
        int reps = 3;
        if (argc > 2)
            reps = atoi(argv[2]);
        printf("impl,workers,rep,processed,pps,mean_batch,evictions,drained_packets,offer_seconds\n");
        for (int rep = 0; rep < reps; rep++) {
            for (int w = 1; w <= 4; w *= 2) {
                bench_one(rep % 2, w, rep);
                bench_one(1 - rep % 2, w, rep);
            }
        }
        return 0;
    }

    if (argc > 1 && !strcmp(argv[1], "udp")) {
        int reps = 3;
        if (argc > 2)
            reps = atoi(argv[2]);
        fastpath_udp(reps, NULL, NULL);
        return 0;
    }

    if (argc > 1 && (!strcmp(argv[1], "udp-paced") || !strcmp(argv[1], "udp-measure"))) {
        bool measure = !strcmp(argv[1], "udp-measure");
        udp_pace_t pace;
        if (argc != (measure ? 5 : 4) || !udp_pace_args(argv[2], argv[3], &pace)) {
            fprintf(stderr, "uso: %s %s LOTES_POR_PRODUTOR PERIODO_US%s (janela até 60 s)\n",
                    argv[0], argv[1], measure ? " AMOSTRAS.csv" : "");
            return 2;
        }
        FILE *samples = measure ? fopen(argv[4], "wx") : NULL;
        if (measure && !samples) {
            perror("amostras UDP");
            return 2;
        }
        bool ok = fastpath_udp(6, &pace, samples);
        if (samples && fclose(samples) != 0) {
            perror("amostras UDP");
            return 2;
        }
        return ok ? 0 : 1;
    }

    fprintf(stderr, "uso: %s test|bench|udp [reps]|udp-paced LOTES PERIODO_US|udp-measure LOTES PERIODO_US AMOSTRAS.csv\n",
            argv[0]);
    return 1;
}

#endif /* FASTPATH_CORE_ONLY */
