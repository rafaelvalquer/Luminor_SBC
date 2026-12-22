#include <linux/io_uring.h>
#include <stdio.h>
#include <string.h>
#include <sys/syscall.h>
#include <unistd.h>

int main(void)
{
    struct io_uring_params p;
    memset(&p, 0, sizeof(p));
    long fd = syscall(__NR_io_uring_setup, 8, &p);
    if (fd < 0) {
        perror("io_uring_setup");
        return 1;
    }
    printf("io_uring_setup OK fd=%ld sq_entries=%u cq_entries=%u\n",
           fd, p.sq_entries, p.cq_entries);
    return 0;
}
