/* Append this fixture to the candidate codec.c for the upstream test-transcode build. */
void luminor_test_codec_store_prepare(void);

static void test_codec_store_population(void) {
	struct call_media caller = { .type_id = MT_AUDIO, .protocol = &transport_protocols[PROTO_RTP_AVP] };
	struct call_media callee = { .type_id = MT_AUDIO, .protocol = &transport_protocols[PROTO_RTP_AVP] };
	struct codec_store incoming = {0}, previous = {0}, out = {0};
	codec_store_init(&caller.codecs, &caller);
	codec_store_init(&callee.codecs, &callee);
	codec_store_init(&out, &callee);

	rtp_payload_type *active_in = rtp_payload_type_dup(rtp_get_rfc_payload_type(8));
	rtp_payload_type *active_out = rtp_payload_type_dup(rtp_get_rfc_payload_type(8));
	rtp_payload_type *additional = rtp_payload_type_dup(rtp_get_rfc_payload_type(9));
	rtp_payload_type *retained = rtp_payload_type_dup(rtp_get_rfc_payload_type(0));
	str_free_dup(&active_in->codec_opts);
	str_init_dup(&active_in->codec_opts, "incoming-options");
	str_free_dup(&active_out->codec_opts);
	str_init_dup(&active_out->codec_opts, "previous-options");
	active_out->bitrate = 64000;
	active_out->for_transcoding = 1;
	active_out->accepted = 1;
	codec_store_add_raw(&caller.codecs, active_in);
	codec_store_add_raw(&caller.codecs, additional);
	codec_store_add_raw(&callee.codecs, active_out);
	codec_store_add_raw(&callee.codecs, retained);
	g_assert_true(codec_store_snapshot(&incoming, &caller.codecs, &caller));
	g_assert_true(codec_store_snapshot(&previous, &callee.codecs, &callee));
	rtp_payload_type *prior_pcma = t_hash_table_lookup(previous.codecs, GINT_TO_POINTER(8));
	rtp_payload_type *prior_pcmu = t_hash_table_lookup(previous.codecs, GINT_TO_POINTER(0));

	codec_store_populate_working(&out, &incoming, &previous,
			(struct codec_store_args) { .merge_cs = &incoming });
	g_assert_false(t_hash_table_is_set(previous.codecs));
	g_assert_cmpuint(out.codec_prefs.length, ==, 2);
	rtp_payload_type *prepared = t_hash_table_lookup(out.codecs, GINT_TO_POINTER(8));
	g_assert_nonnull(prepared);
	g_assert_cmpint(str_cmp(&prepared->codec_opts, "previous-options"), ==, 0);
	g_assert_cmpint(prepared->bitrate, ==, 64000);
	g_assert_true(prepared->for_transcoding && prepared->accepted);
	g_assert_true(is_codec_touched_rate(out.tracker, 8000));
	g_assert_cmpuint(incoming.codec_prefs.length, ==, 3);
	g_assert_true(incoming.codec_prefs.head->data == prior_pcma);
	g_assert_true(incoming.codec_prefs.head->next->data == prior_pcmu);
	g_assert_cmpint(incoming.codec_prefs.tail->data->payload_type, ==, 9);
	g_assert_true(t_hash_table_lookup(incoming.codecs, GINT_TO_POINTER(8)) == prior_pcma);
	g_assert_cmpint(prior_pcma->codec_opts.len, ==, 0);

	codec_store_cleanup(&incoming);
	g_assert_cmpint(str_cmp(&prepared->codec_opts, "previous-options"), ==, 0);
	codec_store_cleanup(&out);
	g_assert_true(t_hash_table_lookup(caller.codecs.codecs, GINT_TO_POINTER(8)) == active_in);
	g_assert_true(t_hash_table_lookup(callee.codecs.codecs, GINT_TO_POINTER(8)) == active_out);
	g_assert_cmpint(str_cmp(&active_in->codec_opts, "incoming-options"), ==, 0);
	g_assert_cmpint(str_cmp(&active_out->codec_opts, "previous-options"), ==, 0);
	g_assert_true(caller.codecs.codec_prefs.tail->data == additional);
	g_assert_true(callee.codecs.codec_prefs.tail->data == retained);
	codec_store_cleanup(&caller.codecs);
	codec_store_cleanup(&callee.codecs);
	puts("PASS: detached codec population and merge preserved the active stores");
}

