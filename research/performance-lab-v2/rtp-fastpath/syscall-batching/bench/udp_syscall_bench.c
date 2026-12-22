/*
 * udp_syscall_bench.c - Microbenchmark de batching de syscalls UDP (EXP-RTP-002)
 *
 * Mede a taxa de encaminhamento de pacotes UDP em loopback comparando
 * recvmsg/sendmsg (1 pacote por syscall) com recvmmsg/sendmmsg (lote N).
 *
 * Modelo de carga: sender saturante (sendmmsg de 32 pacotes, socket
 * nao-bloqueante) -> socket de ingresso -> forwarder (recvmmsg lote B +
 * sendmmsg n) -> socket de egresso -> sink (dreno). O forwarder mede a
 * janela ativa entre o primeiro recebimento e o ultimo encaminhamento.
 *
 * Saida CSV: batch,rep,forwarded,sent,duration_ns,ns_per_pkt,pps,
 *            tsc_per_pkt,tsc_ghz
 *
 * Uso:
 *   ./udp_syscall_bench --batch 16 --seconds 3 --reps 5 \
 *       --fwd-cpu 0 --snd-cpu 2 --sink-cpu 4
 */
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <pthread.h>
#include <sched.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/types.h>
#include <time.h>
#include <unistd.h>

#if defined(__x86_64__)
#include <x86intrin.h>
#define HAVE_TSC 1
#endif

#define PKT_SIZE 172 /* G.711 20 ms: 160 payload + 12 cabecalho RTP */
#define MAX_BATCH 64
#define BUF_SIZE 2048
#define SND_BATCH 32
#define SOCK_BUF (4 * 1024 * 1024)
#define TS_BUCKET_US 1
#define TS_BUCKETS 1024

static uint64_t ts_hist[TS_BUCKETS];
static uint64_t ts_overflow;

typedef union {
    char buf[CMSG_SPACE(sizeof(struct timespec))];
    struct cmsghdr align;
} cmsg_t;

typedef struct {
    int ingest_fd; /* forwarder le daqui */
    int egress_fd; /* forwarder envia para ca */
    int sink_fd;   /* sink drena daqui */
    int send_fd;   /* sender envia para o ingresso */
    struct sockaddr_in ingest_addr;
    struct sockaddr_in egress_addr;
    int batch;
    int seconds;
    int senders;
    int adaptive;
    int batch_min;
    int batch_max;
    int lat_target_us;
    int rate_pps;
    double batch_mean;
    int batch_final;
    double p50_us, p99_us;
    int fwd_cpu;
    int snd_cpu;
    int sink_cpu;
    volatile int stop;
    /* resultados */
    long forwarded;
    long sent;
    uint64_t duration_ns;
    uint64_t tsc_delta;
} ctx_t;

static ctx_t *g;

static uint64_t now_ns(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ull + (uint64_t)ts.tv_nsec;
}

static uint64_t now_tsc(void)
{
#ifdef HAVE_TSC
    return __rdtsc();
#else
    return now_ns();
#endif
}

static double tsc_ghz(void)
{
    uint64_t ns0 = now_ns(), t0 = now_tsc();
    struct timespec ts = {0, 200 * 1000 * 1000};
    nanosleep(&ts, NULL);
    uint64_t ns1 = now_ns(), t1 = now_tsc();
    return (double)(t1 - t0) / (double)(ns1 - ns0);
}

static void pin_cpu(int cpu)
{
    cpu_set_t set;
    CPU_ZERO(&set);
    CPU_SET(cpu, &set);
    if (sched_setaffinity(0, sizeof(set), &set) != 0) {
        perror("sched_setaffinity");
        pthread_exit(NULL);
    }
}

