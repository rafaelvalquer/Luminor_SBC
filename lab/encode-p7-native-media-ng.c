/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Lab adapter: drive the C producer boundary with an already captured NG reply. */
#include "media_ng.h"

#include <errno.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int copy_arg(char *dest, size_t capacity, const char *value)
{
	size_t length = strlen(value);

	if (length >= capacity)
		return -1;
	memcpy(dest, value, length + 1);
	return 0;
}

static int number_arg(const char *text, uint64_t limit, uint64_t *number)
{
	char *end;
	unsigned long long value;

	if (*text < '0' || *text > '9')
		return -1;
	errno = 0;
	value = strtoull(text, &end, 10);
	if (errno || *end || value == 0 || value > limit)
		return -1;
	*number = value;
	return 0;
}

int main(int argc, char **argv)
{
	char reply[65536], line[LUMINOR_MEDIA_LINE_SIZE];
	struct luminor_media_observation observation = {0};
	bencode_item_t *document;
	bencode_buffer_t buffer;
	uint64_t attempt, observed_us;
	size_t length;
	FILE *input;
	int rc;
	str ingress, egress;

	if ((argc != 11 && (argc != 12 ||
			(strcmp(argv[11], "quality") && strcmp(argv[11], "codecs")))) ||
			copy_arg(observation.node, sizeof observation.node, argv[2]) ||
			copy_arg(observation.generation, sizeof observation.generation, argv[3]) ||
			copy_arg(observation.logical_call, sizeof observation.logical_call, argv[4]) ||
			number_arg(argv[5], UINT32_MAX, &attempt) ||
			number_arg(argv[6], INT64_MAX, &observed_us) ||
			copy_arg(observation.ng_session_sha256, sizeof observation.ng_session_sha256, argv[7]) ||
			(strcmp(argv[8], "-") && copy_arg(observation.branch, sizeof observation.branch, argv[8])) ||
			strlen(argv[9]) > INT_MAX || strlen(argv[10]) > INT_MAX)
		return 2;

	observation.attempt = (uint32_t)attempt;
	observation.observed_us = (int64_t)observed_us;
	ingress.s = argv[9];
	ingress.len = (int)strlen(argv[9]);
	egress.s = argv[10];
	egress.len = (int)strlen(argv[10]);

	input = fopen(argv[1], "rb");
	if (!input)
		return 2;
	length = fread(reply, 1, sizeof reply, input);
	rc = ferror(input);
	if (fclose(input) || rc || length == 0 || length >= sizeof reply)
		return 2;

	if (bencode_buffer_init(&buffer))
		return 2;
	document = bencode_decode_expect(&buffer, reply, (int)length, BENCODE_DICTIONARY);
	rc = !document || document->str_len != length ? -1 :
		luminor_media_from_ng(document, &ingress, &egress, &observation.stats);
	if (!rc && argc == 12)
		luminor_media_quality_from_ng(document, &ingress, &egress,
				&observation.stats, observation.quality);
	if (!rc && argc == 12 && !strcmp(argv[11], "codecs"))
		luminor_media_codecs_from_ng(document, &ingress, &egress, observation.codecs);
	bencode_buffer_free(&buffer);
	memset(reply, 0, length);

	if (rc)
		return 3;
	rc = luminor_media_format(&observation, line, sizeof line);
	if (rc < 0)
		return 3;
	return fwrite(line, 1, (size_t)rc, stdout) == (size_t)rc ? 0 : 2;
}
