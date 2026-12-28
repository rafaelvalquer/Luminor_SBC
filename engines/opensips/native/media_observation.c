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

static int media_identity_valid(const struct luminor_media_observation *event)
{
	return event && event->attempt != 0 && event->observed_us >= 1000000 &&
		event->observed_us <= INT64_C(253402300799999999) &&
		event->node[0] != '_' && token(event->node, sizeof event->node) &&
		digest(event->generation, sizeof event->generation) &&
		digest(event->logical_call, sizeof event->logical_call);
}

static int format_offer_refusal(const struct luminor_media_observation *event,
		char *out, size_t capacity)
{
	char line[LUMINOR_MEDIA_LINE_SIZE];
	int length;

	if (!out || !media_identity_valid(event) || event->ng_session_sha256[0] || event->branch[0] ||
			event->window_kind != LUMINOR_RTCP_WINDOW_NONE || event->window_sequence ||
			event->offer_refusal != LUMINOR_MEDIA_OFFER_TRANSCODING_QUOTA)
		return -1;
	for (size_t i = 0; i < sizeof event->stats.streams / sizeof event->stats.streams[0]; i++)
		if (event->stats.streams[i].present)
			return -1;
	if (event->quality[0].samples || event->quality[1].samples ||
			event->codecs[0].name[0] || event->codecs[1].name[0])
		return -1;

	length = snprintf(line, sizeof line,
			"mf1|%s|%s|%s|%" PRIu32 "|%" PRId64 "|%" PRId64 "|transcoding_quota\n",
			event->node, event->generation, event->logical_call, event->attempt,
			event->observed_us / INT64_C(1000000), event->observed_us % INT64_C(1000000));
	if (length < 0 || (size_t)length >= sizeof line || (size_t)length >= capacity)
		return -1;
	memcpy(out, line, (size_t)length + 1);
	return length;
}

