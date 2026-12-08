/* Appended to codec.c only in the native test executable. */
void luminor_test_media_graph_init(call_t *, struct call_monologue *legs[2]);
void luminor_test_media_graph_clear(call_t *);
void luminor_test_media_pair(struct call_monologue *sender, struct call_monologue *recipient,
		struct stream_params *, sdp_ng_flags *, GHashTable *mid_sender, GHashTable *mid_recipient,
		struct call_media *media[2], bool detached);

static unsigned int test_conversion_class(const rtp_payload_type *source, const rtp_payload_type *destination) {
	if (!source->codec_def || !destination->codec_def)
		return 0;
	const char *from = source->codec_def->rtpname;
	const char *to = destination->codec_def->rtpname;
	if (!strcmp(from, "G729") || !strcmp(from, "G729a")) {
		if (!strcmp(to, "PCMA"))
			return 1U << CODEC_QUOTA_G729_TO_PCMA;
		if (!strcmp(to, "PCMU"))
			return 1U << CODEC_QUOTA_G729_TO_PCMU;
	}
	if (!strcmp(to, "G729") || !strcmp(to, "G729a")) {
		if (!strcmp(from, "PCMA"))
			return 1U << CODEC_QUOTA_PCMA_TO_G729;
		if (!strcmp(from, "PCMU"))
			return 1U << CODEC_QUOTA_PCMU_TO_G729;
	}
	return 0;
}

/* A class is charged once for each directed media pair, regardless of PT aliases. */
static unsigned int test_planned_classes(const struct codec_direction_plan *plan) {
	unsigned int classes = 0;
	GHashTableIter iter;
	void *value;
	g_hash_table_iter_init(&iter, plan->routes);
	while (g_hash_table_iter_next(&iter, NULL, &value)) {
		const struct codec_direction_entry *route = value;
		if (!route->answer.passthrough)
			classes |= test_conversion_class(route->source, route->answer.destination);
	}
	return classes;
}

static unsigned int test_installed_classes(struct call_media *source, struct call_media *sink) {
	unsigned int classes = 0;
	if (!call_get_media_subscription(source->media_subscribers_ht, sink))
		return classes;
	for (const rtp_pt_list *node = source->codecs.codec_prefs.head; node; node = node->next) {
		const struct codec_handler *handler = codec_handler_lookup(source->codec_handlers,
				node->data->payload_type, sink);
		if (handler && handler->transcoder)
			classes |= test_conversion_class(&handler->source_pt, &handler->dest_pt);
	}
	return classes;
}

static void test_add_conversion_classes(struct codec_quota_vector *charge, unsigned int classes) {
	for (unsigned int i = CODEC_QUOTA_PCMA_TO_G729; i < CODEC_QUOTA_CLASSES; i++)
		charge->units[i] += !!(classes & (1U << i));
}

enum { TEST_CALLER, TEST_CALLEE };

struct test_media_section {
	struct call_media *staged[2];
	struct call_media *installed[2];
	struct codec_direction_plan from_caller;
	struct codec_direction_plan from_callee;
};

static void test_prepare_section(struct call_monologue *legs[2], struct stream_params *sp,
		sdp_ng_flags *flags, GHashTable *trackers[2], struct call_media *media[2], bool detached)
{
	unsigned int source = flags->opmode == OP_OFFER ? TEST_CALLER : TEST_CALLEE;
	unsigned int sink = 1 - source;
	struct call_media *ordered[2];
	luminor_test_media_pair(legs[source], legs[sink], sp, flags, trackers[source], trackers[sink], ordered, detached);
	media[source] = ordered[0];
	media[sink] = ordered[1];
}

