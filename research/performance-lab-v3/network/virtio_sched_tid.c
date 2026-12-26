#define _GNU_SOURCE
#include <errno.h>
#include <linux/perf_event.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/syscall.h>
#include <unistd.h>

static void ring_copy(const char *ring, size_t mask, uint64_t at, void *out, size_t length) {
    for (size_t i = 0; i < length; i++) ((char *)out)[i] = ring[(at + i) & mask];
}

int main(int argc, char **argv) {
    if (argc != 4) return 2;
    int target = atoi(argv[1]), offset = atoi(argv[3]);
    struct perf_event_attr attr = {
        .type = PERF_TYPE_TRACEPOINT, .size = sizeof(attr), .config = strtoul(argv[2], NULL, 10),
        .sample_period = 1, .sample_type = PERF_SAMPLE_RAW, .disabled = 1, .wakeup_events = 1,
    };
    int fd = syscall(SYS_perf_event_open, &attr, target, -1, -1, PERF_FLAG_FD_CLOEXEC);
    if (fd < 0) { perror("perf_event_open"); return 1; }
    size_t page = sysconf(_SC_PAGESIZE);
    struct perf_event_mmap_page *meta = mmap(NULL, 9 * page, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    if (meta == MAP_FAILED) { perror("mmap"); return 1; }
    struct pollfd notification = { .fd = fd, .events = POLLIN };
    if (ioctl(fd, PERF_EVENT_IOC_ENABLE, 0)) { perror("enable perf tracepoint"); return 1; }
    puts("ready");
    fflush(stdout);
    if (poll(&notification, 1, 3000) <= 0) { fputs("sem amostra de calibração do TID\n", stderr); return 1; }
    ioctl(fd, PERF_EVENT_IOC_DISABLE, 0);
    uint64_t end = __atomic_load_n(&meta->data_head, __ATOMIC_ACQUIRE);
    if (!meta->data_size || (meta->data_size & (meta->data_size - 1))
        || meta->data_offset > 9 * page || meta->data_size > 9 * page - meta->data_offset
        || end < meta->data_tail || end - meta->data_tail > meta->data_size) {
        fputs("buffer perf inconsistente\n", stderr);
        return 1;
    }
    int32_t calibrated = 0;
    const char *ring = (const char *)meta + meta->data_offset;
    size_t mask = meta->data_size - 1;
    for (uint64_t at = meta->data_tail; at < end;) {
        struct perf_event_header header;
        ring_copy(ring, mask, at, &header, sizeof(header));
        if (header.size < sizeof(header) || header.size > end - at) return 1;
        if (header.type == PERF_RECORD_LOST || header.type == PERF_RECORD_LOST_SAMPLES) return 1;
        if (header.type == PERF_RECORD_SAMPLE) {
            uint32_t length;
            int32_t tid;
            if (header.size < sizeof(header) + sizeof(length)) return 1;
            ring_copy(ring, mask, at + sizeof(header), &length, sizeof(length));
            if (length > header.size - sizeof(header) - sizeof(length)) return 1;
            if (offset < 0 || (uint32_t)offset + sizeof(tid) > length) return 1;
            ring_copy(ring, mask, at + sizeof(header) + sizeof(length) + offset, &tid, sizeof(tid));
            if (tid <= 0 || (calibrated && calibrated != tid)) return 1;
            calibrated = tid;
        }
        at += header.size;
    }
    if (!calibrated) return 1;
    printf("%d %d\n", target, calibrated);
    return 0;
}
