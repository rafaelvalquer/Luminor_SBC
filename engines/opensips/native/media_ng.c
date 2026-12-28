/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "media_ng.h"

#include <inttypes.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

/* Only the projection is bounded here. The reply tree belongs to OpenSIPS. */
enum { MAX_VISITS = 4096, MAX_STREAMS_PER_ROLE = 32 };

struct field {
	const char *name;
	const bencode_item_t *value;
};

struct ports {
	int64_t values[MAX_STREAMS_PER_ROLE];
	size_t count;
};

static int bytes_equal(const bencode_item_t *item, const char *s, size_t len)
{
	return item && item->type == BENCODE_STRING && item->iov[1].iov_len == len &&
		(!len || (item->iov[1].iov_base && !memcmp(item->iov[1].iov_base, s, len)));
}

static int literal(const bencode_item_t *item, const char *s)
{
	return bytes_equal(item, s, strlen(s));
}

/* Scan once, rejecting duplicate projected keys instead of choosing one. */
static int read_fields(const bencode_item_t *dict, struct field *fields,
		size_t count, int *budget)
{
	const bencode_item_t *key, *value;
	size_t i;

	if (!dict || dict->type != BENCODE_DICTIONARY)
		return -1;
	for (key = dict->child; key; key = value->sibling) {
		value = key->sibling;
		if (--*budget < 0 || !value || key->type != BENCODE_STRING)
			return -1;
		for (i = 0; i < count; i++) {
			if (!literal(key, fields[i].name))
				continue;
			if (fields[i].value)
				return -1;
			fields[i].value = value;
			break;
		}
	}
	return 0;
}

enum luminor_media_offer_refusal luminor_media_offer_refusal_from_ng(const bencode_item_t *reply)
{
	struct field fields[] = {{"result", NULL}, {"error-reason", NULL}};
	int budget = MAX_VISITS;

	if (read_fields(reply, fields, 2, &budget) == 0 &&
			literal(fields[0].value, "error") &&
			(literal(fields[1].value, "Codec transcoding session limit reached") ||
			 literal(fields[1].value, "Codec conversion limit reached")))
		return LUMINOR_MEDIA_OFFER_TRANSCODING_QUOTA;
	return LUMINOR_MEDIA_OFFER_REFUSAL_NONE;
}

/* OpenSIPS 3.6.10 uses strtoll without checking ERANGE. Keep a saturated
 * value from becoming a measurement by checking the original token. */
static int nonnegative(const bencode_item_t *item, int64_t *out)
{
	const char *token;
	size_t len, i;
	int64_t value = 0;

	if (!item || item->type != BENCODE_INTEGER)
		return -1;
	token = item->iov[0].iov_base;
	len = item->iov[0].iov_len;
	if (!token || len < 3 || len > 21 || token[0] != 'i' ||
			token[len - 1] != 'e' || (token[1] == '0' && len != 3))
		return -1;
	for (i = 1; i < len - 1; i++) {
		int digit = token[i] - '0';
		if (digit < 0 || digit > 9 || value > (INT64_MAX - digit) / 10)
			return -1;
		value = value * 10 + digit;
	}
	if (value != item->value)
		return -1;
	*out = value;
	return 0;
}

enum { FLAG_RTP = 1, FLAG_RTCP = 2 };

static int read_flags(const bencode_item_t *list, int *budget)
{
	const bencode_item_t *flag;
	int roles = 0;

	if (!list || list->type != BENCODE_LIST)
		return -1;
	for (flag = list->child; flag; flag = flag->sibling) {
		if (--*budget < 0 || flag->type != BENCODE_STRING || literal(flag, "rtcp-mux"))
			return -1;
		if (literal(flag, "RTP"))
			roles |= FLAG_RTP;
		if (literal(flag, "RTCP"))
			roles |= FLAG_RTCP;
	}
	return roles;
}

static int add_stream(const bencode_item_t *stream, struct ports seen[2],
		struct luminor_media_counters counters[2], int *budget)
{
	struct field parts[] = {{"flags", NULL}, {"stats", NULL}, {"local port", NULL}};
	struct field stats[] = {{"packets", NULL}, {"bytes", NULL}, {"errors", NULL}};
	int64_t packets, bytes, errors, port = 0;
	struct luminor_media_counters *sum;
	struct ports *ports;
	size_t i;
	int role;

