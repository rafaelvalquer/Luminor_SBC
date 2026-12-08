/* Directional planning prototype linked only into the native test executable. */
struct codec_direction_entry {
	struct codec_answer_payload answer;
	rtp_payload_type *source;
	int raw_dtmf;
	bool player;
	bool detect_pcm_dtmf;
};

struct codec_direction_plan {
	struct codec_store receiver;
	struct codec_store sink;
	GHashTable *routes;
	GHashTable *inactive;
	bool transcoding;
};

static void codec_direction_entry_free(void *ptr) {
	struct codec_direction_entry *entry = ptr;
	payload_type_destroy(&entry->answer.destination);
	payload_type_destroy(&entry->source);
	g_free(entry);
}

static void codec_direction_plan_clear(struct codec_direction_plan *plan) {
	g_clear_pointer(&plan->routes, g_hash_table_destroy);
	g_clear_pointer(&plan->inactive, g_hash_table_destroy);
	codec_store_cleanup(&plan->receiver);
	codec_store_cleanup(&plan->sink);
	plan->transcoding = false;
}

static void codec_direction_prepare_transcode(struct codec_direction_entry *entry,
		const struct codec_handler *previous, const rtp_payload_type *source,
		const struct codec_handler_route *route, bool player)
{
	const rtp_payload_type *requested = route->destination;
	int dtmf = !player && route->dtmf ? route->dtmf->payload_type : -1;
	int cn = !player && route->cn ? route->cn->payload_type : -1;
	int (*decode)(decoder_t *, AVFrame *, void *, void *) = player
		? packet_decoded_audio_player : packet_decoded_fifo;
	bool reuse = codec_transcoder_reusable(previous, requested, dtmf, route->detect_pcm_dtmf, cn, decode);
	rtp_payload_type *destination;
	if (reuse)
		destination = codec_snapshot_payload(&previous->dest_pt);
	else {
		destination = g_slice_new0(rtp_payload_type);
		codec_transcoder_destination(destination, requested, source);
	}
	if (entry->answer.destination)
		payload_type_free(entry->answer.destination);
	entry->answer = (struct codec_answer_payload) {
		.destination = destination,
		.cn_payload_type = cn,
		.dtmf_payload_type = dtmf == -1 && route->real_dtmf ? route->real_dtmf->payload_type : dtmf,
	};
	entry->player = player;
	entry->detect_pcm_dtmf = route->detect_pcm_dtmf;
	entry->raw_dtmf = dtmf;
}

/* The caller holds the real call lock and passes an empty plan and the initial policy.
 * Stores and output descriptors belong to the plan. Handler lookups are read-only.
 */
