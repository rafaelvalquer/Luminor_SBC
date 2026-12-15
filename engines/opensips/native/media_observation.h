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

/* Owns every byte. No member points into SIP, NG or dialog storage. */
struct luminor_media_observation {
	char node[65];
	char generation[33];
	char logical_call[65];
	uint32_t attempt;
	int64_t observed_us;
	char ng_session_sha256[65];
	char branch[65];
	struct luminor_media_stats stats;
};

/* Returns the number of bytes including LF, excluding NUL, or -1.
 * On failure the output is unchanged. This function performs no I/O. */
int luminor_media_format_m1(const struct luminor_media_observation *observation,
	char *out, size_t capacity);

#endif