	if (read_fields(stream, parts, 3, budget) < 0)
		return -1;
	role = read_flags(parts[0].value, budget);
	if (role != FLAG_RTP && role != FLAG_RTCP)
		return -1;
	if (read_fields(parts[1].value, stats, 3, budget) < 0 ||
			nonnegative(stats[0].value, &packets) < 0 ||
			nonnegative(stats[1].value, &bytes) < 0 ||
			nonnegative(stats[2].value, &errors) < 0)
		return -1;
	if (parts[2].value && (nonnegative(parts[2].value, &port) < 0 ||
			port < 1 || port > 65535))
		return -1;
	ports = &seen[role == FLAG_RTCP];
	sum = &counters[role == FLAG_RTCP];
	if (ports->count >= MAX_STREAMS_PER_ROLE)
		return -1;
	/* Disjoint local ports establish distinct receive counters. If a port
	 * is missing, its one baseline can only be used on its own. */
	for (i = 0; i < ports->count; i++)
		if (!port || !ports->values[i] || ports->values[i] == port)
			return -1;
	if (packets > INT64_MAX - sum->packets || bytes > INT64_MAX - sum->bytes ||
			errors > INT64_MAX - sum->errors)
		return -1;
	ports->values[ports->count++] = port;
	sum->packets += packets;
	sum->bytes += bytes;
	sum->errors += errors;
	sum->present = 1;
	return 0;
}

/* These are the RTP transport names emitted by mr12.5.1.31, including
 * opportunistic SRTP (reported under its AVP/AVPF profile). */
static int rtp_protocol(const bencode_item_t *protocol)
{
	return literal(protocol, "RTP/AVP") || literal(protocol, "RTP/AVPF") ||
		literal(protocol, "RTP/SAVP") || literal(protocol, "RTP/SAVPF") ||
		literal(protocol, "UDP/TLS/RTP/SAVP") || literal(protocol, "UDP/TLS/RTP/SAVPF");
}

static int read_medias(const bencode_item_t *medias,
		struct luminor_media_counters counters[2], int *budget)
{
	const bencode_item_t *media, *stream;
	struct ports seen[2] = {0};

	if (!medias || medias->type != BENCODE_LIST)
		return -1;
	for (media = medias->child; media; media = media->sibling) {
		struct field fields[] = {{"flags", NULL}, {"streams", NULL}, {"protocol", NULL}};
		if (--*budget < 0 || read_fields(media, fields, 3, budget) < 0 ||
				!rtp_protocol(fields[2].value) ||
				read_flags(fields[0].value, budget) < 0 ||
				!fields[1].value || fields[1].value->type != BENCODE_LIST)
			return -1;
		for (stream = fields[1].value->child; stream; stream = stream->sibling) {
			if (--*budget < 0 || add_stream(stream, seen, counters, budget) < 0)
				return -1;
		}
	}
	return 0;
}

/* A pending offer can include an anonymous peer whose counters cannot be
 * assigned to the egress tag. RTPengine prints "<untagged N>" as its key. */
static int anonymous_key(const bencode_item_t *key)
{
	const char prefix[] = "<untagged ";
	const char *s = key->iov[1].iov_base;
	size_t n = key->iov[1].iov_len, i;

	if (!s || n <= sizeof(prefix) || n > sizeof(prefix) + 10 ||
			memcmp(s, prefix, sizeof(prefix) - 1) || s[n - 1] != '>')
		return 0;
	for (i = sizeof(prefix) - 1; i < n - 1; i++)
		if (s[i] < '0' || s[i] > '9')
			return 0;
	return 1;
}

