package main

import (
	"bytes"
	"context"
	"encoding/binary"
	"encoding/json"
	"errors"
	"io"
	"log/slog"
	"mime"
	"net"
	"net/http"
	"net/netip"
	"regexp"
	"slices"
	"strconv"
	"strings"
	"time"

	"github.com/go-chi/chi/v5"
	"github.com/rafaelvalquer/Luminor_SBC/internal/auth"
)

const (
	packetCaptureSocket          = "/run/luminor-packet-capture/control.sock"
	packetCaptureAPIPath         = "/api/v1/packet-captures"
	packetCaptureLocalPath       = "/v1/packet-captures"
	packetCaptureOwnerHeader     = "X-Luminor-Capture-Owner"
	packetCaptureFullHeader      = "X-Luminor-Capture-Full"
	packetCaptureFullPermission  = "packetcapture:full"
	packetCaptureMaxRequest      = 4096
	packetCaptureMaxMetadata     = 1 << 20
	packetCaptureMaxMetrics      = 4096
	packetCaptureMaxSeconds      = 300
	packetCaptureMaxBytes        = 500_000_000
	packetCaptureHeaderSize      = 24
	packetCaptureDownloadTimeout = 5 * time.Minute
)

var (
	packetCaptureIDPattern        = regexp.MustCompile(`^[a-f0-9]{32}$`)
	packetCaptureNodePattern      = regexp.MustCompile(`^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}$`)
	packetCaptureInterfacePattern = regexp.MustCompile(`^[a-zA-Z0-9][a-zA-Z0-9_.:@-]{0,14}$`)
)

type packetCaptureFilter struct {
	SourceIP        string `json:"source_ip,omitempty"`
	DestinationIP   string `json:"destination_ip,omitempty"`
	HostIP          string `json:"host_ip,omitempty"`
	CIDR            string `json:"cidr,omitempty"`
	SourcePort      uint16 `json:"source_port,omitempty"`
	DestinationPort uint16 `json:"destination_port,omitempty"`
	PortFrom        uint16 `json:"port_from,omitempty"`
	PortTo          uint16 `json:"port_to,omitempty"`
	Protocol        string `json:"protocol,omitempty"`
}

type packetCaptureRequest struct {
	Node            string              `json:"node"`
	Interface       string              `json:"interface"`
	Profile         string              `json:"profile"`
	DurationSeconds int                 `json:"duration_seconds,omitempty"`
	MaxBytes        int64               `json:"max_bytes,omitempty"`
	Filters         packetCaptureFilter `json:"filters"`
}

func (input *packetCaptureRequest) validate() bool {
	if input.Profile == "" {
		input.Profile = "sip"
	}
	if !packetCaptureNodePattern.MatchString(input.Node) || !packetCaptureInterfacePattern.MatchString(input.Interface) ||
		!slices.Contains([]string{"sip", "rtp", "rtcp", "sip_rtp_rtcp", "tcp", "udp", "icmp", "general"}, input.Profile) ||
		input.DurationSeconds < 0 || input.DurationSeconds > packetCaptureMaxSeconds ||
		input.MaxBytes < 0 || (input.MaxBytes > 0 && input.MaxBytes < packetCaptureHeaderSize) ||
		input.MaxBytes > packetCaptureMaxBytes {
		return false
	}
	filter := &input.Filters
	for _, address := range []*string{&filter.SourceIP, &filter.DestinationIP, &filter.HostIP} {
		if *address == "" {
			continue
		}
		ip, err := netip.ParseAddr(*address)
		if err != nil || ip.Zone() != "" {
			return false
		}
		*address = ip.String()
	}
	if filter.CIDR != "" {
		prefix, err := netip.ParsePrefix(filter.CIDR)
		if err != nil {
			return false
		}
		filter.CIDR = prefix.Masked().String()
	}
	if (filter.PortFrom == 0) != (filter.PortTo == 0) || filter.PortFrom > filter.PortTo {
		return false
	}
	return slices.Contains([]string{"", "tcp", "udp", "icmp"}, filter.Protocol)
}

func packetCaptureNeedsFull(profile string) bool {
	return profile == "rtp" || profile == "rtcp" || profile == "sip_rtp_rtcp" || profile == "tcp" || profile == "udp" || profile == "general"
}

