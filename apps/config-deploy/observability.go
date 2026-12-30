//go:build linux

package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"mime"
	"net"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"
	"time"

	"github.com/rafaelvalquer/Luminor_SBC/internal/cdrspool"
	"github.com/rafaelvalquer/Luminor_SBC/internal/configuration"
)

const (
	spoolMetricsSocket          = "/run/luminor-cdr-metrics/metrics.sock"
	runtimeOpenSIPS             = "/run/luminor-sbc-signaling/opensips.cfg"
	sipTraceUnit                = "luminor-sbc-sip-trace.service"
	cdrReplayGauge              = "luminor_sbc_cdr_journal_replay_up"
	routingReplayGauge          = "luminor_sbc_routing_trace_journal_replay_up"
	routingDeliveryGauge        = "luminor_sbc_routing_trace_delivery_replay_up"
	maxReplayMetrics            = 64 * 1024
	cdrFrameRequirement         = "# luminor-requires: cdr-journal-frame-v2"
	cdrFrameEmitter             = `raise_event("E_LUMINOR_CDR_JOURNAL", , $avp(cdr_frame));`
	routingR2Requirement        = "# luminor-requires: routing-provenance-v2"
	routingR2Emitter            = `pv_printf($avp(trace_attempt_row), "r2|`
	routingR3Requirement        = "# luminor-requires: routing-evaluation-v3"
	routingR3Emitter            = `pv_printf($avp(trace_attempt_row), "r3|`
	routingR4Requirement        = "# luminor-requires: routing-relay-affinity-v1"
	routingR4Emitter            = `pv_printf($var(trace_affinity_row), "r4|$avp(trace_attempt_row)|$b2b_logic.ctx(media_relay_mode)");`
	routingAdmissionRequirement = "# luminor-requires: routing-admission-a1"
	routingAdmissionEvent       = "E_LUMINOR_ROUTING_ADMISSION"
	mediaCodecRequirement       = "# luminor-requires: media-observation-m3"
	mediaCodecParameter         = `modparam("rtp_relay", "media_audio_codec", 1)`
	mediaRefusalRequirement     = "# luminor-requires: media-offer-refusal-mf1"
	mediaRefusalParameter       = `modparam("rtp_relay", "media_offer_refusal", 1)`
	mediaObservationEvent       = "E_LUMINOR_MEDIA_OBSERVATION"
)

type observabilityPolicy struct {
	cdrSubscription     string
	routingSubscription string
	rtcpWindowJournal   string
	rtcpDeferredReoffer bool
	ladder              bool
	ladderBindContext   bool
	ladderContextV2     bool
	framedCDR           bool
	routingR2           bool
	routingR3           bool
	routingR4           bool
	routingAdmission    bool
	mediaCodecHistory   bool
	mediaRefusalHistory bool
}

const ladderV2Requirement = "# luminor-requires: ladder-bind-context-b2"

func ladderV2Required(artifact string) bool {
	return strings.Contains("\n"+artifact+"\n", "\n"+ladderV2Requirement+"\n")
}

