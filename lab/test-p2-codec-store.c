/* Append this fixture to the candidate codec.c for the upstream test-transcode build. */
void luminor_test_codec_store_prepare(void);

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
}
