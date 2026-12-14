"""Check bridge-transition rollback and paced packets in a lab daemon."""

import argparse
from pathlib import Path


def inject(source):
    text = source.read_text(encoding="utf-8")
    start = text.index("static const char *commit_bridge_transition(")
    end = text.index("\n#endif", start)
    region = text[start:end]

    def insert(anchor, value):
        nonlocal region
        if region.count(anchor) != 1:
            raise ValueError(f"Unexpected bridge-upgrade boundary: {anchor}")
        region = region.replace(anchor, value, 1)

    reserve = "\tif (!call_codec_direction_begin(call, conversion))"
    insert(reserve, """	static int lab_fired;
	int lab_point = 0;
	if (!str_cmp(&call->callid, "p2-bridge-upgrade-first-fault")
			|| !str_cmp(&call->callid, "p2-bridge-return-first-fault"))
		lab_point = 1;
	else if (!str_cmp(&call->callid, "p2-bridge-upgrade-second-fault")
			|| !str_cmp(&call->callid, "p2-bridge-return-second-fault"))
		lab_point = 2;
	else if (!str_cmp(&call->callid, "p2-bridge-upgrade-quota-fault")
			|| !str_cmp(&call->callid, "p2-bridge-return-quota-fault"))
		lab_point = 3;
	const struct codec_quota_reservation lab_lease = call->codec_direction->lease;
	const struct codec_direction_receipt lab_receipt = call->codec_direction->receipt;
	const struct deferred_codec_offer *lab_offer = call->codec_direction->deferred;
	const struct codec_handler *lab_handler[2], *lab_cache[2];
	const struct ssrc_hash *lab_handler_ssrc[2];
	const struct streamhandler *lab_rtp_handler[2], *lab_rtcp_handler[2];
	uint64_t lab_epoch[2];
	const rtp_pt_list *lab_codecs[2];
	const stream_fd *lab_rtp[2], *lab_rtcp[2];
	const char *lab_sdp[2];
	const GString *lab_sdp_cache[2];
	for (unsigned int i = 0; i < G_N_ELEMENTS(media); i++) {
		lab_handler[i] = media[i]->codec_handlers_store.head->data;
		lab_handler_ssrc[i] = lab_handler[i]->ssrc_hash;
		lab_cache[i] = g_atomic_pointer_get(&media[i]->codec_handler_cache);
		lab_epoch[i] = atomic64_get_na(&media[i]->codec_output_epoch);
		lab_rtp_handler[i] = legs[i].rtp_sink->handler;
		lab_rtcp_handler[i] = legs[i].rtcp_sink->handler;
		lab_codecs[i] = media[i]->codecs.codec_prefs.head;
		struct packet_stream *rtp = media[i]->streams.head->data;
		lab_rtp[i] = rtp->selected_sfd;
		lab_rtcp[i] = rtp->rtcp_sibling->selected_sfd;
		lab_sdp[i] = media[i]->monologue->last_in_sdp.s;
		lab_sdp_cache[i] = media[i]->monologue->last_out_sdp;
	}
""" + reserve)
    check = "\t\tif (!bridge_codec_transition_applied(&legs[i], media[1 - i], upgrade))\n\t\t\tgoto rollback;"
    insert(check, check + """
		if (lab_point == (int) applied && g_atomic_int_compare_and_exchange(&lab_fired, 0, 1))
			goto rollback;
""")
    finish = "\tif (memcmp(&observed, projected, sizeof(observed)) || !codec_quota_finish"
    insert(finish, """	if (lab_point == 3 && g_atomic_int_compare_and_exchange(&lab_fired, 0, 1)) {
		g_assert_true(!memcmp(&observed, projected, sizeof(observed)));
		goto rollback;
	}
""" + finish)
    rollback = "\tcodec_quota_finish(lease, NULL);\n\treturn"
    insert(rollback, """	g_assert_true(codec_quota_finish(lease, NULL));
	if (lab_point && g_atomic_int_get(&lab_fired)) {
		g_assert_true(lease->pool == lab_lease.pool && !lease->pending);
		g_assert_true(!memcmp(&lease->committed, &lab_lease.committed, sizeof(lease->committed)));
		g_assert_true(!memcmp(&lease->held, &lab_lease.held, sizeof(lease->held)));
		g_assert_true(call->codec_direction->deferred == lab_offer);
		g_assert_true(call->codec_direction->receipt.sdp == lab_receipt.sdp);
		g_assert_true(call->codec_direction->receipt.fingerprint == lab_receipt.fingerprint);
		g_assert_cmpuint(call->codec_direction->receipt.generation, ==, lab_receipt.generation);
		for (unsigned int i = 0; i < G_N_ELEMENTS(media); i++) {
			struct packet_stream *rtp = media[i]->streams.head->data;
			g_assert_true(rtp->selected_sfd == lab_rtp[i]);
			g_assert_true(rtp->rtcp_sibling->selected_sfd == lab_rtcp[i]);
			g_assert_true(media[i]->codecs.codec_prefs.head == lab_codecs[i]);
			g_assert_true(media[i]->codec_handlers_store.head->data == lab_handler[i]);
			g_assert_true(lab_handler[i]->ssrc_hash == lab_handler_ssrc[i]);
			g_assert_true(g_atomic_pointer_get(&media[i]->codec_handler_cache) == lab_cache[i]);
			g_assert_true(atomic64_get_na(&media[i]->codec_output_epoch) == lab_epoch[i]);
			g_assert_cmpint(!!MEDIA_ISSET(media[i], TRANSCODING), ==, !upgrade);
			g_assert_true(media[i]->rtcp_handler == (upgrade ? NULL : rtcp_transcode_handler));
			g_assert_cmpint(!!legs[i].subscription->attrs.transcoding, ==, !upgrade);
			g_assert_cmpint(!!legs[i].rtp_sink->attrs.transcoding, ==, !upgrade);
			g_assert_cmpint(!!legs[i].rtcp_sink->attrs.transcoding, ==, !upgrade);
			g_assert_true(legs[i].rtp_sink->handler == lab_rtp_handler[i]);
			g_assert_true(legs[i].rtcp_sink->handler == lab_rtcp_handler[i]);
			g_assert_true(media[i]->monologue->last_in_sdp.s == lab_sdp[i]);
			g_assert_true(media[i]->monologue->last_out_sdp == lab_sdp_cache[i]);
			g_assert_null(legs[i].candidate->stats_entry);
		}
		ilog(LOG_NOTICE, "lab restored codec transition at point %d", lab_point);
	}
	return""")
    text = text[:start] + region + text[end:]
    prepare = """	if (!prepare_bridge_codec_leg(&legs[0], media[0], media[1], codecs[0], codecs[1], upgrade)
			|| !prepare_bridge_codec_leg(&legs[1], media[1], media[0], codecs[1], codecs[0], upgrade))"""
    if text.count(prepare) != 1:
        raise ValueError("Unexpected candidate preparation boundary")
    text = text.replace(prepare, """	static int lab_handler_faulted;
	if (!prepare_bridge_codec_leg(&legs[0], media[0], media[1], codecs[0], codecs[1], upgrade))
		return "Could not prepare bridge codecs";
	if (!str_cmp(&call->callid, "p2-bridge-return-handler-prep-fault")
			&& g_atomic_int_compare_and_exchange(&lab_handler_faulted, 0, 1)) {
		ilog(LOG_NOTICE, "lab rejected preparation after first bridge handler");
		return "Could not prepare bridge codecs";
	}
	if (!prepare_bridge_codec_leg(&legs[1], media[1], media[0], codecs[1], codecs[0], upgrade))""")
    render = """	codec_store_cleanup(&advertised);
	if (render_error)
		return "Error rewriting SDP";"""
    if text.count(render) != 1:
        raise ValueError("Unexpected bridge SDP preparation boundary")
    text = text.replace(render, render + """
	static int lab_render_faulted;
	const char *lab_call = offer ? "p2-bridge-return-answer-prep-fault" : "p2-bridge-return-offer-prep-fault";
	if (!str_cmp(&flags->call_id, lab_call) && g_atomic_int_compare_and_exchange(&lab_render_faulted, 0, 1)) {
		ilog(LOG_NOTICE, "lab rejected a prepared %s SDP", offer ? "answer" : "offer");
		return "Error rewriting SDP";
	}
""")
    source.write_text(text, encoding="utf-8")