func observabilityRequirements(profile []byte, artifact string) (observabilityPolicy, error) {
	w2Journal := os.Getenv("LUMINOR_OBSERVABILITY_RTCP_WINDOW_JOURNAL")
	deferred := os.Getenv("LUMINOR_RTCP_W2_DEFERRED")
	if deferred != "" && deferred != "0" && deferred != "1" {
		return observabilityPolicy{}, errors.New("invalid RTCP W2 deferred selection")
	}
	if deferred == "1" && w2Journal == "" {
		return observabilityPolicy{}, errors.New("RTCP W2 deferred reoffers require a journal")
	}
	var fields struct {
		Observability json.RawMessage `json:"observability"`
		SIPListeners  json.RawMessage `json:"sip_listeners"`
	}
	if err := json.Unmarshal(profile, &fields); err != nil {
		return observabilityPolicy{}, errors.New("invalid stored revision profile")
	}
	r4Markers, r4Emitters := routingRelayAffinityArtifact(artifact)
	if (r4Markers != 0 || r4Emitters != 0) &&
		(r4Markers != 1 || r4Emitters != 1 || len(fields.Observability) == 0 ||
			w2Journal == "" || deferred != "1" || os.Getenv("LUMINOR_W2_STANDARD_AFFINITY") != "1") {
		return observabilityPolicy{}, errors.New("routing relay affinity requires its canonical emitter and selected dual runtime")
	}
	if len(fields.Observability) == 0 {
		if ladderV2Required(artifact) {
			return observabilityPolicy{}, errors.New("SIP Ladder b2 requires declared observability")
		}
		if w2Journal != "" {
			return observabilityPolicy{}, errors.New("RTCP W2 requires standard observability")
		}
		if !cdrFrameArtifactMatches(artifact, false) {
			return observabilityPolicy{}, errors.New("framed CDR requires a declared observability profile")
		}
		if !routingArtifactMatches(artifact, false, false) {
			return observabilityPolicy{}, errors.New("routing journal capability requires a declared observability profile")
		}
		if !(observabilityPolicy{}).mediaArtifactMatches(artifact) {
			return observabilityPolicy{}, errors.New("media observation history requires a declared observability profile")
		}
		return observabilityPolicy{}, nil
	}
	var declared struct {
		Level               string          `json:"level"`
		Trunks              []string        `json:"sip_ladder_trunks"`
		Format              json.RawMessage `json:"cdr_journal_format"`
		RoutingFormat       json.RawMessage `json:"routing_journal_format"`
		RoutingAdmission    json.RawMessage `json:"routing_admission"`
		MediaCodecHistory   json.RawMessage `json:"media_codec_history"`
		MediaRefusalHistory json.RawMessage `json:"media_offer_refusal_history"`
	}
	if err := json.Unmarshal(fields.Observability, &declared); err != nil ||
		(declared.Level != "essential" && declared.Level != "standard") ||
		(declared.Level == "essential" && len(declared.Trunks) != 0) {
		return observabilityPolicy{}, errors.New("invalid stored observability policy")
	}
	format := "v1"
	if len(declared.Format) != 0 {
		var declaredFormat *string
		if json.Unmarshal(declared.Format, &declaredFormat) != nil || declaredFormat == nil ||
			(*declaredFormat != "v1" && *declaredFormat != "v2") {
			return observabilityPolicy{}, errors.New("invalid declared CDR journal format")
		}
		format = *declaredFormat
	}
	routingFormat := "r1"
	if len(declared.RoutingFormat) != 0 {
		var declaredFormat *string
		if json.Unmarshal(declared.RoutingFormat, &declaredFormat) != nil || declaredFormat == nil ||
			(*declaredFormat != "r1" && *declaredFormat != "r2" && *declaredFormat != "r3") {
			return observabilityPolicy{}, errors.New("invalid declared routing journal format")
		}
		routingFormat = *declaredFormat
	}
	if routingFormat != "r1" && declared.Level != "standard" {
		return observabilityPolicy{}, errors.New("routing journal r2 and r3 require standard observability")
	}
	var routingAdmission *bool
	if len(declared.RoutingAdmission) != 0 &&
		(json.Unmarshal(declared.RoutingAdmission, &routingAdmission) != nil || routingAdmission == nil) {
		return observabilityPolicy{}, errors.New("invalid declared routing admission policy")
	}
	admission := routingAdmission != nil && *routingAdmission
	if admission && (declared.Level != "standard" || routingFormat == "r1") {
		return observabilityPolicy{}, errors.New("routing admission requires standard observability and routing journal r2 or r3")
	}
	var mediaCodecHistory *bool
	if len(declared.MediaCodecHistory) != 0 &&
		(json.Unmarshal(declared.MediaCodecHistory, &mediaCodecHistory) != nil || mediaCodecHistory == nil) {
		return observabilityPolicy{}, errors.New("invalid declared media codec history policy")
	}
	codecHistory := mediaCodecHistory != nil && *mediaCodecHistory
	if codecHistory && declared.Level != "standard" {
		return observabilityPolicy{}, errors.New("media codec history requires standard observability")
	}
	var mediaRefusalHistory *bool
	if len(declared.MediaRefusalHistory) != 0 &&
		(json.Unmarshal(declared.MediaRefusalHistory, &mediaRefusalHistory) != nil || mediaRefusalHistory == nil) {
		return observabilityPolicy{}, errors.New("invalid declared media offer refusal history policy")
	}
	refusalHistory := mediaRefusalHistory != nil && *mediaRefusalHistory
	if refusalHistory && declared.Level != "standard" {
		return observabilityPolicy{}, errors.New("media offer refusal history requires standard observability")
	}
	v2Context := len(declared.Trunks) != 0 && len(fields.SIPListeners) != 0
	if ladderV2Required(artifact) != v2Context {
		return observabilityPolicy{}, errors.New("compiled SIP Ladder listener context does not match the revision")
	}
	policy := observabilityPolicy{
		cdrSubscription:     journalSubscription(artifact, "E_LUMINOR_CDR_JOURNAL"),
		ladder:              len(declared.Trunks) != 0,
		ladderBindContext:   len(declared.Trunks) != 0 && os.Getenv("LUMINOR_SIP_LADDER_BIND_CONTEXT") == "1",
		ladderContextV2:     v2Context,
		framedCDR:           format == "v2",
		routingR2:           routingFormat != "r1",
		routingR3:           routingFormat == "r3",
		routingR4:           r4Markers == 1,
		routingAdmission:    admission,
		mediaCodecHistory:   codecHistory,
		mediaRefusalHistory: refusalHistory,
	}
	if !cdrFrameArtifactMatches(artifact, policy.framedCDR) {
		return observabilityPolicy{}, errors.New("compiled CDR journal format does not match the declared profile")
	}
	if !routingArtifactMatches(artifact, policy.routingR2, policy.routingR3) {
		return observabilityPolicy{}, errors.New("compiled routing journal format does not match the declared profile")
	}
	if declared.Level == "standard" {
		policy.routingSubscription = journalSubscription(artifact, "E_LUMINOR_ROUTING_ATTEMPT")
	}
	if !policy.routingAdmissionMatches(artifact) {
		return observabilityPolicy{}, errors.New("compiled routing admission does not match the declared profile")
	}
	if !policy.mediaArtifactMatches(artifact) {
		return observabilityPolicy{}, errors.New("compiled media observation history does not match the declared profile and routing journal")
	}
	if w2Journal != "" {
		routingPath := subscriptionPath(policy.routingSubscription, "E_LUMINOR_ROUTING_ATTEMPT")
		if routingPath == "" || w2Journal != filepath.Join(filepath.Dir(filepath.Dir(routingPath)), "rtcp-window", "events.log") {
			return observabilityPolicy{}, errors.New("RTCP W2 journal does not match the observability profile")
		}
		policy.rtcpWindowJournal = w2Journal
		policy.rtcpDeferredReoffer = deferred == "1"
	}
	if policy.cdrSubscription == "" || (declared.Level == "standard" && policy.routingSubscription == "") {
		return observabilityPolicy{}, errors.New("compiled observability subscriptions are missing or invalid")
	}
	return policy, nil
}

