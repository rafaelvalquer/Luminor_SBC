package main

import (
	"context"
	"crypto/sha256"
	"encoding/base64"
	"encoding/binary"
	"encoding/json"
	"errors"
	"net/http"
	"net/url"
	"reflect"
	"strconv"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/rafaelvalquer/Luminor_SBC/internal/mediatrace"
)

type rtcpHistoryKey struct {
	ObservedUS int64  `json:"observed_us"`
	Leg        string `json:"leg"`
	CaptureID  uint32 `json:"capture_id"`
	Reporter   uint32 `json:"reporter_ssrc"`
	PacketType int16  `json:"packet_type"`
}

func (key rtcpHistoryKey) valid() bool {
	return key.ObservedUS > 0 && key.ObservedUS <= 253402300799999999 &&
		(key.Leg == "ingress" || key.Leg == "egress") && key.CaptureID > 0 &&
		(key.PacketType == 200 || key.PacketType == 201)
}

type rtcpHistoryCursor struct {
	Call    callIntelligenceIdentity
	Attempt uint32
	Last    rtcpHistoryKey
}

type rtcpHistoryPageToken struct {
	Scope [32]byte       `json:"scope"`
	Last  rtcpHistoryKey `json:"last"`
}

func (cursor rtcpHistoryCursor) scope() [32]byte {
	data := binary.BigEndian.AppendUint32(nil, cursor.Attempt)
	for _, value := range []string{cursor.Call.Node, cursor.Call.Boot, cursor.Call.Call} {
		data = binary.BigEndian.AppendUint32(data, uint32(len(value)))
		data = append(data, value...)
	}
	return sha256.Sum256(data)
}

type rtcpHistoryItem struct {
	ObservedUS int64  `json:"observed_us"`
	Leg        string `json:"leg"`
	Reporter   uint32 `json:"reporter_ssrc"`
	PacketType int16  `json:"packet_type"`
	mediatrace.RTCPObservationFacts
}

type rtcpHistoryPage struct {
	Attempt uint32            `json:"attempt"`
	Items   []rtcpHistoryItem `json:"items"`
	Next    string            `json:"next"`
}

func parseRTCPHistoryQuery(raw string) (rtcpHistoryCursor, bool) {
	if len(raw) > 4096 {
		return rtcpHistoryCursor{}, false
	}
	query, err := url.ParseQuery(raw)
	if err != nil || len(query["attempt"]) != 1 || len(query["after"]) > 1 {
		return rtcpHistoryCursor{}, false
	}
	attempt, err := strconv.ParseUint(query.Get("attempt"), 10, 32)
	if err != nil || attempt == 0 {
		return rtcpHistoryCursor{}, false
	}
	after := query.Get("after")
	if query.Has("after") && after == "" {
		return rtcpHistoryCursor{}, false
	}
	query.Del("attempt")
	query.Del("after")
	id, _, valid := parseCallIntelligenceQuery(query.Encode())
	if !valid {
		return rtcpHistoryCursor{}, false
	}
	cursor := rtcpHistoryCursor{Call: id, Attempt: uint32(attempt)}
	if after != "" {
		if len(after) > 1024 {
			return rtcpHistoryCursor{}, false
		}
		var decoded rtcpHistoryPageToken
		data, err := base64.RawURLEncoding.DecodeString(after)
		if err != nil || json.Unmarshal(data, &decoded) != nil ||
			decoded.Scope != cursor.scope() || !decoded.Last.valid() {
			return rtcpHistoryCursor{}, false
		}
		cursor.Last = decoded.Last
	}
	return cursor, true
}

func callRTCPHistory(pool *pgxpool.Pool) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Cache-Control", "no-store")
		cursor, valid := parseRTCPHistoryQuery(r.URL.RawQuery)
		if !valid {
			jsonResponse(w, http.StatusBadRequest, map[string]string{"error": "invalid call identity, attempt or cursor"})
			return
		}
		ctx, cancel := context.WithTimeout(r.Context(), 2*time.Second)
		defer cancel()
		result, err := loadCallRTCPHistory(ctx, pool, cursor)
		switch {
		case errors.Is(err, pgx.ErrNoRows):
			jsonResponse(w, http.StatusNotFound, map[string]string{"error": "media attempt not found"})
		case err != nil:
			jsonResponse(w, http.StatusServiceUnavailable, map[string]string{"error": "RTCP history unavailable"})
		default:
			jsonResponse(w, http.StatusOK, result)
		}
	}
}

