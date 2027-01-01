package main

import (
	"bytes"
	"context"
	"encoding/csv"
	"errors"
	"net/http"
	"strconv"
	"strings"
	"time"
	"unicode"
	"unicode/utf8"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/rafaelvalquer/Luminor_SBC/internal/mediatrace"
	"github.com/rafaelvalquer/Luminor_SBC/internal/routingtrace"
)

const callExportLimit = 1000

var errCallExportLimit = errors.New("call export exceeds limit")

var callExportColumns = []string{
	"node", "boot", "logical_call", "search_started_utc", "state", "started_utc", "progressed_utc",
	"answered_utc", "ended_utc", "observation_lost_utc", "setup_us", "total_us", "billable_us", "pdd_us",
	"answer_sip_code", "final_sip_code", "observed_egress_attempts", "successful_egress_attempt_count",
	"successful_egress_attempt", "routing_basis", "routing_attempt", "ingress_trunk", "route_rule", "route_group",
	"routing_strategy", "next_hop_host", "next_hop_port", "media_profile", "requested_media_engine", "routing_retry_sip_code",
	"media_attempt", "ingress_mos_tenths", "ingress_loss_percent", "ingress_jitter_ms", "egress_mos_tenths", "egress_loss_percent", "egress_jitter_ms",
	"selected_egress_trunk", "configuration_profile_sha256", "media_relay_mode",
	"origin_number", "destination_number",
}

type callExportFacts struct {
	Identity          callIntelligenceIdentity
	ObservedAttempts  int64
	SuccessfulCount   int64
	SuccessfulAttempt *int64
	Routing           *routingtrace.Attempt
	Media             *mediatrace.Attempt
}

func callIntelligenceExport(pool *pgxpool.Pool) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Cache-Control", "no-store")
		scope, _, valid := parseCallSearchQueryWithCursor(r.URL.RawQuery, false)
		if !valid {
			jsonResponse(w, http.StatusBadRequest, map[string]string{"error": "invalid call export interval or filters"})
			return
		}
		ctx, cancel := context.WithTimeout(r.Context(), 2*time.Second)
		defer cancel()
		data, err := exportCallIntelligence(ctx, pool, scope)
		switch {
		case errors.Is(err, errCallExportLimit):
			jsonResponse(w, http.StatusRequestEntityTooLarge, map[string]string{"error": "call export exceeds limit"})
		case err != nil:
			jsonResponse(w, http.StatusServiceUnavailable, map[string]string{"error": "call intelligence unavailable"})
		default:
			w.Header().Set("Content-Type", "text/csv; charset=utf-8")
			w.Header().Set("Content-Disposition", `attachment; filename="luminor-cdr-periodo.csv"`)
			w.Header().Set("X-Content-Type-Options", "nosniff")
			w.WriteHeader(http.StatusOK)
			_, _ = w.Write(data)
		}
	}
}

func exportCallIntelligence(ctx context.Context, pool *pgxpool.Pool, scope callSearchScope) ([]byte, error) {
	if pool == nil {
		return nil, errors.New("database unavailable")
	}
	tx, err := pool.BeginTx(ctx, pgx.TxOptions{AccessMode: pgx.ReadOnly, IsoLevel: pgx.RepeatableRead})
	if err != nil {
		return nil, err
	}
	defer func() {
		cleanup, cancel := context.WithTimeout(context.WithoutCancel(ctx), time.Second)
		defer cancel()
		_ = tx.Rollback(cleanup)
	}()
	calls, err := readCallSearchSummaries(ctx, tx, scope, nil, callExportLimit+1)
	if err != nil {
		return nil, err
	}
	if len(calls) > callExportLimit {
		return nil, errCallExportLimit
	}
	facts, err := readCallExportFacts(ctx, tx, scope)
	if err != nil {
		return nil, err
	}
	if len(calls) != len(facts) {
		return nil, errors.New("inconsistent call export snapshot")
	}
	if err := tx.Commit(ctx); err != nil {
		return nil, err
	}

	// Buffer the bounded result so failures cannot produce a partial attachment.
	var data bytes.Buffer
	writer := csv.NewWriter(&data)
	// Keep LF record separators: encoding/csv's CRLF mode drops embedded CR.
	if err := writer.Write(callExportColumns); err != nil {
		return nil, err
	}
	for i, call := range calls {
		if err := ctx.Err(); err != nil {
			return nil, err
		}
		if call.Identity != facts[i].Identity {
			return nil, errors.New("inconsistent call export identity")
		}
		if err := writer.Write(callExportRecord(call, facts[i])); err != nil {
			return nil, err
		}
	}
	writer.Flush()
	if err := writer.Error(); err != nil {
		return nil, err
	}
	return data.Bytes(), ctx.Err()
}

