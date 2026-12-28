/* SPDX-License-Identifier: GPL-2.0-or-later */
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "media_ng.h"

#define REPLY(legs) "d6:result2:ok4:tagsd" legs "ee"
#define LEG(key, tag, medias) key "d3:tag" tag "6:mediasl" medias "ee"
#define PROFILE(proto, flags, streams) "d8:protocol" proto "5:flagsl" flags "e7:streamsl" streams "ee"
#define MEDIA(flags, streams) PROFILE("7:RTP/AVP", flags, streams)
#define STREAM(flags, port, p, b, e) "d5:flagsl" flags "e" port \
	"5:statsd7:packets" p "5:bytes" b "6:errors" e "ee"
#define RTP "3:RTP"
#define RTCP "4:RTCP"
#define PORT1 "10:local porti10000e"
#define PORT2 "10:local porti10002e"
#define ZERO STREAM(RTP, PORT1, "i0e", "i0e", "i0e")
#define A(media) LEG("1:A", "1:A", media)
#define B(media) LEG("1:B", "1:B", media)
#define ONE(stream) A(MEDIA("", stream))
#define POS STREAM(RTP, PORT2, "i2e", "i344e", "i1e")
#define MAX_WIRE "i9223372036854775807e"
#define C(p,b,e) { .packets = p, .bytes = b, .errors = e, .present = 1 }
#define AUDIO(codec, stream) "d4:type5:audio5:codec" codec \
	"8:protocol7:RTP/AVP5:flagsle7:streamsl" stream "ee"
#define AUDIO_NO_CODEC(stream) "d4:type5:audio8:protocol7:RTP/AVP5:flagsle7:streamsl" stream "ee"

static int check_codecs(const char *wire, const char *ingress, const char *egress)
{
	const str from = {"A", 1}, to = {"B", 1};
	struct luminor_received_audio_codec codecs[2];
	struct luminor_media_stats stats;
	bencode_buffer_t buffer;
	bencode_item_t *root;
	int rc = 1;

	memset(codecs, 0xa5, sizeof codecs);
	if (bencode_buffer_init(&buffer))
		return 1;
	root = bencode_decode_expect(&buffer, wire, (int)strlen(wire), BENCODE_DICTIONARY);
	if (root && luminor_media_from_ng(root, &from, &to, &stats) == 0) {
		luminor_media_codecs_from_ng(root, &from, &to, codecs);
		rc = strcmp(codecs[0].name, ingress) || strcmp(codecs[1].name, egress);
	}
	bencode_buffer_free(&buffer);
	return rc;
}

static int project(const char *wire, size_t len, const str *in, const str *out,
		struct luminor_media_stats *stats)
{
	bencode_buffer_t buffer;
	bencode_item_t *root;
	int rc = -1;

	if (len > 65535 || bencode_buffer_init(&buffer))
		return -1;
	root = bencode_decode_expect(&buffer, wire, (int)len, BENCODE_DICTIONARY);
	if (root && root->str_len == len)
		rc = luminor_media_from_ng(root, in, out, stats);
	bencode_buffer_free(&buffer);
	return rc;
}

static int matches(const struct luminor_media_stats *a, const struct luminor_media_stats *b)
{
	for (size_t i = 0; i < 4; i++) {
		const struct luminor_media_counters *x = &a->streams[i], *y = &b->streams[i];
		if (x->present != y->present || x->packets != y->packets ||
				x->bytes != y->bytes || x->errors != y->errors)
			return 0;
	}
	return 1;
}

static int check(const char *name, const char *wire, const str *in, const str *out,
		const struct luminor_media_stats *expected)
{
	struct luminor_media_stats result;
	unsigned char snapshot[sizeof(result)];
	int rc;

	memset(&result, 0xa5, sizeof(result));
	memcpy(snapshot, &result, sizeof(result));
	rc = project(wire, strlen(wire), in, out, &result);
	if (expected ? rc == 0 && matches(&result, expected) :
			rc < 0 && !memcmp(snapshot, &result, sizeof(result)))
		return 0;
	fprintf(stderr, "FAIL: %s\n", name);
	return 1;
}