func newPacketCaptureClient(socket string) *http.Client {
	return newControlSocketClient(socket, 4*time.Second)
}

func newControlSocketClient(socket string, responseTimeout time.Duration) *http.Client {
	return &http.Client{
		Transport: &http.Transport{
			DialContext: func(ctx context.Context, _, _ string) (net.Conn, error) {
				return (&net.Dialer{Timeout: time.Second}).DialContext(ctx, "unix", socket)
			},
			DisableCompression:     true,
			MaxConnsPerHost:        8,
			IdleConnTimeout:        10 * time.Second,
			ResponseHeaderTimeout:  responseTimeout,
			MaxResponseHeaderBytes: 8 << 10,
		},
		CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
	}
}

type packetCaptureAPI struct {
	client    *http.Client
	authorize func(context.Context, string, string) (auth.Principal, error)
	audit     func(context.Context, int64, string, string) error
	shutdown  context.Context
	downloads chan struct{}
	audits    chan struct{}
}

func registerPacketCaptures(router chi.Router, api packetCaptureAPI) {
	api.downloads = make(chan struct{}, 2)
	api.audits = make(chan struct{}, 2)
	router.Get(packetCaptureAPIPath+"/options", api.handler("read", "/options", http.StatusOK))
	router.Get(packetCaptureAPIPath+"/metrics", api.handler("read", "/metrics", http.StatusOK))
	router.Get(packetCaptureAPIPath, api.handler("read", "", http.StatusOK))
	router.Post(packetCaptureAPIPath, api.handler("start", "", http.StatusAccepted))
	router.Get(packetCaptureAPIPath+"/{id}", api.handler("read", "/{id}", http.StatusOK))
	router.Post(packetCaptureAPIPath+"/{id}/stop", api.handler("stop", "/{id}/stop", http.StatusOK))
	router.Get(packetCaptureAPIPath+"/{id}/download", api.handler("download", "/{id}/download", http.StatusOK))
	router.Delete(packetCaptureAPIPath+"/{id}", api.handler("delete", "/{id}", http.StatusNoContent))
}

func (api packetCaptureAPI) record(actor int64, id, event string) bool {
	select {
	case api.audits <- struct{}{}:
		defer func() { <-api.audits }()
	default:
		slog.Warn("packet capture audit capacity unavailable", "event", event, "actor_id", actor)
		return false
	}
	ctx, cancel := context.WithTimeout(api.shutdown, time.Second)
	defer cancel()
	if err := api.audit(ctx, actor, id, "packetcapture."+event); err != nil {
		slog.Warn("packet capture audit persistence unavailable", "event", event, "actor_id", actor)
		return false
	}
	return true
}

func (api packetCaptureAPI) permission(ctx context.Context, r *http.Request, permission string) (auth.Principal, error) {
	check, cancel := context.WithTimeout(ctx, 2*time.Second)
	defer cancel()
	return api.authorize(check, bearerToken(r), permission)
}

func captureError(w http.ResponseWriter, status int) {
	var message string
	switch status {
	case http.StatusBadRequest, http.StatusUnprocessableEntity:
		message = "invalid packet capture request"
	case http.StatusForbidden:
		message = "packet capture permission denied"
	case http.StatusNotFound:
		message = "packet capture not found"
	case http.StatusConflict:
		message = "packet capture is busy or its state has changed"
	case http.StatusGone:
		message = "packet capture expired"
	case http.StatusTooManyRequests:
		message = "packet capture request limit reached"
	case http.StatusInsufficientStorage:
		message = "packet capture storage unavailable"
	default:
		status = http.StatusServiceUnavailable
		message = "packet capture service unavailable"
	}
	jsonResponse(w, status, map[string]string{"error": message})
}