func routingRelayAffinityArtifact(artifact string) (markers, emitters int) {
	for _, line := range strings.Split(artifact, "\n") {
		switch strings.TrimSpace(line) {
		case routingR4Requirement:
			markers++
		case routingR4Emitter:
			emitters++
		}
	}
	return markers, emitters
}

func cdrFrameArtifactMatches(artifact string, framed bool) bool {
	requirements, emitters := 0, 0
	for _, line := range strings.Split(artifact, "\n") {
		switch strings.TrimSpace(line) {
		case cdrFrameRequirement:
			requirements++
		case cdrFrameEmitter:
			emitters++
		}
	}
	if framed {
		return requirements == 1 && emitters == 1
	}
	return requirements == 0 && emitters == 0
}

func routingArtifactMatches(artifact string, r2, r3 bool) bool {
	r2Markers, r2Emitters, r3Markers, r3Emitters := 0, 0, 0, 0
	for _, line := range strings.Split(artifact, "\n") {
		line = strings.TrimSpace(line)
		switch {
		case line == routingR2Requirement:
			r2Markers++
		case line == routingR3Requirement:
			r3Markers++
		case strings.HasPrefix(line, routingR2Emitter):
			r2Emitters++
		case strings.HasPrefix(line, routingR3Emitter):
			r3Emitters++
		}
	}
	if r2Markers != r2Emitters || r2Markers > 1 || r3Markers != r3Emitters || r3Markers > 1 {
		return false
	}
	return (r2Markers == 1) == r2 && (r3Markers == 1) == r3
}