func readCallExportFacts(ctx context.Context, tx pgx.Tx, scope callSearchScope) ([]callExportFacts, error) {
	page, args := callSearchPageSQL(scope, nil, callExportLimit+1)
	rows, err := tx.Query(ctx, page+`
	SELECT page.node,page.boot,page.logical_call, attempts.observed,attempts.successful,
	       CASE WHEN attempts.successful=1 THEN attempts.first_successful END,
	       route.attempt,route.observed_us,route.facts,media.attempt,media.observed_us,media.facts
	FROM page
	CROSS JOIN LATERAL (
	    SELECT count(DISTINCT m.attempt) AS observed,
	           count(DISTINCT m.attempt) FILTER (WHERE m.phase='cdr.ended' AND m.sip_response BETWEEN 200 AND 299) AS successful,
	           min(m.attempt) FILTER (WHERE m.phase='cdr.ended' AND m.sip_response BETWEEN 200 AND 299) AS first_successful
	    FROM luminor.cdr_milestone AS m
	    WHERE (m.node,m.boot,m.logical_call)=(page.node,page.boot,page.logical_call) AND m.leg='egress' AND m.attempt>0
	) AS attempts
	LEFT JOIN LATERAL (
	    SELECT r.attempt,r.observed_us,r.facts
	    FROM luminor.call_routing_attempt AS r
	    WHERE (r.node,r.boot,r.logical_call)=(page.node,page.boot,page.logical_call)
	      AND (attempts.successful=0 OR (attempts.successful=1 AND r.attempt=attempts.first_successful))
	    ORDER BY r.observed_us DESC,r.attempt DESC LIMIT 1
	) AS route ON true
	LEFT JOIN luminor.call_media_attempt AS media ON
	    (media.node,media.boot,media.logical_call)=(page.node,page.boot,page.logical_call)
	    AND attempts.successful=1 AND media.attempt=attempts.first_successful
	ORDER BY page.anchor_us DESC,page.node DESC,page.boot DESC,page.logical_call DESC`, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	result := make([]callExportFacts, 0, callExportLimit)
	for rows.Next() {
		var item callExportFacts
		var routeNumber, routeObserved, mediaNumber, mediaObserved *int64
		var routeData, mediaData []byte
		if err := rows.Scan(&item.Identity.Node, &item.Identity.Boot, &item.Identity.Call, &item.ObservedAttempts,
			&item.SuccessfulCount, &item.SuccessfulAttempt, &routeNumber, &routeObserved, &routeData,
			&mediaNumber, &mediaObserved, &mediaData); err != nil {
			return nil, err
		}
		if routeNumber != nil {
			route, err := decodeRetainedRoutingAttempt(routeData, *routeNumber, routeObserved)
			if err != nil {
				return nil, err
			}
			item.Routing = &route
		}
		if mediaNumber != nil {
			media, err := decodeRetainedMediaAttempt(mediaData, *mediaNumber, mediaObserved)
			if err != nil {
				return nil, err
			}
			if media.OfferRefusal != "" {
				return nil, errors.New("successful egress attempt has a media offer refusal")
			}
			item.Media = &media
		}
		result = append(result, item)
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	return result, nil
}

func callExportText(value string) string {
	trimmed := strings.TrimLeftFunc(value, func(r rune) bool { return unicode.IsSpace(r) || r == '\uFEFF' })
	first, _ := utf8.DecodeRuneInString(trimmed)
	if strings.ContainsRune("=+-@＝＋－＠", first) || strings.HasPrefix(value, "\t") || strings.HasPrefix(value, "\r") || strings.HasPrefix(value, "\n") {
		return "'" + value
	}
	return value
}

func callExportInt[T ~int64 | ~int16](value *T) string {
	if value == nil {
		return ""
	}
	return strconv.FormatInt(int64(*value), 10)
}

func callExportInstant(value *int64) string {
	if value == nil {
		return ""
	}
	return time.UnixMicro(*value).UTC().Format("2006-01-02T15:04:05.000000Z")
}

func callExportRecord(call callSearchSummary, facts callExportFacts) []string {
	o := call.Overview
	row := []string{
		callExportText(call.Identity.Node), callExportText(call.Identity.Boot), callExportText(call.Identity.Call),
		callExportInstant(&call.SearchStartedUS), callExportText(o.State), callExportInstant(o.StartedUS), callExportInstant(o.ProgressedUS),
		callExportInstant(o.AnsweredUS), callExportInstant(o.EndedUS), callExportInstant(o.ObservationLostUS),
		callExportInt(o.SetupUS), callExportInt(o.TotalUS), callExportInt(o.BillableUS), callExportInt(o.PDDUS),
		callExportInt(o.AnswerSIPCode), callExportInt(o.FinalSIPCode), strconv.FormatInt(facts.ObservedAttempts, 10),
		strconv.FormatInt(facts.SuccessfulCount, 10), callExportInt(facts.SuccessfulAttempt),
	}
	if r := facts.Routing; r != nil {
		basis := "latest_observed"
		if facts.SuccessfulCount == 1 {
			basis = "successful_egress"
		}
		row = append(row, basis, strconv.FormatUint(uint64(r.Number), 10), callExportText(r.Ingress), callExportText(r.Route),
			callExportText(r.Group), callExportText(r.Strategy), callExportText(r.Host), callExportOptionalUint(r.Port),
			callExportText(r.Profile), callExportText(r.MediaEngine), callExportOptionalUint(r.RetryCode))
	} else {
		row = append(row, make([]string, 11)...)
	}
	if m := facts.Media; m != nil {
		row = append(row, strconv.FormatUint(uint64(m.Number), 10))
		row = append(row, callExportQuality(m.Ingress.Quality)...)
		row = append(row, callExportQuality(m.Egress.Quality)...)
	} else {
		row = append(row, make([]string, 7)...)
	}
	if r := facts.Routing; r != nil {
		row = append(row, callExportText(r.EgressTrunk), callExportText(r.ProfileSHA256), callExportText(r.MediaRelayMode))
	} else {
		row = append(row, "", "", "")
	}
	return append(row, callExportOptionalText(call.OriginNumber), callExportOptionalText(call.DestinationNumber))
}

func callExportOptionalText(value *string) string {
	if value == nil {
		return ""
	}
	return callExportText(*value)
}

func callExportOptionalUint(value uint16) string {
	if value == 0 {
		return ""
	}
	return strconv.FormatUint(uint64(value), 10)
}

func callExportQuality(value *mediatrace.RTCPQuality) []string {
	if value == nil {
		return []string{"", "", ""}
	}
	return []string{strconv.FormatUint(uint64(value.MOSTenths), 10), strconv.FormatUint(uint64(value.ReportedLossPercent), 10), strconv.FormatUint(uint64(value.JitterMS), 10)}
}