int luminor_media_from_ng(bencode_item_t *reply, const str *ingress_tag,
		const str *egress_tag, struct luminor_media_stats *out)
{
	struct field fields[] = {
		{"result", NULL}, {"tags", NULL}, {"warning", NULL}, {"error-reason", NULL}
	};
	struct luminor_media_stats candidate = {0};
	const bencode_item_t *tags, *key, *leg;
	const str *owner;
	int budget = MAX_VISITS;
	unsigned int seen = 0, index;

	if (!out || !ingress_tag || !egress_tag || !ingress_tag->s || !egress_tag->s ||
			ingress_tag->len < 1 || egress_tag->len < 1 ||
			(ingress_tag->len == egress_tag->len &&
			 !memcmp(ingress_tag->s, egress_tag->s, ingress_tag->len)))
		return -1;
	if (read_fields(reply, fields, 4, &budget) < 0 || !literal(fields[0].value, "ok") ||
			fields[2].value || fields[3].value)
		return -1;
	tags = fields[1].value;
	if (!tags || tags->type != BENCODE_DICTIONARY)
		return -1;
	for (key = tags->child; key; key = leg->sibling) {
		struct field parts[] = {{"tag", NULL}, {"medias", NULL}};
		leg = key->sibling;
		if (--budget < 0 || key->type != BENCODE_STRING ||
				read_fields(leg, parts, 2, &budget) < 0)
			return -1;
		if (literal(parts[0].value, "") && anonymous_key(key))
			continue;
		if (bytes_equal(key, ingress_tag->s, ingress_tag->len)) {
			owner = ingress_tag;
			index = 0;
		} else if (bytes_equal(key, egress_tag->s, egress_tag->len)) {
			owner = egress_tag;
			index = 1;
		} else {
			return -1;
		}
		if ((seen & (1U << index)) || !bytes_equal(parts[0].value, owner->s, owner->len) ||
				read_medias(parts[1].value, &candidate.streams[index * 2], &budget) < 0)
			return -1;
		seen |= 1U << index;
	}
	for (index = 0; index < 4; index++) {
		if (candidate.streams[index].present) {
			*out = candidate;
			return 0;
		}
	}
	return -1;
}

/* RTPengine chooses the audio codec using the primary stream of the media. */
static void read_received_audio_codec(const bencode_item_t *leg,
		struct luminor_received_audio_codec *out, int *budget)
{
	struct field parts[] = {{"medias", NULL}};
	const bencode_item_t *media, *codec = NULL;
	size_t len;

	if (read_fields(leg, parts, 1, budget) < 0 || !parts[0].value ||
			parts[0].value->type != BENCODE_LIST)
		return;
	for (media = parts[0].value->child; media; media = media->sibling) {
		struct field fields[] = {{"type", NULL}, {"streams", NULL}, {"codec", NULL}};
		struct field stream[] = {{"flags", NULL}, {"stats", NULL}};
		struct field stats[] = {{"packets", NULL}};
		int64_t packets;

		if (--*budget < 0 || read_fields(media, fields, 3, budget) < 0 ||
				!fields[0].value || fields[0].value->type != BENCODE_STRING)
			return;
		if (!literal(fields[0].value, "audio"))
			continue;
		if (!fields[1].value || fields[1].value->type != BENCODE_LIST)
			return;
		if (!fields[1].value->child)
			continue;
		if (read_fields(fields[1].value->child, stream, 2, budget) < 0 ||
				read_flags(stream[0].value, budget) != FLAG_RTP ||
				read_fields(stream[1].value, stats, 1, budget) < 0 ||
				nonnegative(stats[0].value, &packets) < 0)
			return;
		if (!packets)
			continue;
		if (codec || !fields[2].value || fields[2].value->type != BENCODE_STRING)
			return;
		codec = fields[2].value;
	}
	if (!codec)
		return;
	len = codec->iov[1].iov_len;
	if (luminor_audio_codec_valid(codec->iov[1].iov_base, len)) {
		memcpy(out->name, codec->iov[1].iov_base, len);
		out->name[len] = '\0';
	}
}

