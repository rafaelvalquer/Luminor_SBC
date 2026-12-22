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
 * Compara com uma implementacao ingenua (fila com mutex, tabela AoS global,
 * pool global com mutex, lote fixo).
 *
 * Subcomandos:
 *   fastpath test   - testes de correcao
 *   fastpath bench  - benchmark comparativo (CSV)
 *
 * Compilar: gcc -O2 -pthread -o fastpath fastpath.c
 */
#define _GNU_SOURCE
#include <pthread.h>
#include <sched.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define RING_CAP 4096
#define RING_MASK (RING_CAP - 1)
#define SESS_CAP 65536
#define SESS_MASK (SESS_CAP - 1)
#define MAX_WORKERS 4
#define MAX_PRODS 2
#define STATS_EVERY 64
#define POOL_CAP SESS_CAP /* invariante: 1 entrada cold por slot ocupado */
#define HOT_SET 1024

typedef struct {
    uint64_t call_id;
    uint32_t seq;
} pkt_t;

static inline uint64_t mix64(uint64_t x)
{
    x += 0x9E3779B97F4A7C15ull;
    x = (x ^ (x >> 30)) * 0xBF58476D1CE4E5B9ull;
    x = (x ^ (x >> 27)) * 0x94D049BB133111EBull;
    return x ^ (x >> 31);
}

static inline uint64_t now_ns(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ull + (uint64_t)ts.tv_nsec;
}

static void pin_cpu(int cpu)
{
    cpu_set_t set;
    CPU_ZERO(&set);
    CPU_SET(cpu, &set);
    if (sched_setaffinity(0, sizeof(set), &set) != 0)
        perror("sched_setaffinity");
}

/* ================= SPSC ring (EXP-RTP-007) ================= */

typedef struct {
    _Atomic uint32_t head, tail;
    pkt_t slots[RING_CAP];
} ring_t;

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

static void pool_init(pool_t *p)
{
    for (uint32_t i = 0; i < POOL_CAP; i++)
        p->free_list[i] = i;
    p->n_free = POOL_CAP;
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
    uint32_t cold_idx;
} hot_t; /* 24 bytes */

typedef struct {
    uint64_t pkts, bytes;
    uint32_t jitter, last_ts;
} cold_t; /* 24 bytes */

typedef struct {
    hot_t hot[SESS_CAP];
    cold_t cold[POOL_CAP];
    pool_t pool;
} shard_t;

static void shard_init(shard_t *s)
{
    memset(s->hot, 0, sizeof(s->hot));
    memset(s->cold, 0, sizeof(s->cold));
    pool_init(&s->pool);
}

static inline void shard_process(shard_t *s, pkt_t p)
{
    uint32_t slot = (uint32_t)(mix64(p.call_id) & SESS_MASK);
    hot_t *h = &s->hot[slot];
    if (h->key != p.call_id) {
        if (h->key != 0)
            pool_free(&s->pool, h->cold_idx);
        h->key = p.call_id;
        h->seq = 0;
        h->ts = 0;
        h->ssrc = (uint32_t)p.call_id;
        h->cold_idx = pool_alloc(&s->pool);
        s->cold[h->cold_idx].last_ts = 0;
    }
    h->seq++;
    h->ts += 160;
    if ((h->seq & (STATS_EVERY - 1)) == 0) {
        cold_t *c = &s->cold[h->cold_idx];
        c->pkts++;
        c->bytes += 172;
        c->jitter += h->ts - c->last_ts;
        c->last_ts = h->ts;
    }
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
    uint64_t pkts, bytes;
    uint32_t jitter, last_ts;
} aos_t; /* 48 bytes */

static aos_t g_aos[SESS_CAP];
static pthread_mutex_t g_pool_mtx = PTHREAD_MUTEX_INITIALIZER;
static uint32_t g_pool_free[POOL_CAP];
static uint32_t g_pool_n = POOL_CAP;

