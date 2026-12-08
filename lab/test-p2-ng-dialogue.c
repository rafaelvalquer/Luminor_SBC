/* Appended to call.c only in the native test executable. */
void luminor_test_ng_dialogue(void);

void luminor_test_ng_dialogue(void) {
	call_t call = { .tags = tags_ht_new(), .viabranches = tags_ht_new(), .labels = labels_ht_new() };
	mutex_init(&call.buffer_lock);
	call_buffer_init(&call.buffer);
	rwlock_init(&call.master_lock);
	rwlock_lock_w(&call.master_lock);
	const str from = STR_CONST_INIT("offerer");
	const str unclaimed = STR_CONST_INIT("unclaimed");
	const str answer = STR_CONST_INIT("answerer");
	const str late = STR_CONST_INIT("late-answerer");
	const str via = STR_CONST_INIT("same-via");
	struct call_monologue *offerer = __monologue_create(&call);
	__monologue_tag(offerer, &from);
	struct call_dialogue_plan plan;
	g_assert_false(call_plan_mono_dialogue(&plan, &call, &from, NULL, NULL));
	g_assert_cmpuint(call.monologues.length, ==, 1);
	g_assert_false(call_plan_mono_dialogue(&plan, &call, &from, &from, NULL));

	struct call_monologue *subscribed = __monologue_create(&call);
	struct call_monologue *by_via = __monologue_create(&call);
	__monologue_viabranch(by_via, &via);
	struct call_media media = {0};
	struct media_subscription subscription = { .monologue = subscribed };
	subscription.attrs.offer_answer = 1;
	t_queue_push_tail(&media.media_subscriptions, &subscription);
	t_ptr_array_add(offerer->medias, &media);
	const unsigned int original_count = call.monologues.length;
	g_assert_true(call_plan_mono_dialogue(&plan, &call, &from, NULL, NULL));
	g_assert_true(plan.recipient == subscribed);
	g_assert_true(call_plan_mono_dialogue(&plan, &call, &from, NULL, &via));
	g_assert_true(plan.recipient == by_via);
	g_assert_true(plan.reused_branch);
	g_assert_true(call_plan_mono_dialogue(&plan, &call, &unclaimed, &from, NULL));
	g_assert_true(plan.sender == subscribed); /* first subscription of the known To tag */

	g_assert_true(call_plan_mono_dialogue(&plan, &call, &from, &answer, &via));
	g_assert_true(plan.sender == offerer);
	g_assert_null(plan.recipient);
	g_assert_true(plan.subscribed_peer == subscribed);
	g_assert_null(call_get_monologue(&call, &answer));
	g_assert_true(t_hash_table_lookup(call.viabranches, &via) == by_via);
	g_assert_cmpuint(call.monologues.length, ==, original_count);
	g_assert_cmpuint(g_hash_table_size(offerer->associated_tags), ==, 0);
	struct call_monologue *legs[2] = {0};
	call_apply_mono_dialogue(legs, &call, &plan);
	g_assert_true(legs[0] == offerer);
	g_assert_true(legs[1] != subscribed && legs[1] != by_via);
	g_assert_true(call_get_monologue(&call, &answer) == subscribed);
	g_assert_true(t_hash_table_lookup(call.viabranches, &via) == legs[1]);
	g_assert_true(g_hash_table_contains(offerer->associated_tags, legs[1]));
	struct call_monologue *new_branch = legs[1];

	g_assert_true(call_plan_mono_dialogue(&plan, &call, &late, &from, &via));
	g_assert_true(plan.sender == new_branch && plan.recipient == offerer);
	g_assert_null(call_get_monologue(&call, &late));
	call_apply_mono_dialogue(legs, &call, &plan);
	g_assert_true(legs[0] == new_branch && legs[1] == offerer);
	g_assert_true(call_get_monologue(&call, &late) == new_branch);
	g_assert_true(call_plan_mono_dialogue(&plan, &call, &unclaimed, &from, &via));
	g_assert_null(plan.sender); /* a tagged Via candidate cannot be reassigned */
	g_assert_true(plan.recipient == offerer);
	g_assert_true(call_plan_mono_dialogue(&plan, &call, &unclaimed, NULL, &via));
	g_assert_null(plan.sender);
	g_assert_null(plan.recipient);
	g_assert_true(t_hash_table_lookup(call.viabranches, &via) == new_branch);

	t_queue_clear(&media.media_subscriptions);
	rwlock_unlock_w(&call.master_lock);
	__call_free(&call);
	puts("PASS: NG dialogue planning preserved branches until application");
}