func mediaArtifactState(artifact, marker, parameterName, directive string) (requested, valid bool) {
	markers, parameters := 0, 0
	for _, line := range strings.Split(artifact, "\n") {
		line = strings.TrimSpace(line)
		switch {
		case line == marker:
			markers++
		case strings.HasPrefix(line, "modparam") && strings.Contains(line, parameterName):
			if line != directive {
				return true, false
			}
			parameters++
		}
	}
	return markers != 0 || parameters != 0, markers == parameters && markers <= 1
}

func mediaCodecArtifactState(artifact string) (requested, valid bool) {
	return mediaArtifactState(artifact, mediaCodecRequirement, `"media_audio_codec"`, mediaCodecParameter)
}

func mediaRefusalArtifactState(artifact string) (requested, valid bool) {
	return mediaArtifactState(artifact, mediaRefusalRequirement, `"media_offer_refusal"`, mediaRefusalParameter)
}

func (policy observabilityPolicy) mediaArtifactMatches(artifact string) bool {
	codec, codecValid := mediaCodecArtifactState(artifact)
	refusal, refusalValid := mediaRefusalArtifactState(artifact)
	if !codecValid || !refusalValid || codec != policy.mediaCodecHistory || refusal != policy.mediaRefusalHistory {
		return false
	}
	if !codec && !refusal {
		return true
	}
	routingPath := subscriptionPath(policy.routingSubscription, "E_LUMINOR_ROUTING_ATTEMPT")
	subscriptions := 0
	for _, line := range strings.Split(artifact, "\n") {
		line = strings.TrimSpace(line)
		if strings.HasPrefix(line, "subscribe_event") && strings.Contains(line, `"`+mediaObservationEvent+`"`) {
			if routingPath == "" || subscriptionPath(line, mediaObservationEvent) != routingPath {
				return false
			}
			subscriptions++
		}
	}
	return subscriptions == 1
}

func (policy observabilityPolicy) routingAdmissionMatches(artifact string) bool {
	markers, emitters, raises, subscriptions := 0, 0, 0, 0
	path := subscriptionPath(policy.routingSubscription, "E_LUMINOR_ROUTING_ATTEMPT")
	for _, line := range strings.Split(artifact, "\n") {
		line = strings.TrimSpace(line)
		switch {
		case line == routingAdmissionRequirement:
			markers++
		case strings.HasPrefix(line, `pv_printf($avp(admission_trace_row), "a1|`):
			emitters++
		case line == `raise_event("E_LUMINOR_ROUTING_ADMISSION", , $avp(admission_trace_row));`:
			raises++
		case strings.HasPrefix(line, "#"):
			continue
		case strings.Contains(line, routingAdmissionEvent):
			if !policy.routingAdmission || path == "" || subscriptionPath(line, routingAdmissionEvent) != path {
				return false
			}
			subscriptions++
		}
	}
	if policy.routingAdmission {
		return markers == 1 && emitters == 1 && raises == 1 && subscriptions == 1
	}
	return markers == 0 && emitters == 0 && raises == 0
}

