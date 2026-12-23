/*
 * multisocket_bench.c - Luminor MultiSocket RTP Benchmark (EXP-RTP-016)
 *
 * Simula o SBC com muitas sessoes RTP independentes: N sockets UDP, cada um
 * com baixa frequencia de pacotes (ex.: 50 pps, G.711 20 ms), distribuidores
 * entre W workers com epoll proprio.
 *
 * Estrategias por socket pronto:
 *   0 epoll1    : 1 recv por evento
 *   1 epollmmsg : recvmmsg(lote) por evento
 *
 * Mede: pps processado, despertares de epoll, eventos por despertar e
 * pacotes por evento - o custo de despacho que domina em milhares de sockets.
 *
 * Saida CSV: strategy,workers,sockets,pps_target,seconds,processed,pps,
 *            events,wakeups,ev_per_wake,pkt_per_event
 */
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <netinet/in.h>
#include <pthread.h>
#include <sched.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/epoll.h>
#include <sys/socket.h>
#include <sys/types.h>
#include <time.h>
#include <unistd.h>

#define NS_MAX 20000
#define MAX_WORKERS 4
#define MAX_SENDERS 2
#define PKT_SIZE 172
#define EPOLL_BATCH 64
#define MMSG_BATCH 16
#define SESS_CAP 65536

typedef struct {
    uint64_t key;
    uint32_t seq, ts;
    uint32_t pad;
} hot_t;

typedef struct {
    int n_sock, workers, seconds, pps_per_sock, strategy, senders;
    volatile int stop;
    int fds[NS_MAX];
    struct sockaddr_in addrs[NS_MAX];
    hot_t hot[SESS_CAP];
    _Atomic uint64_t processed, events, wakeups, sent;
} ctx_t;

static ctx_t *g;

static uint64_t now_ns(void)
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

static inline void session_process(int fd)
{
    hot_t *h = &g->hot[(uint32_t)fd & (SESS_CAP - 1)];
    if (h->key != (uint64_t)fd) {
        h->key = (uint64_t)fd;
        h->seq = 0;
        h->ts = 0;
    }
    h->seq++;
    h->ts += 160;
}

typedef struct {
    int idx;
} targ_t;

static void *sender_main(void *arg)
{
    targ_t *a = (targ_t *)arg;
    pin_cpu(20 + 2 * a->idx);

    int snd = socket(AF_INET, SOCK_DGRAM, 0);
    char pkt[PKT_SIZE];
    memset(pkt, 0xA5, sizeof(pkt));

    int per = g->n_sock / g->senders;
    int base = a->idx * per;
    int end = (a->idx == g->senders - 1) ? g->n_sock : base + per;

    /* 20 ms por tick: envia pps*0,02 pacotes por socket */
    int pkts_per_tick = g->pps_per_sock / 50;
    if (pkts_per_tick < 1)
        pkts_per_tick = 1;

    uint64_t next = now_ns();
    while (!g->stop) {
        for (int i = base; i < end; i++) {
            for (int k = 0; k < pkts_per_tick; k++) {
                ssize_t n = sendto(snd, pkt, sizeof(pkt), 0,
                                   (struct sockaddr *)&g->addrs[i], sizeof(g->addrs[i]));
                if (n > 0)
                    atomic_fetch_add_explicit(&g->sent, 1, memory_order_relaxed);
            }
        }
        next += 20ull * 1000 * 1000;
        uint64_t now = now_ns();
        if (next > now) {
            struct timespec ts = {(time_t)((next - now) / 1000000000ull),
                                  (long)((next - now) % 1000000000ull)};
            nanosleep(&ts, NULL);
        } else {
            next = now;
        }
    }
    close(snd);
    return NULL;
}

static void *worker_main(void *arg)
{
    targ_t *a = (targ_t *)arg;
    pin_cpu(2 + 2 * a->idx);

    int ep = epoll_create1(0);
    int per = g->n_sock / g->workers;
    int base = a->idx * per;
    int end = (a->idx == g->workers - 1) ? g->n_sock : base + per;

    for (int i = base; i < end; i++) {
        struct epoll_event ev;
        ev.events = EPOLLIN;
        ev.data.fd = g->fds[i];
        epoll_ctl(ep, EPOLL_CTL_ADD, g->fds[i], &ev);
    }

    struct epoll_event evs[EPOLL_BATCH];
    struct mmsghdr msgs[MMSG_BATCH];
    struct iovec iov[MMSG_BATCH];
    char bufs[MMSG_BATCH][2048];
    memset(msgs, 0, sizeof(msgs));
    for (int i = 0; i < MMSG_BATCH; i++) {
        iov[i].iov_base = bufs[i];
        iov[i].iov_len = sizeof(bufs[i]);
        msgs[i].msg_hdr.msg_iov = &iov[i];
        msgs[i].msg_hdr.msg_iovlen = 1;
    }

    uint64_t done = 0, ev_count = 0, wk_count = 0;
    while (!g->stop) {
        int n = epoll_wait(ep, evs, EPOLL_BATCH, 100);
        if (n <= 0)
            continue;
        wk_count++;
        ev_count += (uint64_t)n;
        for (int i = 0; i < n; i++) {
            int fd = evs[i].data.fd;
            if (g->strategy == 0) {
                char b[2048];
                ssize_t r = recv(fd, b, sizeof(b), 0);
                if (r > 0) {
                    session_process(fd);
                    done++;
                }
            } else {
                for (int k = 0; k < MMSG_BATCH; k++) {
                    msgs[k].msg_hdr.msg_iov[0].iov_len = sizeof(bufs[k]);
                    msgs[k].msg_len = 0;
                }
                /* MSG_WAITFORONE: nao esperar o lote encher (socket bloqueante) */
                int r = recvmmsg(fd, msgs, MMSG_BATCH, MSG_WAITFORONE, NULL);
                for (int k = 0; k < r; k++)
                    session_process(fd);
                if (r > 0)
                    done += (uint64_t)r;
            }
        }
    }
    atomic_fetch_add_explicit(&g->processed, done, memory_order_relaxed);
    atomic_fetch_add_explicit(&g->events, ev_count, memory_order_relaxed);
    atomic_fetch_add_explicit(&g->wakeups, wk_count, memory_order_relaxed);
    close(ep);
    return NULL;
}