static int check_window_branch(const char *wire, enum luminor_rtcp_window_kind kind, const str *branch, int reverse,
		int64_t epoch, int64_t next, uint32_t ingress, uint32_t egress)
{
	const str from = {"A", 1}, to = {"B", 1};
	struct luminor_rtcp_window got;
	unsigned char before[sizeof got];
	bencode_buffer_t buffer;
	bencode_item_t *root;
	int rc;

	memset(&got, 0xa5, sizeof got);
	memcpy(before, &got, sizeof got);
	if (bencode_buffer_init(&buffer))
		return 1;
	root = bencode_decode_expect(&buffer, wire, (int)strlen(wire), BENCODE_DICTIONARY);
	rc = luminor_rtcp_window_from_ng(root, kind, &from, &to, branch, reverse, &got);
	bencode_buffer_free(&buffer);
	if (epoch == 0)
		return !(rc < 0 && !memcmp(before, &got, sizeof got));
	return !(rc == 0 && got.epoch == epoch && got.next_epoch == next &&
			got.ingress == ingress && got.egress == egress && got.generation[0] == '1');
}

static int check_window(const char *wire, enum luminor_rtcp_window_kind kind, int reverse,
		int64_t epoch, int64_t next, uint32_t ingress, uint32_t egress)
{
	const str branch = {"br2", 3};
	return check_window_branch(wire, kind, kind == LUMINOR_RTCP_WINDOW_CUT ? NULL : &branch,
			reverse, epoch, next, ingress, egress);
}

static int offer_refusal_unit(void)
{
	static const struct {
		const char *wire;
		enum luminor_media_offer_refusal want;
	} cases[] = {
		{"d6:result5:error12:error-reason39:Codec transcoding session limit reachede",
		 LUMINOR_MEDIA_OFFER_TRANSCODING_QUOTA},
		{"d6:result5:error12:error-reason30:Codec conversion limit reachede",
		 LUMINOR_MEDIA_OFFER_TRANSCODING_QUOTA},
		{"d6:result5:error12:error-reason30:Parallel session limit reachede",
		 LUMINOR_MEDIA_OFFER_REFUSAL_NONE},
		{"d6:result2:ok12:error-reason39:Codec transcoding session limit reachede",
		 LUMINOR_MEDIA_OFFER_REFUSAL_NONE},
		{"d6:result10:load limit12:error-reason39:Codec transcoding session limit reachede",
		 LUMINOR_MEDIA_OFFER_REFUSAL_NONE},
		{"d6:result5:error12:error-reason30:Codec conversion limit reached12:error-reason30:Codec conversion limit reachede",
		 LUMINOR_MEDIA_OFFER_REFUSAL_NONE},
	};

	for (size_t i = 0; i < sizeof cases / sizeof cases[0]; i++) {
		bencode_buffer_t buffer;
		bencode_item_t *reply;
		int failed;

		if (bencode_buffer_init(&buffer))
			return 1;
		reply = bencode_decode_expect(&buffer, cases[i].wire,
				(int)strlen(cases[i].wire), BENCODE_DICTIONARY);
		failed = !reply || luminor_media_offer_refusal_from_ng(reply) != cases[i].want;
		bencode_buffer_free(&buffer);
		if (failed)
			return 1;
	}
	return luminor_media_offer_refusal_from_ng(NULL) != LUMINOR_MEDIA_OFFER_REFUSAL_NONE;
}