static void test_codec_snapshot_remap(void) {
	struct call_media media = { .type_id = MT_AUDIO, .protocol = &transport_protocols[PROTO_RTP_AVP] };
	struct codec_store incoming = {0}, previous = {0}, out = {0}, detached = {0};
	codec_store_init(&incoming, &media);
	codec_store_init(&previous, &media);
	codec_store_init(&out, &media);
	rtp_payload_type *received = rtp_payload_type_dup(rtp_get_rfc_payload_type(8));
	rtp_payload_type *prior = rtp_payload_type_dup(rtp_get_rfc_payload_type(8));
	rtp_payload_type *pcmu = rtp_payload_type_dup(rtp_get_rfc_payload_type(0));
	rtp_payload_type *prior_pcmu = rtp_payload_type_dup(pcmu);
	rtp_payload_type *dtmf = rtp_payload_type_dup(&(rtp_payload_type) {
		.payload_type = 101, .encoding = STR_CONST_INIT("telephone-event"), .clock_rate = 8000, .channels = 1,
	});
	received->payload_type = 96;
	codec_store_add_raw(&incoming, received);
	codec_store_add_raw(&incoming, pcmu);
	codec_store_add_raw(&incoming, dtmf);
	codec_store_add_raw(&previous, prior);
	codec_store_add_raw(&previous, prior_pcmu);
	codec_store_populate_working(&out, &incoming, &previous,
			(struct codec_store_args) { .answer_only = true, .allow_asymmetric = true });
	g_assert_cmpint(received->payload_type, ==, 8);
	g_assert_cmpint(received->reverse_payload_type, ==, 96);
	g_assert_true(t_hash_table_lookup(incoming.codecs, GINT_TO_POINTER(96)) == received);
	g_assert_null(t_hash_table_lookup(incoming.codecs, GINT_TO_POINTER(8)));

	received->ptime = 0;
	str_free_dup(&received->format_parameters);
	str_free_dup(&received->codec_opts);
	str_init_dup(&received->codec_opts, "");
	g_queue_push_tail(&received->rtcp_fb, str_dup(&STR_CONST_INIT("nack")));
	incoming.strip_full = 1;
	codec_touched(&incoming, received);
	t_hash_table_insert(incoming.codec_names, str_dup(&STR_CONST_INIT("empty")), g_queue_new());
	g_assert_true(codec_store_snapshot(&detached, &incoming, &media));

	rtp_payload_type *clone = t_hash_table_lookup(detached.codecs, GINT_TO_POINTER(96));
	g_assert_nonnull(clone);
	g_assert_true(clone != received);
	g_assert_true(clone->prefs_link == detached.codec_prefs.head);
	g_assert_null(t_hash_table_lookup(detached.codecs, GINT_TO_POINTER(8)));
	g_assert_true(t_hash_table_lookup(detached.codecs, NULL) == detached.codec_prefs.head->next->data);
	g_assert_true(detached.supp_link == detached.codec_prefs.tail);
	g_assert_true(detached.strip_full && is_codec_touched_rate(detached.tracker, 8000));

	/* An index referring outside the owned queue cannot be copied safely. */
	t_hash_table_insert(incoming.codecs, GINT_TO_POINTER(97), out.codec_prefs.head->data);
	g_assert_false(codec_store_snapshot(&detached, &incoming, &media));
	g_assert_true(t_hash_table_lookup(detached.codecs, GINT_TO_POINTER(96)) == clone);
	t_hash_table_remove(incoming.codecs, GINT_TO_POINTER(97));
	codec_store_cleanup(&incoming);
	codec_store_cleanup(&out);

	GQueue *numbers = t_hash_table_lookup(detached.codec_names, &STR_CONST_INIT("PCMA"));
	g_assert_nonnull(numbers);
	g_assert_cmpuint(numbers->length, ==, 1);
	g_assert_cmpint(GPOINTER_TO_INT(numbers->head->data), ==, 96);
	g_assert_true(g_queue_is_empty(t_hash_table_lookup(detached.codec_names, &STR_CONST_INIT("empty"))));
	g_assert_cmpint(clone->payload_type, ==, 8);
	g_assert_cmpint(clone->reverse_payload_type, ==, 96);
	g_assert_cmpint(clone->ptime, ==, 0);
	g_assert_null(clone->format_parameters.s);
	g_assert_nonnull(clone->codec_opts.s);
	g_assert_cmpint(clone->codec_opts.len, ==, 0);
	g_assert_cmpstr(((str *) clone->rtcp_fb.head->data)->s, ==, "nack");
	codec_store_cleanup(&detached);
	puts("PASS: codec snapshot preserved original lookup keys and ownership");
}

static struct codec_answer_payload test_answer_resolve(int payload_type, void *context) {
	if (payload_type != 0)
		return (struct codec_answer_payload) {0};
	return (struct codec_answer_payload) {
		.destination = context, .cn_payload_type = 13, .dtmf_payload_type = 101,
	};
}

static void test_prepared_answer_mapping(void) {
	struct call_media caller = { .type_id = MT_AUDIO, .protocol = &transport_protocols[PROTO_RTP_AVP] };
	struct call_media callee = { .type_id = MT_AUDIO, .protocol = &transport_protocols[PROTO_RTP_AVP] };
	codec_store_init(&caller.codecs, &caller);
	codec_store_init(&callee.codecs, &callee);
	rtp_payload_type *active_pcma = rtp_payload_type_dup(rtp_get_rfc_payload_type(8));
	rtp_payload_type *active_pcmu = rtp_payload_type_dup(rtp_get_rfc_payload_type(0));
	rtp_payload_type *cn = rtp_payload_type_dup(rtp_get_rfc_payload_type(13));
	rtp_payload_type *dtmf = rtp_payload_type_dup(&(rtp_payload_type) {
		.payload_type = 101, .encoding = STR_CONST_INIT("telephone-event"), .clock_rate = 8000, .channels = 1,
	});
	active_pcmu->for_transcoding = 1;
	codec_store_add_raw(&caller.codecs, active_pcma);
	codec_store_add_raw(&caller.codecs, cn);
	codec_store_add_raw(&caller.codecs, dtmf);
	codec_store_add_raw(&callee.codecs, active_pcmu);
	struct codec_store destination = {0}, source = {0};
	g_assert_true(codec_store_snapshot(&destination, &caller.codecs, &caller));
	g_assert_true(codec_store_snapshot(&source, &callee.codecs, &callee));
	rtp_payload_type *planned_pcma = rtp_payload_type_dup(active_pcma);
	sdp_ng_flags flags = { .opmode = OP_ANSWER, .single_codec = true };
	codec_store_answer_working(&destination, &source, &flags, (struct codec_store_args) {0},
			NULL, test_answer_resolve, planned_pcma);

	const int expected[] = {8, 13, 101};
	g_assert_cmpuint(destination.codec_prefs.length, ==, G_N_ELEMENTS(expected));
	const rtp_pt_list *node = destination.codec_prefs.head;
	for (size_t i = 0; i < G_N_ELEMENTS(expected); i++, node = node->next)
		g_assert_cmpint(node->data->payload_type, ==, expected[i]);
	g_assert_true(destination.codec_prefs.head->data != planned_pcma);
	payload_type_free(planned_pcma);
	g_assert_cmpint(destination.codec_prefs.head->data->payload_type, ==, 8);
	codec_store_cleanup(&destination);
	codec_store_cleanup(&source);
	g_assert_true(t_hash_table_lookup(caller.codecs.codecs, GINT_TO_POINTER(8)) == active_pcma);
	g_assert_true(t_hash_table_lookup(callee.codecs.codecs, GINT_TO_POINTER(0)) == active_pcmu);
	g_assert_true(caller.codecs.codec_prefs.tail->data == dtmf);
	codec_store_cleanup(&caller.codecs);
	codec_store_cleanup(&callee.codecs);
	puts("PASS: detached answer assembly used planned payloads without installing handlers");
}

