/* SPDX-License-Identifier: GPL-2.0-or-later */
#include <limits.h>

#include "media_queue.h"

#define TICKET_MASK (ULONG_MAX >> 1)
#define ADMISSION_CLOSED (~TICKET_MASK)
#define RESERVATION_ATTEMPTS 16

_Static_assert(ATOMIC_LONG_LOCK_FREE == 2 && ULONG_MAX >= UINT64_MAX,
	"the shared queue requires lock-free 64-bit tickets");
_Static_assert(LUMINOR_MEDIA_QUEUE_CAPACITY > 1 &&
	(LUMINOR_MEDIA_QUEUE_CAPACITY & (LUMINOR_MEDIA_QUEUE_CAPACITY - 1)) == 0,
	"ring capacity must divide the ticket space");

void luminor_media_queue_init(struct luminor_media_queue *queue)
{
	atomic_init(&queue->admission, 0);
	queue->read_ticket = 0;
	for (unsigned long i = 0; i < LUMINOR_MEDIA_QUEUE_CAPACITY; i++)
		atomic_init(&queue->slots[i].sequence, i);
}

void luminor_media_queue_close(struct luminor_media_queue *queue)
{
	/* Shares the reservation's linearization point. Tickets acquired before
	 * this operation may still be published and are visible to the drainer. */
	atomic_fetch_or_explicit(&queue->admission, ADMISSION_CLOSED, memory_order_acq_rel);
}

enum luminor_media_queue_result luminor_media_queue_offer(
	struct luminor_media_queue *queue, const struct luminor_media_observation *observation)
{
	unsigned long ticket = atomic_load_explicit(&queue->admission, memory_order_relaxed);

	for (unsigned int i = 0; i < RESERVATION_ATTEMPTS; i++) {
		struct luminor_media_queue_slot *slot;
		unsigned long next;

		if (ticket & ADMISSION_CLOSED)
			return LUMINOR_MEDIA_QUEUE_CLOSED;
		slot = &queue->slots[ticket % LUMINOR_MEDIA_QUEUE_CAPACITY];
		if (atomic_load_explicit(&slot->sequence, memory_order_acquire) != ticket) {
			/* The prior copy still occupies this slot, or another producer
			 * already claimed our ticket. Only the former means FULL. */
			unsigned long current = atomic_load_explicit(&queue->admission, memory_order_relaxed);
			if (current == ticket)
				return LUMINOR_MEDIA_QUEUE_FULL;
			ticket = current;
			continue;
		}
		next = (ticket + 1) & TICKET_MASK;
		if (atomic_compare_exchange_strong_explicit(&queue->admission, &ticket, next,
				memory_order_relaxed, memory_order_relaxed)) {
			slot->observation = *observation;
			atomic_store_explicit(&slot->sequence, next, memory_order_release);
			return LUMINOR_MEDIA_QUEUE_OK;
		}
	}
	return (ticket & ADMISSION_CLOSED) ? LUMINOR_MEDIA_QUEUE_CLOSED : LUMINOR_MEDIA_QUEUE_BUSY;
}

static void release_head(struct luminor_media_queue *queue, struct luminor_media_queue_slot *slot,
	unsigned long ticket)
{
	atomic_store_explicit(&slot->sequence,
		(ticket + LUMINOR_MEDIA_QUEUE_CAPACITY) & TICKET_MASK, memory_order_release);
	queue->read_ticket = (ticket + 1) & TICKET_MASK;
}

enum luminor_media_queue_result luminor_media_queue_take(
	struct luminor_media_queue *queue, struct luminor_media_observation *out)
{
	unsigned long ticket = queue->read_ticket;
	struct luminor_media_queue_slot *slot = &queue->slots[ticket % LUMINOR_MEDIA_QUEUE_CAPACITY];
	unsigned long next = (ticket + 1) & TICKET_MASK;

	if (atomic_load_explicit(&slot->sequence, memory_order_acquire) != next) {
		unsigned long admission = atomic_load_explicit(&queue->admission, memory_order_acquire);
		return (admission & TICKET_MASK) == ticket ? LUMINOR_MEDIA_QUEUE_EMPTY : LUMINOR_MEDIA_QUEUE_BUSY;
	}

	*out = slot->observation;
	/* Only after the copy may a producer reuse this slot on the next lap. */
	release_head(queue, slot, ticket);
	return LUMINOR_MEDIA_QUEUE_OK;
}

int luminor_media_queue_discard_unpublished_head(struct luminor_media_queue *queue)
{
	unsigned long admission = atomic_load_explicit(&queue->admission, memory_order_acquire);
	unsigned long ticket = queue->read_ticket;
	struct luminor_media_queue_slot *slot = &queue->slots[ticket % LUMINOR_MEDIA_QUEUE_CAPACITY];

	if (!(admission & ADMISSION_CLOSED) || (admission & TICKET_MASK) == ticket ||
			atomic_load_explicit(&slot->sequence, memory_order_acquire) != ticket)
		return 0;
	release_head(queue, slot, ticket);
	return 1;
}