static int window_unit(void)
{
	const str branch = {"br2", 3}, other_branch = {"br1", 3};
	static const char opened[] =
		"d19:luminor_rtcp_answerd11:created_seci1700000000e12:created_useci15e5:epochi22e14:fro"
		"m_monologuei0e8:from_tag1:A10:generation32:1111111111111111111111111111111112:observed"
		"_seci1700000001e13:observed_useci20e12:to_monologuei7e6:to_tag1:B10:via_branch3:br2e6:"
		"result2:oke";
	static const char cut[] =
		"d18:luminor_rtcp_offerd5:epochi23e10:generation32:1111111111111111111111111111111112:o"
		"bserved_seci1700000002e13:observed_useci30e14:previous_epochi22ee6:result2:oke";
	static const char branched_cut[] =
		"d18:luminor_rtcp_offerd5:epochi23e10:generation32:1111111111111111111111111111111112:o"
		"bserved_seci1700000002e13:observed_useci30e14:previous_epochi22e10:via_branch3:br2e6:result2:oke";
	static const char closed[] =
		"d7:createdi1700000000e10:created_usi15e23:luminor_rtcp_closed_seci1700000002e24:lumino"
		"r_rtcp_closed_useci30e18:luminor_rtcp_epochi22e23:luminor_rtcp_generation32:1111111111"
		"11111111111111111111116:result2:oke";
	static const char bad_epoch[] =
		"d18:luminor_rtcp_offerd5:epochi22e10:generation32:1111111111111111111111111111111112:o"
		"bserved_seci1700000002e13:observed_useci30e14:previous_epochi22ee6:result2:oke";
	static const char bad_time[] =
		"d19:luminor_rtcp_answerd11:created_seci1700000000e12:created_useci15e5:epochi22e14:fro"
		"m_monologuei0e8:from_tag1:A10:generation32:1111111111111111111111111111111112:observed"
		"_seci1700000001e13:observed_useci1000000e12:to_monologuei7e6:to_tag1:B10:via_branch3:b"
		"r2e6:result2:oke";
	static const char bad_tag[] =
		"d19:luminor_rtcp_answerd11:created_seci1700000000e12:created_useci15e5:epochi22e14:fro"
		"m_monologuei0e8:from_tag1:A10:generation32:1111111111111111111111111111111112:observed"
		"_seci1700000001e13:observed_useci20e12:to_monologuei7e6:to_tag5:wrong10:via_branch3:br"
		"2e6:result2:oke";
	static const char bad_id[] =
		"d19:luminor_rtcp_answerd11:created_seci1700000000e12:created_useci15e5:epochi22e14:fro"
		"m_monologuei0e8:from_tag1:A10:generation32:1111111111111111111111111111111112:observed"
		"_seci1700000001e13:observed_useci20e12:to_monologuei4294967296e6:to_tag1:B10:via_branc"
		"h3:br2e6:result2:oke";
	static const char warning[] =
		"d7:createdi1700000000e10:created_usi15e23:luminor_rtcp_closed_seci1700000002e24:lumino"
		"r_rtcp_closed_useci30e18:luminor_rtcp_epochi22e23:luminor_rtcp_generation32:1111111111"
		"11111111111111111111116:result2:ok7:warning12:not measurede";

	if (check_window(opened, LUMINOR_RTCP_WINDOW_OPEN, 0, 22, 0, 0, 7) ||
			check_window(opened, LUMINOR_RTCP_WINDOW_OPEN, 1, 22, 0, 7, 0) ||
			check_window(cut, LUMINOR_RTCP_WINDOW_CUT, 0, 22, 23, 0, 0) ||
			check_window_branch(branched_cut, LUMINOR_RTCP_WINDOW_CUT, &branch, 0, 22, 23, 0, 0) ||
			check_window_branch(branched_cut, LUMINOR_RTCP_WINDOW_CUT, &other_branch, 0, 0, 0, 0, 0) ||
			check_window_branch(cut, LUMINOR_RTCP_WINDOW_CUT, &branch, 0, 0, 0, 0, 0) ||
			check_window(branched_cut, LUMINOR_RTCP_WINDOW_CUT, 0, 0, 0, 0, 0) ||
			check_window(closed, LUMINOR_RTCP_WINDOW_CLOSE, 0, 22, 0, 0, 0) ||
			check_window(bad_epoch, LUMINOR_RTCP_WINDOW_CUT, 0, 0, 0, 0, 0) ||
			check_window(bad_time, LUMINOR_RTCP_WINDOW_OPEN, 0, 0, 0, 0, 0) ||
			check_window(bad_tag, LUMINOR_RTCP_WINDOW_OPEN, 0, 0, 0, 0, 0) ||
			check_window(bad_id, LUMINOR_RTCP_WINDOW_OPEN, 0, 0, 0, 0, 0) ||
			check_window(warning, LUMINOR_RTCP_WINDOW_CLOSE, 0, 0, 0, 0, 0))
		return 1;
	puts("RTCP windows: positive, reverse orientation and invalid receipt controls passed");
	return 0;
}

