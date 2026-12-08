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
	codec_quota_finish(&established, true);
	g_assert_false(codec_quota_begin(&other_pool, &established, &limits, after));
	g_assert_true(codec_quota_begin(&other_pool, &competitor, &limits, before));
	codec_quota_release(&competitor);

	g_assert_true(codec_quota_begin(&pool, &established, &limits, after));
	g_assert_false(codec_quota_begin(&pool, &established, &limits, before));
	g_assert_false(codec_quota_begin(&pool, &competitor, &limits, before));
	g_assert_false(codec_quota_begin(&pool, &competitor, &limits, after));
	codec_quota_finish(&established, false);
	codec_quota_finish(&established, true); /* stale commit after rollback */
	g_assert_cmpuint(pool.used.units[CODEC_QUOTA_PCMA_TO_G729], ==, 1);
	g_assert_cmpuint(pool.used.units[CODEC_QUOTA_G729_TO_PCMA], ==, 0);

	g_assert_true(codec_quota_begin(&pool, &established, &limits, after));
	codec_quota_finish(&established, true);
	g_assert_cmpuint(pool.used.units[CODEC_QUOTA_PCMA_TO_G729], ==, 0);
	g_assert_cmpuint(pool.used.units[CODEC_QUOTA_G729_TO_PCMA], ==, 1);
	const struct codec_quota_vector last = { .units = { [CODEC_QUOTA_G729_TO_PCMU] = 1 } };
	g_assert_true(codec_quota_begin(&pool, &competitor, &limits, last));
	codec_quota_finish(&competitor, true);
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
	codec_quota_finish(&established, true);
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
	codec_quota_finish(&first, true);
	g_assert_false(codec_quota_begin(&pool, &second, &full, one));
	g_assert_cmpuint(pool.used.units[CODEC_QUOTA_G729_TO_PCMA], ==, UINT64_MAX);
	g_assert_true(codec_quota_begin(&pool, &first, &zero, one)); /* lowered limit */
	codec_quota_finish(&first, true);
	g_assert_cmpuint(pool.used.units[CODEC_QUOTA_G729_TO_PCMA], ==, 1);
	g_assert_true(codec_quota_begin(&pool, &first, &zero, zero));
	codec_quota_finish(&first, true);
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
	codec_quota_finish(&attempt->reservation, attempt->admitted);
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

void luminor_test_codec_quota(void) {
	test_codec_quota_transaction();
	test_codec_quota_bounds();
	test_codec_quota_concurrent();
	puts("PASS: codec quota preserved atomic acquisition, rollback and concurrent readmission");
}
