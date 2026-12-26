/* Canário externo de dois diálogos, restrito a sockets e peers de loopback. */

#define WIRE_CALLS 2
#define WIRE_LEGS (WIRE_CALLS * 2)
#define WIRE_QUEUE 64

typedef struct {
    int fd;
    uint16_t local, endpoint, engine;
    unsigned from_endpoint, from_engine, to_endpoint, to_engine;
    unsigned foreign, invalid, inactive, stale, send_errors, overflow, queued;
} wire_leg_t;

typedef struct {
    pthread_mutex_t lock; /* serializa o envio do worker com o fechamento */
    unsigned generation;
    bool active;
} wire_call_t;

typedef struct {
    unsigned leg, generation;
    bool from_engine;
    unsigned char packet[UDP_PKT];
} wire_packet_t;

typedef struct wire_context wire_context_t;

typedef struct {
    _Atomic unsigned head, tail;
    sem_t pending;
    wire_packet_t slots[WIRE_QUEUE];
    wire_context_t *context;
    shard_t *shard;
} wire_worker_t;

struct wire_context {
    wire_leg_t legs[WIRE_LEGS];
    wire_call_t calls[WIRE_CALLS];
    wire_worker_t workers[WIRE_CALLS];
    bool sharded;
};

static const uint64_t wire_call_ids[WIRE_CALLS] = {1, 6};

static void wire_system_error(const char *what)
{
    perror(what);
    exit(EXIT_FAILURE);
}

static void wire_reply(int fd, const char *message)
{
    size_t length = strlen(message);
    if (send(fd, message, length, MSG_NOSIGNAL) != (ssize_t)length)
        wire_system_error("controle RTP wire");
}

static void wire_forward(wire_context_t *wire, shard_t *shard, const wire_packet_t *packet)
{
    unsigned call_index = packet->leg / 2;
    wire_call_t *call = &wire->calls[call_index];
    wire_leg_t *leg = &wire->legs[packet->leg];
    mutex_checked(pthread_mutex_lock(&call->lock));
    if (call->active && call->generation == packet->generation) {
        if (shard)
            shard_process(shard, (pkt_t){.call_id = wire_call_ids[call_index]});
        uint16_t destination = packet->from_engine ? leg->endpoint : leg->engine;
        struct sockaddr_in peer = {.sin_family = AF_INET, .sin_addr.s_addr = htonl(INADDR_LOOPBACK),
                                   .sin_port = htons(destination)};
        ssize_t bytes = sendto(leg->fd, packet->packet, sizeof(packet->packet), MSG_DONTWAIT,
                               (const struct sockaddr *)&peer, sizeof(peer));
        if (bytes != (ssize_t)sizeof(packet->packet))
            leg->send_errors++;
        else if (packet->from_engine)
            leg->to_endpoint++;
        else
            leg->to_engine++;
    } else {
        leg->stale++;
    }
    mutex_checked(pthread_mutex_unlock(&call->lock));
}

static bool wire_enqueue(wire_worker_t *worker, const wire_packet_t *packet)
{
    unsigned tail = atomic_load_explicit(&worker->tail, memory_order_relaxed);
    unsigned head = atomic_load_explicit(&worker->head, memory_order_acquire);
    if (tail - head == WIRE_QUEUE)
        return false;
    worker->slots[tail % WIRE_QUEUE] = *packet;
    atomic_store_explicit(&worker->tail, tail + 1, memory_order_release);
    if (sem_post(&worker->pending) < 0)
        wire_system_error("sem_post wire");
    return true;
}

static void *wire_worker(void *argument)
{
    wire_worker_t *worker = argument;
    for (;;) {
        int status;
        do {
            status = sem_wait(&worker->pending);
        } while (status < 0 && errno == EINTR);
        if (status < 0)
            wire_system_error("sem_wait wire");
        unsigned head = atomic_load_explicit(&worker->head, memory_order_relaxed);
        unsigned tail = atomic_load_explicit(&worker->tail, memory_order_acquire);
        if (head == tail)
            return NULL; /* só o teardown sinaliza sem adicionar um pacote */
        wire_packet_t packet = worker->slots[head % WIRE_QUEUE];
        atomic_store_explicit(&worker->head, head + 1, memory_order_release);
        wire_forward(worker->context, worker->shard, &packet);
    }
}