func (api packetCaptureAPI) handler(action, suffix string, success int) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		deadline := 6 * time.Second
		if action == "download" {
			deadline = packetCaptureDownloadTimeout
		}
		ctx, cancel := context.WithTimeout(r.Context(), deadline)
		defer cancel()
		stop := context.AfterFunc(api.shutdown, cancel)
		defer stop()

		id := chi.URLParam(r, "id")
		auditID := ""
		if packetCaptureIDPattern.MatchString(id) {
			auditID = id
		}
		principal, err := api.permission(ctx, r, "packetcapture:"+action)
		if err != nil {
			if errors.Is(err, auth.ErrUnauthorized) || errors.Is(err, auth.ErrForbidden) {
				api.record(principal.ID, auditID, action+".denied")
			}
			authError(w, err)
			return
		}
		if principal.ID <= 0 {
			authError(w, auth.ErrUnauthorized)
			return
		}
		if principal.Role != "admin" {
			api.record(principal.ID, auditID, action+".denied")
			authError(w, auth.ErrForbidden)
			return
		}
		if (strings.Contains(suffix, "{id}") && auditID == "") || r.URL.RawQuery != "" {
			captureError(w, http.StatusUnprocessableEntity)
			return
		}
		path := packetCaptureLocalPath + strings.Replace(suffix, "{id}", id, 1)
		var body io.Reader
		needsFull := suffix == "/metrics"
		if action == "start" {
			input, valid := readPacketCaptureRequest(w, r)
			if !valid {
				captureError(w, http.StatusUnprocessableEntity)
				return
			}
			needsFull = input.Interface == "any" || packetCaptureNeedsFull(input.Profile)
			encoded, err := json.Marshal(input)
			if err != nil {
				captureError(w, http.StatusServiceUnavailable)
				return
			}
			body = bytes.NewReader(encoded)
		} else if r.ContentLength != 0 {
			captureError(w, http.StatusUnprocessableEntity)
			return
		}
		fullPrincipal, fullErr := api.permission(ctx, r, packetCaptureFullPermission)
		full := fullErr == nil && fullPrincipal.ID == principal.ID
		if !full && !(errors.Is(fullErr, auth.ErrForbidden) && !needsFull) {
			if fullErr == nil {
				fullErr = auth.ErrUnauthorized
			}
			if errors.Is(fullErr, auth.ErrUnauthorized) || errors.Is(fullErr, auth.ErrForbidden) {
				api.record(principal.ID, auditID, action+".denied")
			}
			authError(w, fullErr)
			return
		}
		if action == "download" {
			select {
			case api.downloads <- struct{}{}:
				defer func() { <-api.downloads }()
			default:
				captureError(w, http.StatusTooManyRequests)
				return
			}
		}
		if action != "read" && !api.record(principal.ID, auditID, action+".requested") {
			captureError(w, http.StatusServiceUnavailable)
			return
		}
		request, err := http.NewRequestWithContext(ctx, r.Method, "http://localhost"+path, body)
		if err != nil {
			captureError(w, http.StatusServiceUnavailable)
			return
		}
		request.Header.Set(packetCaptureOwnerHeader, strconv.FormatInt(principal.ID, 10))
		if full {
			request.Header.Set(packetCaptureFullHeader, "1")
		}
		if body != nil {
			request.Header.Set("Content-Type", "application/json")
		}
		response, err := api.client.Do(request)
		if err != nil {
			if action != "read" {
				api.record(principal.ID, auditID, action+".failed")
			}
			captureError(w, http.StatusServiceUnavailable)
			return
		}
		defer response.Body.Close()
		if response.StatusCode != success {
			event := action + ".failed"
			if response.StatusCode == http.StatusForbidden || response.StatusCode == http.StatusNotFound {
				event = action + ".denied"
			}
			if action != "read" || event == "read.denied" {
				api.record(principal.ID, auditID, event)
			}
			captureError(w, response.StatusCode)
			return
		}
		if suffix == "/metrics" {
			packetCaptureMetrics(w, response)
			return
		}
		switch action {
		case "delete":
			api.record(principal.ID, id, "deleted")
			w.Header().Set("Cache-Control", "no-store")
			w.WriteHeader(http.StatusNoContent)
		case "download":
			if streamPacketCapture(ctx, w, response, id) {
				api.record(principal.ID, id, "downloaded")
			} else {
				api.record(principal.ID, id, "download.failed")
			}
		default:
			api.metadata(w, response, principal.ID, action, suffix, id)
		}
	}
}

