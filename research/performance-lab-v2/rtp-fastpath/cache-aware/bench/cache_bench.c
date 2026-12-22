/*
 * cache_bench.c - Microbenchmark de layouts de sessao RTP (EXP-RTP-005)
 *
 * Simula o processamento de M pacotes RTP sobre uma tabela de N sessoes
 * (mapeamento direto por hash), comparando tres layouts:
 *   - aos:     struct unica de 64 bytes (hot+cold juntos)
 *   - hotcold: vetor hot de 32 bytes + vetor cold de 32 bytes
 *   - soa:     vetores separados por campo (Structure of Arrays)
 *
 * O trabalho por pacote e identico nos tres casos:
 *   lookup/criacao, seq++, ts += 160 e, a cada 64 pacotes, estatisticas.
 *
 * Working sets: N = 4096 (cabe em L2), 65536 (L2/L3), 1048576 (L3/RAM).
 * Perfil de trafego: 80% dos pacotes vindos de um conjunto quente de 1024
 * sessoes, 20% uniformes.
 *
 * Saida CSV: layout,sessions,rep,packets,elapsed_ns,ns_per_pkt
 */
#define _GNU_SOURCE
#include <sched.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define HOT_SESSIONS 1024
#define STATS_EVERY 64
#define PKT_BYTES 172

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

static inline uint64_t splitmix64(uint64_t x)
{
    x += 0x9E3779B97F4A7C15ull;
    x = (x ^ (x >> 30)) * 0xBF58476D1CE4E5B9ull;
    x = (x ^ (x >> 27)) * 0x94D049BB133111EBull;
    return x ^ (x >> 31);
}

/* ---------------- layouts ---------------- */

typedef struct {
    uint64_t key;
    uint32_t ssrc, seq, ts;
    uint32_t pkts, bytes;
    uint32_t jitter, last_ts;
    uint32_t loss, codec;
    uint32_t pad[4];
} aos_t; /* 64 bytes */

typedef struct {
    uint64_t key;
    uint32_t ssrc, seq, ts;
    uint32_t pad;
} hot_t; /* 32 bytes */

typedef struct {
    uint32_t pkts, bytes;
    uint32_t jitter, last_ts;
    uint32_t loss, codec;
    uint32_t pad[2];
} cold_t; /* 32 bytes */

typedef struct {
    uint64_t *key;
    uint32_t *ssrc, *seq, *ts;
    uint32_t *pkts, *bytes;
    uint32_t *jitter, *last_ts;
    uint32_t *loss, *codec;
} soa_t;

/* ---------------- workload ---------------- */

static uint64_t process_aos(aos_t *t, uint32_t mask, const uint64_t *keys, long m)
{
    uint64_t acc = 0;
    for (long i = 0; i < m; i++) {
        uint64_t k = keys[i];
        uint32_t slot = (uint32_t)(splitmix64(k) & mask);
        aos_t *s = &t[slot];
        if (s->key != k) {
            s->key = k;
            s->ssrc = (uint32_t)k;
            s->seq = 0;
            s->ts = 0;
        }
        s->seq++;
        s->ts += 160;
        if ((s->seq & (STATS_EVERY - 1)) == 0) {
            s->pkts++;
            s->bytes += PKT_BYTES;
            s->jitter += s->ts - s->last_ts;
            s->last_ts = s->ts;
        }
        acc += s->ts;
    }
    return acc;
}

static uint64_t process_hotcold(hot_t *h, cold_t *c, uint32_t mask,
                                const uint64_t *keys, long m)
{
    uint64_t acc = 0;
    for (long i = 0; i < m; i++) {
        uint64_t k = keys[i];
        uint32_t slot = (uint32_t)(splitmix64(k) & mask);
        hot_t *s = &h[slot];
        if (s->key != k) {
            s->key = k;
            s->ssrc = (uint32_t)k;
            s->seq = 0;
            s->ts = 0;
        }
        s->seq++;
        s->ts += 160;
        if ((s->seq & (STATS_EVERY - 1)) == 0) {
            cold_t *q = &c[slot];
            q->pkts++;
            q->bytes += PKT_BYTES;
            q->jitter += s->ts - q->last_ts;
            q->last_ts = s->ts;
        }
        acc += s->ts;
    }
    return acc;
}

