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

/* Initialize in shared memory before starting any producer or consumer.
 * Only the two atomic flags may be accessed without the queue guard. */
struct luminor_media_queue {
	atomic_bool locked;
	atomic_bool accepting;
	unsigned int head;
	unsigned int count;
	struct luminor_media_observation entries[LUMINOR_MEDIA_QUEUE_CAPACITY];
};

void luminor_media_queue_init(struct luminor_media_queue *queue);
void luminor_media_queue_close(struct luminor_media_queue *queue);

/* Each operation tries the guard once. On failure take leaves out unchanged.
 * A close allows a producer already inside the guard to finish its copy. */
enum luminor_media_queue_result luminor_media_queue_offer(
	struct luminor_media_queue *queue, const struct luminor_media_observation *observation);
enum luminor_media_queue_result luminor_media_queue_take(
	struct luminor_media_queue *queue, struct luminor_media_observation *out);

#endif
