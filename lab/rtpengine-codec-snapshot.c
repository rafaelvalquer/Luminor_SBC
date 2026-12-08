/* Prototype linked only into the native codec planning tests. */
static rtp_payload_type *codec_snapshot_payload(const rtp_payload_type *src) {
	rtp_payload_type *copy = g_slice_alloc(sizeof(*copy));
	*copy = *src;
	copy->prefs_link = NULL;
	copy->rtcp_fb = (GQueue) G_QUEUE_INIT;
	for (const GList *entry = src->rtcp_fb.head; entry; entry = entry->next)
		g_queue_push_tail(&copy->rtcp_fb, str_dup(entry->data));

	str *fields[] = {
		&copy->encoding, &copy->encoding_parameters, &copy->encoding_with_params,
		&copy->encoding_with_full_params, &copy->format_parameters, &copy->codec_opts,
	};
	for (size_t i = 0; i < G_N_ELEMENTS(fields); i++) {
		if (fields[i]->s)
			str_init_dup_str(fields[i], fields[i]);
	}
	return copy;
}

/* The caller keeps src stable. The result owns its payloads, but borrows media
 * and the codec definitions. An invalid index leaves dst unchanged.
 */
bool codec_store_snapshot(struct codec_store *dst, const struct codec_store *src, struct call_media *media);

bool codec_store_snapshot(struct codec_store *dst, const struct codec_store *src,
		struct call_media *media) {
	if (dst == src)
		return false;

	struct codec_store copy = {0};
	codec_store_init(&copy, media);
	g_autoptr(GHashTable) payloads = g_hash_table_new(g_direct_hash, g_direct_equal);
	for (const rtp_pt_list *entry = src->codec_prefs.head; entry; entry = entry->next) {
		rtp_payload_type *pt = entry->data;
		if (!pt || pt->prefs_link != entry || g_hash_table_contains(payloads, pt))
			goto fail;
		rtp_payload_type *clone = codec_snapshot_payload(pt);
		t_queue_push_tail(&copy.codec_prefs, clone);
		clone->prefs_link = copy.codec_prefs.tail;
		g_hash_table_insert(payloads, pt, clone);
		if (entry == src->supp_link)
			copy.supp_link = clone->prefs_link;
	}
	if (src->supp_link && !copy.supp_link)
		goto fail;

	GHashTableIter iter;
	void *key, *value;
	if (src->codecs.ht) {
		g_hash_table_iter_init(&iter, src->codecs.ht);
		while (g_hash_table_iter_next(&iter, &key, &value)) {
			rtp_payload_type *clone = g_hash_table_lookup(payloads, value);
			if (value && !clone)
				goto fail;
			t_hash_table_insert(copy.codecs, key, clone);
		}
	}
	else
		codecs_ht_destroy_ptr(&copy.codecs);

	if (src->codec_names.ht) {
		g_hash_table_iter_init(&iter, src->codec_names.ht);
		while (g_hash_table_iter_next(&iter, &key, &value)) {
			GQueue *numbers = value;
			if (!numbers)
				goto fail;
			t_hash_table_insert(copy.codec_names, str_dup(key), g_queue_copy(numbers));
		}
	}
	else
		codec_names_ht_destroy_ptr(&copy.codec_names);

#ifdef WITH_TRANSCODING
	if (src->tracker) {
		copy.tracker->all_touched = src->tracker->all_touched;
		g_hash_table_iter_init(&iter, src->tracker->touched);
		while (g_hash_table_iter_next(&iter, &key, &value))
			g_hash_table_insert(copy.tracker->touched, key, value);
	}
	else
		codec_tracker_destroy(&copy.tracker);
#endif
	copy.strip_all = src->strip_all;
	copy.strip_full = src->strip_full;
	codec_store_cleanup(dst);
	*dst = copy;
	return true;

fail:
	codec_store_cleanup(&copy);
	return false;
}
