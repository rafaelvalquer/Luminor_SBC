/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "media_observation.h"

#include <inttypes.h>
#include <stdio.h>
#include <string.h>

static int token(const char *value, size_t size)
{
	size_t i;

	for (i = 0; i < size; i++) {
		unsigned char ch = value[i];

		if (!ch)
			return i > 0;
		if ((ch >= 'A' && ch <= 'Z') || (ch >= 'a' && ch <= 'z') ||
				(ch >= '0' && ch <= '9') || ch == '_')
			continue;
		if (i == 0 || (ch != '-' && ch != '.'))
			return 0;
	}
	return 0;
}

static int digest(const char *value, size_t size)
{
	size_t i;

	for (i = 0; i + 1 < size; i++) {
		unsigned char ch = value[i];

		if (!((ch >= 'a' && ch <= 'f') || (ch >= '0' && ch <= '9')))
			return 0;
	}
	return value[i] == '\0';
}

int luminor_media_format_m1(const struct luminor_media_observation *event,
		char *out, size_t capacity)
{
	char line[LUMINOR_MEDIA_LINE_SIZE];
	size_t i, used;
	int written;
	int measured = 0;

	if (!event || !out || event->attempt == 0 || event->observed_us < 1000000 ||
			event->observed_us > INT64_C(253402300799999999) ||
			event->node[0] == '_' || !token(event->node, sizeof event->node) ||
			!digest(event->generation, sizeof event->generation) ||
			!digest(event->logical_call, sizeof event->logical_call) ||
			!digest(event->ng_session_sha256, sizeof event->ng_session_sha256) ||
			(event->branch[0] && !token(event->branch, sizeof event->branch)))
		return -1;

	written = snprintf(line, sizeof line, "m1|%s|%s|%s|%" PRIu32 "|%" PRId64
			"|%" PRId64 "|%s|%s", event->node, event->generation,
			event->logical_call, event->attempt,
			event->observed_us / INT64_C(1000000), event->observed_us % INT64_C(1000000),
			event->ng_session_sha256, event->branch[0] ? event->branch : "-");
	if (written < 0 || (size_t)written >= sizeof line)
		return -1;
	used = (size_t)written;

	for (i = 0; i < sizeof event->stats.streams / sizeof event->stats.streams[0]; i++) {
		const struct luminor_media_counters *stream = &event->stats.streams[i];

		if (stream->present == 0) {
			written = snprintf(line + used, sizeof line - used, "|-|-|-");
		} else {
			if (stream->present != 1 || stream->packets < 0 ||
					stream->bytes < 0 || stream->errors < 0)
				return -1;
			measured = 1;
			written = snprintf(line + used, sizeof line - used,
					"|%" PRId64 "|%" PRId64 "|%" PRId64,
					stream->packets, stream->bytes, stream->errors);
		}
		if (written < 0 || (size_t)written >= sizeof line - used)
			return -1;
		used += (size_t)written;
	}

	if (!measured || used + 1 >= sizeof line || used + 1 >= capacity)
		return -1;
	line[used++] = '\n';
	line[used] = '\0';
	memcpy(out, line, used + 1);
	return (int)used;
}