static int unit(void)
{
	const str a = {"A", 1}, b = {"B", 1};
	const struct luminor_media_stats zero = {.streams = {C(0, 0, 0)}};
	const struct luminor_media_stats two = {.streams = {C(2, 344, 1)}};
	const struct luminor_media_stats max = {.streams = {C(INT64_MAX, 0, 0)}};
	const struct luminor_media_stats reversed = {
		.streams = {{0}, C(1, 8, 0), C(2, 344, 1)}
	};
	const char reversed_wire[] = REPLY(A(MEDIA("", POS))
		B(MEDIA("", STREAM(RTCP, "", "i1e", "i8e", "i0e"))));
	const struct { const char *name, *wire; } invalid[] = {
		{"error", "d6:result5:error4:tagsd" ONE(ZERO) "ee"},
		{"warning", "d6:result2:ok7:warning0:4:tagsd" ONE(ZERO) "ee"},
		{"error reason", "d6:result2:ok12:error-reason0:4:tagsd" ONE(ZERO) "ee"},
		{"missing result", "d4:tagsd" ONE(ZERO) "ee"},
		{"duplicate result", "d6:result2:ok6:result2:ok4:tagsd" ONE(ZERO) "ee"},
		{"missing tags", "d6:result2:oke"},
		{"no measurements", REPLY(A(MEDIA("", "")))},
		{"unrelated tag", REPLY(ONE(ZERO) LEG("1:C", "1:C", MEDIA("", POS)))},
		{"leg mismatch", REPLY(LEG("1:A", "1:B", MEDIA("", ZERO)))},
		{"duplicate leg", REPLY(ONE(ZERO) ONE(POS))},
		{"non-RTP profile", REPLY(A(PROFILE("5:udptl", "", ZERO)))},
		{"media mux", REPLY(A(MEDIA("8:rtcp-mux", ZERO)))},
		{"mixed stream", REPLY(ONE(STREAM(RTP RTCP, "", "i1e", "i8e", "i0e")))},
		{"no role", REPLY(ONE(STREAM("6:filled", "", "i1e", "i8e", "i0e")))},
		{"missing stats", REPLY(ONE("d5:flagsl3:RTPee"))},
		{"missing counter", REPLY(ONE("d5:flagsl3:RTPe5:statsd7:packetsi0e5:bytesi0eee"))},
		{"duplicate counter", REPLY(ONE("d5:flagsl3:RTPe5:statsd7:packetsi0e7:packetsi3e5:bytesi0e6:errorsi0eee"))},
		{"counter type", REPLY(ONE(STREAM(RTP, "", "1:1", "i8e", "i0e")))},
		{"negative counter", REPLY(ONE(STREAM(RTP, "", "i0e", "i8e", "i-1e")))},
		{"wire overflow", REPLY(ONE(STREAM(RTP, "", "i9223372036854775808e", "i0e", "i0e")))},
		{"sum overflow", REPLY(ONE(STREAM(RTP, PORT1, MAX_WIRE, "i0e", "i0e") POS))},
		{"repeated port", REPLY(ONE(POS POS))},
		{"missing port when aggregating", REPLY(ONE(STREAM(RTP, "", "i0e", "i0e", "i0e") POS))},
		{"invalid port", REPLY(ONE(STREAM(RTP, "10:local porti65536e", "i1e", "i8e", "i0e")))},
	};
	int failures = 0;
	char budget_wire[40000];
	size_t pos = 1;

	failures += check("reversed explicit legs", reversed_wire, &b, &a, &reversed);
	failures += check("equal legs", reversed_wire, &a, &a, NULL);
	failures += check("measured zero and anonymous peer",
			REPLY(ONE(ZERO) LEG("12:<untagged 1>", "0:", MEDIA("", POS))), &a, &b, &zero);
	failures += check("sum disjoint streams", REPLY(A(MEDIA("", ZERO) MEDIA("", POS))),
			&a, &b, &two);
	failures += check("maximum valid counter",
			REPLY(ONE(STREAM(RTP, "", MAX_WIRE, "i0e", "i0e"))), &a, &b, &max);
	for (size_t i = 0; i < sizeof(invalid) / sizeof(invalid[0]); i++)
		failures += check(invalid[i].name, invalid[i].wire, &a, &b, NULL);

	/* Decoded irrelevant dictionary entries also consume the projection budget. */
	budget_wire[0] = 'd';
	for (size_t i = 0; i < 4200; i++) {
		memcpy(budget_wire + pos, "1:x0:", 5);
		pos += 5;
	}
	strcpy(budget_wire + pos, REPLY(ONE(ZERO)) + 1);
	failures += check("visit budget", budget_wire, &a, &b, NULL);
	if (!failures)
		puts("PASS: native NG counters and negative controls");
	return failures != 0;
}

