/* SPDX-License-Identifier: GPL-2.0-or-later */
#include <errno.h>
#include <poll.h>

#include "../../config.h"
#include "../../dprint.h"
#include "../../evi/evi_modules.h"
#include "../../ipc.h"
#include "../../mem/shm_mem.h"
#include "../../statistics.h"
#include "../../status_report.h"
#include "../../shutdown.h"
#include "media_queue.h"
#include "luminor_media_sink.h"

#define MEDIA_DRAIN_BATCH 32
#define MEDIA_POLL_MS 20

enum media_counter {
	MEDIA_ENQUEUED,
	MEDIA_QUEUE_BUSY,
	MEDIA_QUEUE_FULL,
	MEDIA_QUEUE_CLOSED,
	MEDIA_EVI_UNAVAILABLE,
	MEDIA_EVI_ERROR,
	MEDIA_EVI_OK,
	MEDIA_COUNTER_COUNT,
};

struct media_sink {
	struct luminor_media_queue queue;
	atomic_ulong counters[MEDIA_COUNTER_COUNT];
};

_Static_assert(ATOMIC_LONG_LOCK_FREE == 2, "media counters require lock-free atomics");

static struct media_sink *sink;
static event_id_t media_event = EVI_ERROR, window_event = EVI_ERROR;

static void increment(enum media_counter counter)
{
	atomic_fetch_add_explicit(&sink->counters[counter], 1, memory_order_relaxed);
}

#ifdef STATISTICS
static unsigned long media_stat(void *counter)
{
	return atomic_load_explicit((atomic_ulong *)counter, memory_order_relaxed);
}

static int media_register_stats(void)
{
	static char *const names[] = {
		[MEDIA_ENQUEUED] = "media_observations_enqueued",
		[MEDIA_QUEUE_BUSY] = "media_observations_queue_busy",
		[MEDIA_QUEUE_FULL] = "media_observations_queue_full",
		[MEDIA_QUEUE_CLOSED] = "media_observations_queue_closed",
		[MEDIA_EVI_UNAVAILABLE] = "media_observations_evi_unavailable",
		[MEDIA_EVI_ERROR] = "media_observations_evi_error",
		[MEDIA_EVI_OK] = "media_observations_evi_ok",
	};
	enum media_counter counter;

	for (counter = 0; counter < MEDIA_COUNTER_COUNT; counter++)
		if (register_stat2("rtp_relay", names[counter], (stat_var **)media_stat,
				STAT_IS_FUNC | STAT_NO_RESET, &sink->counters[counter], 0) < 0)
			return -1;
	return 0;
}
#endif

int luminor_media_sink_init(int windows)
{
	sink = shm_malloc(sizeof(*sink));
	if (!sink)
		return -1;
	luminor_media_queue_init(&sink->queue);
	for (enum media_counter counter = 0; counter < MEDIA_COUNTER_COUNT; counter++)
		atomic_init(&sink->counters[counter], 0);

	media_event = evi_publish_event(str_init("E_LUMINOR_MEDIA_OBSERVATION"));
	if (media_event == EVI_ERROR)
		return -1;
	if (windows) {
		window_event = evi_publish_event(str_init("E_LUMINOR_RTCP_WINDOW"));
		if (window_event == EVI_ERROR)
			return -1;
	}
#ifdef STATISTICS
	if (media_register_stats() < 0)
		return -1;
#endif
	return 0;
}

void luminor_media_sink_destroy(void)
{
	if (sink) {
		shm_free(sink);
		sink = NULL;
	}
}

int luminor_media_sink_enabled(void)
{
	return sink != NULL;
}

int luminor_media_sink_offer(const struct luminor_media_observation *observation)
{
	static const enum media_counter counters[] = {
		[LUMINOR_MEDIA_QUEUE_OK] = MEDIA_ENQUEUED,
		[LUMINOR_MEDIA_QUEUE_BUSY] = MEDIA_QUEUE_BUSY,
		[LUMINOR_MEDIA_QUEUE_FULL] = MEDIA_QUEUE_FULL,
		[LUMINOR_MEDIA_QUEUE_CLOSED] = MEDIA_QUEUE_CLOSED,
	};

	enum luminor_media_queue_result result = luminor_media_queue_offer(&sink->queue, observation);

	increment(counters[result]);
	return result == LUMINOR_MEDIA_QUEUE_OK;
}