static void test_answer_t38_destination(void) {
	struct codec_handler handler = {0};
	rtp_payload_type_copy(&handler.dest_pt, rtp_get_rfc_payload_type(0));
	struct media_player player = { .coder.handler = &handler };
	struct t38_gateway gateway = { .pcm_player = &player };
	struct call_media audio = { .type_id = MT_AUDIO, .t38_gateway = &gateway,
		.protocol = &transport_protocols[PROTO_RTP_AVP] };
	struct call_media image = { .type_id = MT_IMAGE, .protocol = &transport_protocols[PROTO_UDPTL] };
	codec_store_init(&audio.codecs, &audio);
	codec_store_init(&image.codecs, &image);
	rtp_payload_type *before = rtp_payload_type_dup(rtp_get_rfc_payload_type(8));
	codec_store_add_raw(&audio.codecs, before);
	codec_touched(&audio.codecs, before);
	sdp_ng_flags flags = { .opmode = OP_ANSWER };
	codec_store_answer(&audio.codecs, &image.codecs, &flags);
	g_assert_cmpuint(audio.codecs.codec_prefs.length, ==, 1);
	g_assert_cmpint(audio.codecs.codec_prefs.head->data->payload_type, ==, 0);
	g_assert_true(audio.codecs.codec_prefs.head->data != &handler.dest_pt);
	g_assert_true(is_codec_touched_rate(audio.codecs.tracker, 8000));
	codec_store_cleanup(&audio.codecs);
	codec_store_cleanup(&image.codecs);
	payload_type_clear(&handler.dest_pt);
	puts("PASS: synthetic T.38 response retained the player payload and tracker");
}

static void test_dtmf_route_policy(void) {
	call_t call = {0};
	struct call_monologue source = { .call = &call, .block_dtmf = BLOCK_DTMF_SILENCE };
	struct call_monologue sink = { .call = &call };
	struct codec_route_policy forward = {0}, reverse = {0};
	ML_SET(&source, DETECT_DTMF);
	ML_SET(&sink, INJECT_DTMF);

	codec_route_dtmf_policy(&forward, &source, &sink);
	codec_route_dtmf_policy(&reverse, &sink, &source);
	g_assert_true(forward.block_pcm_dtmf);
	g_assert_true(forward.block_dtmf);
	g_assert_true(forward.detect_pcm_dtmf);
	g_assert_true(forward.inject_dtmf);
	g_assert_true(forward.force_transcoding);
	g_assert_false(reverse.block_pcm_dtmf);
	g_assert_false(reverse.block_dtmf);
	g_assert_false(reverse.detect_pcm_dtmf);
	g_assert_false(reverse.inject_dtmf);
	g_assert_false(reverse.force_transcoding);

	source.block_dtmf = BLOCK_DTMF_OFF;
	source.dtmf_delay = 40;
	codec_route_dtmf_policy(&forward, &source, &sink);
	g_assert_true(forward.block_pcm_dtmf);
	g_assert_false(forward.block_dtmf);
	g_assert_true(forward.force_transcoding);

	codec_route_dtmf_policy(&forward, NULL, NULL);
	g_assert_false(forward.inject_dtmf);
	g_assert_false(forward.force_transcoding);
	puts("PASS: codec policy keeps DTMF blocking at source and injection at destination");
}

static void test_plan_dtmf_injection(void) {
	struct call_monologue detached[2] = {0}, live[2] = {0};
	struct call_media staged[2] = {0}, active[2] = {0};
	struct call_media *previous[] = { &active[0], &active[1] };
	for (unsigned int i = 0; i < G_N_ELEMENTS(staged); i++) {
		staged[i].type_id = MT_AUDIO;
		staged[i].protocol = &transport_protocols[PROTO_RTP_AVP];
		staged[i].monologue = &detached[i];
		active[i].monologue = &live[i];
		codec_store_init(&staged[i].codecs, &staged[i]);
	}
	struct stream_params section = { .rtp_endpoint.port = 18000 };
	struct codec_store incoming = {0};
	codec_store_init(&incoming, NULL);
	codec_store_add_raw(&incoming, rtp_payload_type_dup(rtp_get_rfc_payload_type(8)));
	bf_set(&section.sp_flags, SP_FLAG_RECV | SP_FLAG_SEND);
	sdp_ng_flags flags = { .opmode = OP_OFFER, .inject_dtmf = true, .audio_player = AP_OFF };
	struct codec_quota_vector usage = {0};

	g_assert_true(codec_plan_section(&usage, NULL, staged, previous, &incoming, &section, &flags, false));
	g_assert_true(ML_ISSET(&detached[0], INJECT_DTMF));
	g_assert_false(ML_ISSET(&detached[1], INJECT_DTMF));
	g_assert_false(ML_ISSET(&live[0], INJECT_DTMF));
	g_assert_false(ML_ISSET(&live[1], INJECT_DTMF));
	for (unsigned int i = 0; i < CODEC_QUOTA_CLASSES; i++)
		g_assert_cmpuint(usage.units[i], ==, 0);

	codec_store_cleanup(&incoming);
	for (unsigned int i = 0; i < G_N_ELEMENTS(staged); i++)
		codec_store_cleanup(&staged[i].codecs);
	puts("PASS: planned DTMF injection stays on the detached destination without charging a codec direction");
}

