/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef LUMINOR_MEDIA_OBSERVATION_H
#define LUMINOR_MEDIA_OBSERVATION_H

#include <stddef.h>
#include <stdint.h>

#define LUMINOR_MEDIA_LINE_SIZE 768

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
	uint32_t window_sequence; /* Zero retains the W1 envelope. */
	union {
		struct {
			struct luminor_media_stats stats;
			struct luminor_rtcp_quality quality[2]; /* Ingress and egress reporters. */
		};
		struct luminor_rtcp_window window;
	};
};

/* Returns the number of bytes including LF, excluding NUL, or -1.
 * On failure the output is unchanged. This function performs no I/O. */
int luminor_media_format_m1(const struct luminor_media_observation *observation,
	char *out, size_t capacity);

/* Serialize m2 only when at least one unambiguous quality block is present. */
int luminor_media_format(const struct luminor_media_observation *observation,
		char *out, size_t capacity);

#endif
