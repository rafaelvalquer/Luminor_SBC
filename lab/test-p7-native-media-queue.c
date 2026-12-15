/* SPDX-License-Identifier: GPL-2.0-or-later */
#define _GNU_SOURCE
#include <assert.h>
#include <limits.h>
#include <sched.h>
#include <stdio.h>
#include <sys/mman.h>
#include <sys/wait.h>
#include <unistd.h>

#include "media_queue.h"

#define PRODUCERS 4
#define RECORDS_PER_PRODUCER 2000

static void check_boundaries(struct luminor_media_queue *queue)
{
	struct luminor_media_observation observation = { .attempt = 1 };
	struct luminor_media_observation out = { .attempt = 99 };

	/* Deterministically reject a consumer that acquires a shared lock even
	 * transiently when polling an empty queue. The mapping is page-private
	 * to this test and no processes have been forked yet. */
	assert(mprotect(queue, sizeof(*queue), PROT_READ) == 0);
	assert(luminor_media_queue_take(queue, &out) == LUMINOR_MEDIA_QUEUE_EMPTY);
	assert(out.attempt == 99);
	assert(mprotect(queue, sizeof(*queue), PROT_READ | PROT_WRITE) == 0);

	for (unsigned int i = 0; i < LUMINOR_MEDIA_QUEUE_CAPACITY; i++) {
		observation.attempt = i + 1;
		assert(luminor_media_queue_offer(queue, &observation) == LUMINOR_MEDIA_QUEUE_OK);
	}
	assert(luminor_media_queue_offer(queue, &observation) == LUMINOR_MEDIA_QUEUE_FULL);
	luminor_media_queue_close(queue);
	assert(luminor_media_queue_offer(queue, &observation) == LUMINOR_MEDIA_QUEUE_CLOSED);
	for (unsigned int i = 0; i < LUMINOR_MEDIA_QUEUE_CAPACITY; i++) {
		assert(luminor_media_queue_take(queue, &out) == LUMINOR_MEDIA_QUEUE_OK);
		assert(out.attempt == i + 1);
	}
	assert(luminor_media_queue_take(queue, &out) == LUMINOR_MEDIA_QUEUE_EMPTY);
}

static void check_pending_at_close(struct luminor_media_queue *queue)
{
	struct luminor_media_observation second = { .attempt = 2 };
	struct luminor_media_observation out = { .attempt = 99 };

	/* Model the exact pause after a producer reserves ticket zero and
	 * before it publishes. Another producer can reserve/publish ticket one. */
	atomic_store(&queue->admission, 1);
	assert(luminor_media_queue_offer(queue, &second) == LUMINOR_MEDIA_QUEUE_OK);
	luminor_media_queue_close(queue);
	assert(luminor_media_queue_offer(queue, &second) == LUMINOR_MEDIA_QUEUE_CLOSED);
	assert(luminor_media_queue_take(queue, &out) == LUMINOR_MEDIA_QUEUE_BUSY);
	assert(out.attempt == 99);

	queue->slots[0].observation = (struct luminor_media_observation){ .attempt = 1 };
	atomic_store_explicit(&queue->slots[0].sequence, 1, memory_order_release);
	assert(luminor_media_queue_take(queue, &out) == LUMINOR_MEDIA_QUEUE_OK && out.attempt == 1);
	assert(luminor_media_queue_take(queue, &out) == LUMINOR_MEDIA_QUEUE_OK && out.attempt == 2);
	assert(luminor_media_queue_take(queue, &out) == LUMINOR_MEDIA_QUEUE_EMPTY);
}

static void check_abandoned_at_close(struct luminor_media_queue *queue)
{
	const struct luminor_media_observation second = { .attempt = 2 };
	struct luminor_media_observation out = { .attempt = 99 };
	int ready[2], retire[2], status;
	unsigned long admission = 0;
	pid_t first, follower;
	char token = 'R';

	assert(pipe(ready) == 0 && pipe(retire) == 0);
	first = fork();
	assert(first >= 0);
	if (first == 0) {
		close(ready[0]);
		close(retire[1]);
		/* Reproduce the reservation CAS, then leave without publication. */
		assert(atomic_compare_exchange_strong(&queue->admission, &admission, 1));
		assert(write(ready[1], &token, 1) == 1);
		assert(read(retire[0], &token, 1) == 1);
		_exit(0);
	}

	close(ready[1]);
	close(retire[0]);
	assert(read(ready[0], &token, 1) == 1);
	close(ready[0]);
	follower = fork();
	assert(follower >= 0);
	if (follower == 0) {
		assert(luminor_media_queue_offer(queue, &second) == LUMINOR_MEDIA_QUEUE_OK);
		_exit(0);
	}
	assert(waitpid(follower, &status, 0) == follower && WIFEXITED(status) && WEXITSTATUS(status) == 0);
	assert(luminor_media_queue_discard_unpublished_head(queue) == 0);
	luminor_media_queue_close(queue);
	assert(luminor_media_queue_take(queue, &out) == LUMINOR_MEDIA_QUEUE_BUSY && out.attempt == 99);

	assert(write(retire[1], &token, 1) == 1);
	close(retire[1]);
	assert(waitpid(first, &status, 0) == first && WIFEXITED(status) && WEXITSTATUS(status) == 0);
	assert(luminor_media_queue_discard_unpublished_head(queue) == 1);
	assert(luminor_media_queue_discard_unpublished_head(queue) == 0);
	assert(luminor_media_queue_take(queue, &out) == LUMINOR_MEDIA_QUEUE_OK && out.attempt == 2);
	assert(luminor_media_queue_take(queue, &out) == LUMINOR_MEDIA_QUEUE_EMPTY);
	assert(luminor_media_queue_discard_unpublished_head(queue) == 0);
}

