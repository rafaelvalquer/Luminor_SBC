/* Appended to codec.c only in the native test executable. */
void luminor_codec_offer_prepare(struct call_media *callee, struct call_media *caller,
		struct codec_store *incoming, sdp_ng_flags *flags);
void luminor_codec_answer_prepare(struct call_media *callee, struct codec_store *incoming,
		sdp_ng_flags *flags, bool filter_offer);

static void test_retain_inactive_routes(struct codec_direction_plan *next, GHashTable *previous) {
	if (!previous)
		return;
	GHashTableIter iter;
	void *key, *entry;
	g_hash_table_iter_init(&iter, previous);
	while (g_hash_table_iter_next(&iter, &key, &entry)) {
		if (g_hash_table_contains(next->routes, key) || g_hash_table_contains(next->inactive, key))
			continue;
		g_hash_table_iter_steal(&iter);
		g_hash_table_insert(next->inactive, key, entry);
	}
}

static bool test_codec_pass(struct codec_direction_plan *pending,
		struct call_media *receiver, struct call_media *sink, const sdp_ng_flags *flags)
{
	struct codec_direction_plan next = {0};
	if (!codec_direction_plan_build_after(&next, receiver, sink, (struct codec_route_policy) {
			.flags = flags,
			.ptime_override = MEDIA_ISSET(receiver, PTIME_OVERRIDE) || MEDIA_ISSET(sink, PTIME_OVERRIDE),
	}, pending))
		return false;
	codec_store_cleanup(&receiver->codecs);
	codec_store_cleanup(&sink->codecs);
	receiver->codecs = next.receiver;
	sink->codecs = next.sink;
	ZERO(next.receiver);
	ZERO(next.sink);
	/* The daemon keeps handlers for PTs that this pass did not visit. */
	test_retain_inactive_routes(&next, pending->routes);
	test_retain_inactive_routes(&next, pending->inactive);
	codec_direction_plan_clear(pending);
	*pending = next;
	return true;
}

static void test_plan_offer(struct codec_direction_plan *inbound, struct call_media *callee,
		struct call_media *caller, struct codec_store *in, sdp_ng_flags *flags)
{
	luminor_codec_offer_prepare(callee, caller, in, flags);
	g_assert_true(test_codec_pass(inbound, callee, caller, flags));
	codec_tracker_update(&callee->codecs, in);
	g_assert_true(test_codec_pass(inbound, callee, caller, flags));
}

static void test_plan_answer(struct codec_direction_plan *inbound, struct codec_direction_plan *outbound,
		struct call_media *callee, struct call_media *caller, struct codec_store *in,
		sdp_ng_flags *flags, bool filter_offer)
{
	luminor_codec_answer_prepare(callee, in, flags, filter_offer);
	g_assert_true(test_codec_pass(inbound, callee, caller, NULL));
	codec_store_answer_working(&caller->codecs, &callee->codecs, flags,
			(struct codec_store_args) {0}, NULL, codec_direction_plan_resolve, inbound);
	g_assert_true(test_codec_pass(outbound, caller, callee, flags));
	codec_tracker_update(&caller->codecs, NULL);
	codec_tracker_update(&callee->codecs, NULL);
	g_assert_true(test_codec_pass(outbound, caller, callee, flags));
	g_assert_true(test_codec_pass(inbound, callee, caller, NULL));
}

static void test_compare_route(struct codec_direction_plan *plan, struct call_media *receiver,
		struct call_media *sink, int from, int to)
{
	struct codec_handler *handler = codec_handler_lookup(receiver->codec_handlers, from, sink);
	g_assert_nonnull(handler);
	struct codec_answer_payload planned = codec_direction_plan_resolve(from, plan);
	g_assert_nonnull(planned.destination);
	g_assert_cmpint(planned.destination->payload_type, ==, to);
	g_assert_cmpint(planned.passthrough, ==, from == to);
	g_assert_cmpint(planned.passthrough, ==, handler->passthrough);
	g_assert_cmpint(!planned.passthrough, ==, handler->transcoder);
	g_assert_true(rtp_payload_type_eq_exact(planned.destination, &handler->dest_pt));
	g_assert_cmpint(planned.destination->ptime, ==, handler->dest_pt.ptime);
	g_assert_cmpint(planned.dtmf_payload_type, ==, handler->dtmf_payload_type);
	g_assert_cmpint(planned.cn_payload_type, ==, handler->cn_payload_type);
}

static void test_compare_codec_store(const struct codec_store *planned, const struct codec_store *live) {
	g_assert_cmpuint(planned->codec_prefs.length, ==, live->codec_prefs.length);
	const rtp_pt_list *other = live->codec_prefs.head;
	for (const rtp_pt_list *entry = planned->codec_prefs.head; entry; entry = entry->next, other = other->next) {
		g_assert_true(rtp_payload_type_eq_exact(entry->data, other->data));
		g_assert_cmpint(entry->data->reverse_payload_type, ==, other->data->reverse_payload_type);
		g_assert_cmpint(entry->data->ptime, ==, other->data->ptime);
	}
}