static int format_media(const struct luminor_media_observation *event,
		char *out, size_t capacity, int quality, const char *const codecs[2])
{
	char line[LUMINOR_MEDIA_LINE_SIZE];
	size_t i, used;
	int written;
	int measured = 0;

	if (!out || !media_identity_valid(event) ||
			event->offer_refusal != LUMINOR_MEDIA_OFFER_REFUSAL_NONE ||
			!digest(event->ng_session_sha256, sizeof event->ng_session_sha256) ||
			(event->branch[0] && !token(event->branch, sizeof event->branch)))
		return -1;

	written = snprintf(line, sizeof line, "m%d|%s|%s|%s|%" PRIu32 "|%" PRId64
			"|%" PRId64 "|%s|%s", codecs ? 3 : quality ? 2 : 1, event->node, event->generation,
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

	if (quality || codecs) {
		for (i = 0; i < 2; i++) {
			const struct luminor_rtcp_quality *q = &event->quality[i];

			if (!quality || !q->samples) {
				written = snprintf(line + used, sizeof line - used, "|-|-|-|-|-|-|-");
			} else {
				char rtt[11] = "-";
				if (q->round_trip_leg_us)
					snprintf(rtt, sizeof rtt, "%" PRIu32, q->round_trip_leg_us);
				written = snprintf(line + used, sizeof line - used,
						"|%" PRIu32 "|%" PRIu32 "|%" PRIu32 "|%" PRIu32 "|%" PRIu32 "|%" PRIu32 "|%s",
						q->reporter_ssrc, q->reported_source_ssrc, q->samples, q->jitter_ms,
						q->reported_loss_percent, q->mos_tenths, rtt);
			}
			if (written < 0 || (size_t)written >= sizeof line - used)
				return -1;
			used += (size_t)written;
		}
	}

	if (codecs) {
		written = snprintf(line + used, sizeof line - used, "|%s|%s",
				codecs[0] ? codecs[0] : "-", codecs[1] ? codecs[1] : "-");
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


static int format_window(const struct luminor_media_observation *event, char *out, size_t capacity)
{
	char line[LUMINOR_MEDIA_LINE_SIZE];
	const struct luminor_rtcp_window *window = &event->window;
	char sequence[sizeof("|4294967295")] = "";
	const char *kind;
	int written;

	if (!out || !event->attempt || event->node[0] == '_' ||
			!token(event->node, sizeof event->node) ||
			!digest(event->generation, sizeof event->generation) ||
			!digest(event->logical_call, sizeof event->logical_call) ||
			!digest(event->ng_session_sha256, sizeof event->ng_session_sha256) ||
			(event->branch[0] && !token(event->branch, sizeof event->branch)) ||
			!digest(window->generation, sizeof window->generation) ||
			window->epoch < 1 || window->observed_us < 1000000 ||
			window->observed_us > INT64_C(253402300799999999))
		return -1;
	switch (event->window_kind) {
	case LUMINOR_RTCP_WINDOW_OPEN:
		if (window->next_epoch || window->created_us < 1000000 ||
				window->created_us > window->observed_us || window->ingress == window->egress)
			return -1;
		kind = "open";
		break;
	case LUMINOR_RTCP_WINDOW_CUT:
		if (window->next_epoch <= window->epoch || window->created_us || window->ingress || window->egress)
			return -1;
		kind = "cut";
		break;
	case LUMINOR_RTCP_WINDOW_CLOSE:
		if (window->next_epoch || window->created_us < 1000000 ||
				window->created_us > window->observed_us || window->ingress || window->egress)
			return -1;
		kind = "close";
		break;
	default:
		return -1;
	}

	if (event->window_sequence)
		snprintf(sequence, sizeof sequence, "|%" PRIu32, event->window_sequence);
	written = snprintf(line, sizeof line, "w%c|%s|%s|%s|%" PRIu32 "|%s|%s|%s|%s|%" PRId64
			"|%" PRId64 "|%" PRId64 "|%" PRId64 "|%" PRIu32 "|%" PRIu32 "%s\n",
			event->window_sequence ? '2' : '1', event->node, event->generation, event->logical_call, event->attempt,
			event->ng_session_sha256, event->branch[0] ? event->branch : "-", kind, window->generation,
			window->epoch, window->next_epoch, window->created_us, window->observed_us,
			window->ingress, window->egress, sequence);
	if (written < 0 || (size_t)written >= sizeof line || (size_t)written >= capacity)
		return -1;
	memcpy(out, line, (size_t)written + 1);
	return written;
}

int luminor_media_format_m1(const struct luminor_media_observation *event,
		char *out, size_t capacity)
{
	return format_media(event, out, capacity, 0, NULL);
}

int luminor_media_format(const struct luminor_media_observation *event,
		char *out, size_t capacity)
{
	int quality = 0;
	const char *codecs[2] = {NULL, NULL};

	if (event && event->offer_refusal != LUMINOR_MEDIA_OFFER_REFUSAL_NONE)
		return format_offer_refusal(event, out, capacity);
	if (event && event->window_kind != LUMINOR_RTCP_WINDOW_NONE)
		return format_window(event, out, capacity);
	if (event) {
		const struct luminor_rtcp_quality *a = &event->quality[0], *b = &event->quality[1];
		quality = (a->samples || b->samples) &&
			luminor_rtcp_quality_valid(a, &event->stats, 0) &&
			luminor_rtcp_quality_valid(b, &event->stats, 1) &&
			(!a->samples || !b->samples ||
			 (a->reporter_ssrc == b->reported_source_ssrc &&
			  a->reported_source_ssrc == b->reporter_ssrc));
		for (unsigned int side = 0; side < 2; side++) {
			const char *name = event->codecs[side].name;
			const char *end = memchr(name, '\0', sizeof event->codecs[side].name);
			const struct luminor_media_counters *rtp = &event->stats.streams[side * 2];

			if (rtp->present == 1 && rtp->packets > 0 && end &&
					luminor_audio_codec_valid(name, (size_t)(end - name)))
				codecs[side] = name;
		}
	}
	return format_media(event, out, capacity, quality, (codecs[0] || codecs[1]) ? codecs : NULL);
}