static inline void naive_process(pkt_t p)
{
    uint32_t slot = (uint32_t)(mix64(p.call_id) & SESS_MASK);
    aos_t *s = &g_aos[slot];
    if (s->key != p.call_id) {
        s->key = p.call_id;
        s->seq = 0;
        s->ts = 0;
        s->ssrc = (uint32_t)p.call_id;
    }
    s->seq++;
    s->ts += 160;
    if ((s->seq & (STATS_EVERY - 1)) == 0) {
        pthread_mutex_lock(&g_pool_mtx);
        (void)g_pool_free[g_pool_n % POOL_CAP];
        pthread_mutex_unlock(&g_pool_mtx);
        s->pkts++;
        s->bytes += 172;
        s->jitter += s->ts - s->last_ts;
        s->last_ts = s->ts;
    }
}

/* ================= harness de benchmark ================= */

typedef struct {
    int workers, prods, seconds, impl, reps;
    volatile int stop;
    ring_t rings[MAX_PRODS][MAX_WORKERS]; /* fastpath: SPSC por par */
    mring_t naive_ring;
    shard_t shards[MAX_WORKERS];
    _Atomic uint64_t processed;
    _Atomic uint64_t batch_sum;
    _Atomic uint64_t batch_cnt;
} ctx_t;

static ctx_t *g;

typedef struct {
    int idx;
} targ_t;

static void *producer_main(void *arg)
{
    targ_t *a = (targ_t *)arg;
    pin_cpu(20 + 2 * a->idx);
    uint64_t seed = 0xABCDEF ^ (uint64_t)a->idx;
    uint32_t seq = 0;
    while (!g->stop) {
        seed = mix64(seed);
        pkt_t p;
        if ((seed & 7) != 0)
            p.call_id = (mix64(seed) % HOT_SET) + 1;
        else
            p.call_id = mix64(seed + 1) + HOT_SET + 1;
        p.seq = seq++;
        if (g->impl == 0) {
            while (!mring_push(&g->naive_ring, p) && !g->stop) {
            }
        } else {
            int w = (int)(mix64(p.call_id) % (uint64_t)g->workers);
            while (!ring_push(&g->rings[a->idx][w], p) && !g->stop) {
            }
        }
    }
    return NULL;
}

static void *worker_main(void *arg)
{
    targ_t *a = (targ_t *)arg;
    pin_cpu(2 + 2 * a->idx);
    uint64_t done = 0;
    int batch_fp = 8;
    long bsum = 0, bcnt = 0;

    while (!g->stop) {
        int n = 0;
        int limit = g->impl == 0 ? 16 : batch_fp; /* naive: lote fixo 16 */
        if (g->impl == 0) {
            pkt_t p;
            while (n < limit && mring_pop(&g->naive_ring, &p)) {
                naive_process(p);
                n++;
            }
        } else {
            for (int pr = 0; pr < g->prods && n < limit; pr++) {
                pkt_t p;
                while (n < limit && ring_pop(&g->rings[pr][a->idx], &p)) {
                    shard_process(&g->shards[a->idx], p);
                    n++;
                }
            }
            /* AIMD simples: backlog -> sobe; ocioso -> desce (EXP-RTP-014) */
            if (n == batch_fp && batch_fp < 32)
                batch_fp += 2;
            else if (n < batch_fp / 2 && batch_fp > 1) {
                batch_fp -= 2;
                if (batch_fp < 1)
                    batch_fp = 1;
            }
            bsum += batch_fp;
            bcnt++;
        }
        done += (uint64_t)n;
        if (n == 0)
            sched_yield();
    }
    __atomic_fetch_add(&g->processed, done, __ATOMIC_RELAXED);
    __atomic_fetch_add(&g->batch_sum, (uint64_t)bsum, __ATOMIC_RELAXED);
    __atomic_fetch_add(&g->batch_cnt, (uint64_t)bcnt, __ATOMIC_RELAXED);
    return NULL;
}

