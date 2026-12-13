/* Appended to call.c only for the native test executable. */
#include "sdp.h"

void luminor_test_ng_media(void);
void luminor_test_media_graph_init(call_t *, struct call_monologue *legs[2]);
void luminor_test_media_graph_clear(call_t *);
void luminor_test_media_pair(struct call_monologue *sender, struct call_monologue *recipient,
		struct stream_params *, sdp_ng_flags *, GHashTable *mid_sender, GHashTable *mid_recipient,
		struct call_media *media[2], bool detached);

void luminor_test_media_graph_init(call_t *call, struct call_monologue *legs[2]) {
	call->tags = tags_ht_new();
	call->viabranches = tags_ht_new();
	call->labels = labels_ht_new();
	mutex_init(&call->buffer_lock);
	call_buffer_init(&call->buffer);
	rwlock_init(&call->master_lock);
	rwlock_lock_w(&call->master_lock);
	legs[0] = __monologue_create(call);
	legs[1] = __monologue_create(call);
}

void luminor_test_media_graph_clear(call_t *call) {
	rwlock_unlock_w(&call->master_lock);
	__call_free(call);
}

/* Both graphs are private to the fixture. The reference runs the live initializer. */
void luminor_test_media_pair(struct call_monologue *sender, struct call_monologue *recipient,
		struct stream_params *sp, sdp_ng_flags *flags, GHashTable *mid_sender, GHashTable *mid_recipient,
		struct call_media *media[2], bool detached)
{
	media[1] = __get_media(recipient, sp, flags, 0, mid_recipient);
	media[0] = __get_media(sender, sp, flags, 0, mid_sender);
	if (!call_get_media_subscription(media[1]->media_subscribers_ht, media[0]) &&
			!call_get_media_subscription(media[0]->media_subscribers_ht, media[1]))
		__subscribe_medias_both_ways(media[1], media[0]);
	if (!detached) {
		__media_init_from_flags(media[0], media[1], sp, flags);
		return;
	}
	__update_media_transport(media[1], media[0], sp, flags);
	__update_media_ptime(media[1], media[0], sp, flags);
	__update_media_id(media[1], media[0], sp, flags);
}

static void test_select_media_by_mid(void) {
	struct call_media first = { .type_id = MT_AUDIO, .index = 1, .media_id = STR_CONST_INIT("a") };
	struct call_media second = { .type_id = MT_AUDIO, .index = 2, .media_id = STR_CONST_INIT("b") };
	struct call_monologue ml = {
		.medias = medias_arr_new(),
		.media_ids = g_hash_table_new((GHashFunc) str_hash, (GEqualFunc) str_equal),
	};
	t_ptr_array_add(ml.medias, &first);
	t_ptr_array_add(ml.medias, &second);
	g_hash_table_insert(ml.media_ids, &first.media_id, &first);
	g_hash_table_insert(ml.media_ids, &second.media_id, &second);
	g_autoptr(GHashTable) planned = g_hash_table_new((GHashFunc) str_hash, (GEqualFunc) str_equal);
	g_autoptr(GHashTable) live = g_hash_table_new((GHashFunc) str_hash, (GEqualFunc) str_equal);
	const sdp_ng_flags flags = { .opmode = OP_OFFER };
	struct stream_params sp = { .index = 1, .type_id = MT_AUDIO, .media_id = STR_CONST_INIT("b") };
	struct media_selection reordered = call_select_media(&ml, &sp, 0, planned);
	g_assert_true(reordered.existing == &second);
	g_assert_cmpuint(reordered.index, ==, 2);
	g_assert_true(__get_media(&ml, &sp, &flags, 0, live) == reordered.existing);
	struct media_selection duplicate = call_select_media(&ml, &sp, 0, planned);
	g_assert_true(duplicate.existing == &first);
	g_assert_cmpint(duplicate.mid, ==, MEDIA_MID_SKIPPED);
	g_assert_true(__get_media(&ml, &sp, &flags, 0, live) == duplicate.existing);

	struct stream_params wrong_type = { .index = 1, .type_id = MT_IMAGE, .media_id = STR_CONST_INIT("a") };
	struct media_selection mismatch = call_select_media(&ml, &wrong_type, 2, planned);
	g_assert_cmpint(mismatch.mid, ==, MEDIA_MID_TYPE_MISMATCH);
	g_assert_true(mismatch.existing == &second);
	struct stream_params repeated = { .index = 1, .type_id = MT_AUDIO, .media_id = STR_CONST_INIT("a") };
	struct media_selection seen_mismatch = call_select_media(&ml, &repeated, 2, planned);
	g_assert_true(seen_mismatch.existing == &second);
	g_assert_cmpint(seen_mismatch.mid, ==, MEDIA_MID_SKIPPED);

	struct media_selection missing = call_select_media(NULL, &repeated, 3, planned);
	g_assert_null(missing.existing);
	g_assert_cmpuint(missing.index, ==, 3);
	g_assert_cmpuint(ml.medias->len, ==, 2);
	g_assert_true(g_hash_table_lookup(ml.media_ids, &first.media_id) == &first);
	g_hash_table_destroy(ml.media_ids);
	t_ptr_array_free(ml.medias, true);
}