static bool codec_direction_plan_build_after(struct codec_direction_plan *plan,
		struct call_media *receiver, struct call_media *sink, struct codec_route_policy policy,
		const struct codec_direction_plan *pending)
{
	if (plan->routes || !receiver->monologue || !sink->monologue
			|| !proto_is_rtp(receiver->protocol) || !proto_is_rtp(sink->protocol))
		return false;
	if (!codec_store_snapshot(&plan->receiver, &receiver->codecs, receiver)
			|| !codec_store_snapshot(&plan->sink, &sink->codecs, sink))
		goto fail;

	plan->routes = g_hash_table_new_full(g_direct_hash, g_direct_equal, NULL, codec_direction_entry_free);
	plan->inactive = g_hash_table_new_full(g_direct_hash, g_direct_equal, NULL, codec_direction_entry_free);
	policy.sink = &plan->sink;
	policy.preferred = NULL;
	policy.supplemental_sinks = codec_prepare_list(&plan->sink, sink, &policy.preferred);
	policy.supplemental_recvs = codec_prepare_list(&plan->receiver, receiver, NULL);
	bool valid = true;
	for (rtp_pt_list *node = plan->receiver.codec_prefs.head; node; node = node->next) {
		rtp_payload_type *pt = node->data;
		void *key = GINT_TO_POINTER(pt->payload_type);
		if (g_hash_table_contains(plan->routes, key)) {
			valid = false;
			break;
		}
		const struct codec_handler *previous = NULL;
		struct codec_handler view = {0};
		const struct codec_direction_entry *planned = pending && pending->routes
			? g_hash_table_lookup(pending->routes, key) : NULL;
		if (!planned && pending && pending->inactive)
			planned = g_hash_table_lookup(pending->inactive, key);
		if (planned) {
			view.source_pt = *planned->source;
			view.dest_pt = *planned->answer.destination;
			view.transcoder = !planned->answer.passthrough;
			view.handler_func = planned->source->codec_def && planned->source->codec_def->dtmf
				? handler_func_dtmf : handler_func_transcode;
			view.packet_decoded = planned->player ? packet_decoded_audio_player : packet_decoded_fifo;
			view.dtmf_payload_type = planned->raw_dtmf;
			view.cn_payload_type = planned->answer.cn_payload_type;
			view.pcm_dtmf_detect = planned->detect_pcm_dtmf;
			previous = &view;
		}
		else if (t_hash_table_is_set(receiver->codec_handlers))
			previous = codec_handler_lookup(receiver->codec_handlers, pt->payload_type, sink);
		if (previous && !rtp_payload_type_eq_exact(pt, &previous->source_pt))
			previous = NULL;
		g_autoptr(rtp_payload_type) new_source = previous ? NULL : rtp_payload_type_dup(pt);
		const rtp_payload_type *source = previous ? &previous->source_pt : new_source;
		struct codec_handler_route route = codec_plan_handler_route(pt, &policy);
		struct codec_direction_entry *entry = g_new0(struct codec_direction_entry, 1);
		entry->source = codec_snapshot_payload(source);
		g_hash_table_insert(plan->routes, key, entry);
		if (!route.destination) {
			entry->answer = (struct codec_answer_payload) {
				.destination = rtp_payload_type_dup(source),
				.dtmf_payload_type = route.dtmf ? route.dtmf->payload_type : -1,
				.cn_payload_type = route.cn ? route.cn->payload_type : -1,
				.passthrough = true,
			};
			continue;
		}
		if (!codec_def_supported(source->codec_def) || !codec_def_supported(route.destination->codec_def)) {
			valid = false;
			break;
		}
		rtp_payload_type *reverse = t_hash_table_lookup(plan->sink.codecs,
				GINT_TO_POINTER(route.destination->payload_type));
		if (reverse) {
			if (!route.destination->bitrate)
				route.destination->bitrate = reverse->bitrate;
			if (!route.destination->codec_opts.len) {
				str_free_dup(&route.destination->codec_opts);
				str_init_dup_str(&route.destination->codec_opts, &reverse->codec_opts);
			}
		}
		codec_direction_prepare_transcode(entry, previous, source, &route, policy.use_player);
		plan->transcoding = true;
	}
	g_hash_table_destroy(policy.supplemental_recvs);
	g_hash_table_destroy(policy.supplemental_sinks);
	if (!valid)
		goto fail;
	if (!plan->transcoding)
		return true;

	for (rtp_pt_list *node = plan->receiver.codec_prefs.head; node; ) {
		rtp_payload_type *pt = node->data;
		void *key = GINT_TO_POINTER(pt->payload_type);
		struct codec_direction_entry *entry = g_hash_table_lookup(plan->routes, key);
		if (!codec_def_supported(pt->codec_def)) {
			g_hash_table_steal(plan->routes, key);
			g_hash_table_insert(plan->inactive, key, entry);
			codec_touched(&plan->receiver, pt);
			node = __codec_store_delete_link(node, &plan->receiver);
			continue;
		}
		if (entry->answer.passthrough && policy.use_player && policy.preferred
				&& codec_def_supported(entry->answer.destination->codec_def)) {
			/* The live post-pass starts from a freshly assigned passthrough handler. */
			struct codec_handler_route player_route = { .destination = policy.preferred };
			codec_direction_prepare_transcode(entry, NULL, entry->source, &player_route, true);
		}
		node = node->next;
	}
	return true;

fail:
	codec_direction_plan_clear(plan);
	return false;
}

static bool codec_direction_plan_build(struct codec_direction_plan *plan,
		struct call_media *receiver, struct call_media *sink, struct codec_route_policy policy)
{
	return codec_direction_plan_build_after(plan, receiver, sink, policy, NULL);
}

static struct codec_answer_payload codec_direction_plan_resolve(int pt, void *context) {
	struct codec_direction_plan *plan = context;
	struct codec_direction_entry *entry = g_hash_table_lookup(plan->routes, GINT_TO_POINTER(pt));
	return entry ? entry->answer : (struct codec_answer_payload) {0};
}