static void check_ticket_rollover(struct luminor_media_queue *queue)
{
	const unsigned long mask = ULONG_MAX >> 1;
	const unsigned long first = mask - 3;
	struct luminor_media_observation observation = {0};

	atomic_store(&queue->admission, first);
	queue->read_ticket = first;
	for (unsigned int i = 0; i < LUMINOR_MEDIA_QUEUE_CAPACITY; i++) {
		unsigned long ticket = (first + i) & mask;
		atomic_store(&queue->slots[ticket % LUMINOR_MEDIA_QUEUE_CAPACITY].sequence, ticket);
	}
	for (unsigned int lap = 0; lap < 2; lap++) {
		for (unsigned int i = 0; i < LUMINOR_MEDIA_QUEUE_CAPACITY; i++) {
			observation.attempt = i + 1;
			assert(luminor_media_queue_offer(queue, &observation) == LUMINOR_MEDIA_QUEUE_OK);
		}
		assert(luminor_media_queue_offer(queue, &observation) == LUMINOR_MEDIA_QUEUE_FULL);
		for (unsigned int i = 0; i < LUMINOR_MEDIA_QUEUE_CAPACITY; i++) {
			assert(luminor_media_queue_take(queue, &observation) == LUMINOR_MEDIA_QUEUE_OK);
			assert(observation.attempt == i + 1);
		}
		assert(luminor_media_queue_take(queue, &observation) == LUMINOR_MEDIA_QUEUE_EMPTY);
	}
}

static void produce(struct luminor_media_queue *queue, unsigned int producer,
	unsigned int producers)
{
	struct luminor_media_observation observation = { .attempt = producer + 1 };
	enum luminor_media_queue_result result;

	for (unsigned int i = 1; i <= RECORDS_PER_PRODUCER; i++) {
		observation.observed_us = i;
		observation.stats.streams[0].packets = (producer + 1) * 10000 + i;
		do {
			result = luminor_media_queue_offer(queue, &observation);
			if (result != LUMINOR_MEDIA_QUEUE_OK) {
				assert(result == LUMINOR_MEDIA_QUEUE_FULL ||
					(producers > 1 && result == LUMINOR_MEDIA_QUEUE_BUSY));
				sched_yield();
			}
		} while (result != LUMINOR_MEDIA_QUEUE_OK);
	}
}

static void check_processes(struct luminor_media_queue *queue, unsigned int producers)
{
	pid_t children[PRODUCERS];
	unsigned int last[PRODUCERS] = {0}, producer, received = 0;
	struct luminor_media_observation observation;
	enum luminor_media_queue_result result;
	int status, start[2];
	char token;

	/* Release all workers and the consumer together after the last fork. */
	assert(pipe(start) == 0);
	for (producer = 0; producer < producers; producer++) {
		children[producer] = fork();
		assert(children[producer] >= 0);
		if (children[producer] == 0) {
			close(start[1]);
			assert(read(start[0], &token, 1) == 0);
			close(start[0]);
			produce(queue, producer, producers);
			_exit(0);
		}
	}
	close(start[0]);
	close(start[1]);
	while (received < producers * RECORDS_PER_PRODUCER) {
		result = luminor_media_queue_take(queue, &observation);
		if (result != LUMINOR_MEDIA_QUEUE_OK) {
			assert(result == LUMINOR_MEDIA_QUEUE_EMPTY || result == LUMINOR_MEDIA_QUEUE_BUSY);
			sched_yield();
			continue;
		}
		assert(observation.attempt >= 1 && observation.attempt <= producers);
		producer = observation.attempt - 1;
		assert(observation.observed_us == ++last[producer]);
		assert(observation.stats.streams[0].packets == (producer + 1) * 10000 + last[producer]);
		received++;
	}
	for (producer = 0; producer < producers; producer++) {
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
	check_pending_at_close(queue);
	luminor_media_queue_init(queue);
	check_abandoned_at_close(queue);
	luminor_media_queue_init(queue);
	check_ticket_rollover(queue);
	luminor_media_queue_init(queue);
	check_processes(queue, 1);
	luminor_media_queue_init(queue);
	check_processes(queue, PRODUCERS);
	assert(munmap(queue, sizeof(*queue)) == 0);
	puts("PASS: 128 slots, read-only consumer poll, full/close, delayed and abandoned publication, ticket rollover,"
		" FIFO, 2,000 single-producer and 8,000 multi-producer records");
	return 0;
}
