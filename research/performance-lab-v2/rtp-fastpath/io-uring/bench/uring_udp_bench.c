/*
 * uring_udp_bench.c - Recepcao UDP via io_uring vs recvmmsg (EXP-RTP-009)
 *
 * Mesmo modelo de carga do udp_syscall_bench: senders saturantes em loopback,
 * forwarder (papel do SBC) recebe e encaminha via sendmmsg, sink drena.
 *
 * Modos do forwarder:
 *   --mode mmsg  : recvmmsg(lote B) + sendmmsg(n)
 *   --mode uring : K recebimentos pre-postados (IORING_OP_RECV) em aneis
 *                  SQ/CQ, reaping em lote e re-postagem; envio via sendmmsg.
 *
 * Requer container com seccomp=unconfined (io_uring_setup bloqueado pelo
 * perfil padrao do Docker; ver probe.c).
 *
 * Saida CSV: mode,batch,rep,forwarded,sent,duration_ns,ns_per_pkt,pps
 */
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/io_uring.h>
#include <netinet/in.h>
#include <pthread.h>
#include <sched.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <sys/syscall.h>
#include <sys/types.h>
#include <time.h>
#include <unistd.h>

#define PKT_SIZE 172
#define MAX_BATCH 64
#define BUF_SIZE 2048
#define SND_BATCH 32
#define SOCK_BUF (4 * 1024 * 1024)
#define RING_ENTRIES 256

struct uring {
    int fd;
    unsigned *sq_head, *sq_tail, *sq_mask, *sq_entries, *sq_array;
    struct io_uring_sqe *sqes;
    unsigned *cq_head, *cq_tail, *cq_mask;
    struct io_uring_cqe *cqes;
    void *sq_ptr, *cq_ptr;
    unsigned to_submit;
};

