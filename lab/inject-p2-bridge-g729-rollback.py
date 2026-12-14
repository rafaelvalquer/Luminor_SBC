"""Check private bridge-upgrade state after reversible failures in a lab daemon."""

import argparse
from pathlib import Path


def inject(source):
    text = source.read_text(encoding="utf-8")
    start = text.index("static const char *commit_bridge_upgrade(")
    end = text.index("\n#endif", start)
    region = text[start:end]

    def insert(anchor, value):
        nonlocal region
        if region.count(anchor) != 1:
            raise ValueError(f"Unexpected bridge-upgrade boundary: {anchor}")
        region = region.replace(anchor, value, 1)

    reserve = "\tif (!call_codec_direction_begin(call, projected))"
    insert(reserve, """	static int lab_fired;
	int lab_point = 0;
	if (!str_cmp(&call->callid, "p2-bridge-upgrade-first-fault"))
		lab_point = 1;
	else if (!str_cmp(&call->callid, "p2-bridge-upgrade-second-fault"))
		lab_point = 2;
	else if (!str_cmp(&call->callid, "p2-bridge-upgrade-quota-fault"))
		lab_point = 3;
	const struct codec_quota_reservation lab_lease = call->codec_direction->lease;
	const struct codec_direction_receipt lab_receipt = call->codec_direction->receipt;
	const struct deferred_codec_offer *lab_offer = call->codec_direction->deferred;
	const struct codec_handler *lab_handler[2], *lab_cache[2];
	const rtp_pt_list *lab_codecs[2];
	const stream_fd *lab_rtp[2], *lab_rtcp[2];
	const char *lab_sdp[2];
	const GString *lab_sdp_cache[2];
	for (unsigned int i = 0; i < G_N_ELEMENTS(media); i++) {
		lab_handler[i] = media[i]->codec_handlers_store.head->data;
		lab_cache[i] = g_atomic_pointer_get(&media[i]->codec_handler_cache);
		lab_codecs[i] = media[i]->codecs.codec_prefs.head;
		struct packet_stream *rtp = media[i]->streams.head->data;
		lab_rtp[i] = rtp->selected_sfd;
		lab_rtcp[i] = rtp->rtcp_sibling->selected_sfd;
		lab_sdp[i] = media[i]->monologue->last_in_sdp.s;
		lab_sdp_cache[i] = media[i]->monologue->last_out_sdp;
	}
""" + reserve)
    check = "\t\tif (!bridge_upgrade_applied(&legs[i], media[1 - i]))\n\t\t\tgoto rollback;"
    insert(check, check + """
		if (lab_point == (int) applied && g_atomic_int_compare_and_exchange(&lab_fired, 0, 1))
			goto rollback;
""")
    finish = "\tif (memcmp(&observed, &projected, sizeof(observed)) || !codec_quota_finish"
    insert(finish, """	if (lab_point == 3 && g_atomic_int_compare_and_exchange(&lab_fired, 0, 1)) {
		g_assert_true(!memcmp(&observed, &projected, sizeof(observed)));
		goto rollback;
	}
""" + finish)
    rollback = "\tcodec_quota_finish(&call->codec_direction->lease, NULL);\n\treturn"
    insert(rollback, """	g_assert_true(codec_quota_finish(&call->codec_direction->lease, NULL));
	if (lab_point && g_atomic_int_get(&lab_fired)) {
		const struct codec_quota_reservation *lease = &call->codec_direction->lease;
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
			g_assert_true(g_atomic_pointer_get(&media[i]->codec_handler_cache) == lab_cache[i]);
			g_assert_false(MEDIA_ISSET(media[i], TRANSCODING));
			g_assert_null(media[i]->rtcp_handler);
			g_assert_false(legs[i].subscription->attrs.transcoding);
			g_assert_false(legs[i].rtp_sink->attrs.transcoding);
			g_assert_false(legs[i].rtcp_sink->attrs.transcoding);
			g_assert_true(legs[i].rtp_sink->handler == legs[i].old_rtp_handler);
			g_assert_true(legs[i].rtcp_sink->handler == legs[i].old_rtcp_handler);
			g_assert_true(media[i]->monologue->last_in_sdp.s == lab_sdp[i]);
			g_assert_true(media[i]->monologue->last_out_sdp == lab_sdp_cache[i]);
			g_assert_null(legs[i].candidate->stats_entry);
		}
		ilog(LOG_NOTICE, "lab restored bridge upgrade at point %d", lab_point);
	}
	return""")
    source.write_text(text[:start] + region + text[end:], encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="disposable daemon/call_interfaces.c")
    inject(parser.parse_args().source)