static void one(int n_sock, int workers, int strategy, int pps, int seconds)
{
    memset(g->hot, 0, sizeof(g->hot));
    atomic_store(&g->processed, 0);
    atomic_store(&g->events, 0);
    atomic_store(&g->wakeups, 0);
    atomic_store(&g->sent, 0);
    g->n_sock = n_sock;
    g->workers = workers;
    g->strategy = strategy;
    g->pps_per_sock = pps;
    g->seconds = seconds;
    g->stop = 0;

    /* cria sockets e enderecos */
    for (int i = 0; i < n_sock; i++) {
        int fd = socket(AF_INET, SOCK_DGRAM, 0);
        int buf = 128 * 1024;
        setsockopt(fd, SOL_SOCKET, SO_RCVBUF, &buf, sizeof(buf));
        struct sockaddr_in a;
        memset(&a, 0, sizeof(a));
        a.sin_family = AF_INET;
        a.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
        a.sin_port = 0;
        bind(fd, (struct sockaddr *)&a, sizeof(a));
        socklen_t len = sizeof(a);
        getsockname(fd, (struct sockaddr *)&a, &len);
        g->fds[i] = fd;
        g->addrs[i] = a;
    }

    pthread_t th_w[MAX_WORKERS], th_s[MAX_SENDERS];
    targ_t aw[MAX_WORKERS], as[MAX_SENDERS];
    for (int w = 0; w < workers; w++) {
        aw[w].idx = w;
        pthread_create(&th_w[w], NULL, worker_main, &aw[w]);
    }
    for (int s = 0; s < g->senders; s++) {
        as[s].idx = s;
        pthread_create(&th_s[s], NULL, sender_main, &as[s]);
    }

    uint64_t t0 = now_ns();
    struct timespec dur = {seconds, 0};
    nanosleep(&dur, NULL);
    uint64_t el = now_ns() - t0;
    g->stop = 1;

    for (int s = 0; s < g->senders; s++)
        pthread_join(th_s[s], NULL);
    for (int w = 0; w < workers; w++)
        pthread_join(th_w[w], NULL);
    for (int i = 0; i < n_sock; i++)
        close(g->fds[i]);

    uint64_t proc = atomic_load(&g->processed);
    uint64_t ev = atomic_load(&g->events);
    uint64_t wk = atomic_load(&g->wakeups);
    const char *sname = strategy == 0 ? "epoll1" : "epollmmsg";
    printf("%s,%d,%d,%d,%d,%llu,%.0f,%llu,%llu,%.2f,%.2f\n", sname, workers, n_sock, pps,
           seconds, (unsigned long long)proc, (double)proc / ((double)el / 1e9),
           (unsigned long long)ev, (unsigned long long)wk,
           wk ? (double)ev / (double)wk : 0.0,
           ev ? (double)proc / (double)ev : 0.0);
    fflush(stdout);
}

int main(int argc, char **argv)
{
    static ctx_t c;
    memset(&c, 0, sizeof(c));
    c.senders = 2;
    g = &c;

    int seconds = 5;
    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--seconds") && i + 1 < argc)
            seconds = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--senders") && i + 1 < argc)
            c.senders = atoi(argv[++i]);
    }
    if (c.senders < 1)
        c.senders = 1;
    if (c.senders > MAX_SENDERS)
        c.senders = MAX_SENDERS;

    printf("strategy,workers,sockets,pps_target,seconds,processed,pps,events,wakeups,ev_per_wake,pkt_per_event\n");

    int sizes[] = {100, 500, 1000, 2000, 5000, 10000};
    for (int i = 0; i < 6; i++) {
        for (int s = 0; s < 2; s++)
            one(sizes[i], 4, s, 50, seconds);
    }
    /* regime saturado: 1.000 sockets a 500 pps */
    for (int s = 0; s < 2; s++)
        one(1000, 4, s, 500, seconds);
    return 0;
}
