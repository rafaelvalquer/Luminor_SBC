/* Deterministic exercise of the upstream RTPengine output timer queue. */
#include <stdbool.h>
#include <stdio.h>
#include <string.h>

#include "timerthread.h"

struct observation {
	unsigned int sequence;
	const char *route;
};

struct fixture_queue {
	struct timerthread_queue queue;
	struct observation sent[2];
	unsigned int count;
};

static void record(struct timerthread_queue *queue, void *object, const char *route)
{
	struct fixture_queue *fixture = (struct fixture_queue *)queue;
	const struct timerthread_queue_entry *entry = object;
	assert(fixture->count < 2);
	fixture->sent[fixture->count++] = (struct observation){GPOINTER_TO_UINT(entry->source), route};
}

static void record_now(struct timerthread_queue *queue, void *object)
{
	record(queue, object, "immediate");
}

static void record_later(struct timerthread_queue *queue, void *object)
{
	record(queue, object, "timer");
}

static bool exercise(const char *label, bool service_old_first)
{
	struct timerthread timer = {0};
	timerthread_init(&timer, 1, timerthread_queue_run);
	struct fixture_queue *fixture = timerthread_queue_new(
		"P2 output order test", sizeof(*fixture), &timer, record_now, record_later, NULL, NULL);
	struct timerthread_queue_entry older = {
		.when = {.tv_sec = 1, .tv_usec = 20000},
		.source = GUINT_TO_POINTER(132),
	};
	struct timerthread_queue_entry newer = {
		.when = {.tv_sec = 1, .tv_usec = 40000},
		.source = GUINT_TO_POINTER(133),
	};

	rtpe_now = (struct timeval){.tv_sec = 1, .tv_usec = 1000};
	timerthread_queue_push(&fixture->queue, &older);
	assert(fixture->count == 0 && g_tree_nnodes(fixture->queue.entries) == 1);

	if (service_old_first) {
		rtpe_now = older.when;
		timerthread_queue_run(&fixture->queue);
		assert(fixture->count == 1 && fixture->sent[0].sequence == 132);
	}
	rtpe_now = newer.when;
	timerthread_queue_push(&fixture->queue, &newer);
	timerthread_queue_run(&fixture->queue);
	assert(fixture->count == 2 && g_tree_nnodes(fixture->queue.entries) == 0);

	printf("%s: %u (%s), %u (%s)\n", label,
	       fixture->sent[0].sequence, fixture->sent[0].route,
	       fixture->sent[1].sequence, fixture->sent[1].route);
	bool ordered = fixture->sent[0].sequence == 132 && fixture->sent[1].sequence == 133;
	timerthread_obj_deschedule(&fixture->queue.tt_obj);
	obj_put(&fixture->queue.tt_obj);
	timerthread_free(&timer);
	return ordered;
}

int main(int argc, char **argv)
{
	if (argc != 2 || (strcmp(argv[1], "--expect-overtake") && strcmp(argv[1], "--require-order"))) {
		fprintf(stderr, "usage: %s --expect-overtake|--require-order\n", argv[0]);
		return 2;
	}
	const bool control = exercise("timer serviced promptly", true);
	const bool delayed = exercise("timer delayed until after the new push", false);
	return control && (delayed == (strcmp(argv[1], "--require-order") == 0)) ? 0 : 1;
}
