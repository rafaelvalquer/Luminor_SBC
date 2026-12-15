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
	return 0;
}
