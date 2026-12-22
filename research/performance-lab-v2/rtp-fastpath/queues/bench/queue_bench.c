/*
 * queue_bench.c - Microbenchmark de arquiteturas de fila (EXP-RTP-007)
 *
 * Compara:
 *   - mutex: ring buffer protegido por pthread_mutex (spin de retry)
 *   - spsc:  ring lock-free single-producer/single-consumer (acquire/release)
 *   - mpmc:  ring bounded MPMC com sequencia por slot (algoritmo de Vyukov)
 *
 * Mede throughput (Mops/s) com P produtores e C consumidores pinados em
 * nucleos fisicos distintos e, opcionalmente (--latency 1, apenas 1P/1C),
 * a latencia ping-pong em ciclos TSC (p50/p99).
 *
 * Saida CSV: queue,producers,consumers,rep,ops,mops,p50_cyc,p99_cyc,tsc_ghz
 */
#define _GNU_SOURCE
#include <errno.h>
#include <pthread.h>
#include <sched.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#if defined(__x86_64__)
#include <x86intrin.h>
#define HAVE_TSC 1
#endif

#define QCAP 4096
#define QMASK (QCAP - 1)
#define MAX_THREADS 8
#define MAX_SAMPLES 500000

enum qtype { Q_MUTEX, Q_SPSC, Q_MPMC };

typedef struct {
    enum qtype type;
    int producers, consumers;
    int seconds;
    int reps;
    int latency;
    int prod_base, cons_base;
    volatile int stop;

    /* mutex ring */
    pthread_mutex_t mtx;
    uint64_t mring[QCAP];
    uint32_t mhead, mtail;

    /* spsc ring */
    _Atomic uint32_t shead, stail;
    uint64_t sring[QCAP];

    /* mpmc ring */
    _Atomic uint64_t mhead64, mtail64;
    struct {
        _Atomic uint64_t seq;
        uint64_t val;
    } mpring[QCAP];

    /* latency ping-pong */
    _Atomic uint64_t ack;
    uint64_t *samples;
    long nsamples;

    /* throughput */
    _Atomic uint64_t ops;
} ctx_t;

static ctx_t *g;
static double g_ghz = 3.393;

static uint64_t now_tsc(void)
{
#ifdef HAVE_TSC
    return __rdtsc();
#else
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ull + ts.tv_nsec;
#endif
}

static void pin_cpu(int cpu)
{
    cpu_set_t set;
    CPU_ZERO(&set);
    CPU_SET(cpu, &set);
    if (sched_setaffinity(0, sizeof(set), &set) != 0)
        perror("sched_setaffinity");
}

static inline void cpu_relax(void)
{
#if defined(__x86_64__)
    __builtin_ia32_pause();
#endif
}

/* ---------------- filas ---------------- */

static int mutex_push(uint64_t v)
{
    for (;;) {
        pthread_mutex_lock(&g->mtx);
        if (g->mtail - g->mhead < QCAP) {
            g->mring[g->mtail & QMASK] = v;
            g->mtail++;
            pthread_mutex_unlock(&g->mtx);
            return 1;
        }
        pthread_mutex_unlock(&g->mtx);
        if (g->stop)
            return 0;
        cpu_relax();
    }
}

static int mutex_pop(uint64_t *v)
{
    for (;;) {
        pthread_mutex_lock(&g->mtx);
        if (g->mhead != g->mtail) {
            *v = g->mring[g->mhead & QMASK];
            g->mhead++;
            pthread_mutex_unlock(&g->mtx);
            return 1;
        }
        pthread_mutex_unlock(&g->mtx);
        if (g->stop)
            return 0;
        cpu_relax();
    }
}

static int spsc_push(uint64_t v)
{
    uint32_t t = atomic_load_explicit(&g->stail, memory_order_relaxed);
    uint32_t h = atomic_load_explicit(&g->shead, memory_order_acquire);
    if (t - h >= QCAP) {
        if (g->stop)
            return 0;
        cpu_relax();
        return 2; /* cheio: tenta de novo */
    }
    g->sring[t & QMASK] = v;
    atomic_store_explicit(&g->stail, t + 1, memory_order_release);
    return 1;
}

