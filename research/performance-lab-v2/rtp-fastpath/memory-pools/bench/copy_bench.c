/*
 * copy_bench.c - Custo das copias de memoria por pacote RTP (EXP-RTP-003)
 *
 * Emula o caminho de um pacote (172 B) atraves de 0..3 copias de buffer,
 * cada uma seguida de processamento (leitura de cabecalho e escrita de campo).
 * Buffers em aneis pequenos para permanecerem em cache.
 *
 * Saida CSV: copies,rep,packets,elapsed_ns,ns_per_pkt
 */
#define _GNU_SOURCE
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define PKT 172
#define RING 256

static inline uint64_t now_ns(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ull + (uint64_t)ts.tv_nsec;
}

int main(int argc, char **argv)
{
    long packets = 50000000;
    int reps = 5;
    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--packets") && i + 1 < argc)
            packets = atol(argv[++i]);
        else if (!strcmp(argv[i], "--reps") && i + 1 < argc)
            reps = atoi(argv[++i]);
    }

    uint8_t *src = aligned_alloc(64, PKT);
    memset(src, 0x5A, PKT);
    uint8_t *ring[4];
    for (int r = 0; r < 4; r++)
        ring[r] = aligned_alloc(64, (size_t)RING * 64);

    printf("copies,rep,packets,elapsed_ns,ns_per_pkt\n");
    for (int copies = 0; copies <= 3; copies++) {
        for (int rep = 0; rep < reps; rep++) {
            uint64_t acc = 0;
            uint64_t t0 = now_ns();
            for (long i = 0; i < packets; i++) {
                uint8_t *p = src;
                for (int k = 0; k < copies; k++) {
                    uint8_t *dst = ring[k] + (size_t)(i & (RING - 1)) * 64;
                    memcpy(dst, p, PKT);
                    p = dst;
                }
                acc += p[0] + p[PKT - 1];
                p[40] = (uint8_t)i;
            }
            uint64_t el = now_ns() - t0;
            printf("%d,%d,%ld,%llu,%.3f\n", copies, rep, packets,
                   (unsigned long long)el, (double)el / (double)packets);
            if (acc == 0xDEADBEEF)
                fprintf(stderr, "unreachable\n");
            fflush(stdout);
        }
    }
    return 0;
}