static void test_dtmf_rebuild_payload_peak(void) {
	struct call_monologue legs[2] = {0};
	struct call_media source = {
		.type_id = MT_AUDIO, .protocol = &transport_protocols[PROTO_RTP_AVP], .monologue = &legs[0],
	};
	struct call_media sink = {
		.type_id = MT_AUDIO, .protocol = &transport_protocols[PROTO_RTP_AVP], .monologue = &legs[1],
	};
	source.media_subscribers_ht = subscription_ht_new();
	codec_store_init(&source.codecs, &source);
	codec_store_init(&sink.codecs, &sink);
	codec_store_add_raw(&source.codecs, rtp_payload_type_dup(rtp_get_rfc_payload_type(8)));
	codec_store_add_raw(&sink.codecs, rtp_payload_type_dup(rtp_get_rfc_payload_type(18)));
	codec_handlers_update(&source, &sink);
	unsigned int g729 = 1U << CODEC_QUOTA_PCMA_TO_G729;
	g_assert_cmpuint(codec_media_conversion_classes(&source, &sink, &source.codecs), ==, g729);

	struct codec_direction_plan plan = {0};
	g_assert_true(codec_direction_plan_build(&plan, &source, &sink, (struct codec_route_policy) {0}));
	g_assert_cmpuint(codec_dtmf_sdp_new_classes(&plan, &source, &sink), ==, 0);
	codec_direction_plan_clear(&plan);

	rtp_payload_type *alternate = rtp_payload_type_dup(rtp_get_rfc_payload_type(8));
	alternate->payload_type = 96;
	codec_store_add_raw(&source.codecs, alternate);
	g_assert_true(codec_direction_plan_build(&plan, &source, &sink, (struct codec_route_policy) {0}));
	g_assert_cmpuint(codec_dtmf_sdp_new_classes(&plan, &source, &sink), ==, g729);
	codec_direction_plan_clear(&plan);
	codec_handlers_free(&source);
	codec_handlers_free(&sink);
	codec_store_cleanup(&source.codecs);
	codec_store_cleanup(&sink.codecs);
	t_hash_table_destroy(source.media_subscribers_ht);
	puts("PASS: DTMF rebuild peak kept a codec class moving to another payload");
}

static void test_handler_route_policy(void) {
	struct call_media source = { .type_id = MT_AUDIO };
	struct call_media sink = { .type_id = MT_AUDIO };
	codec_store_init(&source.codecs, &source);
	codec_store_init(&sink.codecs, &sink);
	rtp_payload_type *from_pcma = rtp_payload_type_dup(rtp_get_rfc_payload_type(8));
	rtp_payload_type *from_pcmu = rtp_payload_type_dup(rtp_get_rfc_payload_type(0));
	rtp_payload_type *to_pcma = rtp_payload_type_dup(from_pcma);
	rtp_payload_type *to_pcmu = rtp_payload_type_dup(from_pcmu);
	rtp_payload_type *to_dtmf = rtp_payload_type_dup(&(rtp_payload_type) {
		.payload_type = 101, .encoding = STR_CONST_INIT("telephone-event"), .clock_rate = 8000, .channels = 1,
	});
	from_pcma->ptime = from_pcmu->ptime = to_pcma->ptime = 20;
	to_pcmu->ptime = 40;
	codec_store_add_raw(&source.codecs, from_pcma);
	codec_store_add_raw(&source.codecs, from_pcmu);
	codec_store_add_raw(&sink.codecs, to_pcma);
	codec_store_add_raw(&sink.codecs, to_pcmu);
	codec_store_add_raw(&sink.codecs, to_dtmf);
	rtp_payload_type *preferred = NULL;
	GHashTable *recvs = codec_prepare_list(&source.codecs, &source, NULL);
	GHashTable *sinks = codec_prepare_list(&sink.codecs, &sink, &preferred);
	g_assert_true(preferred == to_pcma);
	struct codec_route_policy policy = {
		.sink = &sink.codecs, .supplemental_recvs = recvs, .supplemental_sinks = sinks,
		.preferred = preferred, .ptime_override = true, .player_on_transcoding = true,
	};
	struct codec_handler_route first = codec_plan_handler_route(from_pcma, &policy);
	g_assert_null(first.destination);
	g_assert_null(first.dtmf);
	g_assert_false(policy.use_player);
	struct codec_handler_route second = codec_plan_handler_route(from_pcmu, &policy);
	g_assert_true(second.destination == to_pcma);
	g_assert_null(second.dtmf);
	g_assert_true(policy.use_player);
	g_assert_true(policy.force_transcoding);
	struct codec_handler_route next = codec_plan_handler_route(from_pcma, &policy);
	g_assert_true(next.destination == to_pcma);
	g_assert_false(t_hash_table_is_set(source.codec_handlers));
	g_assert_false(t_hash_table_is_set(sink.codec_handlers));
	g_assert_cmpint(to_pcmu->ptime, ==, 40);
	g_hash_table_destroy(recvs);
	g_hash_table_destroy(sinks);
	codec_store_cleanup(&source.codecs);
	codec_store_cleanup(&sink.codecs);
	puts("PASS: RTP route planning kept payload order and propagated player policy");
}

