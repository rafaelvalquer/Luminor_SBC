/* SPDX-License-Identifier: GPL-2.0-or-later */
#define _GNU_SOURCE
#include <assert.h>
#include <sched.h>
#include <stdbool.h>
#include <stdio.h>
#include <sys/mman.h>
#include <sys/wait.h>
#include <unistd.h>

#include "media_queue.h"

#define PRODUCERS 4
#define RECORDS_PER_PRODUCER 500

static void check_boundaries(struct luminor_media_queue *queue)
{
	struct luminor_media_observation observation = { .attempt = 1 };
	struct luminor_media_observation out = { .attempt = 99 };
	unsigned int i;

	assert(luminor_media_queue_take(queue, &out) == LUMINOR_MEDIA_QUEUE_EMPTY);
	assert(out.attempt == 99);
	atomic_store(&queue->locked, true);
	assert(luminor_media_queue_take(queue, &out) == LUMINOR_MEDIA_QUEUE_BUSY);
	assert(out.attempt == 99);
	assert(luminor_media_queue_offer(queue, &observation) == LUMINOR_MEDIA_QUEUE_BUSY);
	atomic_store(&queue->locked, false);

	for (i = 0; i < LUMINOR_MEDIA_QUEUE_CAPACITY; i++) {
		observation.attempt = i + 1;
		assert(luminor_media_queue_offer(queue, &observation) == LUMINOR_MEDIA_QUEUE_OK);
	}
	assert(luminor_media_queue_offer(queue, &observation) == LUMINOR_MEDIA_QUEUE_FULL);
	luminor_media_queue_close(queue);
	assert(luminor_media_queue_offer(queue, &observation) == LUMINOR_MEDIA_QUEUE_CLOSED);
	for (i = 0; i < LUMINOR_MEDIA_QUEUE_CAPACITY; i++) {
		assert(luminor_media_queue_take(queue, &out) == LUMINOR_MEDIA_QUEUE_OK);
		assert(out.attempt == i + 1);
	}
	assert(luminor_media_queue_take(queue, &out) == LUMINOR_MEDIA_QUEUE_EMPTY);
}

static void produce(struct luminor_media_queue *queue, unsigned int producer)
{
	struct luminor_media_observation observation = { .attempt = producer + 1 };
	enum luminor_media_queue_result result;
	unsigned int i;

	for (i = 1; i <= RECORDS_PER_PRODUCER; i++) {
		observation.observed_us = i;
		observation.stats.streams[0].packets = (producer + 1) * 10000 + i;
		do {
			result = luminor_media_queue_offer(queue, &observation);
			if (result != LUMINOR_MEDIA_QUEUE_OK) {
				assert(result == LUMINOR_MEDIA_QUEUE_BUSY || result == LUMINOR_MEDIA_QUEUE_FULL);
				sched_yield();
			}
		} while (result != LUMINOR_MEDIA_QUEUE_OK);
	}
}

static void check_processes(struct luminor_media_queue *queue)
{
	pid_t children[PRODUCERS];
	unsigned int last[PRODUCERS] = {0}, producer, received = 0;
	struct luminor_media_observation observation;
	enum luminor_media_queue_result result;
	int status;

	for (producer = 0; producer < PRODUCERS; producer++) {
		children[producer] = fork();
		assert(children[producer] >= 0);
		if (children[producer] == 0) {
			produce(queue, producer);
			_exit(0);
		}
	}

	while (received < PRODUCERS * RECORDS_PER_PRODUCER) {
		result = luminor_media_queue_take(queue, &observation);
		if (result != LUMINOR_MEDIA_QUEUE_OK) {
			assert(result == LUMINOR_MEDIA_QUEUE_EMPTY || result == LUMINOR_MEDIA_QUEUE_BUSY);
			sched_yield();
			continue;
		}
		assert(observation.attempt >= 1 && observation.attempt <= PRODUCERS);
		producer = observation.attempt - 1;
		assert(observation.observed_us == ++last[producer]);
		assert(observation.stats.streams[0].packets == (producer + 1) * 10000 + last[producer]);
		received++;
	}
	for (producer = 0; producer < PRODUCERS; producer++) {
		assert(last[producer] == RECORDS_PER_PRODUCER);
		assert(waitpid(children[producer], &status, 0) == children[producer]);
		assert(WIFEXITED(status) && WEXITSTATUS(status) == 0);
	}
	assert(luminor_media_queue_take(queue, &observation) == LUMINOR_MEDIA_QUEUE_EMPTY);
}

int main(void)
{
	struct luminor_media_queue *queue = mmap(NULL, sizeof(*queue), PROT_READ | PROT_WRITE,
		MAP_SHARED | MAP_ANONYMOUS, -1, 0);

	assert(queue != MAP_FAILED);
	luminor_media_queue_init(queue);
	check_boundaries(queue);
	luminor_media_queue_init(queue);
	check_processes(queue);
	assert(munmap(queue, sizeof(*queue)) == 0);
	puts("PASS: 128 slots, busy/full/closed, FIFO, 2,000 records across four worker processes");
	return 0;
}