func subscriptionPath(line, event string) string {
	value, ok := strings.CutPrefix(line, fmt.Sprintf(`subscribe_event("%s", "flatstore:`, event))
	if !ok {
		return ""
	}
	path, ok := strings.CutSuffix(value, `");`)
	if !ok || !filepath.IsAbs(path) || filepath.Clean(path) != path {
		return ""
	}
	return path
}

func journalSubscription(artifact, event string) string {
	var subscription string
	for _, line := range strings.Split(artifact, "\n") {
		line = strings.TrimSpace(line)
		if subscriptionPath(line, event) != "" {
			if subscription != "" {
				return ""
			}
			subscription = line
		}
	}
	return subscription
}

func (policy observabilityPolicy) consumersReady(ctx context.Context) error {
	if policy.cdrSubscription == "" {
		return nil
	}
	ctx, cancel := context.WithTimeout(ctx, 2*time.Second)
	defer cancel()
	if policy.routingAdmission {
		capability, err := exec.CommandContext(ctx, "/usr/bin/dpkg-query", "-W", "-f", "${db:Status-Status}:${X-Luminor-Routing-Admission}",
			"luminor-sbc-config").Output()
		if err != nil || string(capability) != "installed:a1" {
			return errors.New("routing admission requires a compatible configuration package")
		}
	}
	transport := &http.Transport{DialContext: func(ctx context.Context, _, _ string) (net.Conn, error) {
		return (&net.Dialer{}).DialContext(ctx, "unix", spoolMetricsSocket)
	}}
	defer transport.CloseIdleConnections()
	client := &http.Client{Transport: transport, CheckRedirect: func(*http.Request, []*http.Request) error {
		return http.ErrUseLastResponse
	}}
	cdrPath := subscriptionPath(policy.cdrSubscription, "E_LUMINOR_CDR_JOURNAL")
	if !journalFileReady(cdrPath) || readReplayMetrics(ctx, client, "/metrics", cdrReplayGauge) != nil {
		return errors.New("CDR journal replay is unavailable")
	}
	if policy.framedCDR && cdrspool.VerifyActiveJournalFrame(ctx, spoolMetricsSocket, cdrPath) != nil {
		return errors.New("active CDR spool has not confirmed framed journal support")
	}
	if policy.routingSubscription != "" &&
		(!journalFileReady(subscriptionPath(policy.routingSubscription, "E_LUMINOR_ROUTING_ATTEMPT")) ||
			readReplayMetrics(ctx, client, "/routing/metrics", routingReplayGauge, routingDeliveryGauge) != nil) {
		return errors.New("Routing Trace replay is unavailable")
	}
	routingPath := subscriptionPath(policy.routingSubscription, "E_LUMINOR_ROUTING_ATTEMPT")
	if policy.routingR3 {
		if cdrspool.VerifyActiveRoutingEvaluation(ctx, spoolMetricsSocket, routingPath) != nil {
			return errors.New("active CDR spool has not confirmed routing evaluation r3 support")
		}
	} else if policy.routingR2 && cdrspool.VerifyActiveRoutingProvenance(ctx, spoolMetricsSocket, routingPath) != nil {
		return errors.New("active CDR spool has not confirmed routing provenance r2 support")
	}
	if policy.routingR4 && cdrspool.VerifyActiveRoutingRelayAffinity(ctx, spoolMetricsSocket, routingPath) != nil {
		return errors.New("active CDR spool has not confirmed routing relay affinity r4 support")
	}
	if policy.mediaCodecHistory && cdrspool.VerifyActiveMediaCodecs(ctx, spoolMetricsSocket, routingPath) != nil {
		return errors.New("active CDR spool has not confirmed media codec history m3 support")
	}
	if policy.mediaRefusalHistory && cdrspool.VerifyActiveMediaRefusal(ctx, spoolMetricsSocket, routingPath) != nil {
		return errors.New("active CDR spool has not confirmed media offer refusal history mf1 support")
	}
	if policy.rtcpWindowJournal != "" && !journalFileReady(policy.rtcpWindowJournal) {
		return errors.New("RTCP W2 journal is unavailable")
	}
	if policy.ladder && !ladderListening(ctx, policy.ladderContextVersion()) {
		return errors.New("SIP Ladder listener is unavailable")
	}
	return nil
}