static void test_unpublished_transcoder(int input_pt, int output_pt) {
	struct call_monologue origin = { .ssrc_hash = create_ssrc_hash_call() };
	struct call_media source = { .type_id = MT_AUDIO, .monologue = &origin };
	struct call_media peer = { .type_id = MT_AUDIO };
	const uint32_t ssrc = 0x12345678;
	struct ssrc_entry_call *entry = get_ssrc(ssrc, origin.ssrc_hash);
	g_assert_nonnull(entry);
	GHashTable *sequencers = g_hash_table_new_full(g_direct_hash, g_direct_equal, NULL, __seq_free);
	packet_sequencer_t *sequencer = g_slice_alloc0(sizeof(*sequencer));
	packet_sequencer_init(sequencer, (GDestroyNotify) __transcode_packet_free);
	g_hash_table_insert(sequencers, GINT_TO_POINTER(3), sequencer);
	entry->sequencers = sequencers;

	rtp_payload_type input = *rtp_get_rfc_payload_type(input_pt);
	rtp_payload_type output = *rtp_get_rfc_payload_type(output_pt);
	input.ptime = output.ptime = 20;
	if (input_pt == 18)
		input.format_parameters = STR_CONST_INIT("annexb=no");
	if (output_pt == 18)
		output.format_parameters = STR_CONST_INIT("annexb=no");
	g_autofree char *key = g_strdup_printf(STR_FORMAT " -> " STR_FORMAT,
			STR_FMT(&input.encoding_with_params), STR_FMT(&output.encoding_with_params));
	unsigned int count = g_hash_table_size(rtpe_codec_stats.ht);
	const struct codec_stats *prior = t_hash_table_lookup(rtpe_codec_stats, key);
	int prior_handlers = prior ? g_atomic_int_get(&prior->num_transcoders) : 0;

	rtp_payload_type unsupported = output;
	unsupported.ptime = 40;
	g_assert_null(codec_transcoder_prepare(&source, &peer, &input, &unsupported));
	unsupported = output;
	unsupported.codec_def = codec_find(&input.encoding, MT_AUDIO);
	g_assert_nonnull(unsupported.codec_def);
	g_assert_null(codec_transcoder_prepare(&source, &peer, &input, &unsupported));
	peer.buffer_delay = 10;
	g_assert_null(codec_transcoder_prepare(&source, &peer, &input, &output));
	peer.buffer_delay = 0;
	struct codec_handler *candidate = codec_transcoder_prepare(&source, &peer, &input, &output);
	g_assert_nonnull(candidate);
	g_assert_nonnull(candidate->ssrc_hash->precreat);
	g_assert_null(candidate->stats_entry);
	g_assert_null(candidate->stats_chain);
	g_assert_true(candidate->output_handler == candidate);
	g_assert_true(candidate->sink == &peer);
	g_assert_true(candidate->media == &source);
	g_assert_cmpint(candidate->source_pt.payload_type, ==, input_pt);
	g_assert_cmpint(candidate->dest_pt.payload_type, ==, output_pt);
	g_assert_true(candidate->source_pt.codec_def == codec_find(&input.encoding, MT_AUDIO));
	g_assert_true(candidate->dest_pt.codec_def == codec_find(&output.encoding, MT_AUDIO));
	g_assert_true(entry->sequencers == sequencers);
	codec_handler_free(&candidate);
	g_assert_null(candidate);
	g_assert_true(entry->sequencers == sequencers);
	g_assert_true(g_hash_table_lookup(sequencers, GINT_TO_POINTER(3)) == sequencer);
	g_assert_cmpuint(g_hash_table_size(rtpe_codec_stats.ht), ==, count);
	g_assert_true(t_hash_table_lookup(rtpe_codec_stats, key) == prior);
	if (prior)
		g_assert_cmpint(g_atomic_int_get(&prior->num_transcoders), ==, prior_handlers);

	candidate = codec_transcoder_prepare(&source, &peer, &input, &output);
	g_assert_nonnull(candidate);
	struct ssrc_entry *prepared_entry = candidate->ssrc_hash->precreat;
	codec_transcoder_publish(candidate);
	g_assert_null(entry->sequencers);
	struct codec_stats *published = candidate->stats_entry;
	g_assert_nonnull(published);
	g_assert_true(t_hash_table_lookup(rtpe_codec_stats, key) == published);
	g_assert_cmpint(g_atomic_int_get(&published->num_transcoders), ==, prior_handlers + 1);
	g_assert_true(candidate->ssrc_hash->precreat == prepared_entry);
	entry->sequencers = g_hash_table_new(g_direct_hash, g_direct_equal);
	GHashTable *successor = entry->sequencers;
	codec_transcoder_publish(candidate);
	g_assert_true(entry->sequencers == successor);
	g_assert_true(candidate->stats_entry == published);
	g_assert_cmpint(g_atomic_int_get(&published->num_transcoders), ==, prior_handlers + 1);
	codec_handler_free(&candidate);
	g_assert_cmpint(g_atomic_int_get(&published->num_transcoders), ==, prior_handlers);
	obj_put(&entry->h);
	free_ssrc_hash(&origin.ssrc_hash);
}

