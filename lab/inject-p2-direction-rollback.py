"""Check queue and negotiation identity after faults in a disposable daemon build."""

import argparse
from pathlib import Path


def replace_once(contents, anchor, replacement):
    if contents.count(anchor) != 1:
        raise ValueError(f"Expected exactly one source boundary matching {anchor!r}")
    return contents.replace(anchor, replacement, 1)


def instrument(source):
    contents = source.read_text(encoding="utf-8")
    marker = "struct deferred_codec_offer {\n"
    contents = replace_once(contents, marker, marker + "\tbool lab_faulted;\n")
    marker = "\tg_auto(direction_changes) changes = {0};\n"
    contents = replace_once(contents, marker, "\tconst struct codec_quota_reservation lab_lease = state->lease;\n" + marker)
    marker = "\tfor (unsigned int i = 0; i < G_N_ELEMENTS(changes); i++) {\n"
    contents = replace_once(contents, marker, """	int lab_stage = -1;
	if (generation == 3 && !offer->lab_faulted) {
		if (!str_cmp(&flags->call_id, "p2-direction-fault-first"))
			lab_stage = 0;
		else if (!str_cmp(&flags->call_id, "p2-direction-fault-second"))
			lab_stage = 1;
	}
	sink_handler_q lab_original[2];
	const struct sink_handler *lab_sink[2] = {0};
	const struct streamhandler *lab_handler[2] = {0};
	const struct codec_handler *lab_codec[2] = {0};
	const struct ssrc_hash *lab_ssrc_hash[2] = {0};
	const struct call_monologue *lab_legs[] = { dialogue.sender, dialogue.recipient };
	const char *lab_input[2];
	GString *lab_cache[2];
	unsigned long long lab_version[2];
	bool lab_send[2], lab_recv[2];
	stream_fd *lab_rtp[2], *lab_rtcp[2];
	for (unsigned int i = 0; i < G_N_ELEMENTS(changes); i++) {
		lab_original[i] = changes[i].rtp->rtp_sinks;
		if (lab_original[i].head) {
			lab_sink[i] = lab_original[i].head->data;
			lab_handler[i] = lab_sink[i]->handler;
		}
		struct call_media *media = changes[i].media;
		if (MEDIA_ISSET(media, TRANSCODING)) {
			const rtp_payload_type *pt = media->codecs.codec_prefs.head->data;
			lab_codec[i] = codec_handler_lookup(media->codec_handlers, pt->payload_type, changes[1 - i].media);
			g_assert_nonnull(lab_codec[i]);
			lab_ssrc_hash[i] = lab_codec[i]->ssrc_hash;
		}
		lab_input[i] = lab_legs[i]->last_in_sdp.s;
		lab_cache[i] = lab_legs[i]->last_out_sdp;
		lab_version[i] = lab_legs[i]->session_last_sdp_orig->version_num;
		lab_send[i] = MEDIA_ISSET(changes[i].media, SEND);
		lab_recv[i] = MEDIA_ISSET(changes[i].media, RECV);
		lab_rtp[i] = changes[i].rtp->selected_sfd;
		lab_rtcp[i] = changes[i].rtp->rtcp_sibling->selected_sfd;
	}
	const struct codec_direction_receipt lab_receipt = state->receipt;
""" + marker)
    marker = "		if (!direction_change_applied(&changes[i], transmit[i], transmit[1 - i])) {\n"
    contents = replace_once(contents, marker,
                            "		if (!direction_change_applied(&changes[i], transmit[i], transmit[1 - i])\n"
                            "				|| lab_stage == (int) i) {\n"
                            "			if (lab_stage == (int) i) {\n"
                            "				g_assert_true(changes[i].swap_sinks);\n"
                            "				g_assert_true(changes[i].rtp->rtp_sinks.head != lab_original[i].head);\n"
                            "			}\n")
    marker = '\t\t\treturn "Could not commit media direction";'
    contents = replace_once(contents, marker, """			if (lab_stage == (int) i) {
				for (unsigned int j = 0; j < G_N_ELEMENTS(changes); j++) {
					const sink_handler_q *restored = &changes[j].rtp->rtp_sinks;
					g_assert_true(restored->head == lab_original[j].head);
					g_assert_true(restored->tail == lab_original[j].tail);
					g_assert_cmpuint(restored->length, ==, lab_original[j].length);
					if (restored->head) {
						g_assert_true(restored->head->data == lab_sink[j]);
						g_assert_nonnull(lab_handler[j]);
						g_assert_true(restored->head->data->handler == lab_handler[j]);
					}
					if (lab_codec[j]) {
						struct call_media *media = changes[j].media;
						const rtp_payload_type *pt = media->codecs.codec_prefs.head->data;
						const struct codec_handler *codec = codec_handler_lookup(
								media->codec_handlers, pt->payload_type, changes[1 - j].media);
						g_assert_true(codec == lab_codec[j]);
						g_assert_true(codec->ssrc_hash == lab_ssrc_hash[j]);
					}
					g_assert_cmpint(!!MEDIA_ISSET(changes[j].media, SEND), ==, lab_send[j]);
					g_assert_cmpint(!!MEDIA_ISSET(changes[j].media, RECV), ==, lab_recv[j]);
					g_assert_true(changes[j].rtp->selected_sfd == lab_rtp[j]);
					g_assert_true(changes[j].rtp->rtcp_sibling->selected_sfd == lab_rtcp[j]);
					g_assert_true(lab_legs[j]->last_in_sdp.s == lab_input[j]);
					g_assert_nonnull(lab_cache[j]);
					g_assert_true(lab_legs[j]->last_out_sdp == lab_cache[j]);
					g_assert_cmpuint(lab_legs[j]->session_last_sdp_orig->version_num, ==, lab_version[j]);
				}
				g_assert_true(state->deferred == offer);
				g_assert_cmpuint(state->transaction, ==, generation);
				g_assert_cmpuint(state->receipt.generation, ==, lab_receipt.generation);
				g_assert_true(state->receipt.sdp == lab_receipt.sdp);
				g_assert_true(state->receipt.fingerprint == lab_receipt.fingerprint);
				g_assert_true(state->lease.pool == lab_lease.pool && state->lease.pending == lab_lease.pending);
				g_assert_true(!memcmp(&state->lease.committed, &lab_lease.committed, sizeof(lab_lease.committed)));
				g_assert_true(!memcmp(&state->lease.held, &lab_lease.held, sizeof(lab_lease.held)));
				offer->lab_faulted = true;
				ilog(LOG_NOTICE, "lab restored direction after leg %u", i + 1);
			}
""" + marker)
    source.write_text(contents, encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="disposable daemon/call_interfaces.c")
    args = parser.parse_args()
    instrument(args.source)
