/* Appended to call.c for the native test executable only. */
bool codec_store_snapshot(struct codec_store *dst, const struct codec_store *src, struct call_media *media);
void luminor_test_codec_offer_prepare(void);
void luminor_codec_offer_prepare(struct call_media *callee, struct call_media *caller,
		struct codec_store *incoming, sdp_ng_flags *flags);
void luminor_codec_answer_prepare(struct call_media *callee, struct codec_store *incoming,
		sdp_ng_flags *flags, bool filter_offer);

void luminor_codec_offer_prepare(struct call_media *callee, struct call_media *caller,
		struct codec_store *incoming, sdp_ng_flags *flags)
{
	codecs_offer_prepare(callee, caller, incoming, flags);
}

void luminor_codec_answer_prepare(struct call_media *callee, struct codec_store *incoming,
		sdp_ng_flags *flags, bool filter_offer)
{
	codecs_answer_prepare(callee, incoming, flags, filter_offer);
}

struct codec_offer_test_stores {
	struct call_media caller;
	struct call_media callee;
	struct codec_store incoming;
};

static void test_answer_prepare_inputs(void) {
	struct call_monologue monologue = { .tag = STR_CONST_INIT("answerer") };
	struct call_media live = { .monologue = &monologue, .type_id = MT_AUDIO,
		.protocol = &transport_protocols[PROTO_RTP_AVP] };
	struct call_media staged = { .monologue = &monologue, .type_id = MT_AUDIO,
		.protocol = &transport_protocols[PROTO_RTP_AVP] };
	struct codec_store incoming = {0}, working = {0};
	codec_store_init(&live.codecs, &live);
	codec_store_init(&incoming, NULL);
	rtp_payload_type *pcmu = rtp_payload_type_dup(rtp_get_rfc_payload_type(0));
	codec_store_add_raw(&live.codecs, pcmu);
	codec_store_add_raw(&incoming, rtp_payload_type_dup(pcmu));
	codec_store_add_raw(&incoming, rtp_payload_type_dup(rtp_get_rfc_payload_type(8)));
	g_assert_true(codec_store_snapshot(&staged.codecs, &live.codecs, &staged));
	g_assert_true(codec_store_snapshot(&working, &incoming, NULL));

	sdp_ng_flags flags = { .opmode = OP_ANSWER };
	codecs_answer_prepare(&staged, &working, &flags, true);
	g_assert_cmpuint(staged.codecs.codec_prefs.length, ==, 1);
	g_assert_cmpint(staged.codecs.codec_prefs.head->data->payload_type, ==, 0);
	g_assert_null(t_hash_table_lookup(staged.codecs.codecs, GINT_TO_POINTER(8)));
	codec_store_cleanup(&staged.codecs);
	codec_store_cleanup(&working);
	g_assert_true(t_hash_table_lookup(live.codecs.codecs, NULL) == pcmu);
	g_assert_cmpuint(incoming.codec_prefs.length, ==, 2);
	codec_store_cleanup(&incoming);
	codec_store_cleanup(&live.codecs);
	puts("PASS: detached answer preparation kept only codecs from the offer");
}

static void test_offer_stores_cleanup(struct codec_offer_test_stores *stores) {
	codec_store_cleanup(&stores->caller.codecs);
	codec_store_cleanup(&stores->callee.codecs);
	codec_store_cleanup(&stores->incoming);
}

static void test_offer_snapshot(struct codec_offer_test_stores *dst, const struct codec_offer_test_stores *src) {
	/* Only the media fields read by the store preparation are carried over. */
	dst->caller = (struct call_media) {
		.call = src->caller.call, .index = src->caller.index,
		.monologue = src->caller.monologue, .type_id = src->caller.type_id,
		.protocol = src->caller.protocol, .ptime = src->caller.ptime,
	};
	dst->callee = (struct call_media) {
		.call = src->callee.call, .index = src->callee.index,
		.monologue = src->callee.monologue, .type_id = src->callee.type_id,
		.protocol = src->callee.protocol, .ptime = src->callee.ptime,
	};
	g_assert_true(codec_store_snapshot(&dst->caller.codecs, &src->caller.codecs, &dst->caller));
	g_assert_true(codec_store_snapshot(&dst->callee.codecs, &src->callee.codecs, &dst->callee));
	g_assert_true(codec_store_snapshot(&dst->incoming, &src->incoming, NULL));
}

static void test_prepared_offer(const struct codec_offer_test_stores *stores) {
	g_assert_cmpuint(stores->caller.codecs.codec_prefs.length, ==, 1);
	rtp_payload_type *source = t_hash_table_lookup(stores->caller.codecs.codecs, GINT_TO_POINTER(8));
	g_assert_nonnull(source);
	g_assert_cmpint(source->ptime, ==, 20);
	g_assert_cmpint(source->bitrate, ==, 64000);
	g_assert_cmpuint(stores->callee.codecs.codec_prefs.length, ==, 1);
	rtp_payload_type *target = t_hash_table_lookup(stores->callee.codecs.codecs, GINT_TO_POINTER(0));
	g_assert_nonnull(target);
	g_assert_cmpint(target->ptime, ==, 40);
	g_assert_true(target->for_transcoding);
}