static void test_select_media_after_mid_change(void) {
	call_t private_call = {0};
	mutex_init(&private_call.buffer_lock);
	call_buffer_init(&private_call.buffer);
	struct call_monologue legs[2] = {0};
	struct call_media media[2][2] = {0};
	GHashTable *trackers[2];
	for (unsigned int leg = 0; leg < G_N_ELEMENTS(legs); leg++) {
		legs[leg].medias = medias_arr_new();
		legs[leg].media_ids = g_hash_table_new((GHashFunc) str_hash, (GEqualFunc) str_equal);
		trackers[leg] = g_hash_table_new((GHashFunc) str_hash, (GEqualFunc) str_equal);
		for (unsigned int index = 0; index < G_N_ELEMENTS(media[leg]); index++) {
			struct call_media *entry = &media[leg][index];
			entry->call = &private_call;
			entry->monologue = &legs[leg];
			entry->type_id = MT_AUDIO;
			entry->index = index + 1;
			entry->media_id = index == 0 ? STR_CONST_INIT("a") : STR_CONST_INIT("b");
			t_ptr_array_add(legs[leg].medias, entry);
			g_hash_table_insert(legs[leg].media_ids, &entry->media_id, entry);
		}
	}
	struct stream_params first = { .index = 1, .type_id = MT_AUDIO, .media_id = STR_CONST_INIT("c") };
	struct stream_params second = { .index = 2, .type_id = MT_AUDIO, .media_id = STR_CONST_INIT("a") };
	const sdp_ng_flags offer = { .opmode = OP_OFFER };
	struct media_selection sender = call_select_media(&legs[0], &first, 0, trackers[0]);
	struct media_selection recipient = call_select_media(&legs[1], &first, 0, trackers[1]);
	g_assert_true(sender.existing == &media[0][0]);
	g_assert_true(recipient.existing == &media[1][0]);
	__update_media_id(recipient.existing, sender.existing, &first, &offer);
	sender = call_select_media(&legs[0], &second, 0, trackers[0]);
	recipient = call_select_media(&legs[1], &second, 0, trackers[1]);
	g_assert_cmpint(sender.mid, ==, MEDIA_MID_UNKNOWN);
	g_assert_true(sender.existing == &media[0][1]);
	g_assert_cmpint(recipient.mid, ==, MEDIA_MID_FOUND);
	g_assert_true(recipient.existing == &media[1][0]);
	for (unsigned int leg = 0; leg < G_N_ELEMENTS(legs); leg++) {
		g_hash_table_destroy(trackers[leg]);
		g_hash_table_destroy(legs[leg].media_ids);
		t_ptr_array_free(legs[leg].medias, true);
	}
	call_buffer_free(&private_call.buffer);
	mutex_destroy(&private_call.buffer_lock);
}

