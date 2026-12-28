/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef LUMINOR_MEDIA_NG_H
#define LUMINOR_MEDIA_NG_H

#include "bencode.h"
#include "media_observation.h"

/* Classify the definitive result of an NG offer while the caller owns the reply. */
enum luminor_media_offer_refusal luminor_media_offer_refusal_from_ng(const bencode_item_t *reply);

/* Borrow a decoded final NG reply and explicit session leg tags for this call.
 * The caller owns all buffers. Failure leaves the output unchanged. */
int luminor_media_from_ng(bencode_item_t *reply, const str *ingress_tag,
		const str *egress_tag, struct luminor_media_stats *out);

/* Call after luminor_media_from_ng verified this reply and its leg tags.
 * An unavailable or ambiguous codec leaves that side empty. */
void luminor_media_codecs_from_ng(bencode_item_t *reply, const str *ingress_tag,
		const str *egress_tag, struct luminor_received_audio_codec out[2]);

/* On ambiguity or absence return -1 without changing out or the m1 counters. */
int luminor_media_quality_from_ng(bencode_item_t *reply, const str *ingress_tag,
		const str *egress_tag, const struct luminor_media_stats *stats,
		struct luminor_rtcp_quality out[2]);

/* Answer tags are in original NG request order, even for an egress offer. */
int luminor_rtcp_window_from_ng(bencode_item_t *reply, enum luminor_rtcp_window_kind kind,
		const str *from, const str *to, const str *branch, int reverse,
		struct luminor_rtcp_window *out);

#endif
