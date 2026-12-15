/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "media_ng.h"

#include <stdint.h>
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
