#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <net/if.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/syscall.h>
#include <sys/time.h>
#include <unistd.h>

enum {
    FRAME_SIZE = 172,
    TRACKED_FIRST = 30040,
    TRACKED_SECOND = 30041,
    PEER_PORT = 31040,
    OUTSIDE_PORT = 31041,
};

static void require(int condition, const char *message)
{
    if (!condition) {
        fprintf(stderr, "test_bridge_udp_fd_fixture: %s (errno=%d)\n", message, errno);
        exit(EXIT_FAILURE);
    }
}

static void require_loopback_only(void)
{
    struct if_nameindex *interfaces = if_nameindex();
    require(interfaces != NULL, "interfaces indisponíveis");
    size_t count = 0;
    for (const struct if_nameindex *it = interfaces; it->if_index != 0; ++it) {
        require(strcmp(it->if_name, "lo") == 0, "execute em um namespace com apenas loopback");
        ++count;
    }
    if_freenameindex(interfaces);
    require(count == 1, "interface loopback indisponível");
}

static struct sockaddr_in loopback(uint16_t port)
{
    const struct sockaddr_in address = {
        .sin_family = AF_INET,
        .sin_port = htons(port),
        .sin_addr = { .s_addr = htonl(INADDR_LOOPBACK) },
    };
    return address;
}

static int bind_port(int fd, uint16_t port)
{
    const struct sockaddr_in address = loopback(port);
    return bind(fd, (const struct sockaddr *)&address, sizeof(address));
}

static int bound_socket(uint16_t port)
{
    int fd = socket(AF_INET, SOCK_DGRAM | SOCK_CLOEXEC, 0);
    require(fd >= 0, "socket UDP indisponível");
    require(bind_port(fd, port) == 0, "bind UDP falhou");
    const struct timeval timeout = { .tv_sec = 2 };
    require(setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof(timeout)) == 0,
            "timeout UDP indisponível");
    return fd;
}

static void transfer(int source_fd, uint16_t source_port, int destination_fd,
                     uint16_t destination_port, uint16_t sequence)
{
    unsigned char packet[FRAME_SIZE] = { 0x80, 0x08, 0, 0, 0, 0, 0, 0, 0x53, 0, 0, 0x01 };
    packet[2] = (unsigned char)(sequence >> 8);
    packet[3] = (unsigned char)sequence;
    memset(packet + 12, 0xd5, sizeof(packet) - 12);
    struct sockaddr_in destination = loopback(destination_port);
    struct iovec outgoing = { .iov_base = packet, .iov_len = sizeof(packet) };
    const struct msghdr send_message = {
        .msg_name = &destination,
        .msg_namelen = sizeof(destination),
        .msg_iov = &outgoing,
        .msg_iovlen = 1,
    };
    require(sendmsg(source_fd, &send_message, 0) == FRAME_SIZE, "falha no sendmsg");

    struct sockaddr_in source;
    unsigned char received[FRAME_SIZE];
    struct iovec incoming = { .iov_base = received, .iov_len = sizeof(received) };
    struct msghdr receive_message = {
        .msg_name = &source,
        .msg_namelen = sizeof(source),
        .msg_iov = &incoming,
        .msg_iovlen = 1,
    };
    require(recvmsg(destination_fd, &receive_message, 0) == FRAME_SIZE, "falha no recvmsg");
    require(receive_message.msg_namelen == sizeof(source) && source.sin_family == AF_INET &&
            source.sin_addr.s_addr == htonl(INADDR_LOOPBACK) && ntohs(source.sin_port) == source_port,
            "origem UDP divergente");
    require(!(receive_message.msg_flags & MSG_TRUNC) && memcmp(received, packet, sizeof(packet)) == 0,
            "datagrama PCMA divergente");
}

static void round_trip(int subject, uint16_t port, int peer, uint16_t sequence)
{
    transfer(subject, port, peer, PEER_PORT, sequence);
    transfer(peer, PEER_PORT, subject, port, (uint16_t)(sequence + 1));
}

int main(int argc, char **argv)
{
    int raw_close = argc == 2 && strcmp(argv[1], "--raw-close") == 0;
    require(argc == 1 || raw_close, "argumento inválido");
    require_loopback_only();
    int peer = bound_socket(PEER_PORT);
    int first = bound_socket(TRACKED_FIRST);
    round_trip(first, TRACKED_FIRST, peer, 100);
    for (uint16_t sequence = 1000; sequence < 1064; sequence += 2)
        round_trip(first, TRACKED_FIRST, peer, sequence);

    require(close(first) == 0, "falha ao fechar o primeiro socket");
    int second = bound_socket(TRACKED_SECOND);
    require(second == first, "o segundo socket não reutilizou o primeiro FD");
    round_trip(second, TRACKED_SECOND, peer, 180);
    require(close(second) == 0, "falha ao fechar o segundo socket");
    int outside = bound_socket(OUTSIDE_PORT);
    require(outside == first, "o socket fora do escopo não reutilizou o primeiro FD");
    round_trip(outside, OUTSIDE_PORT, peer, 110);

    int target = bound_socket(TRACKED_SECOND);
    round_trip(target, TRACKED_SECOND, peer, 120);
    require(bind_port(target, PEER_PORT) == -1, "um novo bind do socket vinculado teve sucesso");
    round_trip(target, TRACKED_SECOND, peer, 130);

    int alias = fcntl(target, F_DUPFD_CLOEXEC, 100);
    require(alias >= 100, "F_DUPFD_CLOEXEC falhou");
    round_trip(alias, TRACKED_SECOND, peer, 140);

    require(dup3(outside, target, O_CLOEXEC) == target, "dup3 para fora do escopo falhou");
    round_trip(target, OUTSIDE_PORT, peer, 150);
    round_trip(alias, TRACKED_SECOND, peer, 160);

    require(dup2(alias, target) == target, "dup2 para dentro do escopo falhou");
    round_trip(target, TRACKED_SECOND, peer, 170);
    if (raw_close) {
        int victim = bound_socket(TRACKED_FIRST);
        require(syscall(SYS_close, victim) == 0, "close direto falhou");
        int reused = fcntl(outside, F_DUPFD_CLOEXEC, victim);
        require(reused == victim, "duplicação não retomou o FD liberado fora do hook");
        round_trip(reused, OUTSIDE_PORT, peer, 190);
        require(close(reused) == 0, "close da cópia falhou");
    }
    require(close(alias) == 0 && close(target) == 0 && close(outside) == 0 && close(peer) == 0,
            "falha ao fechar os descritores restantes");
    return EXIT_SUCCESS;
}
