/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef LUMINOR_MEDIA_OBSERVATION_H
#define LUMINOR_MEDIA_OBSERVATION_H

#include <stddef.h>
#include <stdint.h>

#define LUMINOR_MEDIA_LINE_SIZE 768
#define LUMINOR_AUDIO_CODEC_SIZE 33

struct luminor_received_audio_codec {
	char name[LUMINOR_AUDIO_CODEC_SIZE];
};

static inline int luminor_codec_alnum(unsigned char ch)
{
	return (ch >= '0' && ch <= '9') || (ch >= 'A' && ch <= 'Z') ||
		(ch >= 'a' && ch <= 'z');
}

static inline int luminor_audio_codec_valid(const char *value, size_t len)
{
	size_t pos = 0;
	unsigned int part;

	if (!value || len < 3 || len >= LUMINOR_AUDIO_CODEC_SIZE ||
			!luminor_codec_alnum(value[0]))
		return 0;
	for (; pos < len && value[pos] != '/'; pos++)
		if (!luminor_codec_alnum(value[pos]) && value[pos] != '_' &&
				value[pos] != '.' && value[pos] != '+' && value[pos] != '-')
			return 0;
	for (part = 0; part < 2; part++) {
		if (pos == len || value[pos++] != '/' || pos == len ||
				value[pos] < '1' || value[pos] > '9')
			return 0;
		while (++pos < len && value[pos] >= '0' && value[pos] <= '9')
			;
		if (pos == len)
			return 1;
	}
	return 0;
}

struct luminor_media_counters {
	int64_t packets;
	int64_t bytes;
	int64_t errors;
	unsigned char present;
};

/* Ingress RTP, ingress RTCP, egress RTP, egress RTCP. */
struct luminor_media_stats {
	struct luminor_media_counters streams[4];
};

/* One receiver's aggregated reports about the opposite RTP source.
 * Zero samples means absent. Zero RTT means unmeasured. */
struct luminor_rtcp_quality {
	uint32_t reporter_ssrc;
	uint32_t reported_source_ssrc;
	uint32_t samples;
	uint32_t jitter_ms;
	uint32_t reported_loss_percent;
	uint32_t mos_tenths;
	uint32_t round_trip_leg_us;
};

static inline int luminor_rtcp_quality_valid(const struct luminor_rtcp_quality *q,
		const struct luminor_media_stats *stats, unsigned int side)
{
	const struct luminor_media_counters *incoming = &stats->streams[side * 2 + 1];
	const struct luminor_media_counters *source = &stats->streams[(1 - side) * 2];

	return !q->samples || (incoming->present == 1 && incoming->packets >= q->samples &&
			source->present == 1 && source->packets > 0 &&
			q->reporter_ssrc != q->reported_source_ssrc &&
			q->reported_loss_percent <= 100 && q->mos_tenths >= 10 &&
			q->mos_tenths <= 50 && q->round_trip_leg_us <= 10000000);
}

enum luminor_rtcp_window_kind {
	LUMINOR_RTCP_WINDOW_NONE,
	LUMINOR_RTCP_WINDOW_OPEN,
	LUMINOR_RTCP_WINDOW_CUT,
	LUMINOR_RTCP_WINDOW_CLOSE,
};

struct luminor_rtcp_window {
	char generation[33];
	int64_t epoch;
	int64_t next_epoch;
	int64_t created_us;
	int64_t observed_us;
	uint32_t ingress;
	uint32_t egress;
};

enum luminor_media_offer_refusal {
	LUMINOR_MEDIA_OFFER_REFUSAL_NONE = 0,
	LUMINOR_MEDIA_OFFER_TRANSCODING_QUOTA,
};

/* Owns every byte. No member points into SIP, NG or dialog storage. */
struct luminor_media_observation {
	char node[65];
	char generation[33];
	char logical_call[65];
	uint32_t attempt;
	int64_t observed_us;
	char ng_session_sha256[65];
	char branch[65];
	enum luminor_rtcp_window_kind window_kind;
	enum luminor_media_offer_refusal offer_refusal;
	uint32_t window_sequence; /* Zero retains the W1 envelope. */
	union {
		struct {
			struct luminor_media_stats stats;
			struct luminor_rtcp_quality quality[2]; /* Ingress and egress reporters. */
			struct luminor_received_audio_codec codecs[2]; /* Ingress and egress audio. */
		};
		struct luminor_rtcp_window window;
	};
};

/* Returns the number of bytes including LF, excluding NUL, or -1.
 * On failure the output is unchanged. This function performs no I/O. */
int luminor_media_format_m1(const struct luminor_media_observation *observation,
	char *out, size_t capacity);

/* Serialize quality, codecs, an initial offer refusal or an RTCP window. */
int luminor_media_format(const struct luminor_media_observation *observation,
		char *out, size_t capacity);

#endif
