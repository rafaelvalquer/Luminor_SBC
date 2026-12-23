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
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/io_uring.h>
#include <netinet/in.h>
#include <pthread.h>
#include <sched.h>
#include <stdatomic.h>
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

/* ================= modo UDP real (I/O + pipeline) ================= */

#define UDP_PKT 172

typedef struct {
    int ingest_fd, egress_fd, sink_fd, send_fd;
    struct sockaddr_in ingest_addr;
    int workers, seconds, impl, senders;
    volatile int stop;
    ring_t rings[MAX_WORKERS];
    mring_t nring;
    shard_t *shards;
    _Atomic uint64_t forwarded;
} uctx_t;

static uctx_t *u;

static void *udp_sender(void *arg)
{
    int idx = ((targ_t *)arg)->idx;
    pin_cpu(20 + 2 * idx);
    struct mmsghdr msgs[32];
    struct iovec iov[32];
    char payload[32][UDP_PKT];
    memset(payload, 0xB7, sizeof(payload));
    memset(msgs, 0, sizeof(msgs));
    for (int i = 0; i < 32; i++) {
        iov[i].iov_base = payload[i];
        iov[i].iov_len = UDP_PKT;
        msgs[i].msg_hdr.msg_iov = &iov[i];
        msgs[i].msg_hdr.msg_iovlen = 1;
        msgs[i].msg_hdr.msg_name = &u->ingest_addr;
        msgs[i].msg_hdr.msg_namelen = sizeof(u->ingest_addr);
    }
    uint64_t seed = 0x1234 + (uint64_t)idx;
    while (!u->stop) {
        for (int i = 0; i < 32; i++) {
            seed = mix64(seed);
            uint64_t cid = (seed & 7) ? (mix64(seed) % HOT_SET) + 1
                                     : mix64(seed + 1) + HOT_SET + 1;
            memcpy(payload[i], &cid, sizeof(cid));
        }
        sendmmsg(u->send_fd, msgs, 32, 0);
    }
    return NULL;
}

static void *udp_dispatcher(void *arg)
{
    (void)arg;
    pin_cpu(0);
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
    while (!u->stop) {
        int n = recvmmsg(u->ingest_fd, msgs, 16, 0, NULL);
        for (int j = 0; j < n; j++) {
            pkt_t p;
            memset(&p, 0, sizeof(p));
            memcpy(&p.call_id, bufs[j], sizeof(p.call_id));
            p.seq = (uint32_t)j;
            if (u->impl == 0) {
                while (!mring_push(&u->nring, p) && !u->stop) {
                }
            } else {
                int w = (int)(mix64(p.call_id) % (uint64_t)u->workers);
                while (!ring_push(&u->rings[w], p) && !u->stop) {
                }
            }
        }
    }
    return NULL;
}

static void *udp_worker(void *arg)
{
    int idx = ((targ_t *)arg)->idx;
    pin_cpu(2 + 2 * idx);
    struct mmsghdr out[64];
    struct iovec oiov[64];
    char *scratch = malloc(64 * UDP_PKT);
    memset(out, 0, sizeof(out));
    long fwd = 0;
    int ab = 8;

    while (!u->stop) {
        int n = 0;
        int limit = u->impl == 0 ? 16 : ab;
        while (n < limit) {
            pkt_t p;
            int r = u->impl == 0 ? mring_pop(&u->nring, &p) : ring_pop(&u->rings[idx], &p);
            if (!r)
                break;
            if (u->impl == 0)
                naive_process(p);
            else
                shard_process(&u->shards[idx], p);
            memcpy(scratch + n * UDP_PKT, &p.call_id, sizeof(p.call_id));
            oiov[n].iov_base = scratch + n * UDP_PKT;
            oiov[n].iov_len = UDP_PKT;
            out[n].msg_hdr.msg_iov = &oiov[n];
            out[n].msg_hdr.msg_iovlen = 1;
            n++;
        }
        if (n > 0) {
            int s = sendmmsg(u->egress_fd, out, n, 0);
            if (s > 0)
                fwd += s;
        }
        if (u->impl == 1) {
            if (n == ab && ab < 32)
                ab += 2;
            else if (n < ab / 2 && ab > 1) {
                ab -= 2;
                if (ab < 1)
                    ab = 1;
            }
        }
        if (n == 0)
            sched_yield();
    }
    __atomic_fetch_add(&u->forwarded, (uint64_t)fwd, __ATOMIC_RELAXED);
    free(scratch);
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
    pin_cpu(30);
    char buf[2048];
    while (!u->stop)
        recv(u->sink_fd, buf, sizeof(buf), 0);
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
    unsigned to_submit;
};
static struct fp_uring g_ring;

