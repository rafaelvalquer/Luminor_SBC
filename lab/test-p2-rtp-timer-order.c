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
	struct observation sent[3];
	unsigned int count;
	struct timerthread_queue_entry *push_during_callback;
};

#ifdef LUMINOR_TEST_LOCKED_DEADLINE
static GTree *future_queue_entries;
static unsigned int future_removals;

gboolean __real_g_tree_remove(GTree *tree, gconstpointer key);

gboolean __wrap_g_tree_remove(GTree *tree, gconstpointer key)
{
	if (tree == future_queue_entries)
		future_removals++;
	return __real_g_tree_remove(tree, key);
}
#endif

static void record(struct timerthread_queue *queue, void *object, const char *route)
{
	struct fixture_queue *fixture = (struct fixture_queue *)queue;
	const struct timerthread_queue_entry *entry = object;
	assert(fixture->count < G_N_ELEMENTS(fixture->sent));
	fixture->sent[fixture->count++] = (struct observation){GPOINTER_TO_UINT(entry->source), route};
}

static void record_now(struct timerthread_queue *queue, void *object)
{
	record(queue, object, "immediate");
}

static void record_later(struct timerthread_queue *queue, void *object)
{
	struct fixture_queue *fixture = (struct fixture_queue *)queue;
	if (fixture->push_during_callback) {
		struct timerthread_queue_entry *next = fixture->push_during_callback;
		fixture->push_during_callback = NULL;
		rtpe_now = next->when;
		timerthread_queue_push(queue, next);
	}
	record(queue, object, "timer");
}

static struct fixture_queue *new_fixture(struct timerthread *timer)
{
	timerthread_init(timer, 1, timerthread_queue_run);
	struct fixture_queue *fixture = timerthread_queue_new(
		"P2 output order test", sizeof(*fixture), timer, record_now, record_later, NULL, NULL);
#ifdef LUMINOR_TEST_ORDERED_SEND
	fixture->queue.ordered_send = true;
#endif
	return fixture;
}

static void free_fixture(struct fixture_queue *fixture, struct timerthread *timer)
{
#ifdef LUMINOR_TEST_ORDERED_SEND
	assert(g_atomic_int_get(&fixture->queue.pending_send) == 0);
#endif
	timerthread_obj_deschedule(&fixture->queue.tt_obj);
	obj_put(&fixture->queue.tt_obj);
	timerthread_free(timer);
}