static void test_transcoder_destination(void) {
	struct call_monologue monologue = {0};
	struct call_media source = { .type_id = MT_AUDIO, .monologue = &monologue };
	struct call_media sink = { .type_id = MT_AUDIO };
	source.codec_handlers = codec_handlers_ht_new();
	rtp_payload_type *from = rtp_payload_type_dup(rtp_get_rfc_payload_type(8));
	from->ptime = 20;
	rtp_payload_type *target = rtp_payload_type_dup(&(rtp_payload_type) {
		.payload_type = 96, .encoding = STR_CONST_INIT("opus"), .clock_rate = 48000, .channels = 2,
		.ptime = 20, .bitrate = 32000, .format_parameters = STR_CONST_INIT("stereo=1; sprop-stereo=0"),
	});
	ensure_codec_def(target, &sink);
	g_assert_true(target->format.fmtp_parsed);
	g_assert_cmpint(target->format.parsed.opus.stereo_recv, ==, 1);
	g_assert_cmpint(target->format.parsed.opus.stereo_send, ==, -1);
	struct codec_handler *handler = __get_pt_handler(&source, from, &sink);
	rtp_payload_type planned = {0};
	codec_transcoder_destination(&planned, target, &handler->source_pt);
	g_assert_cmpint(planned.format.parsed.opus.stereo_recv, ==, -1);
	g_assert_cmpint(planned.format.parsed.opus.stereo_send, ==, 1);
	g_assert_cmpint(target->format.parsed.opus.stereo_recv, ==, 1);
	g_assert_false(codec_transcoder_reusable(handler, target, -1, false, -1, packet_decoded_fifo));
	__make_transcoder(handler, target, NULL, -1, false, -1);
	g_assert_cmpint(handler->dest_pt.format.parsed.opus.stereo_recv, ==, planned.format.parsed.opus.stereo_recv);
	g_assert_cmpint(handler->dest_pt.format.parsed.opus.stereo_send, ==, planned.format.parsed.opus.stereo_send);

	from->ptime = 40;
	target->ptime = 40;
	target->bitrate = 48000;
	codec_handlers_stop(&source.codec_handlers_store, &sink);
	g_assert_true(__get_pt_handler(&source, from, &sink) == handler);
	g_assert_true(codec_transcoder_reusable(handler, target, -1, false, -1, packet_decoded_fifo));
	__make_transcoder(handler, target, NULL, -1, false, -1);
	g_assert_cmpint(handler->dest_pt.ptime, ==, planned.ptime);
	g_assert_cmpint(handler->dest_pt.bitrate, ==, planned.bitrate);

	g_assert_false(codec_transcoder_reusable(handler, target, -1, true, -1, packet_decoded_fifo));
	codec_transcoder_destination(&planned, target, &handler->source_pt);
	__make_transcoder(handler, target, NULL, -1, true, -1);
	g_assert_cmpint(handler->dest_pt.ptime, ==, planned.ptime);
	g_assert_cmpint(handler->dest_pt.bitrate, ==, planned.bitrate);
	g_assert_cmpint(handler->dest_pt.format.parsed.opus.stereo_recv, ==, planned.format.parsed.opus.stereo_recv);

	__make_passthrough(handler, -1, -1);
	g_assert_cmpint(handler->dest_pt.payload_type, ==, from->payload_type);
	g_assert_cmpint(handler->dest_pt.ptime, ==, 20);
	g_assert_cmpint(from->ptime, ==, 40);
	payload_type_clear(&planned);
	payload_type_free(from);
	payload_type_free(target);
	codec_handlers_free(&source);
	puts("PASS: planned Opus destination matched creation, reuse and reset");
}