static void test_plan_rtp_media_context(void) {
	call_t call = {0};
	mutex_init(&call.buffer_lock);
	call_buffer_init(&call.buffer);
	struct call_monologue from = {0}, to = {0};
	struct call_media sender = { .call = &call, .monologue = &from, .type_id = MT_AUDIO,
		.type = STR_CONST_INIT("audio"), .protocol = &transport_protocols[PROTO_RTP_AVP] };
	struct call_media recipient = { .call = &call, .monologue = &to, .type_id = MT_AUDIO,
		.type = STR_CONST_INIT("audio"), .protocol = &transport_protocols[PROTO_RTP_AVP] };
	struct stream_params sdp = { .type_id = MT_AUDIO, .type = STR_CONST_INIT("audio"),
		.protocol = &transport_protocols[PROTO_RTP_AVP], .protocol_str = STR_CONST_INIT("RTP/AVP"),
		.ptime = 20 };
	sdp_ng_flags flags = { .opmode = OP_OFFER, .ptime = 30, .osrtp_offer = true };
	struct call_media pending_sender = { .protocol = sender.protocol };
	struct call_media pending_recipient = { .protocol = recipient.protocol };
	__update_media_transport(&pending_recipient, &pending_sender, &sdp, &flags);
	__update_media_ptime(&pending_recipient, &pending_sender, &sdp, &flags);
	g_assert_cmpint(sender.ptime, ==, 0);
	g_assert_true(recipient.protocol == &transport_protocols[PROTO_RTP_AVP]);
	__media_init_from_flags(&sender, &recipient, &sdp, &flags);
	g_assert_true(recipient.protocol == pending_recipient.protocol);
	g_assert_true(sender.protocol == pending_sender.protocol);
	g_assert_true(recipient.protocol == &transport_protocols[PROTO_RTP_SAVP_OSRTP]);
	g_assert_cmpint(recipient.ptime, ==, pending_recipient.ptime);
	g_assert_cmpint(sender.ptime, ==, pending_sender.ptime);
	g_assert_cmpint(recipient.ptime, ==, 30);
	g_assert_cmpint(sender.ptime, ==, 20);
	g_assert_true(MEDIA_ISSET(&pending_sender, PTIME_OVERRIDE));
	g_assert_true(MEDIA_ISSET(&pending_recipient, PTIME_OVERRIDE));

	flags = (sdp_ng_flags) { .opmode = OP_ANSWER };
	sdp.ptime = 40;
	pending_sender.protocol = &transport_protocols[PROTO_RTP_SAVP];
	__update_media_transport(&pending_recipient, &pending_sender, &sdp, &flags);
	__update_media_ptime(&pending_recipient, &pending_sender, &sdp, &flags);
	g_assert_true(pending_recipient.protocol == &transport_protocols[PROTO_RTP_AVP]);
	g_assert_cmpint(pending_recipient.ptime, ==, 30);
	g_assert_cmpint(pending_sender.ptime, ==, 20);

	flags.osrtp_accept_rfc = true;
	flags.rev_ptime = 10;
	pending_sender.protocol = &transport_protocols[PROTO_RTP_SAVP];
	pending_recipient.protocol = &transport_protocols[PROTO_RTP_SAVP_OSRTP];
	__update_media_transport(&pending_recipient, &pending_sender, &sdp, &flags);
	__update_media_ptime(&pending_recipient, &pending_sender, &sdp, &flags);
	g_assert_true(pending_recipient.protocol == &transport_protocols[PROTO_RTP_SAVP_OSRTP]);
	g_assert_cmpint(pending_recipient.ptime, ==, 30);
	g_assert_cmpint(pending_sender.ptime, ==, 10);
	call_buffer_free(&call.buffer);
	mutex_destroy(&call.buffer_lock);
}

static struct sdp_chopper *test_replace_sdp(str *body, struct call_monologue *leg,
		sdp_ng_flags *flags, int expected, bool publish)
{
	g_auto(sdp_sessions_q) sessions = {0};
	g_auto(sdp_rewrite) rewrite = {0};
	g_assert_cmpint(sdp_parse(body, &sessions, flags), ==, 0);
	struct sdp_chopper *chopper = sdp_chopper_new(body);
	const char *session_name = leg->sdp_session_name;
	GString *last_out_sdp = leg->last_out_sdp;
	unsigned long long version = leg->session_last_sdp_orig->version_num;
	g_assert_cmpint(sdp_prepare_replace(chopper, &sessions, leg, flags, &rewrite), ==, expected);
	g_assert_true(session_name == leg->sdp_session_name);
	g_assert_true(last_out_sdp == leg->last_out_sdp);
	g_assert_cmpuint(version, ==, leg->session_last_sdp_orig->version_num);
	if (publish)
		sdp_commit_replace(leg, &rewrite);
	return chopper;
}