static void test_conversion_payload_aliases(void) {
	call_t scratch = {0};
	struct call_monologue *legs[2];
	luminor_test_media_graph_init(&scratch, legs);
	GHashTable *trackers[] = {
		g_hash_table_new((GHashFunc) str_hash, (GEqualFunc) str_equal),
		g_hash_table_new((GHashFunc) str_hash, (GEqualFunc) str_equal),
	};
	struct stream_params sp = { .index = 1, .type_id = MT_AUDIO, .type = STR_CONST_INIT("audio"),
		.protocol = &transport_protocols[PROTO_RTP_AVP], .protocol_str = STR_CONST_INIT("RTP/AVP") };
	sdp_ng_flags flags = { .opmode = OP_OFFER, .audio_player = AP_OFF };
	struct call_media *pair[2];
	test_prepare_section(legs, &sp, &flags, trackers, pair, false);
	struct call_media *source = pair[TEST_CALLER], *sink = pair[TEST_CALLEE];
	rtp_payload_type *alias = rtp_payload_type_dup(rtp_get_rfc_payload_type(8));
	alias->payload_type = 96;
	codec_store_add_raw(&source->codecs, rtp_payload_type_dup(rtp_get_rfc_payload_type(8)));
	codec_store_add_raw(&source->codecs, alias);
	codec_store_add_raw(&source->codecs, rtp_payload_type_dup(rtp_get_rfc_payload_type(0)));
	codec_store_add_raw(&sink->codecs, rtp_payload_type_dup(rtp_get_rfc_payload_type(18)));
	struct codec_direction_plan plan = {0};
	g_assert_true(codec_direction_plan_build(&plan, source, sink, (struct codec_route_policy) { .flags = &flags }));
	unsigned int expected = (1U << CODEC_QUOTA_PCMA_TO_G729) | (1U << CODEC_QUOTA_PCMU_TO_G729);
	g_assert_cmpuint(test_planned_classes(&plan), ==, expected);
	codec_handlers_update(source, sink, .flags = &flags);
	g_assert_cmpuint(test_installed_classes(source, sink), ==, expected);
	const struct codec_handler *pcma = codec_handler_lookup(source->codec_handlers, 8, sink);
	const struct codec_handler *remapped = codec_handler_lookup(source->codec_handlers, 96, sink);
	const struct codec_handler *pcmu = codec_handler_lookup(source->codec_handlers, 0, sink);
	g_assert_nonnull(pcma);
	g_assert_nonnull(remapped);
	g_assert_nonnull(pcmu);
	g_assert_nonnull(pcma->output_handler);
	g_assert_true(pcma->output_handler == remapped->output_handler);
	g_assert_true(pcma->output_handler == pcmu->output_handler);
	codec_direction_plan_clear(&plan);
	g_hash_table_destroy(trackers[0]);
	g_hash_table_destroy(trackers[1]);
	luminor_test_media_graph_clear(&scratch);
}