static void test_direction_plan(bool use_player) {
	struct call_monologue origin = {0}, destination = {0};
	struct call_media source = {
		.type_id = MT_AUDIO, .monologue = &origin, .protocol = &transport_protocols[PROTO_RTP_AVP],
	};
	struct call_media sink = {
		.type_id = MT_AUDIO, .monologue = &destination, .protocol = &transport_protocols[PROTO_RTP_AVP],
	};
	source.media_subscribers_ht = subscription_ht_new();
	codec_store_init(&source.codecs, &source);
	codec_store_init(&sink.codecs, &sink);
	rtp_payload_type *from_pcma = rtp_payload_type_dup(rtp_get_rfc_payload_type(8));
	rtp_payload_type *from_pcmu = rtp_payload_type_dup(rtp_get_rfc_payload_type(0));
	rtp_payload_type *to_pcma = rtp_payload_type_dup(from_pcma);
	rtp_payload_type *to_pcmu = rtp_payload_type_dup(from_pcmu);
	rtp_payload_type *unknown = rtp_payload_type_dup(&(rtp_payload_type) {
		.payload_type = 110, .encoding = STR_CONST_INIT("unknown-local-test"), .clock_rate = 16000, .channels = 1,
	});
	from_pcma->reverse_payload_type = 8;
	from_pcma->ptime = from_pcmu->ptime = to_pcma->ptime = 20;
	to_pcmu->ptime = 40;
	codec_store_add_raw(&source.codecs, from_pcma);
	codec_store_add_raw(&source.codecs, unknown);
	codec_store_add_raw(&source.codecs, from_pcmu);
	codec_store_add_raw(&sink.codecs, to_pcma);
	codec_store_add_raw(&sink.codecs, to_pcmu);
	MEDIA_SET(&sink, PTIME_OVERRIDE);

	struct codec_direction_plan plan = {0};
	sink.protocol = &transport_protocols[PROTO_UDPTL];
	g_assert_false(codec_direction_plan_build(&plan, &source, &sink, (struct codec_route_policy) {0}));
	g_assert_null(plan.routes);
	sink.protocol = &transport_protocols[PROTO_RTP_AVP];
	g_assert_true(codec_direction_plan_build(&plan, &source, &sink, (struct codec_route_policy) {
		.ptime_override = true, .player_on_transcoding = use_player,
	}));
	g_assert_true(plan.transcoding);
	g_assert_null(codec_direction_plan_resolve(110, &plan).destination);
	g_assert_true(t_hash_table_lookup(source.codecs.codecs, GINT_TO_POINTER(110)) == unknown);
	g_assert_cmpuint(source.codecs.codec_prefs.length, ==, 3);
	g_assert_cmpint(to_pcmu->ptime, ==, 40);
	g_assert_false(t_hash_table_is_set(source.codec_handlers));
	g_assert_false(MEDIA_ISSET(&sink, AUDIO_PLAYER));

	__auto_type player_setting = rtpe_config.use_audio_player;
	unsigned int buffer_length = rtpe_config.audio_buffer_length;
	rtpe_config.use_audio_player = use_player ? UAP_TRANSCODING : UAP_ON_DEMAND;
	rtpe_config.audio_buffer_length = 0;
	codec_handlers_update(&source, &sink);
	g_assert_cmpuint(source.codecs.codec_prefs.length, ==, plan.receiver.codec_prefs.length);
	g_assert_true(is_codec_touched_rate(source.codecs.tracker, 16000));
	g_assert_true(is_codec_touched_rate(plan.receiver.tracker, 16000));
	g_assert_nonnull(codec_handler_lookup(source.codec_handlers, 110, &sink));
	g_assert_cmpint(!!MEDIA_ISSET(&sink, AUDIO_PLAYER), ==, use_player);
	struct codec_answer_live_context live_context = { .source = &source, .sink = &sink };
	for (rtp_pt_list *node = plan.receiver.codec_prefs.head; node; node = node->next) {
		int pt = node->data->payload_type;
		struct codec_direction_entry *entry = g_hash_table_lookup(plan.routes, GINT_TO_POINTER(pt));
		struct codec_answer_payload live = codec_answer_live_resolve(pt, &live_context);
		struct codec_handler *handler = codec_handler_lookup(source.codec_handlers, pt, &sink);
		g_assert_nonnull(handler);
		g_assert_true(rtp_payload_type_eq_exact(entry->answer.destination, live.destination));
		g_assert_cmpint(entry->answer.destination->ptime, ==, live.destination->ptime);
		g_assert_cmpint(entry->answer.dtmf_payload_type, ==, live.dtmf_payload_type);
		g_assert_cmpint(entry->answer.cn_payload_type, ==, live.cn_payload_type);
		g_assert_cmpint(entry->answer.passthrough, ==, live.passthrough);
		g_assert_cmpint(entry->player, ==, handler->packet_decoded == packet_decoded_audio_player);
		g_assert_cmpint(entry->detect_pcm_dtmf, ==, handler->pcm_dtmf_detect);
	}
	struct codec_answer_payload pcma = codec_direction_plan_resolve(8, &plan);
	struct codec_answer_payload pcmu = codec_direction_plan_resolve(0, &plan);
	g_assert_cmpint(pcma.passthrough, ==, !use_player);
	g_assert_cmpint(pcmu.destination->payload_type, ==, use_player ? 8 : 0);
	if (!use_player) {
		to_pcmu->ptime = 60;
		struct codec_direction_plan reuse = {0};
		g_assert_true(codec_direction_plan_build(&reuse, &source, &sink,
				(struct codec_route_policy) { .ptime_override = true }));
		struct codec_answer_payload retained = codec_direction_plan_resolve(0, &reuse);
		g_assert_cmpint(retained.destination->ptime, ==, 40);
		g_assert_cmpint(to_pcmu->ptime, ==, 60);
		codec_handlers_update(&source, &sink);
		struct codec_answer_payload refreshed = codec_answer_live_resolve(0, &live_context);
		g_assert_cmpint(refreshed.destination->ptime, ==, retained.destination->ptime);
		codec_direction_plan_clear(&reuse);
	}
	rtpe_config.audio_buffer_length = buffer_length;
	rtpe_config.use_audio_player = player_setting;

	sdp_ng_flags flags = { .opmode = OP_ANSWER };
	codec_store_answer_working(&plan.sink, &plan.receiver, &flags, (struct codec_store_args) {0},
			NULL, codec_direction_plan_resolve, &plan);
	codec_store_answer(&sink.codecs, &source.codecs, &flags);
	g_assert_cmpuint(plan.sink.codec_prefs.length, ==, sink.codecs.codec_prefs.length);
	g_assert_cmpuint(plan.sink.codec_prefs.length, ==, use_player ? 1 : 2);
	const rtp_pt_list *live = sink.codecs.codec_prefs.head;
	for (const rtp_pt_list *node = plan.sink.codec_prefs.head; node; node = node->next, live = live->next)
		g_assert_true(rtp_payload_type_eq_exact(node->data, live->data));

	codec_handlers_free(&source);
	codec_handlers_free(&sink);
	codec_store_cleanup(&source.codecs);
	codec_store_cleanup(&sink.codecs);
	t_hash_table_destroy(source.media_subscribers_ht);
	codec_direction_plan_clear(&plan);
}