static bool exercise(const char *label, bool service_old_first, bool insert_in_callback, bool raw)
{
	struct timerthread timer = {0};
	struct fixture_queue *fixture = new_fixture(&timer);
	struct timerthread_queue_entry older = {
		.when = {.tv_sec = 1, .tv_usec = 20000},
		.source = GUINT_TO_POINTER(132),
	};
	struct timerthread_queue_entry newer = {
		.when = {.tv_sec = raw ? 0 : 1, .tv_usec = 40000},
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
	if (insert_in_callback) {
		fixture->push_during_callback = &newer;
		rtpe_now = older.when;
	} else {
		rtpe_now = (struct timeval){.tv_sec = 1, .tv_usec = 40000};
		timerthread_queue_push(&fixture->queue, &newer);
	}
	timerthread_queue_run(&fixture->queue);
	assert(fixture->count == 2 && g_tree_nnodes(fixture->queue.entries) == 0);
	if (raw)
		assert(fixture->sent[0].sequence == 133 && !strcmp(fixture->sent[0].route, "immediate"));
	printf("%s: %u (%s), %u (%s)\n", label,
	       fixture->sent[0].sequence, fixture->sent[0].route,
	       fixture->sent[1].sequence, fixture->sent[1].route);
	bool ordered = fixture->sent[0].sequence == 132 && fixture->sent[1].sequence == 133;
	free_fixture(fixture, &timer);
	return ordered;
}

static void exercise_flush(void)
{
	struct timerthread timer = {0};
	struct fixture_queue *fixture = new_fixture(&timer);
	struct timerthread_queue_entry removed = {
		.when = {.tv_sec = 1, .tv_usec = 20000},
		.source = GUINT_TO_POINTER(132),
	};
	struct timerthread_queue_entry retained = {
		.when = {.tv_sec = 1, .tv_usec = 40000},
		.source = GUINT_TO_POINTER(133),
	};
	struct timerthread_queue_entry due = {
		.when = {.tv_sec = 1, .tv_usec = 60000},
		.source = GUINT_TO_POINTER(134),
	};

	rtpe_now = (struct timeval){.tv_sec = 1, .tv_usec = 1000};
	timerthread_queue_push(&fixture->queue, &removed);
	timerthread_queue_push(&fixture->queue, &retained);
	timerthread_queue_run(&fixture->queue);
	assert(fixture->count == 0 && g_tree_nnodes(fixture->queue.entries) == 2);

	assert(timerthread_queue_flush(&fixture->queue, removed.source) == 1);
	timerthread_queue_flush_data(&fixture->queue);
	assert(fixture->count == 1 && fixture->sent[0].sequence == 133);
	rtpe_now = due.when;
	timerthread_queue_push(&fixture->queue, &due);
	assert(fixture->count == 2 && !strcmp(fixture->sent[1].route, "immediate"));
	assert(g_tree_nnodes(fixture->queue.entries) == 0);
	puts("early reinsert and flush: removed 132, drained 133, sent 134 immediately");
	free_fixture(fixture, &timer);
}

static void exercise_jitter_reset_flush(void)
{
	struct timerthread timer = {0};
	timerthread_init(&timer, 1, timerthread_queue_run);
	struct fixture_queue *fixture = timerthread_queue_new(
		"P2 jitter flush test", sizeof(*fixture), &timer, NULL, record_later, NULL, NULL);
	struct timerthread_queue_entry buffered = {
		.when = {.tv_sec = 2, .tv_usec = 30000},
		.source = GUINT_TO_POINTER(132),
	};
	struct timerthread_queue_entry fresh = {
		.when = {.tv_sec = 2, .tv_usec = 60000},
		.source = GUINT_TO_POINTER(133),
	};

	rtpe_now = (struct timeval){.tv_sec = 2, .tv_usec = 1000};
	timerthread_queue_push(&fixture->queue, &buffered);
	timerthread_queue_run(&fixture->queue);
	assert(fixture->count == 0 && g_tree_nnodes(fixture->queue.entries) == 1);

	/* The jitter buffer reset drains pending data through the deferred callback. */
	timerthread_queue_flush_data(&fixture->queue);
	assert(fixture->count == 1 && fixture->sent[0].sequence == 132);
	assert(g_tree_nnodes(fixture->queue.entries) == 0);

	rtpe_now = buffered.when;
	timerthread_queue_run(&fixture->queue);
	assert(fixture->count == 1);
	timerthread_queue_push(&fixture->queue, &fresh);
	assert(fixture->count == 1);
	rtpe_now = fresh.when;
	timerthread_queue_run(&fixture->queue);
	assert(fixture->count == 2 && fixture->sent[1].sequence == 133);
	assert(g_tree_nnodes(fixture->queue.entries) == 0);
	puts("jitter reset flush: drained one future entry once, then released fresh media at its deadline");
	free_fixture(fixture, &timer);
}

static void exercise_equal_deadlines(void)
{
	struct timerthread timer = {0};
	struct fixture_queue *fixture = new_fixture(&timer);
	struct timerthread_queue_entry first = {
		.when = {.tv_sec = 1, .tv_usec = 20000},
		.source = GUINT_TO_POINTER(132),
	};
	struct timerthread_queue_entry second = {
		.when = first.when,
		.source = GUINT_TO_POINTER(133),
	};

	rtpe_now = (struct timeval){.tv_sec = 1, .tv_usec = 18999};
	timerthread_queue_push(&fixture->queue, &first);
#ifdef LUMINOR_TEST_LOCKED_DEADLINE
	future_queue_entries = fixture->queue.entries;
	future_removals = 0;
#endif
	timerthread_queue_run(&fixture->queue);
#ifdef LUMINOR_TEST_LOCKED_DEADLINE
	future_queue_entries = NULL;
	assert(future_removals == 0);
#endif
	assert(fixture->count == 0 && g_tree_nnodes(fixture->queue.entries) == 1);
	timerthread_queue_push(&fixture->queue, &second);
	assert(fixture->count == 0 && g_tree_nnodes(fixture->queue.entries) == 2);

	rtpe_now.tv_usec++;
	timerthread_queue_run(&fixture->queue);
	assert(fixture->count == 2 && g_tree_nnodes(fixture->queue.entries) == 0);
	assert(fixture->sent[0].sequence == 132 && fixture->sent[1].sequence == 133);
	puts("equal deadlines: retained the future head and drained 132 then 133 at the 1 ms threshold");
	free_fixture(fixture, &timer);
}

#ifdef LUMINOR_TEST_ORDERED_SEND
static void exercise_equal_deadline_during_callback(void)
{
	struct timerthread timer = {0};
	struct fixture_queue *fixture = new_fixture(&timer);
	struct timerthread_queue_entry first = {
		.when = {.tv_sec = 1, .tv_usec = 20000},
		.source = GUINT_TO_POINTER(132),
	};
	struct timerthread_queue_entry second = {
		.when = first.when,
		.source = GUINT_TO_POINTER(133),
	};
	struct timerthread_queue_entry third = {
		.when = first.when,
		.source = GUINT_TO_POINTER(134),
	};

	rtpe_now = (struct timeval){.tv_sec = 1, .tv_usec = 18999};
	timerthread_queue_push(&fixture->queue, &first);
	timerthread_queue_push(&fixture->queue, &second);
	assert(fixture->count == 0 && g_tree_nnodes(fixture->queue.entries) == 2);

	fixture->push_during_callback = &third;
	rtpe_now = first.when;
	timerthread_queue_run(&fixture->queue);
	assert(fixture->count == 3 && g_tree_nnodes(fixture->queue.entries) == 0);
	assert(fixture->sent[0].sequence == 132 && fixture->sent[1].sequence == 133);
	assert(fixture->sent[2].sequence == 134);

	puts("equal deadlines during callback: drained 132, 133, then 134");
	free_fixture(fixture, &timer);
}
#endif

int main(int argc, char **argv)
{
	if (argc != 2 || (strcmp(argv[1], "--expect-overtake") && strcmp(argv[1], "--require-order"))) {
		fprintf(stderr, "usage: %s --expect-overtake|--require-order\n", argv[0]);
		return 2;
	}
	const bool expected_order = strcmp(argv[1], "--require-order") == 0;
	const bool control = exercise("timer serviced promptly", true, false, false);
	const bool delayed = exercise("timer delayed until after the new push", false, false, false);
	const bool during_callback = exercise("new push while the timer callback is in flight", false, true, false);
	const bool raw_ordered = exercise("untimed raw packet with scheduled output pending", false, false, true);
	exercise_flush();
	exercise_jitter_reset_flush();
	exercise_equal_deadlines();
#ifdef LUMINOR_TEST_ORDERED_SEND
	if (expected_order)
		exercise_equal_deadline_during_callback();
#endif
	return control && delayed == expected_order && during_callback == expected_order && !raw_ordered ? 0 : 1;
}
