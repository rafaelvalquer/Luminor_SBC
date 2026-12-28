/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "media_observation.h"

#include <assert.h>
#include <stdio.h>
#include <string.h>

#define GENERATION "0123456789abcdef0123456789abcdef"
#define CALL "0000000000000000000000000000000000000000000000000000000000000000"
#define SESSION "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"

static const struct luminor_media_observation event = {
	.node = "fixture-node",
	.generation = GENERATION,
	.logical_call = CALL,
	.attempt = 2,
	.observed_us = INT64_C(1797340000123456),
	.ng_session_sha256 = SESSION,
	.branch = "br2",
	.stats = {.streams = {
		{.packets = 8, .bytes = 1376, .errors = 0, .present = 1},
		{.present = 1},
		{.present = 0},
		{.packets = 1, .bytes = 8, .errors = 0, .present = 1},
	}},
};

static void rejects(const struct luminor_media_observation *bad)
{
	char out[LUMINOR_MEDIA_LINE_SIZE] = "unchanged";

	assert(luminor_media_format_m1(bad, out, sizeof out) == -1);
	assert(strcmp(out, "unchanged") == 0);
}

static void offer_refusal_limits(void)
{
	static const char expected[] = "mf1|fixture-node|" GENERATION "|" CALL "|2|1797340000|123456|transcoding_quota\n";
	struct luminor_media_observation observation = {
		.node = "fixture-node", .generation = GENERATION, .logical_call = CALL,
		.attempt = 2, .observed_us = INT64_C(1797340000123456),
		.offer_refusal = LUMINOR_MEDIA_OFFER_TRANSCODING_QUOTA,
	};
	char out[LUMINOR_MEDIA_LINE_SIZE] = "unchanged";

	assert(luminor_media_format(&observation, out, sizeof expected - 1) == -1);
	assert(strcmp(out, "unchanged") == 0);
	assert(luminor_media_format(&observation, out, sizeof expected) == (int)sizeof expected - 1);
	assert(strcmp(out, expected) == 0);
	observation.stats.streams[0].present = 1;
	assert(luminor_media_format(&observation, out, sizeof out) == -1);
	observation.stats.streams[0].present = 0;
	observation.ng_session_sha256[0] = 'a';
	assert(luminor_media_format(&observation, out, sizeof out) == -1);
	assert(strcmp(out, expected) == 0);
}

static void quality_limits(void)
{
	struct luminor_media_observation observation = event;
	char m1[LUMINOR_MEDIA_LINE_SIZE], out[LUMINOR_MEDIA_LINE_SIZE] = "unchanged";
	int len;

	memset(observation.node, 'n', sizeof observation.node - 1);
	memset(observation.branch, 'b', sizeof observation.branch - 1);
	observation.attempt = UINT32_MAX;
	observation.observed_us = INT64_C(253402300799999999);
	for (size_t i = 0; i < 4; i++) {
		observation.stats.streams[i] = (struct luminor_media_counters){
			.packets = INT64_MAX, .bytes = INT64_MAX, .errors = INT64_MAX, .present = 1,
		};
	}
	observation.quality[0] = (struct luminor_rtcp_quality){
		.reporter_ssrc = UINT32_MAX, .reported_source_ssrc = UINT32_MAX - 1,
		.samples = UINT32_MAX, .jitter_ms = UINT32_MAX,
		.reported_loss_percent = 100, .mos_tenths = 50, .round_trip_leg_us = 10000000,
	};
	observation.quality[1] = observation.quality[0];
	observation.quality[1].reporter_ssrc = UINT32_MAX - 1;
	observation.quality[1].reported_source_ssrc = UINT32_MAX;

	len = luminor_media_format(&observation, out, sizeof out);
	assert(len > 0 && (size_t)len < sizeof out && strncmp(out, "m2|", 3) == 0);
	assert(strstr(out, "|4294967295|4294967294|4294967295|4294967295|100|50|10000000|"));
	strcpy(out, "unchanged");
	assert(luminor_media_format(&observation, out, (size_t)len) == -1);
	assert(strcmp(out, "unchanged") == 0);
	strcpy(observation.codecs[0].name, "abcdefghijklmnopqrstuvwx/48000/2");
	strcpy(observation.codecs[1].name, observation.codecs[0].name);
	len = luminor_media_format(&observation, out, sizeof out);
	assert(len > 0 && (size_t)len < sizeof out && strncmp(out, "m3|", 3) == 0);
	assert(strstr(out, "|abcdefghijklmnopqrstuvwx/48000/2|abcdefghijklmnopqrstuvwx/48000/2\n"));
	strcpy(out, "unchanged");
	assert(luminor_media_format(&observation, out, (size_t)len) == -1);
	assert(strcmp(out, "unchanged") == 0);
	memset(observation.codecs, 0, sizeof observation.codecs);
	observation.quality[1].reported_source_ssrc--;
	assert(luminor_media_format_m1(&observation, m1, sizeof m1) > 0);
	assert(luminor_media_format(&observation, out, sizeof out) > 0 && strcmp(out, m1) == 0);
}