static int spsc_pop(uint64_t *v)
{
    uint32_t h = atomic_load_explicit(&g->shead, memory_order_relaxed);
    uint32_t t = atomic_load_explicit(&g->stail, memory_order_acquire);
    if (h == t) {
        if (g->stop)
            return 0;
        cpu_relax();
        return 2;
    }
    *v = g->sring[h & QMASK];
    atomic_store_explicit(&g->shead, h + 1, memory_order_release);
    return 1;
}

static int mpmc_push(uint64_t v)
{
    for (;;) {
        uint64_t pos = atomic_load_explicit(&g->mtail64, memory_order_relaxed);
        uint64_t seq = atomic_load_explicit(&g->mpring[pos & QMASK].seq, memory_order_acquire);
        int64_t dif = (int64_t)seq - (int64_t)pos;
        if (dif == 0) {
            if (atomic_compare_exchange_weak_explicit(&g->mtail64, &pos, pos + 1,
                                                     memory_order_relaxed,
                                                     memory_order_relaxed)) {
                g->mpring[pos & QMASK].val = v;
                atomic_store_explicit(&g->mpring[pos & QMASK].seq, pos + 1,
                                      memory_order_release);
                return 1;
            }
        } else if (dif < 0) {
            if (g->stop)
                return 0;
            cpu_relax();
        }
    }
}

static int mpmc_pop(uint64_t *v)
{
    for (;;) {
        uint64_t pos = atomic_load_explicit(&g->mhead64, memory_order_relaxed);
        uint64_t seq = atomic_load_explicit(&g->mpring[pos & QMASK].seq, memory_order_acquire);
        int64_t dif = (int64_t)seq - (int64_t)(pos + 1);
        if (dif == 0) {
            if (atomic_compare_exchange_weak_explicit(&g->mhead64, &pos, pos + 1,
                                                     memory_order_relaxed,
                                                     memory_order_relaxed)) {
                *v = g->mpring[pos & QMASK].val;
                atomic_store_explicit(&g->mpring[pos & QMASK].seq, pos + QCAP,
                                      memory_order_release);
                return 1;
            }
        } else if (dif < 0) {
            if (g->stop)
                return 0;
            cpu_relax();
        }
    }
}

/* ---------------- threads ---------------- */

static inline int q_push(uint64_t v)
{
    return g->type == Q_MUTEX ? mutex_push(v) : g->type == Q_SPSC ? spsc_push(v) : mpmc_push(v);
}

static inline int q_pop(uint64_t *v)
{
    return g->type == Q_MUTEX ? mutex_pop(v) : g->type == Q_SPSC ? spsc_pop(v) : mpmc_pop(v);
}

typedef struct {
    int idx;
    int is_producer;
} thread_arg_t;

static void *worker_main(void *arg)
{
    thread_arg_t *ta = (thread_arg_t *)arg;
    /* produtores na base de prod, consumidores na base de cons */
    int cpu = ta->is_producer ? g->prod_base + 2 * ta->idx : g->cons_base + 2 * ta->idx;
    pin_cpu(cpu);

    uint64_t local = 0;
    uint64_t v = 0;

    if (g->latency) {
        if (ta->is_producer) {
            for (long i = 1; i <= g->nsamples && !g->stop; i++) {
                uint64_t t0 = now_tsc();
                while (q_push(i) != 1) {
                }
                while (atomic_load_explicit(&g->ack, memory_order_acquire) < (uint64_t)i)
                    cpu_relax();
                g->samples[i - 1] = now_tsc() - t0;
            }
            g->stop = 1;
        } else {
            while (!g->stop) {
                uint64_t x;
                int r = q_pop(&x);
                if (r == 1)
                    atomic_store_explicit(&g->ack, x, memory_order_release);
                else if (r == 0)
                    break;
            }
        }
        return NULL;
    }

    while (!g->stop) {
        if (ta->is_producer) {
            int r = q_push(v);
            if (r == 1) {
                local++;
                v++;
            } else if (r == 0)
                break;
        } else {
            uint64_t x;
            int r = q_pop(&x);
            if (r == 1)
                local++;
            else if (r == 0)
                break;
        }
    }
    __atomic_fetch_add(&g->ops, local, __ATOMIC_RELAXED);
    return NULL;
}