int main(int argc, char **argv)
{
	char wire[65536];
	struct luminor_media_stats result;
	size_t len;
	FILE *file;
	str in, out;

	if (argc == 1) {
		int failed = unit() || window_unit() || offer_refusal_unit() ||
			check_codecs(REPLY(A(AUDIO("9:PCMA/8000", POS))
				B(AUDIO("12:opus/48000/2", POS))), "PCMA/8000", "opus/48000/2") ||
			check_codecs(REPLY(A(AUDIO("9:PCMA/8000", ZERO))
				B(AUDIO("12:opus/48000/2", POS))), "", "opus/48000/2") ||
			check_codecs(REPLY(A(AUDIO("9:PCMA/8000", POS)
				AUDIO("12:opus/48000/2", STREAM(RTP, PORT1, "i1e", "i10e", "i0e")))
				B(AUDIO("12:opus/48000/2", POS))), "", "opus/48000/2") ||
			check_codecs(REPLY(A(AUDIO("9:PCMA/8000", POS)
				AUDIO_NO_CODEC(STREAM(RTP, PORT1, "i1e", "i10e", "i0e")))
				B(AUDIO("12:opus/48000/2", POS))), "", "opus/48000/2") ||
			check_codecs(REPLY(A(AUDIO("11:PCMA|x/8000", POS))
				B(AUDIO("12:opus/48000/2", POS))), "", "opus/48000/2");
		puts(failed ? "FAIL: native media codec and offer refusal controls" :
				"PASS: native media codec and offer refusal controls");
		return failed;
	}
	if (argc != 2 && argc != 4) {
		fprintf(stderr, "usage: %s [reply.bencode [ingress-tag egress-tag]]\n", argv[0]);
		return 2;
	}
	in.s = argc == 4 ? argv[2] : "from_tag";
	out.s = argc == 4 ? argv[3] : "to_tag";
	in.len = (int)strlen(in.s);
	out.len = (int)strlen(out.s);
	file = fopen(argv[1], "rb");
	if (!file)
		return 1;
	len = fread(wire, 1, sizeof(wire), file);
	int read_failed = ferror(file);
	if (fclose(file) || read_failed || len == sizeof(wire) ||
			project(wire, len, &in, &out, &result) < 0)
		return 1;
	for (size_t i = 0; i < 4; i++) {
		struct luminor_media_counters *c = &result.streams[i];
		if (i)
			putchar('|');
		if (c->present)
			printf("%" PRId64 "|%" PRId64 "|%" PRId64, c->packets, c->bytes, c->errors);
		else
			fputs("-|-|-", stdout);
	}
	putchar('\n');
	return 0;
}