static uint64_t process_soa(soa_t *t, uint32_t mask, const uint64_t *keys, long m)
{
    uint64_t acc = 0;
    for (long i = 0; i < m; i++) {
        uint64_t k = keys[i];
        uint32_t slot = (uint32_t)(splitmix64(k) & mask);
        if (t->key[slot] != k) {
            t->key[slot] = k;
            t->ssrc[slot] = (uint32_t)k;
            t->seq[slot] = 0;
            t->ts[slot] = 0;
        }
        t->seq[slot]++;
        t->ts[slot] += 160;
        if ((t->seq[slot] & (STATS_EVERY - 1)) == 0) {
            t->pkts[slot]++;
            t->bytes[slot] += PKT_BYTES;
            t->jitter[slot] += t->ts[slot] - t->last_ts[slot];
            t->last_ts[slot] = t->ts[slot];
        }
        acc += t->ts[slot];
    }
    return acc;
}

/* ---------------- geracao de trafego ---------------- */

static uint64_t *make_keys(long m, uint64_t seed)
{
    uint64_t *keys = malloc((size_t)m * sizeof(uint64_t));
    uint64_t x = seed;
    for (long i = 0; i < m; i++) {
        x = splitmix64(x);
        uint64_t k;
        if ((x & 7) != 0) { /* 7/8 = trafego quente */
            k = splitmix64(x) % HOT_SESSIONS;
        } else {
            k = splitmix64(x + 1);
        }
        keys[i] = k;
    }
    return keys;
}

int main(int argc, char **argv)
{
    long packets = 20000000;
    int reps = 5;
    long sizes[3] = {4096, 65536, 1048576};

    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--packets") && i + 1 < argc)
            packets = atol(argv[++i]);
        else if (!strcmp(argv[i], "--reps") && i + 1 < argc)
            reps = atoi(argv[++i]);
    }

    pin_cpu(2);
    uint64_t *keys = make_keys(packets, 0xC0FFEE);

    printf("layout,sessions,rep,packets,elapsed_ns,ns_per_pkt\n");
    fflush(stdout);

    for (int s = 0; s < 3; s++) {
        uint32_t n = (uint32_t)sizes[s];
        uint32_t mask = n - 1;

        for (int rep = 0; rep < reps; rep++) {
            /* aos */
            aos_t *a = calloc(n, sizeof(aos_t));
            uint64_t t0 = now_ns();
            uint64_t acc = process_aos(a, mask, keys, packets);
            uint64_t el = now_ns() - t0;
            printf("aos,%u,%d,%ld,%llu,%.2f\n", n, rep, packets,
                   (unsigned long long)el, (double)el / (double)packets);
            free(a);

            /* hotcold */
            hot_t *h = calloc(n, sizeof(hot_t));
            cold_t *c = calloc(n, sizeof(cold_t));
            t0 = now_ns();
            acc += process_hotcold(h, c, mask, keys, packets);
            el = now_ns() - t0;
            printf("hotcold,%u,%d,%ld,%llu,%.2f\n", n, rep, packets,
                   (unsigned long long)el, (double)el / (double)packets);
            free(h);
            free(c);

            /* soa */
            soa_t t;
            t.key = calloc(n, sizeof(uint64_t));
            t.ssrc = calloc(n, 4); t.seq = calloc(n, 4); t.ts = calloc(n, 4);
            t.pkts = calloc(n, 4); t.bytes = calloc(n, 4);
            t.jitter = calloc(n, 4); t.last_ts = calloc(n, 4);
            t.loss = calloc(n, 4); t.codec = calloc(n, 4);
            t0 = now_ns();
            acc += process_soa(&t, mask, keys, packets);
            el = now_ns() - t0;
            printf("soa,%u,%d,%ld,%llu,%.2f\n", n, rep, packets,
                   (unsigned long long)el, (double)el / (double)packets);
            free(t.key); free(t.ssrc); free(t.seq); free(t.ts);
            free(t.pkts); free(t.bytes); free(t.jitter); free(t.last_ts);
            free(t.loss); free(t.codec);

            if (acc == 0xDEADBEEF)
                fprintf(stderr, "unreachable %llu\n", (unsigned long long)acc);
            fflush(stdout);
        }
    }
    free(keys);
    return 0;
}
