/*
 * pool_bench.c - Custo de alocacao de buffers RTP (EXP-RTP-004)
 *
 * Compara, para blocos de 172 B:
 *   - malloc:    malloc/free por operacao
 *   - pool_pt:   pool por thread (free list LIFO, sem sincronizacao)
 *   - pool_mtx:  pool compartilhado com pthread_mutex
 *   - pool_atomic: pool compartilhado com contador atomico
 *
 * Cada thread executa um laco alloc -> toque -> free por N operacoes.
 *
 * Saida CSV: mode,threads,rep,ops,elapsed_ns,ns_per_op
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

#define BLOCK 172
#define SLOTS 8192
#define MAXT 4

typedef struct {
    uint32_t *free_list;
    atomic_uint n_free;
    pthread_mutex_t mtx;
    uint8_t *mem;
} __attribute__((aligned(64))) pool_t;

static pool_t g_pool;
static pool_t g_tpool[MAXT];
static int g_mode; /* 0 malloc, 1 pool_pt, 2 pool_mtx, 3 pool_atomic */
static long g_ops;
static __thread volatile uint8_t g_sink;

static inline uint64_t now_ns(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ull + (uint64_t)ts.tv_nsec;
}

static void pool_init(pool_t *p)
{
    p->mem = malloc((size_t)SLOTS * BLOCK);
    p->free_list = malloc(SLOTS * sizeof(uint32_t));
    for (int i = 0; i < SLOTS; i++)
        p->free_list[i] = (uint32_t)i;
    atomic_store(&p->n_free, SLOTS);
    pthread_mutex_init(&p->mtx, NULL);
}

static inline uint32_t pool_alloc_pt(pool_t *p)
{
    return p->free_list[--p->n_free];
}

static inline void pool_free_pt(pool_t *p, uint32_t idx)
{
    p->free_list[p->n_free++] = idx;
}

static inline uint32_t pool_alloc_mtx(pool_t *p)
{
    pthread_mutex_lock(&p->mtx);
    uint32_t idx = p->free_list[--p->n_free];
    pthread_mutex_unlock(&p->mtx);
    return idx;
}

static inline void pool_free_mtx(pool_t *p, uint32_t idx)
{
    pthread_mutex_lock(&p->mtx);
    p->free_list[p->n_free++] = idx;
    pthread_mutex_unlock(&p->mtx);
}

static inline uint32_t pool_alloc_atomic(pool_t *p)
{
    unsigned n = atomic_fetch_sub(&p->n_free, 1) - 1;
    return p->free_list[n];
}

static inline void pool_free_atomic(pool_t *p, uint32_t idx)
{
    unsigned n = atomic_fetch_add(&p->n_free, 1);
    p->free_list[n] = idx;
}

static void *worker(void *arg)
{
    int idx = (int)(intptr_t)arg;
    cpu_set_t set;
    CPU_ZERO(&set);
    CPU_SET(2 + 2 * idx, &set);
    sched_setaffinity(0, sizeof(set), &set);

    long n = g_ops;
    if (g_mode == 0) {
        for (long i = 0; i < n; i++) {
            uint8_t *b = malloc(BLOCK);
            b[0] = (uint8_t)i;
            g_sink = b[0];
            __asm__ __volatile__("" : : "r"(b) : "memory");
            free(b);
        }
    } else if (g_mode == 1) {
        pool_t *p = &g_tpool[idx];
        for (long i = 0; i < n; i++) {
            uint32_t b = pool_alloc_pt(p);
            p->mem[(size_t)b * BLOCK] = (uint8_t)i;
            g_sink = p->mem[(size_t)b * BLOCK];
            pool_free_pt(p, b);
        }
    } else if (g_mode == 2) {
        for (long i = 0; i < n; i++) {
            uint32_t b = pool_alloc_mtx(&g_pool);
            g_pool.mem[(size_t)b * BLOCK] = (uint8_t)i;
            g_sink = g_pool.mem[(size_t)b * BLOCK];
            pool_free_mtx(&g_pool, b);
        }
    } else {
        for (long i = 0; i < n; i++) {
            uint32_t b = pool_alloc_atomic(&g_pool);
            g_pool.mem[(size_t)b * BLOCK] = (uint8_t)i;
            g_sink = g_pool.mem[(size_t)b * BLOCK];
            pool_free_atomic(&g_pool, b);
        }
    }
    return NULL;
}

int main(int argc, char **argv)
{
    g_ops = 5000000;
    int reps = 5;
    long ops = 5000000;
    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--ops") && i + 1 < argc)
            ops = atol(argv[++i]);
        else if (!strcmp(argv[i], "--reps") && i + 1 < argc)
            reps = atoi(argv[++i]);
    }
    g_ops = ops;

    pool_init(&g_pool);
    for (int i = 0; i < MAXT; i++)
        pool_init(&g_tpool[i]);

    const char *names[] = {"malloc", "pool_pt", "pool_mtx", "pool_atomic"};
    printf("mode,threads,rep,ops,elapsed_ns,ns_per_op\n");
    for (int mode = 0; mode < 4; mode++) {
        g_mode = mode;
        for (int nt = 1; nt <= 4; nt *= 4) {
            for (int rep = 0; rep < reps; rep++) {
                pthread_t th[MAXT];
                uint64_t t0 = now_ns();
                for (int t = 0; t < nt; t++)
                    pthread_create(&th[t], NULL, worker, (void *)(intptr_t)t);
                for (int t = 0; t < nt; t++)
                    pthread_join(th[t], NULL);
                uint64_t el = now_ns() - t0;
                printf("%s,%d,%d,%ld,%llu,%.2f\n", names[mode], nt, rep,
                       ops * nt, (unsigned long long)el,
                       (double)el / (double)(ops * nt));
            }
        }
    }
    return 0;
}
