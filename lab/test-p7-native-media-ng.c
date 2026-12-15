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

	if (argc == 1)
		return unit();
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