typedef struct {
    int ingest_fd, egress_fd, sink_fd, send_fd;
    struct sockaddr_in ingest_addr;
    int mode_uring;
    int batch; /* mmsg: lote; uring: numero de recvs pre-postados */
    int seconds, senders, fwd_cpu, snd_cpu, sink_cpu;
    volatile int stop;
    long forwarded, sent;
    uint64_t duration_ns;
    struct uring ring;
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

/* ---------------- io_uring minimo ---------------- */

static int uring_setup(struct uring *r, unsigned entries)
{
    struct io_uring_params p;
    memset(&p, 0, sizeof(p));
    r->fd = (int)syscall(__NR_io_uring_setup, entries, &p);
    if (r->fd < 0)
        return -1;

    size_t sq_sz = p.sq_off.array + p.sq_entries * sizeof(unsigned);
    size_t cq_sz = p.cq_off.cqes + p.cq_entries * sizeof(struct io_uring_cqe);

    if (p.features & IORING_FEAT_SINGLE_MMAP) {
        if (cq_sz > sq_sz)
            sq_sz = cq_sz;
        r->sq_ptr = mmap(0, sq_sz, PROT_READ | PROT_WRITE,
                         MAP_SHARED | MAP_POPULATE, r->fd, IORING_OFF_SQ_RING);
        if (r->sq_ptr == MAP_FAILED)
            return -1;
        r->cq_ptr = r->sq_ptr;
    } else {
        r->sq_ptr = mmap(0, sq_sz, PROT_READ | PROT_WRITE,
                         MAP_SHARED | MAP_POPULATE, r->fd, IORING_OFF_SQ_RING);
        r->cq_ptr = mmap(0, cq_sz, PROT_READ | PROT_WRITE,
                         MAP_SHARED | MAP_POPULATE, r->fd, IORING_OFF_CQ_RING);
        if (r->sq_ptr == MAP_FAILED || r->cq_ptr == MAP_FAILED)
            return -1;
    }
    r->sqes = mmap(0, p.sq_entries * sizeof(struct io_uring_sqe),
                   PROT_READ | PROT_WRITE, MAP_SHARED | MAP_POPULATE,
                   r->fd, IORING_OFF_SQES);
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

static struct io_uring_sqe *uring_get_sqe(struct uring *r)
{
    unsigned tail = __atomic_load_n(r->sq_tail, __ATOMIC_RELAXED);
    unsigned head = __atomic_load_n(r->sq_head, __ATOMIC_ACQUIRE);
    if (tail - head >= *r->sq_entries)
        return NULL;
    unsigned idx = tail & *r->sq_mask;
    struct io_uring_sqe *sqe = &r->sqes[idx];
    memset(sqe, 0, sizeof(*sqe));
    r->sq_array[idx] = idx;
    __atomic_store_n(r->sq_tail, tail + 1, __ATOMIC_RELEASE);
    r->to_submit++;
    return sqe;
}

static int uring_enter(struct uring *r, unsigned wait_nr)
{
    int ret = (int)syscall(__NR_io_uring_enter, r->fd, r->to_submit, wait_nr,
                           wait_nr ? IORING_ENTER_GETEVENTS : 0, NULL, 0);
    r->to_submit = 0;
    return ret;
}

static int uring_post_recv(struct uring *r, int fd, void *buf, size_t len, uint64_t tag)
{
    struct io_uring_sqe *sqe = uring_get_sqe(r);
    if (!sqe)
        return -1;
    sqe->opcode = IORING_OP_RECV;
    sqe->fd = fd;
    sqe->addr = (uint64_t)(uintptr_t)buf;
    sqe->len = (uint32_t)len;
    sqe->user_data = tag;
    return 0;
}

/* ---------------- threads ---------------- */

static void *sender_main(void *arg)
{
    int idx = (int)(intptr_t)arg;
    pin_cpu(g->snd_cpu + 2 * idx);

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
        msgs[i].msg_hdr.msg_name = &g->ingest_addr;
        msgs[i].msg_hdr.msg_namelen = sizeof(g->ingest_addr);
    }
    long sent = 0;
    while (!g->stop) {
        int n = sendmmsg(g->send_fd, msgs, SND_BATCH, 0);
        if (n > 0)
            sent += n;
        else if (errno != EAGAIN && errno != EWOULDBLOCK)
            break;
    }
    __atomic_fetch_add(&g->sent, sent, __ATOMIC_RELAXED);
    return NULL;
}

static void *sink_main(void *arg)
{
    (void)arg;
    pin_cpu(g->sink_cpu);
    char buf[BUF_SIZE];
    while (!g->stop) {
        ssize_t n = recv(g->sink_fd, buf, sizeof(buf), 0);
        (void)n;
    }
    return NULL;
}

static void *forwarder_mmsg(void *arg)
{
    (void)arg;
    pin_cpu(g->fwd_cpu);

    struct mmsghdr msgs[MAX_BATCH];
    struct iovec iov[MAX_BATCH];
    char bufs[MAX_BATCH][BUF_SIZE];
    memset(msgs, 0, sizeof(msgs));
    for (int i = 0; i < MAX_BATCH; i++) {
        iov[i].iov_base = bufs[i];
        iov[i].iov_len = BUF_SIZE;
        msgs[i].msg_hdr.msg_iov = &iov[i];
        msgs[i].msg_hdr.msg_iovlen = 1;
    }

    long forwarded = 0;
    uint64_t t0 = 0, t1 = 0;
    while (!g->stop) {
        int n = recvmmsg(g->ingest_fd, msgs, g->batch, 0, NULL);
        if (n <= 0)
            continue;
        if (forwarded == 0)
            t0 = now_ns();
        sendmmsg(g->egress_fd, msgs, n, 0);
        forwarded += n;
        t1 = now_ns();
    }
    g->forwarded = forwarded;
    g->duration_ns = t1 > t0 ? t1 - t0 : 0;
    return NULL;
}

static void *forwarder_uring(void *arg)
{
    (void)arg;
    pin_cpu(g->fwd_cpu);
    struct uring *r = &g->ring;
    /* anel novo por repeticao: evita recv pendentes vazando entre reps */
    if (uring_setup(r, RING_ENTRIES) != 0) {
        perror("io_uring_setup");
        return NULL;
    }
    int k = g->batch;

    char bufs[MAX_BATCH][BUF_SIZE];
    struct mmsghdr out[MAX_BATCH];
    struct iovec oiov[MAX_BATCH];
    memset(out, 0, sizeof(out));

    for (int i = 0; i < k; i++) {
        if (uring_post_recv(r, g->ingest_fd, bufs[i], BUF_SIZE, (uint64_t)i) != 0)
            return NULL;
    }
    uring_enter(r, 0);

    long forwarded = 0;
    uint64_t t0 = 0, t1 = 0;
    while (!g->stop) {
        int ret = uring_enter(r, 1); /* aguarda ao menos 1 conclusao */
        if (ret < 0 && errno != EINTR)
            break;

        int no = 0;
        int reaped[MAX_BATCH];
        unsigned head = __atomic_load_n(r->cq_head, __ATOMIC_RELAXED);
        unsigned tail = __atomic_load_n(r->cq_tail, __ATOMIC_ACQUIRE);
        while (head != tail) {
            struct io_uring_cqe *cqe = &r->cqes[head & *r->cq_mask];
            int idx = (int)cqe->user_data;
            int n = cqe->res;
            head++;
            if (n > 0) {
                if (forwarded == 0)
                    t0 = now_ns();
                oiov[no].iov_base = bufs[idx];
                oiov[no].iov_len = (size_t)n;
                out[no].msg_hdr.msg_iov = &oiov[no];
                out[no].msg_hdr.msg_iovlen = 1;
                reaped[no] = idx;
                no++;
            } else {
                uring_post_recv(r, g->ingest_fd, bufs[idx], BUF_SIZE, (uint64_t)idx);
            }
        }
        __atomic_store_n(r->cq_head, head, __ATOMIC_RELEASE);

        if (no > 0) {
            sendmmsg(g->egress_fd, out, no, 0);
            forwarded += no;
            t1 = now_ns();
            /* so re-posta depois do envio: evita corrida de reuso do buffer */
            for (int i = 0; i < no; i++)
                uring_post_recv(r, g->ingest_fd, bufs[reaped[i]], BUF_SIZE,
                                (uint64_t)reaped[i]);
        }
        uring_enter(r, 0);
    }
    g->forwarded = forwarded;
    g->duration_ns = t1 > t0 ? t1 - t0 : 0;
    close(r->fd); /* cancela recv pendentes */
    return NULL;
}

/* ---------------- main ---------------- */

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
    c.senders = 8;
    c.fwd_cpu = 0;
    c.snd_cpu = 2;
    c.sink_cpu = 20;
    int reps = 5;

    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--mode") && i + 1 < argc)
            c.mode_uring = !strcmp(argv[++i], "uring");
        else if (!strcmp(argv[i], "--batch") && i + 1 < argc)
            c.batch = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--seconds") && i + 1 < argc)
            c.seconds = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--senders") && i + 1 < argc)
            c.senders = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--reps") && i + 1 < argc)
            reps = atoi(argv[++i]);
    }
    if (c.batch < 1 || c.batch > MAX_BATCH)
        return 1;
    g = &c;

    int ingest_fd, sink_fd;
    struct sockaddr_in ingest_addr, egress_addr;
    if (bind_udp(&ingest_fd, &ingest_addr) || bind_udp(&sink_fd, &egress_addr)) {
        perror("bind");
        return 1;
    }
    c.ingest_fd = ingest_fd;
    c.sink_fd = sink_fd;
    c.ingest_addr = ingest_addr;
    c.send_fd = socket(AF_INET, SOCK_DGRAM, 0);
    c.egress_fd = socket(AF_INET, SOCK_DGRAM, 0);
    int flags = fcntl(c.send_fd, F_GETFL, 0);
    fcntl(c.send_fd, F_SETFL, flags | O_NONBLOCK);
    /* timeouts: evitam bloqueio permanente apos o stop */
    struct timeval tv = {0, 100 * 1000};
    setsockopt(ingest_fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));
    setsockopt(sink_fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));
    /* egresso conectado ao sink */
    connect(c.egress_fd, (struct sockaddr *)&egress_addr, sizeof(egress_addr));

    for (int rep = 0; rep < reps; rep++) {
        c.stop = 0;
        c.forwarded = 0;
        c.sent = 0;
        c.duration_ns = 0;

        pthread_t th_snd[8], th_fwd, th_sink;
        pthread_create(&th_sink, NULL, sink_main, &c);
        pthread_create(&th_fwd, NULL, c.mode_uring ? forwarder_uring : forwarder_mmsg, &c);
        for (int k = 0; k < c.senders; k++)
            pthread_create(&th_snd[k], NULL, sender_main, (void *)(intptr_t)k);

        struct timespec dur = {c.seconds, 0};
        nanosleep(&dur, NULL);
        c.stop = 1;
        /* acorda o forwarder bloqueado em io_uring_enter(GETEVENTS) */
        if (c.mode_uring) {
            sendto(c.send_fd, "wakeup", 6, 0, (struct sockaddr *)&c.ingest_addr,
                   sizeof(c.ingest_addr));
        }
        for (int k = 0; k < c.senders; k++)
            pthread_join(th_snd[k], NULL);
        pthread_join(th_fwd, NULL);
        pthread_join(th_sink, NULL);

        double secs = (double)c.duration_ns / 1e9;
        double pps = secs > 0 ? (double)c.forwarded / secs : 0.0;
        double ns_per_pkt = c.forwarded > 0 ? (double)c.duration_ns / (double)c.forwarded : 0.0;
        printf("%s,%d,%d,%ld,%ld,%llu,%.2f,%.0f\n",
               c.mode_uring ? "uring" : "mmsg", c.batch, rep, c.forwarded, c.sent,
               (unsigned long long)c.duration_ns, ns_per_pkt, pps);
        fflush(stdout);
        usleep(200 * 1000);
    }
    return 0;
}