static void *sender_main(void *arg)
{
    ctx_t *c = g;
    int idx = (int)(intptr_t)arg;
    /* stride 2: irmaos SMT estao em pares consecutivos (0-1, 2-3, ...) */
    pin_cpu(c->snd_cpu + 2 * idx);

    struct mmsghdr msgs[SND_BATCH];
    struct iovec iov[SND_BATCH];
    char payload[SND_BATCH][PKT_SIZE];
    memset(payload, 0xA5, sizeof(payload));
    memset(msgs, 0, sizeof(msgs));

    for (int i = 0; i < SND_BATCH; i++) {
        iov[i].iov_base = payload[i];
        iov[i].iov_len = PKT_SIZE;
        msgs[i].msg_hdr.msg_iov = &iov[i];
        msgs[i].msg_hdr.msg_iovlen = 1;
        msgs[i].msg_hdr.msg_name = &c->ingest_addr;
        msgs[i].msg_hdr.msg_namelen = sizeof(c->ingest_addr);
    }

    long sent = 0;
    uint64_t t_start = now_ns();
    while (!c->stop) {
        int n = sendmmsg(c->send_fd, msgs, SND_BATCH, 0);
        if (n > 0)
            sent += n;
        else if (errno != EAGAIN && errno != EWOULDBLOCK)
            break;
        if (c->rate_pps > 0) {
            /* limita a taxa: dorme o tempo necessario para nao exceder o alvo */
            double alvo_ns = (double)sent * 1e9 / (double)c->rate_pps;
            double decorrido = (double)(now_ns() - t_start);
            if (alvo_ns > decorrido) {
                struct timespec ts;
                double restante = alvo_ns - decorrido;
                ts.tv_sec = (time_t)(restante / 1e9);
                ts.tv_nsec = (long)(restante - (double)ts.tv_sec * 1e9);
                nanosleep(&ts, NULL);
            }
        }
    }
    __atomic_fetch_add(&c->sent, sent, __ATOMIC_RELAXED);
    return NULL;
}

static void *sink_main(void *arg)
{
    ctx_t *c = (ctx_t *)arg;
    pin_cpu(c->sink_cpu);

    char buf[BUF_SIZE];
    struct sockaddr_in from;
    socklen_t fromlen;

    while (!c->stop) {
        fromlen = sizeof(from);
        ssize_t n = recvfrom(c->sink_fd, buf, sizeof(buf), 0,
                             (struct sockaddr *)&from, &fromlen);
        if (n < 0 && errno != EAGAIN && errno != EWOULDBLOCK)
            break;
    }
    return NULL;
}