void luminor_media_codecs_from_ng(bencode_item_t *reply, const str *ingress_tag,
		const str *egress_tag, struct luminor_received_audio_codec out[2])
{
	struct field fields[] = {{"tags", NULL}};
	const bencode_item_t *key, *leg;
	int budget = MAX_VISITS;

	memset(out, 0, 2 * sizeof(*out));
	if (read_fields(reply, fields, 1, &budget) < 0 || !fields[0].value ||
			fields[0].value->type != BENCODE_DICTIONARY)
		return;
	for (key = fields[0].value->child; key; key = leg->sibling) {
		leg = key->sibling;
		if (--budget < 0 || !leg)
			return;
		if (bytes_equal(key, ingress_tag->s, ingress_tag->len))
			read_received_audio_codec(leg, &out[0], &budget);
		else if (bytes_equal(key, egress_tag->s, egress_tag->len))
			read_received_audio_codec(leg, &out[1], &budget);
	}
}

/* The terminal per-SSRC average identifies the reporter, not the source it
 * measured. Accept it only if both RTP streams establish one reciprocal pair. */
struct ssrc_pair {
	uint32_t received;
	uint32_t sent;
};

static int read_one_ssrc(const bencode_item_t *list, uint32_t *out, int *budget)
{
	struct field field[] = {{"SSRC", NULL}};
	int64_t value;

	if (!list || list->type != BENCODE_LIST || !list->child ||
			list->child->sibling || read_fields(list->child, field, 1, budget) < 0 ||
			nonnegative(field[0].value, &value) < 0 || value > UINT32_MAX)
		return -1;
	*out = (uint32_t)value;
	return 0;
}

static int read_quality_pair(const bencode_item_t *tag, const str *owner,
		struct ssrc_pair *pair, int *budget)
{
	struct field parts[] = {{"tag", NULL}, {"medias", NULL}};
	struct field media[] = {{"protocol", NULL}, {"flags", NULL}, {"streams", NULL}};
	const bencode_item_t *list, *stream;
	int rtp = 0, rtcp = 0;

	if (read_fields(tag, parts, 2, budget) < 0 ||
			!bytes_equal(parts[0].value, owner->s, owner->len))
		return -1;
	list = parts[1].value;
	if (!list || list->type != BENCODE_LIST || !list->child ||
			list->child->sibling || read_fields(list->child, media, 3, budget) < 0 ||
			!rtp_protocol(media[0].value) || read_flags(media[1].value, budget) < 0)
		return -1;
	list = media[2].value;
	if (!list || list->type != BENCODE_LIST)
		return -1;
	for (stream = list->child; stream; stream = stream->sibling) {
		struct field fields[] = {{"flags", NULL}, {"ingress SSRCs", NULL}, {"egress SSRCs", NULL}};
		int role;

		if (--*budget < 0 || read_fields(stream, fields, 3, budget) < 0)
			return -1;
		role = read_flags(fields[0].value, budget);
		if (role == FLAG_RTCP) {
			if (rtcp++)
				return -1;
			continue;
		}
		if (role != FLAG_RTP || rtp++ ||
				read_one_ssrc(fields[1].value, &pair->received, budget) < 0 ||
				read_one_ssrc(fields[2].value, &pair->sent, budget) < 0)
			return -1;
	}
	return rtp == 1 && rtcp == 1 ? 0 : -1;
}

static int read_quality_mean(const bencode_item_t *report, struct luminor_rtcp_quality *q,
		int *budget)
{
	struct field mean[] = {{"average MOS", NULL}};
	struct field fields[] = {
		{"samples", NULL}, {"jitter", NULL}, {"packet loss", NULL},
		{"MOS", NULL}, {"round-trip time leg", NULL}
	};
	uint32_t values[5];
	int64_t value;
	size_t i;

	if (read_fields(report, mean, 1, budget) < 0 ||
			read_fields(mean[0].value, fields, 5, budget) < 0)
		return -1;
	for (i = 0; i < 5; i++) {
		if (nonnegative(fields[i].value, &value) < 0 || value > UINT32_MAX)
			return -1;
		values[i] = (uint32_t)value;
	}
	q->samples = values[0];
	q->jitter_ms = values[1];
	q->reported_loss_percent = values[2];
	q->mos_tenths = values[3];
	q->round_trip_leg_us = values[4];
	return q->samples ? 0 : -1;
}