static int cmp_u64(const void *a, const void *b)
{
    uint64_t x = *(const uint64_t *)a, y = *(const uint64_t *)b;
    return x < y ? -1 : x > y;
}

static void init_ctx(ctx_t *c)
{
    memset(c, 0, sizeof(*c));
    pthread_mutex_init(&c->mtx, NULL);
    for (int i = 0; i < QCAP; i++)
        atomic_store(&c->mpring[i].seq, (uint64_t)i);
    c->samples = calloc(MAX_SAMPLES, sizeof(uint64_t));
}

int main(int argc, char **argv)
{
    ctx_t c;
    init_ctx(&c);
    g = &c;
    c.type = Q_SPSC;
    c.producers = 1;
    c.consumers = 1;
    c.seconds = 2;
    c.reps = 5;
    c.latency = 0;
    c.prod_base = 2;
    c.cons_base = 20;

    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--queue") && i + 1 < argc) {
            const char *q = argv[++i];
            c.type = !strcmp(q, "mutex") ? Q_MUTEX : !strcmp(q, "mpmc") ? Q_MPMC : Q_SPSC;
        } else if (!strcmp(argv[i], "--producers") && i + 1 < argc)
            c.producers = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--consumers") && i + 1 < argc)
            c.consumers = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--seconds") && i + 1 < argc)
            c.seconds = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--reps") && i + 1 < argc)
            c.reps = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--latency") && i + 1 < argc)
            c.latency = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--prod-base") && i + 1 < argc)
            c.prod_base = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--cons-base") && i + 1 < argc)
            c.cons_base = atoi(argv[++i]);
    }
    if (c.producers > MAX_THREADS || c.consumers > MAX_THREADS)
        return 1;

    const char *qname = c.type == Q_MUTEX ? "mutex" : c.type == Q_SPSC ? "spsc" : "mpmc";

    for (int rep = 0; rep < c.reps; rep++) {
        c.stop = 0;
        atomic_store(&c.ops, 0);
        atomic_store(&c.ack, 0);
        c.mhead = c.mtail = 0;
        atomic_store(&c.shead, 0);
        atomic_store(&c.stail, 0);
        atomic_store(&c.mhead64, 0);
        atomic_store(&c.mtail64, 0);
        for (int i = 0; i < QCAP; i++)
            atomic_store(&c.mpring[i].seq, (uint64_t)i);
        c.nsamples = c.latency ? 200000 : 0;

        pthread_t th[MAX_THREADS * 2];
        thread_arg_t ta[MAX_THREADS * 2];
        int n = 0;
        for (int k = 0; k < c.producers; k++) {
            ta[n].idx = k;
            ta[n].is_producer = 1;
            pthread_create(&th[n], NULL, worker_main, &ta[n]);
            n++;
        }
        for (int k = 0; k < c.consumers; k++) {
            ta[n].idx = k;
            ta[n].is_producer = 0;
            pthread_create(&th[n], NULL, worker_main, &ta[n]);
            n++;
        }

        if (c.latency) {
            for (int k = 0; k < n; k++)
                pthread_join(th[k], NULL);
        } else {
            struct timespec dur = {c.seconds, 0};
            nanosleep(&dur, NULL);
            c.stop = 1;
            for (int k = 0; k < n; k++)
                pthread_join(th[k], NULL);
        }

        uint64_t ops = atomic_load(&c.ops);
        double mops = (double)ops / (double)c.seconds / 1e6;
        uint64_t p50 = 0, p99 = 0;
        if (c.latency) {
            qsort(c.samples, c.nsamples, sizeof(uint64_t), cmp_u64);
            p50 = c.samples[c.nsamples / 2];
            p99 = c.samples[(long)(c.nsamples * 0.99)];
            mops = 0;
        }
        printf("%s,%d,%d,%d,%llu,%.2f,%llu,%llu,%.3f,%d,%d\n", qname, c.producers, c.consumers,
               rep, (unsigned long long)ops, mops, (unsigned long long)p50,
               (unsigned long long)p99, g_ghz, c.prod_base, c.cons_base);
        fflush(stdout);
        usleep(200 * 1000);
    }
    return 0;
}