def delay_paced_packet(daemon):
    codec = daemon / "codec.c"
    text = codec.read_text(encoding="utf-8")
    anchor = 'send:\n\tilogs(transcoding, LOG_DEBUG, "Scheduling to send RTP packet'
    if text.count(anchor) != 1:
        raise ValueError("Unexpected RTP pacing boundary")
    codec.write_text(text.replace(anchor, """send:
	if (!str_cmp(&mp->media->call->callid, "p2-bridge-return-queued") && ntohs(mp->rtp->seq_num) == 200) {
		timeval_add_usec(&p->ttq_entry.when, 600000);
		ilog(LOG_NOTICE, "lab delayed a transcoded RTP packet");
	}
	ilogs(transcoding, LOG_DEBUG, "Scheduling to send RTP packet"""), encoding="utf-8")
    player = daemon / "media_player.c"
    text = player.read_text(encoding="utf-8")
    anchor = "\tif (cp->check_codec_epoch && cp->codec_output_epoch != atomic64_get_na(&st->sink->media->codec_output_epoch))\n\t\tgoto out;"
    if text.count(anchor) != 1:
        raise ValueError("Unexpected paced send boundary")
    player.write_text(text.replace(anchor, """	if (cp->check_codec_epoch && cp->codec_output_epoch != atomic64_get_na(&st->sink->media->codec_output_epoch)) {
		if (!str_cmp(&st->call->callid, "p2-bridge-return-queued"))
			ilog(LOG_NOTICE, "lab dropped the retired paced packet");
		goto out;
	}"""), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="disposable daemon/call_interfaces.c")
    parser.add_argument("--paced-output", action="store_true", help="schedule one old packet for after the return")
    args = parser.parse_args()
    inject(args.source)
    if args.paced_output:
        delay_paced_packet(args.source.parent)
