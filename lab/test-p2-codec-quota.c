/* Appended to the native test executable. */
#include "codec_quota.h"

static void test_codec_quota_transaction(void) {
	struct codec_quota pool = {0};
	struct codec_quota other_pool = {0};
	g_mutex_init(&pool.lock);
	g_mutex_init(&other_pool.lock);
	struct codec_quota_reservation established = {0}, competitor = {0};
	const struct codec_quota_vector limits = { .units = {
		[CODEC_QUOTA_PCMA_TO_G729] = 1, [CODEC_QUOTA_G729_TO_PCMA] = 1,
		[CODEC_QUOTA_PCMU_TO_G729] = 1, [CODEC_QUOTA_G729_TO_PCMU] = 1,
	} };
	const struct codec_quota_vector before = { .units = { [CODEC_QUOTA_PCMA_TO_G729] = 1 } };
	const struct codec_quota_vector after = { .units = { [CODEC_QUOTA_G729_TO_PCMA] = 1 } };
	g_assert_true(codec_quota_begin(&pool, &established, &limits, before));
	g_assert_true(codec_quota_finish(&established, &before));
	g_assert_false(codec_quota_begin(&other_pool, &established, &limits, after));
	g_assert_true(codec_quota_begin(&other_pool, &competitor, &limits, before));
	codec_quota_release(&competitor);

	g_assert_true(codec_quota_begin(&pool, &established, &limits, after));
	g_assert_false(codec_quota_begin(&pool, &established, &limits, before));
	g_assert_false(codec_quota_begin(&pool, &competitor, &limits, before));
	g_assert_false(codec_quota_begin(&pool, &competitor, &limits, after));
	g_assert_true(codec_quota_finish(&established, NULL));
	g_assert_false(codec_quota_finish(&established, &after)); /* stale commit after rollback */
	g_assert_cmpuint(pool.used.units[CODEC_QUOTA_PCMA_TO_G729], ==, 1);
	g_assert_cmpuint(pool.used.units[CODEC_QUOTA_G729_TO_PCMA], ==, 0);

	g_assert_true(codec_quota_begin(&pool, &established, &limits, after));
	g_assert_true(codec_quota_finish(&established, &after));
	g_assert_cmpuint(pool.used.units[CODEC_QUOTA_PCMA_TO_G729], ==, 0);
	g_assert_cmpuint(pool.used.units[CODEC_QUOTA_G729_TO_PCMA], ==, 1);
	const struct codec_quota_vector last = { .units = { [CODEC_QUOTA_G729_TO_PCMU] = 1 } };
	g_assert_true(codec_quota_begin(&pool, &competitor, &limits, last));
	g_assert_true(codec_quota_finish(&competitor, &last));
	g_assert_false(codec_quota_begin(&pool, &established, &limits, limits));
	g_assert_cmpuint(pool.used.units[CODEC_QUOTA_PCMA_TO_G729], ==, 0);
	g_assert_cmpuint(pool.used.units[CODEC_QUOTA_PCMU_TO_G729], ==, 0);
	g_assert_cmpuint(pool.used.units[CODEC_QUOTA_G729_TO_PCMA], ==, 1);
	g_assert_cmpuint(pool.used.units[CODEC_QUOTA_G729_TO_PCMU], ==, 1);
	codec_quota_release(&competitor);
	codec_quota_release(&competitor);
	g_assert_true(codec_quota_begin(&pool, &established, &limits, before));
	codec_quota_release(&established);
	codec_quota_release(&established);
	g_assert_false(codec_quota_finish(&established, &before));
	for (unsigned int i = 0; i < CODEC_QUOTA_CLASSES; i++)
		g_assert_cmpuint(pool.used.units[i], ==, 0);
	g_mutex_clear(&pool.lock);
	g_mutex_clear(&other_pool.lock);
}

