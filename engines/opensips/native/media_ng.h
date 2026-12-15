/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef LUMINOR_MEDIA_NG_H
#define LUMINOR_MEDIA_NG_H

#include "bencode.h"
#include "media_observation.h"

/* Borrow a decoded final NG reply and explicit session leg tags for this call.
 * The caller owns all buffers. Failure leaves the output unchanged. */
int luminor_media_from_ng(bencode_item_t *reply, const str *ingress_tag,
		const str *egress_tag, struct luminor_media_stats *out);

#endif