func journalFileReady(path string) bool {
	info, err := os.Lstat(path)
	return err == nil && info.Mode() == 0640 && info.Sys().(*syscall.Stat_t).Nlink == 1
}

func readReplayMetrics(ctx context.Context, client *http.Client, path string, gauges ...string) error {
	request, err := http.NewRequestWithContext(ctx, http.MethodGet, "http://localhost"+path, nil)
	if err != nil {
		return err
	}
	response, err := client.Do(request)
	if err != nil {
		return err
	}
	defer response.Body.Close()
	mediaType, params, err := mime.ParseMediaType(response.Header.Get("Content-Type"))
	if response.StatusCode != http.StatusOK || err != nil || mediaType != "text/plain" || params["version"] != "0.0.4" {
		return errors.New("invalid spool metrics response")
	}
	body, err := io.ReadAll(io.LimitReader(response.Body, maxReplayMetrics+1))
	if err != nil || len(body) > maxReplayMetrics {
		return errors.New("invalid spool metrics size")
	}
	found := make(map[string]bool, len(gauges))
	for _, gauge := range gauges {
		found[gauge] = false
	}
	for _, line := range strings.Split(string(body), "\n") {
		key, value, ok := strings.Cut(line, " ")
		if seen, wanted := found[key]; wanted {
			if seen || !ok || value != "1" {
				return errors.New("replay gauge is not ready")
			}
			found[key] = true
		}
	}
	for _, seen := range found {
		if !seen {
			return errors.New("replay gauge is absent")
		}
	}
	return nil
}

func (policy observabilityPolicy) ladderContextVersion() string {
	if policy.ladderContextV2 {
		return "b2"
	}
	if policy.ladderBindContext {
		return "b1"
	}
	return ""
}

func ladderListening(ctx context.Context, bindContext string) bool {
	output, err := exec.CommandContext(ctx, "/usr/bin/systemctl", "show", "--property=MainPID", "--value", sipTraceUnit).Output()
	if err != nil {
		return false
	}
	pid, err := strconv.Atoi(strings.TrimSpace(string(output)))
	if err != nil || pid <= 0 {
		return false
	}
	if bindContext != "" {
		path := "/run/luminor-sbc-sip-trace/listener-context"
		if bindContext == "b2" {
			path += "-v2"
		}
		marker, err := os.ReadFile(path)
		if err != nil || string(marker) != fmt.Sprintf("%s %d\n", bindContext, pid) {
			return false
		}
	}
	current, err := os.Stat("/proc/self/ns/net")
	if err != nil {
		return false
	}
	collector, err := os.Stat(fmt.Sprintf("/proc/%d/ns/net", pid))
	if err != nil || !os.SameFile(current, collector) {
		return false
	}
	output, err = exec.CommandContext(ctx, "/usr/bin/ss", "-H", "-lunp", "sport", "=", ":9060").Output()
	if err != nil {
		return false
	}
	for _, line := range strings.Split(string(output), "\n") {
		fields := strings.Fields(line)
		if len(fields) >= 5 && fields[3] == "127.0.0.1:9060" && strings.Contains(line, fmt.Sprintf("pid=%d,", pid)) {
			return true
		}
	}
	return false
}

