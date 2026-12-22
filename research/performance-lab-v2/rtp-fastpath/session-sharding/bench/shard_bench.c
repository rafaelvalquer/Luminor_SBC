/*
 * shard_bench.c - Sharding deterministico de sessoes (EXP-RTP-006)
 *
 * Gera N chamadas sinteticas, cada uma com duas pernas (5-tuples distintos)
 * e avalia:
 *   - strategy "naive": shard por hash da 5-tuple de cada pacote (pode separar
 *     as duas pernas da mesma chamada -> migracao/quebra de estado)
 *   - strategy "identity": shard por identidade de sessao (Call-ID)
 *     (as duas pernas sempre no mesmo worker)
 * Para cada estrategia/hash/numero de workers mede a fracao de chamadas com
 * pernas em workers diferentes e o balanceamento (max/media e chi-quadrado).
 *
 * Saida CSV: hash,workers,strategy,mismatch_pct,max_over_mean,chi2
 */
#define _GNU_SOURCE
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define CALLS 1000000
#define MAXW 64

static inline uint64_t splitmix64(uint64_t x)
{
    x += 0x9E3779B97F4A7C15ull;
    x = (x ^ (x >> 30)) * 0xBF58476D1CE4E5B9ull;
    x = (x ^ (x >> 27)) * 0x94D049BB133111EBull;
    return x ^ (x >> 31);
}

static inline uint64_t fnv1a64(uint64_t x)
{
    uint64_t h = 0xcbf29ce484222325ull;
    for (int i = 0; i < 8; i++) {
        h ^= (x >> (i * 8)) & 0xff;
        h *= 0x100000001b3ull;
    }
    return h;
}

typedef uint64_t (*hash_fn)(uint64_t);

static void run(const char *hname, hash_fn h, int workers)
{
    static uint64_t key_a[CALLS], key_b[CALLS];
    uint64_t seed = 0x1234567890ABCDEFull;
    for (long i = 0; i < CALLS; i++) {
        seed = splitmix64(seed);
        key_a[i] = seed;              /* 5-tuple da perna A */
        key_b[i] = splitmix64(seed);   /* 5-tuple da perna B (mesma chamada) */
    }

    /* estrategia naive: shard por 5-tuple de cada pacote */
    long mismatch = 0;
    static uint64_t bucket[MAXW];
    memset(bucket, 0, sizeof(bucket));
    for (long i = 0; i < CALLS; i++) {
        unsigned sa = (unsigned)(h(key_a[i]) % (uint64_t)workers);
        unsigned sb = (unsigned)(h(key_b[i]) % (uint64_t)workers);
        if (sa != sb)
            mismatch++;
        bucket[sa]++;
    }
    double exp = (double)CALLS / workers;
    double chi2 = 0, maxb = 0;
    for (int w = 0; w < workers; w++) {
        double d = (double)bucket[w] - exp;
        chi2 += d * d / exp;
        if ((double)bucket[w] > maxb)
            maxb = (double)bucket[w];
    }
    printf("%s,%d,naive,%.3f,%.4f,%.1f\n", hname, workers,
           100.0 * (double)mismatch / CALLS, maxb / exp, chi2);

    /* estrategia identity: shard pela identidade de sessao (Call-ID = key_a) */
    mismatch = 0;
    memset(bucket, 0, sizeof(bucket));
    for (long i = 0; i < CALLS; i++) {
        unsigned s = (unsigned)(h(key_a[i]) % (uint64_t)workers);
        bucket[s] += 2; /* as duas pernas no mesmo worker */
    }
    chi2 = 0;
    maxb = 0;
    exp = 2.0 * CALLS / workers;
    for (int w = 0; w < workers; w++) {
        double d = (double)bucket[w] - exp;
        chi2 += d * d / exp;
        if ((double)bucket[w] > maxb)
            maxb = (double)bucket[w];
    }
    printf("%s,%d,identity,%.3f,%.4f,%.1f\n", hname, workers, 0.0, maxb / exp, chi2);
}

int main(void)
{
    printf("hash,workers,strategy,mismatch_pct,max_over_mean,chi2\n");
    int ws[] = {2, 4, 8, 16};
    for (int i = 0; i < 4; i++) {
        run("splitmix64", splitmix64, ws[i]);
        run("fnv1a64", fnv1a64, ws[i]);
    }
    return 0;
}