func loadCallRTCPHistory(ctx context.Context, pool *pgxpool.Pool, cursor rtcpHistoryCursor) (rtcpHistoryPage, error) {
	result := rtcpHistoryPage{Attempt: cursor.Attempt, Items: []rtcpHistoryItem{}}
	if pool == nil {
		return result, errors.New("database unavailable")
	}
	var payload []byte
	id, last := cursor.Call, cursor.Last
	err := pool.QueryRow(ctx, `SELECT COALESCE((
		SELECT jsonb_agg(to_jsonb(r) ORDER BY observed_us,leg,capture_id,reporter_ssrc,packet_type)
		FROM (
			SELECT observed_us,leg,capture_id,reporter_ssrc,packet_type,
			       CASE WHEN octet_length(facts::text) <= 16384 THEN facts END AS facts
			FROM luminor.call_media_rtcp_observation
			WHERE (node,boot,logical_call,attempt)=($1,$2,$3,$4)
			  AND (observed_us,leg,capture_id,reporter_ssrc,packet_type)>($5,$6,$7,$8,$9)
			ORDER BY observed_us,leg,capture_id,reporter_ssrc,packet_type
			LIMIT $10
		) AS r), '[]'::jsonb)
		FROM luminor.call_media_attempt AS m
		JOIN luminor.commercial_session AS c USING (node,boot,logical_call)
		WHERE (m.node,m.boot,m.logical_call,m.attempt)=($1,$2,$3,$4)
		  AND NOT (m.facts ? 'offer_refusal')`,
		id.Node, id.Boot, id.Call, int64(cursor.Attempt), last.ObservedUS, last.Leg, int64(last.CaptureID),
		int64(last.Reporter), last.PacketType, callIntelligencePageSize+1).Scan(&payload)
	if err != nil {
		return result, err
	}
	var rows []struct {
		rtcpHistoryKey
		Facts json.RawMessage `json:"facts"`
	}
	if err := json.Unmarshal(payload, &rows); err != nil {
		return result, err
	}
	if len(rows) > callIntelligencePageSize {
		rows = rows[:callIntelligencePageSize]
		cursor.Last = rows[len(rows)-1].rtcpHistoryKey
		data, err := json.Marshal(rtcpHistoryPageToken{Scope: cursor.scope(), Last: cursor.Last})
		if err != nil {
			return result, err
		}
		result.Next = base64.RawURLEncoding.EncodeToString(data)
	}
	for _, row := range rows {
		key := row.rtcpHistoryKey
		if !key.valid() {
			return result, errors.New("invalid retained RTCP identity")
		}
		var facts mediatrace.RTCPObservationFacts
		if err := json.Unmarshal(row.Facts, &facts); err != nil || facts.Reports == nil || len(facts.Reports) > 31 ||
			(facts.Sender != nil) != (key.PacketType == 200) || !completeRTCPFacts(row.Facts, facts) {
			return result, errors.New("invalid retained RTCP observation")
		}
		for _, report := range facts.Reports {
			if report.CumulativeLoss < -(1<<23) || report.CumulativeLoss >= 1<<23 {
				return result, errors.New("invalid retained RTCP loss")
			}
		}
		result.Items = append(result.Items, rtcpHistoryItem{
			ObservedUS: key.ObservedUS, Leg: key.Leg, Reporter: key.Reporter, PacketType: key.PacketType,
			RTCPObservationFacts: facts,
		})
	}
	return result, nil
}

// Check the complete JSON shape after typing it. Omitted or null numbers
// must not be presented as measured zero, and unknown fields are rejected.
func completeRTCPFacts(data []byte, facts mediatrace.RTCPObservationFacts) bool {
	canonical, err := json.Marshal(facts)
	if err != nil {
		return false
	}
	var retained, projected any
	return json.Unmarshal(data, &retained) == nil && json.Unmarshal(canonical, &projected) == nil &&
		reflect.DeepEqual(retained, projected)
}
