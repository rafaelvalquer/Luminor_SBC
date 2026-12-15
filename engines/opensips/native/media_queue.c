/* SPDX-License-Identifier: GPL-2.0-or-later */
#include <stdbool.h>

#include "media_queue.h"

_Static_assert(ATOMIC_BOOL_LOCK_FREE == 2, "the shared queue requires lock-free atomics");

void luminor_media_queue_init(struct luminor_media_queue *queue)
{
	atomic_init(&queue->locked, false);
	atomic_init(&queue->accepting, true);
	queue->head = 0;
	queue->count = 0;
}

void luminor_media_queue_close(struct luminor_media_queue *queue)
{
	atomic_store_explicit(&queue->accepting, false, memory_order_release);
}

static bool try_lock(struct luminor_media_queue *queue)
{
	bool unlocked = false;

	return atomic_compare_exchange_strong_explicit(&queue->locked, &unlocked, true,
		memory_order_acquire, memory_order_relaxed);
}

static void unlock(struct luminor_media_queue *queue)
{
	atomic_store_explicit(&queue->locked, false, memory_order_release);
}

enum luminor_media_queue_result luminor_media_queue_offer(
	struct luminor_media_queue *queue, const struct luminor_media_observation *observation)
{
	enum luminor_media_queue_result result;
	unsigned int slot;

	if (!atomic_load_explicit(&queue->accepting, memory_order_acquire))
		return LUMINOR_MEDIA_QUEUE_CLOSED;
	if (!try_lock(queue))
		return LUMINOR_MEDIA_QUEUE_BUSY;

	if (!atomic_load_explicit(&queue->accepting, memory_order_acquire))
		result = LUMINOR_MEDIA_QUEUE_CLOSED;
	else if (queue->count == LUMINOR_MEDIA_QUEUE_CAPACITY)
		result = LUMINOR_MEDIA_QUEUE_FULL;
	else {
		slot = (queue->head + queue->count) % LUMINOR_MEDIA_QUEUE_CAPACITY;
		queue->entries[slot] = *observation;
		queue->count++;
		result = LUMINOR_MEDIA_QUEUE_OK;
	}
	unlock(queue);
	return result;
}

enum luminor_media_queue_result luminor_media_queue_take(
	struct luminor_media_queue *queue, struct luminor_media_observation *out)
{
	enum luminor_media_queue_result result = LUMINOR_MEDIA_QUEUE_EMPTY;

	if (!try_lock(queue))
		return LUMINOR_MEDIA_QUEUE_BUSY;

	if (queue->count) {
		*out = queue->entries[queue->head];
		queue->head = (queue->head + 1) % LUMINOR_MEDIA_QUEUE_CAPACITY;
		queue->count--;
		result = LUMINOR_MEDIA_QUEUE_OK;
	}
	unlock(queue);
	return result;
}