static void test_multisection_negotiation(void) {
	const int caller_pt[] = { 8, 0, 8, 18 };
	const str mids[] = { STR_CONST_INIT("a"), STR_CONST_INIT("b"), STR_CONST_INIT("c"), STR_CONST_INIT("d") };
	struct test_media_section sections[G_N_ELEMENTS(caller_pt)] = {0};
	struct stream_params staged_offer[G_N_ELEMENTS(sections)] = {0}, live_offer[G_N_ELEMENTS(sections)] = {0};
	struct stream_params staged_answer[G_N_ELEMENTS(sections)] = {0}, live_answer[G_N_ELEMENTS(sections)] = {0};
	struct packet_stream offer_ports[G_N_ELEMENTS(sections)] = {0};
	call_t staged_call = {0}, live_call = {0};
	struct call_monologue *staged_legs[2], *live_legs[2];
	luminor_test_media_graph_init(&staged_call, staged_legs);
	luminor_test_media_graph_init(&live_call, live_legs);
	GHashTable *staged_mid[2], *live_mid[2];
	for (unsigned int side = 0; side < 2; side++) {
		staged_mid[side] = g_hash_table_new((GHashFunc) str_hash, (GEqualFunc) str_equal);
		live_mid[side] = g_hash_table_new((GHashFunc) str_hash, (GEqualFunc) str_equal);
	}
	sdp_ng_flags offer_flags = { .opmode = OP_OFFER, .audio_player = AP_OFF };
	sdp_ng_flags answer_flags = { .opmode = OP_ANSWER, .audio_player = AP_OFF };
	t_queue_push_tail(&offer_flags.codec_mask, str_dup(&STR_CONST_INIT("PCMA")));
	t_queue_push_tail(&offer_flags.codec_mask, str_dup(&STR_CONST_INIT("PCMU")));
	t_queue_push_tail(&offer_flags.codec_transcode, str_dup(&STR_CONST_INIT("G729")));
	__auto_type old_player = rtpe_config.use_audio_player;
	rtpe_config.use_audio_player = UAP_ON_DEMAND;

	struct codec_quota_vector offer_charge = {0};
	for (unsigned int i = 0; i < G_N_ELEMENTS(sections); i++) {
		struct stream_params input = { .type_id = MT_AUDIO, .type = STR_CONST_INIT("audio"),
			.index = i + 1, .media_id = mids[i], .protocol = &transport_protocols[PROTO_RTP_AVP],
			.protocol_str = STR_CONST_INIT("RTP/AVP"), .rtp_endpoint.port = 18000 + 2 * i };
		staged_offer[i] = live_offer[i] = staged_answer[i] = live_answer[i] = input;
		struct stream_params *inputs[] = { &staged_offer[i], &live_offer[i], &staged_answer[i], &live_answer[i] };
		for (unsigned int j = 0; j < G_N_ELEMENTS(inputs); j++) {
			codec_store_init(&inputs[j]->codecs, NULL);
			codec_store_add_raw(&inputs[j]->codecs, rtp_payload_type_dup(rtp_get_rfc_payload_type(j < 2 ? caller_pt[i] : 18)));
		}
		struct test_media_section *section = &sections[i];
		test_prepare_section(staged_legs, &staged_offer[i], &offer_flags, staged_mid, section->staged, true);
		test_plan_offer(&section->from_callee, section->staged[TEST_CALLEE], section->staged[TEST_CALLER],
				&staged_offer[i].codecs, &offer_flags);
		test_add_conversion_classes(&offer_charge, test_planned_classes(&section->from_callee));
	}
	g_assert_cmpuint(live_call.medias.length, ==, 0);
	struct codec_quota pool = {0};
	g_mutex_init(&pool.lock);
	struct codec_quota_reservation call_charge = {0}, other_call = {0};
	const struct codec_quota_vector limits = { .units = {
		[CODEC_QUOTA_PCMA_TO_G729] = 2, [CODEC_QUOTA_G729_TO_PCMA] = 2,
		[CODEC_QUOTA_PCMU_TO_G729] = 1, [CODEC_QUOTA_G729_TO_PCMU] = 1,
	} };
	g_assert_cmpuint(offer_charge.units[CODEC_QUOTA_G729_TO_PCMA], ==, 2);
	g_assert_cmpuint(offer_charge.units[CODEC_QUOTA_G729_TO_PCMU], ==, 1);
	g_assert_true(codec_quota_begin(&pool, &call_charge, &limits, offer_charge));
	for (unsigned int i = 0; i < G_N_ELEMENTS(sections); i++) {
		struct test_media_section *section = &sections[i];
		test_prepare_section(live_legs, &live_offer[i], &offer_flags, live_mid, section->installed, false);
		codecs_offer_answer(section->installed[TEST_CALLEE], section->installed[TEST_CALLER], &live_offer[i], &offer_flags);
		t_queue_push_tail(&section->installed[TEST_CALLEE]->streams, &offer_ports[i]);
		g_assert_cmpuint(test_installed_classes(section->installed[TEST_CALLEE], section->installed[TEST_CALLER]),
				==, test_planned_classes(&section->from_callee));
	}
	codec_quota_finish(&call_charge, true);
	for (unsigned int side = 0; side < 2; side++) {
		g_hash_table_remove_all(staged_mid[side]);
		g_hash_table_remove_all(live_mid[side]);
	}

	struct codec_quota_vector answer_charge = {0};
	for (unsigned int i = 0; i < G_N_ELEMENTS(sections); i++) {
		struct test_media_section *section = &sections[i];
		struct call_media *mapped[2];
		test_prepare_section(staged_legs, &staged_answer[i], &answer_flags, staged_mid, mapped, true);
		g_assert_true(mapped[TEST_CALLER] == section->staged[TEST_CALLER]);
		g_assert_true(mapped[TEST_CALLEE] == section->staged[TEST_CALLEE]);
		test_plan_answer(&section->from_callee, &section->from_caller, mapped[TEST_CALLEE], mapped[TEST_CALLER],
				&staged_answer[i].codecs, &answer_flags, true);
		test_add_conversion_classes(&answer_charge, test_planned_classes(&section->from_callee));
		test_add_conversion_classes(&answer_charge, test_planned_classes(&section->from_caller));
	}
	g_assert_cmpmem(&answer_charge, sizeof(answer_charge), &limits, sizeof(limits));
	const struct codec_quota_vector competitor = { .units = { [CODEC_QUOTA_PCMU_TO_G729] = 1 } };
	g_assert_true(codec_quota_begin(&pool, &other_call, &limits, competitor));
	codec_quota_finish(&other_call, true);
	const struct codec_quota_vector held_before_rejection = pool.used;
	g_assert_false(codec_quota_begin(&pool, &call_charge, &limits, answer_charge));
	g_assert_false(call_charge.pending);
	g_assert_cmpmem(&call_charge.committed, sizeof(offer_charge), &offer_charge, sizeof(offer_charge));
	g_assert_cmpmem(&pool.used, sizeof(pool.used), &held_before_rejection, sizeof(held_before_rejection));
	for (unsigned int i = 0; i < G_N_ELEMENTS(sections); i++) {
		struct call_media *caller = sections[i].installed[TEST_CALLER];
		struct call_media *callee = sections[i].installed[TEST_CALLEE];
		g_assert_false(t_hash_table_is_set(caller->codec_handlers)
				&& codec_handler_lookup(caller->codec_handlers, caller_pt[i], callee));
		g_assert_nonnull(codec_handler_lookup(callee->codec_handlers, 18, caller));
	}
	codec_quota_release(&other_call);
	g_assert_true(codec_quota_begin(&pool, &call_charge, &limits, answer_charge));
	for (unsigned int i = 0; i < G_N_ELEMENTS(sections); i++) {
		struct test_media_section *section = &sections[i];
		struct call_media *mapped[2];
		test_prepare_section(live_legs, &live_answer[i], &answer_flags, live_mid, mapped, false);
		codecs_offer_answer(mapped[TEST_CALLER], mapped[TEST_CALLEE], &live_answer[i], &answer_flags);
		g_assert_nonnull(call_get_media_subscription(mapped[TEST_CALLER]->media_subscribers_ht, mapped[TEST_CALLEE]));
		g_assert_nonnull(call_get_media_subscription(mapped[TEST_CALLEE]->media_subscribers_ht, mapped[TEST_CALLER]));
		test_compare_route(&section->from_caller, mapped[TEST_CALLER], mapped[TEST_CALLEE], caller_pt[i], 18);
		test_compare_route(&section->from_callee, mapped[TEST_CALLEE], mapped[TEST_CALLER], 18, caller_pt[i]);
		test_compare_codec_store(&section->staged[TEST_CALLER]->codecs, &mapped[TEST_CALLER]->codecs);
		test_compare_codec_store(&section->staged[TEST_CALLEE]->codecs, &mapped[TEST_CALLEE]->codecs);
		g_assert_cmpuint(test_installed_classes(mapped[TEST_CALLER], mapped[TEST_CALLEE]),
				==, test_planned_classes(&section->from_caller));
		g_assert_cmpuint(test_installed_classes(mapped[TEST_CALLEE], mapped[TEST_CALLER]),
				==, test_planned_classes(&section->from_callee));
		g_assert_false(t_hash_table_is_set(section->staged[TEST_CALLER]->codec_handlers));
		g_assert_false(t_hash_table_is_set(section->staged[TEST_CALLEE]->codec_handlers));
		codec_direction_plan_clear(&section->from_caller);
		codec_direction_plan_clear(&section->from_callee);
		codec_store_cleanup(&staged_offer[i].codecs);
		codec_store_cleanup(&live_offer[i].codecs);
		codec_store_cleanup(&staged_answer[i].codecs);
		codec_store_cleanup(&live_answer[i].codecs);
	}
	codec_quota_finish(&call_charge, true);
	codec_quota_release(&call_charge);
	for (unsigned int i = 0; i < CODEC_QUOTA_CLASSES; i++)
		g_assert_cmpuint(pool.used.units[i], ==, 0);
	g_mutex_clear(&pool.lock);
	rtpe_config.use_audio_player = old_player;
	call_ng_free_flags(&offer_flags);
	call_ng_free_flags(&answer_flags);
	for (unsigned int side = 0; side < 2; side++) {
		g_hash_table_destroy(staged_mid[side]);
		g_hash_table_destroy(live_mid[side]);
	}
	luminor_test_media_graph_clear(&staged_call);
	luminor_test_media_graph_clear(&live_call);
	test_conversion_payload_aliases();
	puts("PASS: multi-section conversion demand stayed atomic and matched installed media");
}