static void test_codec_quota_bounds(void) {
	struct codec_quota pool = {0};
	g_mutex_init(&pool.lock);
	struct codec_quota_reservation first = {0}, second = {0};
	const struct codec_quota_vector full = { .units = { [CODEC_QUOTA_G729_TO_PCMA] = UINT64_MAX } };
	const struct codec_quota_vector one = { .units = { [CODEC_QUOTA_G729_TO_PCMA] = 1 } };
	const struct codec_quota_vector zero = {0};
	g_assert_false(codec_quota_begin(&pool, &first, &zero, one));
	g_assert_true(codec_quota_begin(&pool, &first, &full, full));
	g_assert_true(codec_quota_finish(&first, &full));
	g_assert_false(codec_quota_begin(&pool, &second, &full, one));
	g_assert_cmpuint(pool.used.units[CODEC_QUOTA_G729_TO_PCMA], ==, UINT64_MAX);
	g_assert_true(codec_quota_begin(&pool, &first, &zero, one)); /* lowered limit */
	g_assert_true(codec_quota_finish(&first, &one));
	g_assert_cmpuint(pool.used.units[CODEC_QUOTA_G729_TO_PCMA], ==, 1);
	g_assert_true(codec_quota_begin(&pool, &first, &zero, zero));
	g_assert_true(codec_quota_finish(&first, &zero));
	g_assert_true(codec_quota_begin(&pool, &second, &one, one));
	codec_quota_release(&second);
	codec_quota_release(&first);
	g_assert_cmpuint(pool.used.units[CODEC_QUOTA_G729_TO_PCMA], ==, 0);
	g_mutex_clear(&pool.lock);
}

struct test_codec_quota_gate {
	GMutex lock;
	GCond changed;
	unsigned int arrived;
	bool open;
};

struct test_codec_quota_attempt {
	struct test_codec_quota_gate *gate;
	struct codec_quota *pool;
	const struct codec_quota_vector *limits;
	struct codec_quota_vector requested;
	struct codec_quota_reservation reservation;
	bool admitted;
};

static void *test_codec_quota_attempt(void *arg) {
	struct test_codec_quota_attempt *attempt = arg;
	struct test_codec_quota_gate *gate = attempt->gate;
	g_mutex_lock(&gate->lock);
	gate->arrived++;
	g_cond_broadcast(&gate->changed);
	while (!gate->open)
		g_cond_wait(&gate->changed, &gate->lock);
	g_mutex_unlock(&gate->lock);
	attempt->admitted = codec_quota_begin(attempt->pool, &attempt->reservation,
			attempt->limits, attempt->requested);
	if (attempt->admitted)
		g_assert_true(codec_quota_finish(&attempt->reservation, &attempt->requested));
	return NULL;
}

static void test_codec_quota_concurrent(void) {
	struct codec_quota pool = {0};
	struct test_codec_quota_gate gate = {0};
	g_mutex_init(&pool.lock);
	g_mutex_init(&gate.lock);
	g_cond_init(&gate.changed);
	const struct codec_quota_vector limits = { .units = {
		[CODEC_QUOTA_PCMA_TO_G729] = 1, [CODEC_QUOTA_G729_TO_PCMA] = 1,
		[CODEC_QUOTA_G729_TO_PCMU] = 1,
	} };
	const struct codec_quota_vector shared = { .units = {
		[CODEC_QUOTA_PCMA_TO_G729] = 1, [CODEC_QUOTA_G729_TO_PCMA] = 1,
	} };
	const struct codec_quota_vector separate = { .units = { [CODEC_QUOTA_G729_TO_PCMU] = 1 } };
	struct test_codec_quota_attempt attempts[] = {
		{ .gate = &gate, .pool = &pool, .limits = &limits, .requested = shared },
		{ .gate = &gate, .pool = &pool, .limits = &limits, .requested = shared },
		{ .gate = &gate, .pool = &pool, .limits = &limits, .requested = separate },
	};
	GThread *threads[G_N_ELEMENTS(attempts)];
	for (unsigned int i = 0; i < G_N_ELEMENTS(attempts); i++)
		threads[i] = g_thread_new("codec-quota", test_codec_quota_attempt, &attempts[i]);
	g_mutex_lock(&gate.lock);
	while (gate.arrived < G_N_ELEMENTS(attempts))
		g_cond_wait(&gate.changed, &gate.lock);
	gate.open = true;
	g_cond_broadcast(&gate.changed);
	g_mutex_unlock(&gate.lock);
	for (unsigned int i = 0; i < G_N_ELEMENTS(attempts); i++)
		g_thread_join(threads[i]);
	g_assert_cmpint(attempts[0].admitted + attempts[1].admitted, ==, 1);
	g_assert_true(attempts[2].admitted);
	g_assert_cmpuint(pool.used.units[CODEC_QUOTA_PCMA_TO_G729], ==, 1);
	g_assert_cmpuint(pool.used.units[CODEC_QUOTA_G729_TO_PCMA], ==, 1);
	for (unsigned int i = 0; i < G_N_ELEMENTS(attempts); i++)
		codec_quota_release(&attempts[i].reservation);
	g_assert_true(codec_quota_begin(&pool, &attempts[0].reservation, &limits, limits));
	codec_quota_release(&attempts[0].reservation);
	g_cond_clear(&gate.changed);
	g_mutex_clear(&gate.lock);
	g_mutex_clear(&pool.lock);
}