static void *forwarder_main(void *arg)
{
    ctx_t *c = (ctx_t *)arg;
    pin_cpu(c->fwd_cpu);

    struct mmsghdr msgs[MAX_BATCH];
    struct iovec iov[MAX_BATCH];
    char bufs[MAX_BATCH][BUF_SIZE];
    static cmsg_t cmsgbuf[MAX_BATCH];
    memset(msgs, 0, sizeof(msgs));

    for (int i = 0; i < MAX_BATCH; i++) {
        iov[i].iov_base = bufs[i];
        iov[i].iov_len = BUF_SIZE;
        msgs[i].msg_hdr.msg_iov = &iov[i];
        msgs[i].msg_hdr.msg_iovlen = 1;
    }

    long forwarded = 0;
    uint64_t t0 = 0, t1 = 0, s0 = 0, s1 = 0;
    int batch = c->batch;
    long iters = 0;
    double bsum = 0.0;

    while (!c->stop) {
        int n;
        for (int i = 0; i < batch && i < MAX_BATCH; i++) {
            msgs[i].msg_hdr.msg_control = &cmsgbuf[i];
            msgs[i].msg_hdr.msg_controllen = sizeof(cmsg_t);
        }
        uint64_t w0 = now_ns();
        if (batch == 1) {
            int r = recvmsg(c->ingest_fd, &msgs[0].msg_hdr, 0);
            n = r >= 0 ? 1 : -1;
        } else {
            n = recvmmsg(c->ingest_fd, msgs, batch, 0, NULL);
        }
        uint64_t wait_ns = now_ns() - w0;
        if (n <= 0)
            continue;

        if (forwarded == 0) {
            t0 = now_ns();
            s0 = now_tsc();
        }
        if (batch == 1)
            sendmsg(c->egress_fd, &msgs[0].msg_hdr, 0);
        else
            sendmmsg(c->egress_fd, msgs, n, 0);

        /* atraso por pacote: chegada (kernel) -> envio concluido */
        uint64_t tnow = now_ns();
        for (int j = 0; j < n; j++) {
            struct cmsghdr *cm = CMSG_FIRSTHDR(&msgs[j].msg_hdr);
            if (cm && cm->cmsg_level == SOL_SOCKET && cm->cmsg_type == SCM_TIMESTAMPNS) {
                struct timespec ts;
                memcpy(&ts, CMSG_DATA(cm), sizeof(ts));
                uint64_t arr = (uint64_t)ts.tv_sec * 1000000000ull + (uint64_t)ts.tv_nsec;
                uint64_t d = tnow > arr ? tnow - arr : 0;
                uint64_t b = d / (TS_BUCKET_US * 1000ull);
                if (b < TS_BUCKETS)
                    ts_hist[b]++;
                else
                    ts_overflow++;
            }
        }

        forwarded += n;
        t1 = now_ns();
        s1 = now_tsc();

        if (c->adaptive) {
            /* orcamento de latencia: se a espera excedeu o alvo, reduz;
               backlog sem espera indica folga: aumenta */
            if (wait_ns > (uint64_t)c->lat_target_us * 1000ull) {
                if (batch > c->batch_min)
                    batch -= 2;
            } else if (n == batch && batch < c->batch_max) {
                batch += 2;
            }
            if (batch > c->batch_max)
                batch = c->batch_max;
            if (batch < c->batch_min)
                batch = c->batch_min;
            bsum += batch;
            iters++;
        }
    }

    c->forwarded = forwarded;
    c->duration_ns = t1 > t0 ? t1 - t0 : 0;
    c->tsc_delta = s1 > s0 ? s1 - s0 : 0;
    c->batch_mean = iters > 0 ? bsum / (double)iters : (double)batch;
    c->batch_final = batch;

    uint64_t total = ts_overflow;
    for (int i = 0; i < TS_BUCKETS; i++)
        total += ts_hist[i];
    uint64_t acc = 0;
    int got50 = 0, got99 = 0;
    for (int i = 0; i < TS_BUCKETS && total > 0; i++) {
        acc += ts_hist[i];
        if (!got50 && acc * 100 >= total * 50) {
            c->p50_us = (double)((i + 1) * TS_BUCKET_US);
            got50 = 1;
        }
        if (!got99 && acc * 100 >= total * 99) {
            c->p99_us = (double)((i + 1) * TS_BUCKET_US);
            got99 = 1;
            break;
        }
    }
    return NULL;
}