static void wire_receive(wire_context_t *wire, unsigned index)
{
    wire_leg_t *leg = &wire->legs[index];
    wire_call_t *call = &wire->calls[index / 2];
    wire_packet_t packet = {.leg = index, .generation = call->generation};
    struct sockaddr_in source = {0};
    socklen_t addr_size = sizeof(source);
    ssize_t bytes = recvfrom(leg->fd, packet.packet, sizeof(packet.packet), MSG_DONTWAIT | MSG_TRUNC,
                             (struct sockaddr *)&source, &addr_size);
    if (bytes < 0) {
        if (errno == EAGAIN || errno == EINTR)
            return;
        wire_system_error("recvfrom wire");
    }
    unsigned port = ntohs(source.sin_port);
    if (source.sin_family != AF_INET || source.sin_addr.s_addr != htonl(INADDR_LOOPBACK)
            || (port != leg->endpoint && port != leg->engine)) {
        leg->foreign++;
    } else if (bytes != (ssize_t)sizeof(packet.packet) || packet.packet[0] != 0x80 || (packet.packet[1] & 127) != 8) {
        leg->invalid++;
    } else if (!call->active) {
        leg->inactive++;
    } else {
        packet.from_engine = port == leg->engine;
        if (packet.from_engine)
            leg->from_engine++;
        else
            leg->from_endpoint++;
        if (!wire->sharded) {
            wire_forward(wire, NULL, &packet);
        } else if (wire_enqueue(&wire->workers[worker_for(wire_call_ids[index / 2], WIRE_CALLS)], &packet)) {
            leg->queued++;
        } else {
            leg->overflow++;
        }
    }
}

static bool wire_ports_valid(const wire_context_t *wire, const unsigned ports[4])
{
    for (unsigned i = 0; i < 4; i++) {
        if (ports[i] < 1024 || ports[i] > UINT16_MAX)
            return false;
        for (unsigned j = 0; j < i; j++)
            if (ports[i] == ports[j])
                return false;
        for (unsigned j = 0; j < WIRE_LEGS; j++)
            if (ports[i] == wire->legs[j].local || ports[i] == wire->legs[j].endpoint
                    || ports[i] == wire->legs[j].engine)
                return false;
    }
    return true;
}

static bool wire_command(wire_context_t *wire, int control)
{
    char message[96], tail;
    ssize_t length = recv(control, message, sizeof(message) - 1, MSG_TRUNC);
    if (length <= 0 || length >= (ssize_t)sizeof(message))
        wire_system_error("mensagem de controle wire");
    message[length] = '\0';
    unsigned index, ports[4];
    if (!strcmp(message, "stop")) {
        bool active = wire->calls[0].active || wire->calls[1].active;
        wire_reply(control, active ? "invalid" : "ok");
        return active;
    }
    if (sscanf(message, "open %1u %5u %5u %5u %5u %c", &index, &ports[0], &ports[1], &ports[2], &ports[3],
               &tail) == 5 && index < WIRE_CALLS && !wire->calls[index].generation && wire_ports_valid(wire, ports)) {
        wire_call_t *call = &wire->calls[index];
        mutex_checked(pthread_mutex_lock(&call->lock));
        for (unsigned side = 0; side < 2; side++) {
            wire_leg_t *leg = &wire->legs[index * 2 + side];
            leg->endpoint = (uint16_t)ports[side];
            leg->engine = (uint16_t)ports[side + 2];
        }
        call->generation = 1;
        call->active = true;
        mutex_checked(pthread_mutex_unlock(&call->lock));
        wire_reply(control, "ok");
    } else if (sscanf(message, "close %1u %c", &index, &tail) == 1 && index < WIRE_CALLS && wire->calls[index].active) {
        wire_call_t *call = &wire->calls[index];
        mutex_checked(pthread_mutex_lock(&call->lock));
        call->active = false;
        call->generation++;
        mutex_checked(pthread_mutex_unlock(&call->lock));
        wire_reply(control, "ok");
    } else {
        wire_reply(control, "invalid");
    }
    return true;
}