void luminor_test_codec_offer_prepare(void) {
	struct call_monologue caller = { .tag = STR_CONST_INIT("offerer") };
	struct call_monologue callee = { .tag = STR_CONST_INIT("answerer") };
	call_t call = {0};
	struct codec_offer_test_stores live = {
		.caller = { .call = &call, .index = 1, .monologue = &caller, .type_id = MT_AUDIO, .ptime = 20,
			.protocol = &transport_protocols[PROTO_RTP_AVP] },
		.callee = { .call = &call, .index = 1, .monologue = &callee, .type_id = MT_AUDIO, .ptime = 40,
			.protocol = &transport_protocols[PROTO_RTP_AVP] },
	};
	codec_store_init(&live.caller.codecs, &live.caller);
	codec_store_init(&live.callee.codecs, &live.callee);
	codec_store_init(&live.incoming, NULL);
	rtp_payload_type *original = rtp_payload_type_dup(rtp_get_rfc_payload_type(8));
	rtp_payload_type *caller_original = rtp_payload_type_dup(original);
	rtp_payload_type *incoming_original = rtp_payload_type_dup(original);
	caller_original->bitrate = 0;
	incoming_original->bitrate = 0;
	codec_store_add_raw(&live.caller.codecs, caller_original);
	codec_store_add_raw(&live.callee.codecs, original);
	codec_store_add_raw(&live.incoming, incoming_original);

	sdp_ng_flags flags = { .opmode = OP_OFFER, .codec_set = str_case_value_ht_new() };
	t_hash_table_insert(flags.codec_set, str_dup(&STR_CONST_INIT("PCMA")),
			str_dup(&STR_CONST_INIT("PCMA/8000/1/64000")));
	t_queue_push_tail(&flags.codec_mask, str_dup(&STR_CONST_INIT("PCMA")));
	t_queue_push_tail(&flags.codec_transcode, str_dup(&STR_CONST_INIT("PCMU")));
	struct codec_offer_test_stores staged = {0};
	test_offer_snapshot(&staged, &live);
	codecs_offer_prepare(&staged.callee, &staged.caller, &staged.incoming, &flags);
	test_prepared_offer(&staged);
	g_assert_true(t_hash_table_lookup(live.callee.codecs.codecs, GINT_TO_POINTER(8)) == original);
	g_assert_null(t_hash_table_lookup(live.callee.codecs.codecs, GINT_TO_POINTER(0)));
	g_assert_cmpint(original->ptime, ==, 40);
	test_offer_stores_cleanup(&staged);

	g_assert_true(t_hash_table_lookup(live.caller.codecs.codecs, GINT_TO_POINTER(8)) == caller_original);
	g_assert_true(t_hash_table_lookup(live.incoming.codecs, GINT_TO_POINTER(8)) == incoming_original);
	g_assert_cmpint(caller_original->bitrate, ==, 0);
	g_assert_cmpint(incoming_original->bitrate, ==, 0);
	g_assert_true(t_hash_table_lookup(live.callee.codecs.codecs, GINT_TO_POINTER(8)) == original);
	/* Occupy PT 96 only on the working callee. Allocation must consult that store. */
	test_offer_snapshot(&staged, &live);
	rtp_payload_type *occupied = rtp_payload_type_dup(rtp_get_rfc_payload_type(0));
	occupied->payload_type = 96;
	codec_store_add_raw(&staged.callee.codecs, occupied);
	sdp_ng_flags dynamic = { .opmode = OP_OFFER, .static_codecs = true };
	t_queue_push_tail(&dynamic.codec_mask, str_dup(&STR_CONST_INIT("PCMA")));
	t_queue_push_tail(&dynamic.codec_transcode, str_dup(&STR_CONST_INIT("opus")));
	codecs_offer_prepare(&staged.callee, &staged.caller, &staged.incoming, &dynamic);
	g_assert_true(t_hash_table_lookup(staged.callee.codecs.codecs, GINT_TO_POINTER(96)) == occupied);
	rtp_payload_type *opus = t_hash_table_lookup(staged.callee.codecs.codecs, GINT_TO_POINTER(97));
	g_assert_nonnull(opus);
	g_assert_cmpint(str_cmp(&opus->encoding, "opus"), ==, 0);
	g_assert_null(t_hash_table_lookup(live.callee.codecs.codecs, GINT_TO_POINTER(96)));
	g_assert_null(t_hash_table_lookup(live.callee.codecs.codecs, GINT_TO_POINTER(97)));
	test_offer_stores_cleanup(&staged);
	call_ng_free_flags(&dynamic);

	codecs_offer_prepare(&live.callee, &live.caller, &live.incoming, &flags);
	test_prepared_offer(&live);
	test_offer_stores_cleanup(&live);
	call_ng_free_flags(&flags);
	puts("PASS: detached offer preparation matched the normal codec policy before handlers");
	test_answer_prepare_inputs();
}