static int bind_udp(int *fd, struct sockaddr_in *addr)
{
    *fd = socket(AF_INET, SOCK_DGRAM, 0);
    if (*fd < 0)
        return -1;
    int buf = SOCK_BUF;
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

int main(int argc, char **argv)
{
    ctx_t c;
    memset(&c, 0, sizeof(c));
    c.batch = 16;
    c.seconds = 3;
    c.senders = 1;
    c.batch_min = 1;
    c.batch_max = 32;
    c.lat_target_us = 200;
    int reps = 5;
    c.fwd_cpu = 0;
    c.snd_cpu = 2;
    c.sink_cpu = 4;

    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--batch") && i + 1 < argc)
            c.batch = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--seconds") && i + 1 < argc)
            c.seconds = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--reps") && i + 1 < argc)
            reps = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--senders") && i + 1 < argc)
            c.senders = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--adaptive") && i + 1 < argc)
            c.adaptive = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--batch-min") && i + 1 < argc)
            c.batch_min = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--batch-max") && i + 1 < argc)
            c.batch_max = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--lat-target-us") && i + 1 < argc)
            c.lat_target_us = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--rate-pps") && i + 1 < argc)
            c.rate_pps = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--fwd-cpu") && i + 1 < argc)
            c.fwd_cpu = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--snd-cpu") && i + 1 < argc)
            c.snd_cpu = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--sink-cpu") && i + 1 < argc)
            c.sink_cpu = atoi(argv[++i]);
    }
    if (c.batch < 1 || c.batch > MAX_BATCH) {
        fprintf(stderr, "batch deve estar entre 1 e %d\n", MAX_BATCH);
        return 1;
    }

    int ingest_fd, sink_fd;
    struct sockaddr_in ingest_addr, egress_addr;
    if (bind_udp(&ingest_fd, &ingest_addr) || bind_udp(&sink_fd, &egress_addr)) {
        perror("bind");
        return 1;
    }
    int send_fd = socket(AF_INET, SOCK_DGRAM, 0);
    int egress_fd = socket(AF_INET, SOCK_DGRAM, 0);
    if (send_fd < 0 || egress_fd < 0) {
        perror("socket");
        return 1;
    }
    /* sender nao-bloqueante: EAGAIN e esperado sob saturacao */
    int flags = fcntl(send_fd, F_GETFL, 0);
    fcntl(send_fd, F_SETFL, flags | O_NONBLOCK);

    struct timeval tv = {0, 100 * 1000};
    setsockopt(ingest_fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));
    setsockopt(sink_fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));
    int one_ts = 1;
    setsockopt(ingest_fd, SOL_SOCKET, SO_TIMESTAMPNS, &one_ts, sizeof(one_ts));

    c.ingest_fd = ingest_fd;
    c.egress_fd = egress_fd;
    c.sink_fd = sink_fd;
    c.send_fd = send_fd;
    c.ingest_addr = ingest_addr;
    c.egress_addr = egress_addr;
    g = &c;

    if (c.senders < 1)
        c.senders = 1;
    if (c.senders > 8)
        c.senders = 8;

    double ghz = tsc_ghz();

    if (c.adaptive) {
        if (c.batch < c.batch_min)
            c.batch = c.batch_min;
        if (c.batch > c.batch_max)
            c.batch = c.batch_max;
    }

    for (int rep = 0; rep < reps; rep++) {
        c.stop = 0;
        c.forwarded = 0;
        c.sent = 0;
        c.duration_ns = 0;
        c.tsc_delta = 0;
        c.p50_us = 0;
        c.p99_us = 0;
        memset(ts_hist, 0, sizeof(ts_hist));
        ts_overflow = 0;

        pthread_t th_snd[8], th_fwd, th_sink;
        pthread_create(&th_sink, NULL, sink_main, &c);
        pthread_create(&th_fwd, NULL, forwarder_main, &c);
        for (int k = 0; k < c.senders; k++)
            pthread_create(&th_snd[k], NULL, sender_main, (void *)(intptr_t)k);

        struct timespec dur = {c.seconds, 0};
        nanosleep(&dur, NULL);
        c.stop = 1;

        for (int k = 0; k < c.senders; k++)
            pthread_join(th_snd[k], NULL);
        pthread_join(th_fwd, NULL);
        pthread_join(th_sink, NULL);

        double secs = (double)c.duration_ns / 1e9;
        double pps = secs > 0 ? (double)c.forwarded / secs : 0.0;
        double ns_per_pkt = c.forwarded > 0 ? (double)c.duration_ns / (double)c.forwarded : 0.0;
        double tsc_per_pkt = c.forwarded > 0 ? (double)c.tsc_delta / (double)c.forwarded : 0.0;

        printf("%d,%d,%d,%ld,%ld,%llu,%.2f,%.0f,%.2f,%.3f,%s,%.2f,%d,%d,%d,%.0f,%.0f\n", c.senders, c.batch, rep,
               c.forwarded, c.sent, (unsigned long long)c.duration_ns,
               ns_per_pkt, pps, tsc_per_pkt, ghz,
               c.adaptive ? "adaptive" : "fixed", c.batch_mean, c.batch_final,
               c.lat_target_us, c.rate_pps, c.p50_us, c.p99_us);
        fflush(stdout);
        usleep(200 * 1000);
    }

    close(ingest_fd);
    close(sink_fd);
    close(send_fd);
    close(egress_fd);
    return 0;
}