static void window_sequence_limits(void)
{
	struct luminor_media_observation observation = event;
	char out[LUMINOR_MEDIA_LINE_SIZE] = "unchanged";
	int len;

	observation.window_kind = LUMINOR_RTCP_WINDOW_OPEN;
	observation.window = (struct luminor_rtcp_window){
		.generation = GENERATION, .epoch = 9, .created_us = 1797340000000000,
		.observed_us = 1797340000123456, .ingress = 0, .egress = 7,
	};
	assert(luminor_media_format(&observation, out, sizeof out) > 0);
	assert(strncmp(out, "w1|", 3) == 0 && strstr(out, "|0|7\n"));
	observation.window_sequence = UINT32_MAX;
	len = luminor_media_format(&observation, out, sizeof out);
	assert(len > 0 && strncmp(out, "w2|", 3) == 0 && strstr(out, "|0|7|4294967295\n"));
	strcpy(out, "unchanged");
	assert(luminor_media_format(&observation, out, (size_t)len) == -1);
	assert(strcmp(out, "unchanged") == 0);
}

int main(void)
{
	const char expected[] = "m1|fixture-node|" GENERATION "|" CALL
		"|2|1797340000|123456|" SESSION "|br2|8|1376|0|0|0|0|-|-|-|1|8|0\n";
	struct luminor_media_observation altered;
	char out[LUMINOR_MEDIA_LINE_SIZE] = "unchanged";
	int len;

	assert(luminor_media_format_m1(&event, out, sizeof expected - 1) == -1);
	assert(strcmp(out, "unchanged") == 0);
	len = luminor_media_format_m1(&event, out, sizeof expected);
	assert(len == (int)sizeof expected - 1 && strcmp(out, expected) == 0);
	fputs(out, stdout);

	altered = event;
	altered.branch[0] = '\0';
	altered.attempt = UINT32_MAX;
	altered.observed_us = INT64_C(253402300799999999);
	altered.stats.streams[0].bytes = INT64_MAX;
	assert(luminor_media_format_m1(&altered, out, sizeof out) > 0);
	assert(strstr(out, "|4294967295|253402300799|999999|") != NULL);
	assert(strstr(out, "|-|8|9223372036854775807|0|") != NULL);
	fputs(out, stdout);

	altered = event;
	altered.node[0] = '|';
	rejects(&altered);
	altered = event;
	memset(altered.node, 'x', sizeof altered.node);
	rejects(&altered);
	altered = event;
	altered.generation[0] = 'A';
	rejects(&altered);
	altered = event;
	altered.ng_session_sha256[sizeof altered.ng_session_sha256 - 1] = 'a';
	rejects(&altered);
	altered = event;
	altered.branch[1] = '\n';
	rejects(&altered);
	altered = event;
	altered.attempt = 0;
	rejects(&altered);
	altered = event;
	altered.observed_us = 999999;
	rejects(&altered);
	altered = event;
	altered.observed_us = INT64_C(253402300800000000);
	rejects(&altered);
	altered = event;
	altered.stats.streams[0].packets = -1;
	rejects(&altered);
	altered = event;
	altered.stats.streams[1].present = 2;
	rejects(&altered);
	altered = event;
	memset(&altered.stats, 0, sizeof altered.stats);
	rejects(&altered);
	quality_limits();
	altered = event;
	strcpy(altered.codecs[0].name, "PCMA/8000");
	strcpy(altered.codecs[1].name, "opus/48000/2");
	assert(luminor_media_format(&altered, out, sizeof out) > 0);
	assert(strncmp(out, "m3|", 3) == 0 && strstr(out, "|-|-|-|-|-|-|-|-|-|-|-|-|-|-|PCMA/8000|-\n"));
	strcpy(altered.codecs[0].name, "codec|8000");
	assert(luminor_media_format(&altered, out, sizeof out) > 0 && strcmp(out, expected) == 0);
	window_sequence_limits();
	offer_refusal_limits();
	return 0;
}