static void test_direction_opus_passthrough(void) {
	struct call_monologue origin = {0}, destination = {0};
	struct call_media source = {
		.type_id = MT_AUDIO, .monologue = &origin,
		.protocol = &transport_protocols[PROTO_RTP_AVP],
	};
	struct call_media sink = {
		.type_id = MT_AUDIO, .monologue = &destination,
		.protocol = &transport_protocols[PROTO_RTP_AVP],
	};
	source.media_subscribers_ht = subscription_ht_new();
	codec_store_init(&source.codecs, &source);
	codec_store_init(&sink.codecs, &sink);
	const rtp_payload_type opus = {
		.payload_type = 96, .encoding = STR_CONST_INIT("opus"), .clock_rate = 48000, .channels = 2,
		.ptime = 20,
	};
	codec_store_add_raw(&source.codecs, rtp_payload_type_dup(&opus));
	codec_store_add_raw(&sink.codecs, rtp_payload_type_dup(&opus));
	source.ptime = sink.ptime = 30;
	struct codec_direction_plan plan = {0};
	g_assert_true(codec_direction_plan_build(&plan, &source, &sink, (struct codec_route_policy) {0}));
	struct codec_answer_payload route = codec_direction_plan_resolve(96, &plan);
	g_assert_true(route.passthrough);
	g_assert_cmpint(plan.receiver.codec_prefs.head->data->ptime, ==, 30);
	g_assert_cmpint(source.codecs.codec_prefs.head->data->ptime, ==, 20);
	__auto_type player_setting = rtpe_config.use_audio_player;
	rtpe_config.use_audio_player = UAP_ON_DEMAND;
	codec_handlers_update(&source, &sink);
	rtpe_config.use_audio_player = player_setting;
	struct codec_handler *handler = codec_handler_lookup(source.codec_handlers, 96, &sink);
	g_assert_nonnull(handler);
	g_assert_cmpint(handler->dest_pt.ptime, ==, 20);
	g_assert_cmpint(route.destination->ptime, ==, handler->dest_pt.ptime);
	codec_handlers_free(&source);
	codec_handlers_free(&sink);
	codec_store_cleanup(&source.codecs);
	codec_store_cleanup(&sink.codecs);
	t_hash_table_destroy(source.media_subscribers_ht);
	codec_direction_plan_clear(&plan);
}

void luminor_test_codec_store_prepare(void) {
	struct call_media media = { .type_id = MT_AUDIO };
	struct codec_store staged = {0};
	codec_store_init(&media.codecs, &media);
	codec_store_init(&staged, &media);

	rtp_payload_type *active = rtp_payload_type_dup(rtp_get_rfc_payload_type(8));
	rtp_payload_type *offered = rtp_payload_type_dup(active);
	rtp_payload_type *accepted = rtp_payload_type_dup(rtp_get_rfc_payload_type(0));
	const rtp_payload_type dtmf_source = {
		.payload_type = 101, .encoding = STR_CONST_INIT("telephone-event"), .clock_rate = 8000, .channels = 1,
	};
	rtp_payload_type *dtmf = rtp_payload_type_dup(&dtmf_source);
	rtp_payload_type *dtmf_duplicate = rtp_payload_type_dup(dtmf);
	accepted->accepted = 1;
	dtmf_duplicate->payload_type = 102;
	codec_store_add_raw(&media.codecs, active);
	codec_store_add_raw(&staged, offered);
	codec_store_add_raw(&staged, accepted);
	codec_store_add_raw(&staged, dtmf);
	codec_store_add_raw(&staged, dtmf_duplicate);

	active->ptime = 20;
	media.ptime = 40;
	rtp_payload_type *preferred = NULL;
	GHashTable *supplemental = codec_prepare_list(&staged, &media, &preferred);
	g_assert_true(preferred == accepted);
	g_assert_true(__supp_payload_type(supplemental, 8000, "telephone-event") == dtmf);
	g_assert_cmpint(offered->ptime, ==, 40);
	g_assert_cmpint(accepted->ptime, ==, 40);
	g_assert_cmpint(dtmf->ptime, ==, 40);
	g_assert_cmpint(dtmf_duplicate->ptime, ==, 40);
	g_assert_cmpint(active->ptime, ==, 20);
	g_assert_cmpuint(media.codecs.codec_prefs.length, ==, 1);
	g_assert_true(t_hash_table_lookup(media.codecs.codecs, GINT_TO_POINTER(8)) == active);

	g_hash_table_destroy(supplemental);
	codec_store_cleanup(&staged);
	g_assert_cmpint(active->ptime, ==, 20);
	g_assert_true(t_hash_table_lookup(media.codecs.codecs, GINT_TO_POINTER(8)) == active);
	codec_store_cleanup(&media.codecs);
	puts("PASS: detached codec normalization preserved the active store");
	test_codec_store_population();
	test_codec_snapshot_remap();
	test_prepared_answer_mapping();
	test_answer_t38_destination();
	test_dtmf_route_policy();
	test_plan_dtmf_injection();
	test_dtmf_rebuild_payload_peak();
	test_handler_route_policy();
	test_unpublished_transcoder(8, 18);
	test_unpublished_transcoder(0, 18);
	test_unpublished_transcoder(18, 8);
	test_unpublished_transcoder(18, 0);
	puts("PASS: staged G.711/G.729 handlers preserved live sequencers and statistics");
	test_transcoder_destination();
	test_direction_plan(false);
	test_direction_plan(true);
	test_direction_opus_passthrough();
	puts("PASS: detached direction and SDP answer matched installed handlers");
	test_codec_negotiation(8, 18, false);
	test_codec_negotiation(0, 18, false);
	test_codec_negotiation(18, 0, false);
	test_codec_negotiation(8, 8, false);
	test_codec_negotiation(0, 0, false);
	test_codec_negotiation(8, 8, true);
	puts("PASS: planned offer and answer matched all four G.711/G.729 conversion directions");
	test_multisection_negotiation();
}