func packetCaptureMetrics(w http.ResponseWriter, response *http.Response) {
	payload, err := io.ReadAll(io.LimitReader(response.Body, packetCaptureMaxMetrics+1))
	if err != nil || len(payload) > packetCaptureMaxMetrics {
		captureError(w, http.StatusServiceUnavailable)
		return
	}
	w.Header().Set("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
	w.Header().Set("Cache-Control", "no-store")
	w.Header().Set("X-Content-Type-Options", "nosniff")
	_, _ = w.Write(payload)
}

func readPacketCaptureRequest(w http.ResponseWriter, r *http.Request) (packetCaptureRequest, bool) {
	var input packetCaptureRequest
	mediaType, _, err := mime.ParseMediaType(r.Header.Get("Content-Type"))
	if err != nil || mediaType != "application/json" {
		return input, false
	}
	decoder := json.NewDecoder(http.MaxBytesReader(w, r.Body, packetCaptureMaxRequest))
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(&input); err != nil || decoder.Decode(&struct{}{}) != io.EOF {
		return input, false
	}
	valid := input.validate()
	return input, valid
}

type packetCaptureReference struct {
	ID    string `json:"id"`
	Owner int64  `json:"owner_id"`
}

func (ref packetCaptureReference) ownedBy(owner int64) bool {
	return ref.Owner == owner && packetCaptureIDPattern.MatchString(ref.ID)
}

func (api packetCaptureAPI) metadata(w http.ResponseWriter, response *http.Response, owner int64, action, suffix, id string) {
	payload, err := io.ReadAll(io.LimitReader(response.Body, packetCaptureMaxMetadata+1))
	if err != nil || len(payload) > packetCaptureMaxMetadata {
		api.record(owner, id, action+".failed")
		captureError(w, http.StatusServiceUnavailable)
		return
	}
	switch {
	case suffix == "/options":
		var options struct {
			Node string `json:"node"`
		}
		if json.Unmarshal(payload, &options) != nil || !packetCaptureNodePattern.MatchString(options.Node) {
			captureError(w, http.StatusServiceUnavailable)
			return
		}
	case action == "read" && suffix == "":
		var history struct {
			Captures []packetCaptureReference `json:"captures"`
		}
		if json.Unmarshal(payload, &history) != nil || history.Captures == nil {
			captureError(w, http.StatusServiceUnavailable)
			return
		}
		for _, ref := range history.Captures {
			if !ref.ownedBy(owner) {
				api.record(owner, "", "read.denied")
				captureError(w, http.StatusServiceUnavailable)
				return
			}
		}
	default:
		var ref packetCaptureReference
		if json.Unmarshal(payload, &ref) != nil || !ref.ownedBy(owner) || (id != "" && ref.ID != id) {
			api.record(owner, id, action+".failed")
			captureError(w, http.StatusServiceUnavailable)
			return
		}
		switch action {
		case "start":
			api.record(owner, ref.ID, "created")
		case "stop":
			api.record(owner, ref.ID, "stop.accepted")
		}
	}
	jsonResponse(w, response.StatusCode, json.RawMessage(payload))
}

func streamPacketCapture(ctx context.Context, w http.ResponseWriter, response *http.Response, id string) bool {
	if response.ContentLength < packetCaptureHeaderSize || response.ContentLength > packetCaptureMaxBytes ||
		response.Header.Get("Content-Encoding") != "" {
		captureError(w, http.StatusServiceUnavailable)
		return false
	}
	var header [packetCaptureHeaderSize]byte
	if _, err := io.ReadFull(response.Body, header[:]); err != nil {
		captureError(w, http.StatusServiceUnavailable)
		return false
	}
	switch binary.BigEndian.Uint32(header[:4]) {
	case 0xa1b2c3d4, 0xd4c3b2a1, 0xa1b23c4d, 0x4d3cb2a1:
	default:
		captureError(w, http.StatusServiceUnavailable)
		return false
	}
	deadline, _ := ctx.Deadline()
	controller := http.NewResponseController(w)
	if err := controller.SetWriteDeadline(deadline); err != nil && !errors.Is(err, http.ErrNotSupported) {
		captureError(w, http.StatusServiceUnavailable)
		return false
	}
	w.Header().Set("Content-Type", "application/vnd.tcpdump.pcap")
	w.Header().Set("Content-Disposition", `attachment; filename="capture-`+id+`.pcap"`)
	w.Header().Set("Content-Length", strconv.FormatInt(response.ContentLength, 10))
	w.Header().Set("Cache-Control", "no-store")
	w.Header().Set("X-Content-Type-Options", "nosniff")
	if _, err := w.Write(header[:]); err != nil {
		return false
	}
	_, err := io.CopyN(w, response.Body, response.ContentLength-packetCaptureHeaderSize)
	return err == nil
}