static int rtp_wire(int control, bool sharded)
{
    int type = 0, domain = 0;
    socklen_t size = sizeof(type);
    if (getsockopt(control, SOL_SOCKET, SO_TYPE, &type, &size) < 0 || type != SOCK_SEQPACKET
            || getsockopt(control, SOL_SOCKET, SO_DOMAIN, &domain, &size) < 0 || domain != AF_UNIX)
        return 2;
    wire_context_t wire = {.sharded = sharded};
    pthread_t threads[WIRE_CALLS];
    struct pollfd readers[WIRE_LEGS + 1] = {{.fd = control, .events = POLLIN}};
    for (unsigned i = 0; i < WIRE_LEGS; i++) {
        struct sockaddr_in address;
        if (bind_udp_sock(&wire.legs[i].fd, &address) != 0)
            wire_system_error("bind wire");
        wire.legs[i].local = ntohs(address.sin_port);
        readers[i + 1] = (struct pollfd){.fd = wire.legs[i].fd, .events = POLLIN};
    }
    for (unsigned i = 0; i < WIRE_CALLS; i++) {
        mutex_checked(pthread_mutex_init(&wire.calls[i].lock, NULL));
        if (sharded) {
            wire_worker_t *worker = &wire.workers[i];
            worker->context = &wire;
            worker->shard = malloc(sizeof(*worker->shard));
            if (!worker->shard || sem_init(&worker->pending, 0, 0) < 0)
                wire_system_error("inicialização da fila wire");
            shard_init(worker->shard, 64);
            atomic_init(&worker->head, 0);
            atomic_init(&worker->tail, 0);
            mutex_checked(pthread_create(&threads[i], NULL, wire_worker, worker));
        }
    }
    char ready[80];
    snprintf(ready, sizeof(ready), "ports %u %u %u %u", wire.legs[0].local, wire.legs[1].local,
             wire.legs[2].local, wire.legs[3].local);
    wire_reply(control, ready);
    for (;;) {
        if (poll(readers, WIRE_LEGS + 1, -1) < 0) {
            if (errno == EINTR)
                continue;
            wire_system_error("poll wire");
        }
        if ((readers[0].revents & POLLIN) && !wire_command(&wire, control))
            break;
        for (unsigned i = 0; i < WIRE_LEGS + 1; i++) {
            if (readers[i].revents & (POLLERR | POLLHUP | POLLNVAL)) {
                fprintf(stderr, "socket wire indisponível\n");
                return 1;
            }
            if (i && (readers[i].revents & POLLIN))
                wire_receive(&wire, i - 1);
        }
    }
    if (sharded) {
        for (unsigned i = 0; i < WIRE_CALLS; i++) {
            wire_worker_t *worker = &wire.workers[i];
            if (sem_post(&worker->pending) < 0)
                wire_system_error("encerramento da fila wire");
            mutex_checked(pthread_join(threads[i], NULL));
            sem_destroy(&worker->pending);
            free(worker->shard);
        }
    }
    printf("{\"mode\":\"%s\",\"legs\":[", sharded ? "sharded" : "direct");
    for (unsigned i = 0; i < WIRE_LEGS; i++) {
        wire_leg_t *leg = &wire.legs[i];
        printf("%s{\"leg\":%u,\"worker\":%d,\"from_endpoint\":%u,\"from_engine\":%u,"
               "\"to_endpoint\":%u,\"to_engine\":%u,\"foreign\":%u,\"invalid\":%u,\"inactive\":%u,"
               "\"stale\":%u,\"send_errors\":%u,\"overflow\":%u,\"queued\":%u}", i ? "," : "", i,
               sharded ? worker_for(wire_call_ids[i / 2], WIRE_CALLS) : -1,
               leg->from_endpoint, leg->from_engine, leg->to_endpoint, leg->to_engine, leg->foreign,
               leg->invalid, leg->inactive, leg->stale, leg->send_errors, leg->overflow, leg->queued);
        close(leg->fd);
    }
    puts("]}");
    for (unsigned i = 0; i < WIRE_CALLS; i++)
        mutex_checked(pthread_mutex_destroy(&wire.calls[i].lock));
    return fflush(stdout) == 0 ? 0 : 1;
}

static int wire_test_generation(void)
{
    wire_context_t wire = {0};
    wire.calls[0].active = true;
    wire.calls[0].generation = 2;
    wire.legs[0].fd = -1;
    mutex_checked(pthread_mutex_init(&wire.calls[0].lock, NULL));
    wire_packet_t old = {.leg = 0, .generation = 1};
    wire_forward(&wire, NULL, &old);
    wire.calls[0].active = false;
    old.generation = 2;
    wire_forward(&wire, NULL, &old);
    mutex_checked(pthread_mutex_destroy(&wire.calls[0].lock));
    CHECK(wire.legs[0].stale == 2 && !wire.legs[0].send_errors, "envio wire após geração ou fechamento inválido");
    return 0;
}