static void test_codec_negotiation(int caller_pt, int callee_pt, bool optional_g729) {
	g_assert_true(codec_def_supported(codec_find(&STR_CONST_INIT("G729"), MT_AUDIO)));
	enum { CALLER, CALLEE };
	struct call_monologue staged_participants[2] = {0}, live_participants[2] = {0};
	struct call_media staged[2] = {0}, live[2] = {0};
	for (unsigned int i = 0; i < G_N_ELEMENTS(staged); i++) {
		staged[i] = (struct call_media) {
			.type_id = MT_AUDIO, .protocol = &transport_protocols[PROTO_RTP_AVP],
			.monologue = &staged_participants[i],
		};
		live[i] = staged[i];
		live[i].monologue = &live_participants[i];
		live[i].media_subscribers_ht = subscription_ht_new();
		codec_store_init(&staged[i].codecs, &staged[i]);
		codec_store_init(&live[i].codecs, &live[i]);
	}
	struct stream_params offer[2] = {0}, answer[2] = {0};
	for (unsigned int i = 0; i < G_N_ELEMENTS(offer); i++) {
		codec_store_init(&offer[i].codecs, NULL);
		codec_store_init(&answer[i].codecs, NULL);
		answer[i].rtp_endpoint.port = 18000;
		codec_store_add_raw(&offer[i].codecs, rtp_payload_type_dup(rtp_get_rfc_payload_type(caller_pt)));
		codec_store_add_raw(&answer[i].codecs, rtp_payload_type_dup(rtp_get_rfc_payload_type(callee_pt)));
	}
	struct packet_stream stream = {0};
	t_queue_push_tail(&live[CALLEE].streams, &stream);
	sdp_ng_flags offer_flags = { .opmode = OP_OFFER, .audio_player = AP_OFF };
	sdp_ng_flags answer_flags = { .opmode = OP_ANSWER, .audio_player = AP_OFF };
	if (caller_pt != callee_pt) {
		t_queue_push_tail(&offer_flags.codec_mask, str_dup(&rtp_get_rfc_payload_type(caller_pt)->encoding));
		t_queue_push_tail(&offer_flags.codec_transcode, str_dup(&rtp_get_rfc_payload_type(callee_pt)->encoding));
	}
	else if (optional_g729)
		t_queue_push_tail(&offer_flags.codec_transcode, str_dup(&STR_CONST_INIT("G729")));
	struct codec_direction_plan outbound = {0}, inbound = {0};
	__auto_type old_player = rtpe_config.use_audio_player;
	rtpe_config.use_audio_player = UAP_ON_DEMAND;

	test_plan_offer(&inbound, &staged[CALLEE], &staged[CALLER], &offer[0].codecs, &offer_flags);
	codecs_offer_answer(&live[CALLEE], &live[CALLER], &offer[1], &offer_flags);
	test_compare_codec_store(&staged[CALLER].codecs, &live[CALLER].codecs);
	test_compare_codec_store(&staged[CALLEE].codecs, &live[CALLEE].codecs);
	test_compare_route(&inbound, &live[CALLEE], &live[CALLER], callee_pt, caller_pt);
	if (optional_g729) {
		g_assert_nonnull(t_hash_table_lookup(staged[CALLEE].codecs.codecs, GINT_TO_POINTER(18)));
		test_compare_route(&inbound, &live[CALLEE], &live[CALLER], 18, caller_pt);
	}

	test_plan_answer(&inbound, &outbound, &staged[CALLEE], &staged[CALLER],
			&answer[0].codecs, &answer_flags, true);
	codecs_offer_answer(&live[CALLER], &live[CALLEE], &answer[1], &answer_flags);

	test_compare_codec_store(&staged[CALLER].codecs, &live[CALLER].codecs);
	test_compare_codec_store(&staged[CALLEE].codecs, &live[CALLEE].codecs);
	test_compare_route(&outbound, &live[CALLER], &live[CALLEE], caller_pt, callee_pt);
	test_compare_route(&inbound, &live[CALLEE], &live[CALLER], callee_pt, caller_pt);
	g_assert_cmpint(outbound.transcoding, ==, caller_pt != callee_pt);
	g_assert_cmpint(inbound.transcoding, ==, caller_pt != callee_pt);
	if (optional_g729) {
		g_assert_null(codec_direction_plan_resolve(18, &inbound).destination);
		g_assert_true(g_hash_table_contains(inbound.inactive, GINT_TO_POINTER(18)));
		g_assert_nonnull(codec_handler_lookup(live[CALLEE].codec_handlers, 18, &live[CALLER]));
		/* Reintroducing PT 18 must reuse the former destination metadata. */
		codec_store_add_raw(&staged[CALLEE].codecs, rtp_payload_type_dup(rtp_get_rfc_payload_type(18)));
		codec_store_add_raw(&live[CALLEE].codecs, rtp_payload_type_dup(rtp_get_rfc_payload_type(18)));
		staged[CALLER].codecs.codec_prefs.head->data->ptime = 40;
		live[CALLER].codecs.codec_prefs.head->data->ptime = 40;
		g_assert_true(test_codec_pass(&inbound, &staged[CALLEE], &staged[CALLER], NULL));
		codec_handlers_update(&live[CALLEE], &live[CALLER]);
		test_compare_route(&inbound, &live[CALLEE], &live[CALLER], 18, caller_pt);
		g_assert_cmpint(codec_direction_plan_resolve(18, &inbound).destination->ptime, ==, 20);
	}
	rtpe_config.use_audio_player = old_player;
	g_assert_false(t_hash_table_is_set(staged[CALLER].codec_handlers));
	g_assert_false(t_hash_table_is_set(staged[CALLEE].codec_handlers));

	codec_direction_plan_clear(&outbound);
	codec_direction_plan_clear(&inbound);
	t_queue_clear(&live[CALLEE].streams);
	for (unsigned int i = 0; i < G_N_ELEMENTS(staged); i++) {
		codec_handlers_free(&live[i]);
		t_hash_table_destroy(live[i].media_subscribers_ht);
		codec_store_cleanup(&live[i].codecs);
		codec_store_cleanup(&staged[i].codecs);
		codec_store_cleanup(&offer[i].codecs);
		codec_store_cleanup(&answer[i].codecs);
	}
	call_ng_free_flags(&offer_flags);
	call_ng_free_flags(&answer_flags);
}