static void test_codec_quota_application_peak(void) {
	struct codec_quota pool = {0};
	g_mutex_init(&pool.lock);
	struct codec_quota_reservation established = {0};
	struct test_codec_quota_gate gate = { .open = true };
	g_mutex_init(&gate.lock);
	g_cond_init(&gate.changed);
	const struct codec_quota_vector limits = { .units = {
		[CODEC_QUOTA_PCMA_TO_G729] = 2, [CODEC_QUOTA_G729_TO_PCMU] = 1,
	} };
	const struct codec_quota_vector steady = { .units = { [CODEC_QUOTA_PCMA_TO_G729] = 1 } };
	const struct codec_quota_vector partial = { .units = { [CODEC_QUOTA_PCMA_TO_G729] = 2 } };
	const struct codec_quota_vector over_envelope = { .units = { [CODEC_QUOTA_G729_TO_PCMU] = 2 } };
	struct test_codec_quota_attempt competitor = {
		.gate = &gate, .pool = &pool, .limits = &limits, .requested = steady,
	};

	g_assert_true(codec_quota_begin(&pool, &established, &limits, steady));
	g_assert_true(codec_quota_finish(&established, &steady));
	g_assert_true(codec_quota_begin(&pool, &competitor.reservation, &limits, steady));
	g_assert_false(codec_quota_begin(&pool, &established, &limits, limits));
	g_assert_false(established.pending);
	g_assert_cmpuint(pool.used.units[CODEC_QUOTA_G729_TO_PCMU], ==, 0);
	codec_quota_release(&competitor.reservation);

	g_assert_true(codec_quota_begin(&pool, &established, &limits, limits));
	g_assert_false(codec_quota_finish(&established, &over_envelope));
	g_assert_true(established.pending);
	g_assert_cmpuint(pool.used.units[CODEC_QUOTA_PCMA_TO_G729], ==, 2);
	g_assert_cmpuint(pool.used.units[CODEC_QUOTA_G729_TO_PCMU], ==, 1);
	GThread *contender = g_thread_new("codec-quota-peak", test_codec_quota_attempt, &competitor);
	g_thread_join(contender);
	g_assert_false(competitor.admitted);

	g_assert_true(codec_quota_finish(&established, &partial));
	g_assert_cmpuint(established.committed.units[CODEC_QUOTA_PCMA_TO_G729], ==, 2);
	g_assert_cmpuint(pool.used.units[CODEC_QUOTA_G729_TO_PCMU], ==, 0);
	g_assert_false(codec_quota_begin(&pool, &competitor.reservation, &limits, steady));
	g_assert_true(codec_quota_begin(&pool, &established, &limits, limits));
	g_assert_true(codec_quota_finish(&established, &steady));
	contender = g_thread_new("codec-quota-after-peak", test_codec_quota_attempt, &competitor);
	g_thread_join(contender);
	g_assert_true(competitor.admitted);
	codec_quota_release(&competitor.reservation);

	g_assert_true(codec_quota_begin(&pool, &established, &limits, limits));
	g_assert_true(codec_quota_finish(&established, NULL));
	g_assert_cmpuint(pool.used.units[CODEC_QUOTA_PCMA_TO_G729], ==, 1);
	g_assert_cmpuint(pool.used.units[CODEC_QUOTA_G729_TO_PCMU], ==, 0);
	g_assert_true(codec_quota_begin(&pool, &established, &limits, limits));
	codec_quota_release(&established);
	codec_quota_release(&established);
	for (unsigned int i = 0; i < CODEC_QUOTA_CLASSES; i++)
		g_assert_cmpuint(pool.used.units[i], ==, 0);

	g_cond_clear(&gate.changed);
	g_mutex_clear(&gate.lock);
	g_mutex_clear(&pool.lock);
	puts("PASS: codec quota held the application peak until measured settlement");
}

void luminor_test_codec_quota(void) {
	test_codec_quota_transaction();
	test_codec_quota_bounds();
	test_codec_quota_concurrent();
	test_codec_quota_application_peak();
	puts("PASS: codec quota preserved atomic acquisition, rollback and concurrent readmission");
}