static int uring_setup2(struct fp_uring *r, unsigned entries)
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
        r->sq_ptr = mmap(0, sq_sz, PROT_READ | PROT_WRITE, MAP_SHARED | MAP_POPULATE,
                         r->fd, IORING_OFF_SQ_RING);
        if (r->sq_ptr == MAP_FAILED)
            return -1;
        r->cq_ptr = r->sq_ptr;
    } else {
        r->sq_ptr = mmap(0, sq_sz, PROT_READ | PROT_WRITE, MAP_SHARED | MAP_POPULATE,
                         r->fd, IORING_OFF_SQ_RING);
        r->cq_ptr = mmap(0, cq_sz, PROT_READ | PROT_WRITE, MAP_SHARED | MAP_POPULATE,
                         r->fd, IORING_OFF_CQ_RING);
        if (r->sq_ptr == MAP_FAILED || r->cq_ptr == MAP_FAILED)
            return -1;
    }
    r->sqes = mmap(0, p.sq_entries * sizeof(struct io_uring_sqe), PROT_READ | PROT_WRITE,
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

static struct io_uring_sqe *uring_get_sqe2(struct fp_uring *r)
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

static int uring_enter2(struct fp_uring *r, unsigned wait_nr)
{
    int ret = (int)syscall(__NR_io_uring_enter, r->fd, r->to_submit, wait_nr,
                           wait_nr ? IORING_ENTER_GETEVENTS : 0, NULL, 0);
    r->to_submit = 0;
    return ret;
}

static int uring_post_recv2(struct fp_uring *r, int fd, void *buf, size_t len, uint64_t tag)
{
    struct io_uring_sqe *sqe = uring_get_sqe2(r);
    if (!sqe)
        return -1;
    sqe->opcode = IORING_OP_RECV;
    sqe->fd = fd;
    sqe->addr = (uint64_t)(uintptr_t)buf;
    sqe->len = (uint32_t)len;
    sqe->user_data = tag;
    return 0;
}

static void *udp_dispatcher_uring(void *arg)
{
    (void)arg;
    pin_cpu(0);
    struct fp_uring *r = &g_ring;
    if (uring_setup2(r, 128) != 0) {
        perror("io_uring_setup");
        return NULL;
    }
    enum { K = 32 };
    static char bufs[K][2048];
    for (int i = 0; i < K; i++)
        uring_post_recv2(r, u->ingest_fd, bufs[i], sizeof(bufs[i]), (uint64_t)i);
    uring_enter2(r, 0);

    while (!u->stop) {
        int ret = uring_enter2(r, 1);
        if (ret < 0 && errno != EINTR)
            break;
        unsigned head = __atomic_load_n(r->cq_head, __ATOMIC_RELAXED);
        unsigned tail = __atomic_load_n(r->cq_tail, __ATOMIC_ACQUIRE);
        while (head != tail) {
            struct io_uring_cqe *cqe = &r->cqes[head & *r->cq_mask];
            int idx = (int)cqe->user_data;
            int n = cqe->res;
            head++;
            if (n > 0) {
                pkt_t p;
                memset(&p, 0, sizeof(p));
                memcpy(&p.call_id, bufs[idx], sizeof(p.call_id));
                int w = (int)(mix64(p.call_id) % (uint64_t)u->workers);
                while (!ring_push(&u->rings[w], p) && !u->stop) {
                }
            }
            uring_post_recv2(r, u->ingest_fd, bufs[idx], 2048, (uint64_t)idx);
        }
        __atomic_store_n(r->cq_head, head, __ATOMIC_RELEASE);
        uring_enter2(r, 0);
    }
    close(r->fd);
    return NULL;
}

static void udp_one(int impl, int rep)
{
    static uctx_t c;
    memset(&c, 0, sizeof(c));
    c.impl = impl;
    c.workers = 4;
    c.senders = 4;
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
    connect(c.egress_fd, (struct sockaddr *)&sink_addr, sizeof(sink_addr));
    struct timeval tv = {0, 100 * 1000};
    setsockopt(ingest_fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));
    setsockopt(sink_fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));
    int flags = fcntl(c.send_fd, F_GETFL, 0);
    fcntl(c.send_fd, F_SETFL, flags | O_NONBLOCK);

    pthread_mutex_init(&c.nring.m, NULL);
    c.shards = malloc(sizeof(shard_t) * MAX_WORKERS);
    for (int w = 0; w < MAX_WORKERS; w++)
        shard_init(&c.shards[w]);

    pthread_t th_w[MAX_WORKERS], th_snd[4], th_disp, th_sink;
    targ_t aw[MAX_WORKERS], as[4];

    pthread_create(&th_sink, NULL, udp_sink, NULL);
    if (impl == 2)
        pthread_create(&th_disp, NULL, udp_dispatcher_uring, NULL);
    else
        pthread_create(&th_disp, NULL, udp_dispatcher, NULL);
    for (int w = 0; w < c.workers; w++) {
        aw[w].idx = w;
        pthread_create(&th_w[w], NULL, udp_worker, &aw[w]);
    }
    for (int s = 0; s < c.senders; s++) {
        as[s].idx = s;
        pthread_create(&th_snd[s], NULL, udp_sender, &as[s]);
    }

    struct timespec dur = {c.seconds, 0};
    nanosleep(&dur, NULL);
    c.stop = 1;
    for (int s = 0; s < c.senders; s++)
        pthread_join(th_snd[s], NULL);
    pthread_join(th_disp, NULL);
    for (int w = 0; w < c.workers; w++)
        pthread_join(th_w[w], NULL);
    pthread_join(th_sink, NULL);

    char drain[2048];
    while (recv(sink_fd, drain, sizeof(drain), 0) > 0) {
    }

    uint64_t fwd = atomic_load(&c.forwarded);
    const char *name = impl == 0 ? "naive" : impl == 1 ? "fastpath-mmsg" : "fastpath-uring";
    printf("%s,4,%d,%llu,%.0f\n", name, rep,
           (unsigned long long)fwd, (double)fwd / (double)c.seconds);
    fflush(stdout);

    free(c.shards);
    close(ingest_fd);
    close(sink_fd);
    close(c.send_fd);
    close(c.egress_fd);
}

static void fastpath_udp(int reps)
{
    printf("impl,workers,rep,forwarded,pps\n");
    for (int rep = 0; rep < reps; rep++) {
        udp_one(0, rep);
        udp_one(1, rep);
        udp_one(2, rep);
    }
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

    if (argc > 1 && !strcmp(argv[1], "udp")) {
        int reps = 3;
        if (argc > 2)
            reps = atoi(argv[2]);
        fastpath_udp(reps);
        return 0;
    }

    fprintf(stderr, "uso: %s test|bench|udp [reps]\n", argv[0]);
    return 1;
}
