"""Instrument RTPengine SDP preparation on a disposable patched source tree."""

import argparse
from pathlib import Path


def replace_once(contents, anchor, replacement):
    if contents.count(anchor) != 1:
        raise ValueError(f"Expected exactly one anchor matching {anchor!r}")
    return contents.replace(anchor, replacement, 1)


def instrument(source):
    formatter = source / "daemon/sdp.c"
    interface = source / "daemon/call_interfaces.c"
    sdp = formatter.read_text(encoding="utf-8")
    ng = interface.read_text(encoding="utf-8")

    first_media_search = "\t\t// look for first usable (non-rejected, non-empty) packet stream"
    fault = """		if (flags->opmode == OP_OFFER
				&& !str_cmp(&flags->call_id, "p2-prepared-two-sections")
				&& !str_cmp(&session->session_name, "reject prepared SDP")) {
			err = "lab formatter failure";
			goto error;
		}

"""
    sdp = replace_once(sdp, first_media_search, fault + first_media_search)
    append_prepared = """		if (prepared_sdp)
			g_string_append_len(chopper->output, prepared_sdp->str, prepared_sdp->len);
"""
    compare = """		if (prepared_sdp) {
			g_auto(sdp_rewrite) reference = {0};
			g_assert_cmpint(sdp_prepare_replace(chopper, &parsed, to_ml, &flags, &reference), ==, 0);
			g_assert_true(g_string_equal(chopper->output, prepared_sdp));
			g_assert_cmpint(rewrite.has_origin, ==, reference.has_origin);
			g_assert_cmpuint(rewrite.origin_version, ==, reference.origin_version);
			g_assert_cmpint(str_cmp_str(&rewrite.session_name, &reference.session_name), ==, 0);
			if (rewrite.last_out_sdp || reference.last_out_sdp)
				g_assert_true(rewrite.last_out_sdp && reference.last_out_sdp
						&& g_string_equal(rewrite.last_out_sdp, reference.last_out_sdp));
			ilog(LOG_NOTICE, "lab verified prepared SDP with %u sections", streams.length);
		}
"""
    ng = replace_once(ng, append_prepared, compare)
    formatter.write_text(sdp, encoding="utf-8")
    interface.write_text(ng, encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="disposable RTPengine source tree")
    instrument(parser.parse_args().source)