int luminor_media_quality_from_ng(bencode_item_t *reply, const str *ingress_tag,
		const str *egress_tag, const struct luminor_media_stats *stats,
		struct luminor_rtcp_quality out[2])
{
	struct field root[] = {
		{"result", NULL}, {"tags", NULL}, {"SSRC", NULL}, {"warning", NULL},
		{"error-reason", NULL}
	};
	struct luminor_rtcp_quality candidate[2] = {0};
	struct ssrc_pair pair[2] = {0};
	const str *owners[2] = {ingress_tag, egress_tag};
	const bencode_item_t *key, *item, *map;
	char names[2][11];
	int budget = MAX_VISITS;
	unsigned int side, seen = 0;

	if (!stats || !out || !ingress_tag || !egress_tag ||
			!ingress_tag->s || !egress_tag->s ||
			ingress_tag->len < 1 || egress_tag->len < 1 ||
			(ingress_tag->len == egress_tag->len &&
			 !memcmp(ingress_tag->s, egress_tag->s, ingress_tag->len)) ||
			read_fields(reply, root, 5, &budget) < 0 ||
			!literal(root[0].value, "ok") || root[3].value || root[4].value ||
			!root[1].value || root[1].value->type != BENCODE_DICTIONARY ||
			!root[2].value || root[2].value->type != BENCODE_DICTIONARY)
		return -1;

	map = root[1].value;
	for (key = map->child; key; key = item->sibling) {
		item = key->sibling;
		for (side = 0; side < 2 && !bytes_equal(key, owners[side]->s, owners[side]->len); side++)
			;
		if (--budget < 0 || side == 2 || (seen & (1U << side)) ||
				read_quality_pair(item, owners[side], &pair[side], &budget) < 0)
			return -1;
		seen |= 1U << side;
	}
	if (seen != 3 || pair[0].received == pair[1].received ||
			pair[0].received != pair[1].sent || pair[1].received != pair[0].sent)
		return -1;

	for (side = 0; side < 2; side++)
		snprintf(names[side], sizeof names[side], "%" PRIu32, pair[side].received);
	map = root[2].value;
	seen = 0;
	for (key = map->child; key; key = item->sibling) {
		item = key->sibling;
		for (side = 0; side < 2 && !literal(key, names[side]); side++)
			;
		if (--budget < 0 || side == 2 || (seen & (1U << side)))
			return -1;
		candidate[side].reporter_ssrc = pair[side].received;
		candidate[side].reported_source_ssrc = pair[side].sent;
		if (read_quality_mean(item, &candidate[side], &budget) < 0 ||
				!luminor_rtcp_quality_valid(&candidate[side], stats, side))
			return -1;
		seen |= 1U << side;
	}
	if (!seen)
		return -1;
	memcpy(out, candidate, sizeof candidate);
	return 0;
}

static int receipt_time(const bencode_item_t *sec, const bencode_item_t *usec, int64_t *out)
{
	int64_t seconds, micros;

	if (nonnegative(sec, &seconds) || nonnegative(usec, &micros) ||
			seconds < 1 || seconds > INT64_C(253402300799) || micros > 999999)
		return -1;
	*out = seconds * INT64_C(1000000) + micros;
	return 0;
}

static int receipt_generation(const bencode_item_t *item, char out[33])
{
	const unsigned char *value;
	int nonzero = 0;

	if (!item || item->type != BENCODE_STRING || item->iov[1].iov_len != 32 ||
			!(value = item->iov[1].iov_base))
		return -1;
	for (int i = 0; i < 32; i++) {
		if (!((value[i] >= '0' && value[i] <= '9') || (value[i] >= 'a' && value[i] <= 'f')))
			return -1;
		nonzero |= value[i] != '0';
	}
	if (!nonzero)
		return -1;
	memcpy(out, value, 32);
	out[32] = 0;
	return 0;
}