func (policy observabilityPolicy) activeReady(ctx context.Context) error {
	if policy.cdrSubscription == "" {
		return nil
	}
	if err := policy.consumersReady(ctx); err != nil {
		return err
	}
	file, err := os.Open(runtimeOpenSIPS)
	if err != nil {
		return errors.New("active OpenSIPS runtime is unavailable")
	}
	defer file.Close()
	const maxRuntimeBytes = configuration.MaxArtifactBytes + 16384
	config, err := io.ReadAll(io.LimitReader(file, maxRuntimeBytes+1))
	if err != nil || len(config) > maxRuntimeBytes {
		return errors.New("active OpenSIPS runtime is invalid")
	}
	return policy.runtimeReady(config)
}

func (policy observabilityPolicy) runtimeReady(config []byte) error {
	if policy.cdrSubscription == "" {
		return nil
	}
	if journalSubscription(string(config), "E_LUMINOR_CDR_JOURNAL") != policy.cdrSubscription ||
		(policy.routingSubscription != "" &&
			journalSubscription(string(config), "E_LUMINOR_ROUTING_ATTEMPT") != policy.routingSubscription) {
		return errors.New("active OpenSIPS runtime lacks required journal subscriptions")
	}
	if !cdrFrameArtifactMatches(string(config), policy.framedCDR) {
		return errors.New("active OpenSIPS runtime has an unexpected CDR journal format")
	}
	if !routingArtifactMatches(string(config), policy.routingR2, policy.routingR3) {
		return errors.New("active OpenSIPS runtime has an unexpected routing journal format")
	}
	r4Markers, r4Emitters := routingRelayAffinityArtifact(string(config))
	if (policy.routingR4 && (r4Markers != 1 || r4Emitters != 1)) ||
		(!policy.routingR4 && (r4Markers != 0 || r4Emitters != 0)) {
		return errors.New("active runtime has unexpected routing relay affinity")
	}
	if !policy.routingAdmissionMatches(string(config)) {
		return errors.New("active OpenSIPS runtime has an unexpected routing admission configuration")
	}
	if !policy.mediaArtifactMatches(string(config)) {
		return errors.New("active OpenSIPS runtime has an unexpected media observation history configuration")
	}
	if policy.rtcpWindowJournal != "" {
		const enableW2 = `modparam("rtp_relay", "media_rtcp_windows", 2)`
		subscription := journalSubscription(string(config), "E_LUMINOR_RTCP_WINDOW")
		if subscriptionPath(subscription, "E_LUMINOR_RTCP_WINDOW") != policy.rtcpWindowJournal ||
			!strings.Contains("\n"+string(config)+"\n", "\n"+enableW2+"\n") {
			return errors.New("active OpenSIPS runtime lacks required RTCP W2 emission")
		}
	}
	if policy.rtcpDeferredReoffer {
		transactions, deferred := 0, 0
		for _, line := range strings.Split(string(config), "\n") {
			switch line {
			case `modparam("rtp_relay", "codec_transactions", 1)`:
				transactions++
			case `modparam("rtp_relay", "codec_deferred_reoffers", 1)`:
				deferred++
			}
		}
		if transactions != 1 || deferred != 1 {
			return errors.New("active OpenSIPS runtime lacks the required deferred codec configuration")
		}
	}
	if policy.ladder && !ladderEmitting(string(config)) {
		return errors.New("active OpenSIPS runtime lacks SIP Ladder emission")
	}
	if version := policy.ladderContextVersion(); version != "" &&
		!strings.Contains("\n"+string(config)+"\n", "\n# luminor-ladder-bind-context: "+version+"\n") {
		return errors.New("active OpenSIPS runtime lacks SIP Ladder listener context")
	}
	return nil
}

func ladderEmitting(config string) bool {
	var socket, trace bool
	for _, line := range strings.Split(config, "\n") {
		switch strings.TrimSpace(line) {
		case `socket=hep_udp:127.0.0.1:9061`:
			socket = true
		case `trace("luminor_ladder", "b", "sip", , , $var(ladder_correlation));`:
			trace = true
		}
	}
	return socket && trace
}