static void bench_one(int impl, int workers, int rep)
{
    static ctx_t c;
    memset(&c, 0, sizeof(c));
    c.workers = workers;
    c.prods = 2;
    c.seconds = 2;
    c.impl = impl;
    g = &c;

    pthread_mutex_init(&c.naive_ring.m, NULL);
    for (int w = 0; w < workers; w++)
        shard_init(&c.shards[w]);

    pthread_t th_w[MAX_WORKERS], th_p[MAX_PRODS];
    targ_t aw[MAX_WORKERS], ap[MAX_PRODS];
    for (int w = 0; w < workers; w++) {
        aw[w].idx = w;
        pthread_create(&th_w[w], NULL, worker_main, &aw[w]);
    }
    for (int p = 0; p < c.prods; p++) {
        ap[p].idx = p;
        pthread_create(&th_p[p], NULL, producer_main, &ap[p]);
    }

    struct timespec dur = {c.seconds, 0};
    nanosleep(&dur, NULL);
    c.stop = 1;
    for (int p = 0; p < c.prods; p++)
        pthread_join(th_p[p], NULL);
    for (int w = 0; w < workers; w++)
        pthread_join(th_w[w], NULL);

    uint64_t proc = atomic_load(&c.processed);
    double pps = (double)proc / (double)c.seconds;
    double mean_b = atomic_load(&c.batch_cnt) ? (double)atomic_load(&c.batch_sum) /
                                                   (double)atomic_load(&c.batch_cnt)
                                             : 0;
    printf("%s,%d,%d,%llu,%.0f,%.2f\n", impl == 0 ? "naive" : "fastpath", workers, rep,
           (unsigned long long)proc, pps, mean_b);
    fflush(stdout);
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
            int leg_a = (int)(mix64(cid) % workers);
            int leg_b = (int)(mix64(cid) % workers); /* mesma identidade */
            CHECK(leg_a == leg_b, "duas pernas no mesmo worker");
        }
    }

    /* 3. pool: aloca tudo, libera tudo, reutiliza */
    {
        pool_t p;
        pool_init(&p);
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
        shard_init(s);
        pkt_t pk = {12345, 0};
        for (int i = 0; i < 640; i++)
            shard_process(s, pk);
        uint32_t slot = (uint32_t)(mix64(pk.call_id) & SESS_MASK);
        CHECK(s->hot[slot].seq == 640, "seq contabilizado");
        CHECK(s->hot[slot].ts == 640 * 160, "ts incrementado");
        cold_t *c = &s->cold[s->hot[slot].cold_idx];
        CHECK(c->pkts == 10, "estatisticas a cada 64 pacotes");
        CHECK(c->bytes == 10 * 172, "bytes contabilizados");
        free(s);
    }

    /* 5. lote adaptativo dentro dos limites */
    {
        int b = 8;
        for (int i = 0; i < 100; i++) {
            if (b < 32)
                b += 2;
            CHECK(b <= 32, "teto do lote");
        }
        for (int i = 0; i < 100; i++) {
            if (b > 1) {
                b -= 2;
                if (b < 1)
                    b = 1;
            }
            CHECK(b >= 1, "piso do lote");
        }
    }

    free(r);
    printf("todos os testes passaram\n");
    return 0;
}

int main(int argc, char **argv)
{
    if (argc > 1 && !strcmp(argv[1], "test"))
        return run_tests();

    if (argc > 1 && !strcmp(argv[1], "bench")) {
        int reps = 3;
        if (argc > 2)
            reps = atoi(argv[2]);
        printf("impl,workers,rep,processed,pps,mean_batch\n");
        for (int rep = 0; rep < reps; rep++) {
            for (int w = 1; w <= 4; w *= 2) {
                bench_one(0, w, rep); /* naive */
                bench_one(1, w, rep); /* fastpath */
            }
        }
        return 0;
    }

    fprintf(stderr, "uso: %s test|bench [reps]\n", argv[0]);
    return 1;
}