static void test_sdp_render_state(void) {
	call_t call = {0};
	mutex_init(&call.buffer_lock);
	call_buffer_init(&call.buffer);
	sdp_origin origin = {
		.username = STR_CONST_INIT("confirmed"), .session_id = STR_CONST_INIT("17"),
		.version_num = ULLONG_MAX,
	};
	struct call_monologue leg = {
		.call = &call, .medias = medias_arr_new(), .session_last_sdp_orig = &origin,
		.last_out_sdp = g_string_new("previous checkpoint"),
	};
	struct call_media media = {0};
	stream_fd socket = {0};
	struct packet_stream stream = { .selected_sfd = &socket };
	t_queue_push_tail(&media.streams, &stream);
	/* The session header finds a usable stream, but its first m-line has no media. */
	t_ptr_array_add(leg.medias, NULL);
	t_ptr_array_add(leg.medias, &media);

	sdp_ng_flags flags = { .opmode = OP_OFFER, .ice_option = ICE_FORCE_RELAY,
		.replace_origin_full = true, .replace_sess_name = true };
	str bad = STR_CONST_INIT("v=0\r\no=new 42 5 IN IP4 127.0.0.1\r\ns=uncommitted\r\n"
			"c=IN IP4 127.0.0.1\r\nt=0 0\r\nm=audio 30000 RTP/AVP 8\r\n");
	struct sdp_chopper *chopper = test_replace_sdp(&bad, &leg, &flags, -1, false);
	g_assert_nonnull(strstr(chopper->output->str, "s=uncommitted\r\n"));
	g_assert_null(leg.sdp_session_name);
	g_assert_cmpuint(origin.version_num, ==, ULLONG_MAX);
	g_assert_cmpstr(leg.last_out_sdp->str, ==, "previous checkpoint");
	sdp_chopper_destroy(chopper);

	g_string_free(leg.last_out_sdp, TRUE);
	leg.last_out_sdp = NULL;
	origin.version_num = 19;
	str good = STR_CONST_INIT("v=0\r\no=new 42 5 IN IP4 127.0.0.1\r\ns=valid\r\n"
			"c=IN IP4 127.0.0.1\r\nt=0 0\r\n");
	chopper = test_replace_sdp(&good, &leg, &flags, 0, false);
	g_assert_nonnull(strstr(chopper->output->str, "o=confirmed 17 19 "));
	g_assert_null(leg.sdp_session_name);
	g_assert_null(leg.last_out_sdp);
	sdp_chopper_destroy(chopper);

	chopper = test_replace_sdp(&good, &leg, &flags, 0, true);
	g_assert_nonnull(strstr(chopper->output->str, "o=confirmed 17 19 "));
	g_assert_cmpstr(leg.sdp_session_name, ==, "valid");
	g_assert_cmpstr(leg.last_out_sdp->str, ==, chopper->output->str);
	sdp_chopper_destroy(chopper);

	str unchanged = STR_CONST_INIT("v=0\r\no=new 42 5 IN IP4 127.0.0.1\r\ns=other\r\n"
			"c=IN IP4 127.0.0.1\r\nt=0 0\r\n");
	chopper = test_replace_sdp(&unchanged, &leg, &flags, 0, true);
	g_assert_cmpstr(leg.last_out_sdp->str, ==, chopper->output->str);
	g_assert_cmpuint(origin.version_num, ==, 19);
	g_assert_nonnull(strstr(chopper->output->str, "s=valid\r\n"));
	sdp_chopper_destroy(chopper);

	flags.force_inc_sdp_ver = 1;
	chopper = test_replace_sdp(&unchanged, &leg, &flags, 0, true);
	g_assert_cmpuint(origin.version_num, ==, 20);
	g_assert_nonnull(strstr(chopper->output->str, "o=confirmed 17 20 "));
	g_assert_cmpstr(leg.last_out_sdp->str, ==, chopper->output->str);
	sdp_chopper_destroy(chopper);

	g_string_free(leg.last_out_sdp, TRUE);
	t_queue_clear(&media.streams);
	t_ptr_array_free(leg.medias, TRUE);
	call_buffer_free(&call.buffer);
	mutex_destroy(&call.buffer_lock);
}

void luminor_test_ng_media(void) {
	test_select_media_by_mid();
	test_select_media_after_mid_change();
	test_plan_rtp_media_context();
	test_sdp_render_state();
	puts("PASS: SDP rewrite committed metadata only on success");
	puts("PASS: NG media selection and RTP context matched applied media");
}