static int receipt_open(const bencode_item_t *dict, const str *from, const str *to,
		const str *branch, int reverse, struct luminor_rtcp_window *out, int *budget)
{
	struct field fields[] = {
		{"generation", NULL}, {"epoch", NULL}, {"created_sec", NULL}, {"created_usec", NULL},
		{"observed_sec", NULL}, {"observed_usec", NULL}, {"from_monologue", NULL}, {"to_monologue", NULL},
		{"from_tag", NULL}, {"to_tag", NULL}, {"via_branch", NULL},
	};
	int64_t first, second;

	if (!from || !to || !branch || !from->s || !to->s || from->len < 1 || to->len < 1 ||
			read_fields(dict, fields, sizeof fields / sizeof fields[0], budget) ||
			!bytes_equal(fields[8].value, from->s, from->len) ||
			!bytes_equal(fields[9].value, to->s, to->len) ||
			(branch->len ? !bytes_equal(fields[10].value, branch->s, branch->len) : fields[10].value != NULL) ||
			receipt_generation(fields[0].value, out->generation) ||
			nonnegative(fields[1].value, &out->epoch) || !out->epoch ||
			receipt_time(fields[2].value, fields[3].value, &out->created_us) ||
			receipt_time(fields[4].value, fields[5].value, &out->observed_us) ||
			out->observed_us < out->created_us ||
			nonnegative(fields[6].value, &first) || nonnegative(fields[7].value, &second) ||
			first == second || first > UINT32_MAX || second > UINT32_MAX)
		return -1;
	out->ingress = reverse ? second : first;
	out->egress = reverse ? first : second;
	return 0;
}

static int receipt_cut(const bencode_item_t *dict, const str *branch,
		struct luminor_rtcp_window *out, int *budget)
{
	struct field fields[] = {
		{"generation", NULL}, {"previous_epoch", NULL}, {"epoch", NULL},
		{"observed_sec", NULL}, {"observed_usec", NULL}, {"via_branch", NULL},
	};

	if (read_fields(dict, fields, sizeof fields / sizeof fields[0], budget) ||
			(branch && branch->len ? !bytes_equal(fields[5].value, branch->s, branch->len) :
				fields[5].value != NULL) ||
			receipt_generation(fields[0].value, out->generation) ||
			nonnegative(fields[1].value, &out->epoch) || !out->epoch ||
			nonnegative(fields[2].value, &out->next_epoch) || out->next_epoch <= out->epoch ||
			receipt_time(fields[3].value, fields[4].value, &out->observed_us))
		return -1;
	return 0;
}

int luminor_rtcp_window_from_ng(bencode_item_t *reply, enum luminor_rtcp_window_kind kind,
		const str *from, const str *to, const str *branch, int reverse,
		struct luminor_rtcp_window *out)
{
	struct field fields[] = {
		{"result", NULL}, {"warning", NULL}, {"error-reason", NULL},
		{"luminor_rtcp_answer", NULL}, {"luminor_rtcp_offer", NULL},
		{"luminor_rtcp_generation", NULL}, {"luminor_rtcp_epoch", NULL},
		{"created", NULL}, {"created_us", NULL},
		{"luminor_rtcp_closed_sec", NULL}, {"luminor_rtcp_closed_usec", NULL},
	};
	struct luminor_rtcp_window receipt = {0};
	int budget = MAX_VISITS;

	if (!out || read_fields(reply, fields, sizeof fields / sizeof fields[0], &budget) ||
			!literal(fields[0].value, "ok") || fields[1].value || fields[2].value)
		return -1;
	switch (kind) {
	case LUMINOR_RTCP_WINDOW_OPEN:
		if (receipt_open(fields[3].value, from, to, branch, reverse, &receipt, &budget))
			return -1;
		break;
	case LUMINOR_RTCP_WINDOW_CUT:
		if (receipt_cut(fields[4].value, branch, &receipt, &budget))
			return -1;
		break;
	case LUMINOR_RTCP_WINDOW_CLOSE:
		if (receipt_generation(fields[5].value, receipt.generation) ||
				nonnegative(fields[6].value, &receipt.epoch) || !receipt.epoch ||
				receipt_time(fields[7].value, fields[8].value, &receipt.created_us) ||
				receipt_time(fields[9].value, fields[10].value, &receipt.observed_us) ||
				receipt.observed_us < receipt.created_us)
			return -1;
		break;
	default:
		return -1;
	}
	*out = receipt;
	return 0;
}