static void media_publish(const struct luminor_media_observation *observation)
{
	char line[LUMINOR_MEDIA_LINE_SIZE];
	evi_param_t param = { .flags = EVI_STR_VAL };
	evi_params_t params = { .first = &param, .last = &param };
	int length;

	event_id_t event = observation->window_kind == LUMINOR_RTCP_WINDOW_NONE ? media_event : window_event;

	if (event == EVI_ERROR || evi_probe_event(event) <= 0) {
		increment(MEDIA_EVI_UNAVAILABLE);
		return;
	}
	length = luminor_media_format(observation, line, sizeof(line));
	if (length < 0) {
		increment(MEDIA_EVI_ERROR);
		return;
	}

	/* Flatstore appends its own LF and may mutate the string while writing. */
	param.val.s = (str){line, length - 1};
	increment(evi_raise_event(event, &params) < 0 ? MEDIA_EVI_ERROR : MEDIA_EVI_OK);
}

#ifdef OPENSIPS_ORDERED_MEDIA_SHUTDOWN
static void media_drain_ordered(void)
{
	struct luminor_media_observation observation;
	enum luminor_media_queue_result result;
	unsigned int abandoned = 0;

	/* The attendant owns the shutdown deadline and can still stop this
	 * consumer if a producer or event transport cannot finish in time. */
	for (unsigned int waits = 0; !shutdown_producers_reaped(); ) {
		if (luminor_media_queue_take(&sink->queue, &observation) == LUMINOR_MEDIA_QUEUE_OK) {
			media_publish(&observation);
			continue;
		}
		if (++waits > GRACEFUL_SHUTDOWN_TIMEOUT * 100) {
			LM_WARN("media writer could not confirm producer exit during shutdown\n");
			return;
		}
		poll(NULL, 0, 10);
	}

	for (;;) {
		result = luminor_media_queue_take(&sink->queue, &observation);
		if (result == LUMINOR_MEDIA_QUEUE_EMPTY)
			break;
		if (result == LUMINOR_MEDIA_QUEUE_OK) {
			media_publish(&observation);
		} else if (luminor_media_queue_discard_unpublished_head(&sink->queue)) {
			abandoned++;
		} else {
			LM_ERR("media writer found an inconsistent reservation after producer exit\n");
			break;
		}
	}
	if (abandoned)
		LM_WARN("media writer skipped %u abandoned reservations after producer exit\n", abandoned);
}
#endif

void luminor_media_sink_run(int worker)
{
	struct pollfd ipc = { .fd = IPC_FD_READ_SELF, .events = POLLIN };
	struct luminor_media_observation observation;
#ifndef OPENSIPS_ORDERED_MEDIA_SHUTDOWN
	enum luminor_media_queue_result result;
#endif
	int drained, ready;

	(void) worker;
	while (sr_get_core_status() != STATE_TERMINATING) {
		drained = 0;
		while (drained < MEDIA_DRAIN_BATCH &&
				luminor_media_queue_take(&sink->queue, &observation) == LUMINOR_MEDIA_QUEUE_OK) {
			media_publish(&observation);
			drained++;
		}
		ready = poll(&ipc, 1, drained == MEDIA_DRAIN_BATCH ? 0 : MEDIA_POLL_MS);
		/* The core sends its terminating RPC through the same descriptor. */
		if (sr_get_core_status() == STATE_TERMINATING)
			break;
		if (ready > 0 && (ipc.revents & POLLIN))
			ipc_handle_job(ipc.fd);
		else if ((ready > 0 && ipc.revents) || (ready < 0 && errno != EINTR)) {
			LM_ERR("media writer IPC unavailable\n");
			ipc.fd = -1;
		}
	}

	luminor_media_queue_close(&sink->queue);
#ifdef OPENSIPS_ORDERED_MEDIA_SHUTDOWN
	media_drain_ordered();
#else
	for (unsigned int waits = 0; ; ) {
		result = luminor_media_queue_take(&sink->queue, &observation);
		if (result == LUMINOR_MEDIA_QUEUE_EMPTY)
			break;
		if (result == LUMINOR_MEDIA_QUEUE_OK) {
			media_publish(&observation);
			continue;
		}
		if (++waits > MEDIA_POLL_MS) {
			LM_WARN("media writer timed out waiting for a reserved observation during shutdown\n");
			break;
		}
		poll(NULL, 0, 1);
	}
#endif
}
