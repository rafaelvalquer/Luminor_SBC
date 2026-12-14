"""Verify codec graph identity after a partial exchange in a disposable daemon."""

import argparse
from pathlib import Path


EXCHANGE = """	for (unsigned int i = 0; i < G_N_ELEMENTS(changes); i++) {
		codec_bridge_exchange(&changes[i]);
		if (!bridge_change_applied(&changes[i], media[1 - i], direction_payload(codecs[i]))) {
"""
ROLLBACK = """			for (unsigned int j = i + 1; j > 0; j--)
				codec_bridge_exchange(&changes[j - 1]);
			return false;
"""


def replace_once(contents, target, replacement):
    if contents.count(target) != 1:
        raise ValueError(f"Unexpected bridge exchange boundary: {target}")
    return contents.replace(target, replacement, 1)


def instrument(source):
    contents = source.read_text(encoding="utf-8")
    capture = """	static int lab_fired;
	const str *call_id = &media[0]->call->callid;
	int lab_leg = -1;
	if (!str_cmp(call_id, "p2-bridge-codec-swap-fault-1"))
		lab_leg = 0;
	else if (!str_cmp(call_id, "p2-bridge-codec-swap-fault-2"))
		lab_leg = 1;
	struct codec_store lab_codecs[2];
	codec_handlers_ht lab_tables[2];
	codec_handlers_q lab_owned[2];
	struct codec_handler *lab_cache[2], *lab_handler[2];
	struct ssrc_hash *lab_ssrc[2];
	stream_fd *lab_sockets[2][2];
	struct packet_stream *lab_rtp[2];
	GString *lab_sdp_cache[2];
	const char *lab_sdp_input[2];
	struct rtp_stats *lab_stats[2];
	for (unsigned int i = 0; i < G_N_ELEMENTS(media); i++) {
		lab_codecs[i] = media[i]->codecs;
		lab_tables[i] = media[i]->codec_handlers;
		lab_owned[i] = media[i]->codec_handlers_store;
		lab_cache[i] = g_atomic_pointer_get(&media[i]->codec_handler_cache);
		lab_handler[i] = lab_owned[i].head->data;
		lab_ssrc[i] = lab_handler[i]->ssrc_hash;
		lab_rtp[i] = media[i]->streams.head->data;
		lab_sockets[i][0] = lab_rtp[i]->selected_sfd;
		lab_sockets[i][1] = lab_rtp[i]->rtcp_sibling->selected_sfd;
		lab_sdp_cache[i] = media[i]->monologue->last_out_sdp;
		lab_sdp_input[i] = media[i]->monologue->last_in_sdp.s;
		lab_stats[i] = g_hash_table_lookup(lab_rtp[i]->rtp_stats, GINT_TO_POINTER(direction_payload(codecs[i])));
	}
"""
    fault = EXCHANGE.replace(
        "\t\tif (!bridge_change",
        "\t\tbool lab_fault = lab_leg == (int) i && g_atomic_int_compare_and_exchange(&lab_fired, 0, 1);\n"
        "\t\tif (lab_fault) {\n"
        "\t\t\tg_assert_true(media[i]->codec_handlers.ht != lab_tables[i].ht);\n"
        "\t\t\tg_assert_true(media[i]->codecs.codecs.ht != lab_codecs[i].codecs.ht);\n"
        "\t\t}\n"
        "\t\tif (lab_fault || !bridge_change",
    )
    verify = """			if (lab_fault) {
				for (unsigned int leg = 0; leg < G_N_ELEMENTS(media); leg++) {
					const struct call_media *active = media[leg];
					g_assert_true(active->codecs.codecs.ht == lab_codecs[leg].codecs.ht);
					g_assert_true(active->codecs.codec_prefs.head == lab_codecs[leg].codec_prefs.head);
					g_assert_true(active->codec_handlers.ht == lab_tables[leg].ht);
					g_assert_true(active->codec_handlers_store.head == lab_owned[leg].head);
					g_assert_true(active->codec_handlers_store.head->data == lab_handler[leg]);
					g_assert_true(lab_handler[leg]->ssrc_hash == lab_ssrc[leg]);
					g_assert_true(g_atomic_pointer_get(&active->codec_handler_cache) == lab_cache[leg]);
					g_assert_true(active->streams.head->data == lab_rtp[leg]);
					g_assert_true(lab_rtp[leg]->selected_sfd == lab_sockets[leg][0]);
					g_assert_true(lab_rtp[leg]->rtcp_sibling->selected_sfd == lab_sockets[leg][1]);
					g_assert_true(active->monologue->last_out_sdp == lab_sdp_cache[leg]);
					g_assert_true(active->monologue->last_in_sdp.s == lab_sdp_input[leg]);
					g_assert_true(g_hash_table_lookup(lab_rtp[leg]->rtp_stats,
							GINT_TO_POINTER(direction_payload(codecs[leg]))) == lab_stats[leg]);
				}
				ilog(LOG_NOTICE, "lab restored bridge codecs after leg %u", i + 1);
			}
"""
    contents = replace_once(contents, EXCHANGE, capture + fault)
    contents = replace_once(contents, ROLLBACK, ROLLBACK.replace("\t\t\treturn false;", verify + "\t\t\treturn false;"))
    source.write_text(contents, encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="disposable daemon/call_interfaces.c")
    instrument(parser.parse_args().source)
