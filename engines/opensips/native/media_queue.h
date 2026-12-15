/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef LUMINOR_MEDIA_QUEUE_H
#define LUMINOR_MEDIA_QUEUE_H

#include <stdatomic.h>

#include "media_observation.h"

#define LUMINOR_MEDIA_QUEUE_CAPACITY 128

enum luminor_media_queue_result {
	LUMINOR_MEDIA_QUEUE_OK,
	LUMINOR_MEDIA_QUEUE_BUSY,
	LUMINOR_MEDIA_QUEUE_EMPTY,
	LUMINOR_MEDIA_QUEUE_FULL,
	LUMINOR_MEDIA_QUEUE_CLOSED,
};

struct luminor_media_queue_slot {
	atomic_ulong sequence;
	struct luminor_media_observation observation;
};

/* Shared across processes. Initialize before forking. Only the dedicated
 * consumer accesses read_ticket. Producers share admission and each owns
 * its reserved slot until publishing the copy. */
struct luminor_media_queue {
	atomic_ulong admission;
	unsigned long read_ticket;
	struct luminor_media_queue_slot slots[LUMINOR_MEDIA_QUEUE_CAPACITY];
};

void luminor_media_queue_init(struct luminor_media_queue *queue);
void luminor_media_queue_close(struct luminor_media_queue *queue);

/* Offer is bounded. BUSY means concurrent producers advanced admission
 * across all retries. The consumer never writes the admission counter. */
enum luminor_media_queue_result luminor_media_queue_offer(
	struct luminor_media_queue *queue, const struct luminor_media_observation *observation);
/* A reserved but unpublished FIFO head returns BUSY, including after close.
 * Every result other than OK leaves out unchanged. */
enum luminor_media_queue_result luminor_media_queue_take(
	struct luminor_media_queue *queue, struct luminor_media_observation *out);

/* Consumer only. The caller must have closed admission and obtained proof
 * that no producer can publish again. Skips one reserved, unpublished head.
 * A ready observation remains the next result of take(). */
int luminor_media_queue_discard_unpublished_head(struct luminor_media_queue *queue);

#endif
