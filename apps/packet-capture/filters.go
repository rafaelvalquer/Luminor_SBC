//go:build linux

package main

import (
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"net"
	"net/netip"
	"os"
	"regexp"
	"slices"
	"strconv"
	"strings"
)

const (
	defaultSeconds = 60
	defaultBytes   = 100_000_000
	maxSeconds     = 300
	maxBytes       = 500_000_000
	maxTotal       = 1_000_000_000
	retention      = 24 * 60 * 60
	minFree        = 512 * 1024 * 1024
)

var (
	interfaceName = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9_.:@-]{0,14}$`)
	nodeName      = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$`)
	profiles      = []string{"sip", "rtp", "rtcp", "sip_rtp_rtcp", "tcp", "udp", "icmp", "general"}
	errPolicy     = errors.New("política de captura indisponível ou divergente")
)

type portRange struct {
	From uint16 `json:"from"`
	To   uint16 `json:"to"`
}

type binding struct {
	Interface string      `json:"interface"`
	Address   string      `json:"address"`
	SIPTCP    []uint16    `json:"sip_tcp"`
	SIPUDP    []uint16    `json:"sip_udp"`
	RTP       []portRange `json:"rtp"`
	RTCP      []portRange `json:"rtcp"`
}

type policy struct {
	Node             string            `json:"node"`
	AllowAny         bool              `json:"allow_any"`
	AllowGeneral     bool              `json:"allow_general"`
	DefaultSeconds   int               `json:"default_seconds"`
	MaxSeconds       int               `json:"max_seconds"`
	DefaultBytes     int64             `json:"default_bytes"`
	MaxBytes         int64             `json:"max_bytes"`
	TotalBytes       int64             `json:"total_bytes"`
	RetentionSeconds int               `json:"retention_seconds"`
	MinFreeBytes     int64             `json:"min_free_bytes"`
	ConfigSHA256     map[string]string `json:"config_sha256"`
	Bindings         []binding         `json:"bindings"`
}

type captureFilters struct {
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

type captureRequest struct {
	Node      string         `json:"node"`
	Interface string         `json:"interface"`
	Profile   string         `json:"profile"`
	Duration  int            `json:"duration_seconds"`
	MaxBytes  int64          `json:"max_bytes"`
	Filters   captureFilters `json:"filters"`
}

type networkInterface struct {
	Name      string   `json:"name"`
	Addresses []string `json:"addresses"`
	Up        bool     `json:"up"`
}

func canonicalIP(text string) (string, error) {
	ip, err := netip.ParseAddr(text)
	if err != nil || ip.Zone() != "" || ip.IsUnspecified() {
		return "", errors.New("endereço IP inválido")
	}
	return ip.Unmap().String(), nil
}

func readPolicy(file *os.File) (policy, error) {
	p := policy{DefaultSeconds: defaultSeconds, MaxSeconds: maxSeconds, DefaultBytes: defaultBytes,
		MaxBytes: maxBytes, TotalBytes: maxTotal, RetentionSeconds: retention, MinFreeBytes: minFree}
	if err := decode(io.LimitReader(file, 65_537), &p); err != nil {
		return p, errPolicy
	}
	if !nodeName.MatchString(p.Node) || len(p.Bindings) == 0 || len(p.Bindings) > 32 ||
		p.DefaultSeconds < 1 || p.DefaultSeconds > p.MaxSeconds || p.MaxSeconds > maxSeconds ||
		p.DefaultBytes < 24 || p.DefaultBytes > p.MaxBytes || p.MaxBytes > maxBytes ||
		p.TotalBytes < p.MaxBytes || p.TotalBytes > maxTotal || p.MinFreeBytes < minFree ||
		p.RetentionSeconds < 60 || p.RetentionSeconds > retention {
		return p, errPolicy
	}
	if p.ConfigSHA256["opensips.cfg"] == "" || p.ConfigSHA256["rtpengine.conf"] == "" || len(p.ConfigSHA256) > 2 {
		return p, errPolicy
	}
	for i := range p.Bindings {
		b := &p.Bindings[i]
		ip, err := canonicalIP(b.Address)
		if !interfaceName.MatchString(b.Interface) || b.Interface == "any" || err != nil ||
			len(b.SIPTCP) > 16 || len(b.SIPUDP) > 16 || len(b.RTP) > 16 || len(b.RTCP) > 16 ||
			slices.Contains(b.SIPTCP, 0) || slices.Contains(b.SIPUDP, 0) {
			return p, errPolicy
		}
		b.Address = ip
		for _, interval := range append(slices.Clone(b.RTP), b.RTCP...) {
			if interval.From == 0 || interval.From > interval.To {
				return p, errPolicy
			}
		}
	}
	return p, nil
}

func (p policy) verifyConfig(directory string) error {
	root, err := os.OpenRoot(directory)
	if err != nil {
		return errPolicy
	}
	defer root.Close()
	contents := make(map[string][]byte, 2)
	for _, name := range []string{"opensips.cfg", "rtpengine.conf"} {
		file, err := root.Open(name)
		if err != nil {
			return errPolicy
		}
		data, readErr := io.ReadAll(io.LimitReader(file, (4<<20)+1))
		file.Close()
		digest := sha256.Sum256(data)
		if readErr != nil || len(data) > 4<<20 || hex.EncodeToString(digest[:]) != p.ConfigSHA256[name] {
			return errPolicy
		}
		contents[name] = data
	}
	return p.verifyBindings(string(contents["opensips.cfg"]), string(contents["rtpengine.conf"]))
}

func (p policy) verifyBindings(signaling, media string) error {
	listeners := make(map[string]bool)
	for _, line := range strings.Split(signaling, "\n") {
		fields := strings.Fields(strings.TrimSpace(line))
		if len(fields) == 0 {
			continue
		}
		value, found := strings.CutPrefix(fields[0], "socket=")
		if !found {
			continue
		}
		transport, endpoint, found := strings.Cut(value, ":")
		if !found || !slices.Contains([]string{"tcp", "udp", "tls"}, transport) {
			continue
		}
		host, port, err := net.SplitHostPort(endpoint)
		if err != nil {
			continue
		}
		address, err := canonicalIP(host)
		if err != nil {
			continue
		}
		if transport == "tls" {
			transport = "tcp"
		}
		listeners[transport+"/"+net.JoinHostPort(address, port)] = true
	}
	mediaFields := make(map[string]string)
	section := ""
	for _, line := range strings.Split(media, "\n") {
		line = strings.TrimSpace(line)
		if strings.HasPrefix(line, "[") {
			section = line
			continue
		}
		if section != "[rtpengine]" {
			continue
		}
		key, value, found := strings.Cut(line, "=")
		key = strings.TrimSpace(key)
		if found && slices.Contains([]string{"interface", "port-min", "port-max"}, key) {
			if _, duplicate := mediaFields[key]; duplicate {
				return errPolicy
			}
			mediaFields[key] = strings.TrimSpace(value)
		}
	}
	for _, b := range p.Bindings {
		for transport, ports := range map[string][]uint16{"tcp": b.SIPTCP, "udp": b.SIPUDP} {
			for _, port := range ports {
				if !listeners[transport+"/"+net.JoinHostPort(b.Address, strconv.Itoa(int(port)))] {
					return errPolicy
				}
			}
		}
		if len(b.RTP)+len(b.RTCP) == 0 {
			continue
		}
		if !slices.Contains(strings.FieldsFunc(mediaFields["interface"], func(r rune) bool { return r == ';' || r == ' ' }), b.Address) {
			return errPolicy
		}
		lower, err1 := strconv.ParseUint(mediaFields["port-min"], 10, 16)
		upper, err2 := strconv.ParseUint(mediaFields["port-max"], 10, 16)
		if err1 != nil || err2 != nil || lower == 0 || upper < lower {
			return errPolicy
		}
		for _, ports := range append(slices.Clone(b.RTP), b.RTCP...) {
			if uint64(ports.From) < lower || uint64(ports.To) > upper {
				return errPolicy
			}
		}
	}
	return nil
}

func (p policy) interfaces() ([]networkInterface, map[string][]binding, error) {
	all, err := net.Interfaces()
	if err != nil {
		return nil, nil, errPolicy
	}
	result := make([]networkInterface, 0)
	active := make(map[string][]binding)
	for _, nic := range all {
		if !slices.ContainsFunc(p.Bindings, func(b binding) bool { return b.Interface == nic.Name }) {
			continue
		}
		addrs, err := nic.Addrs()
		if err != nil {
			continue
		}
		item := networkInterface{Name: nic.Name, Up: nic.Flags&net.FlagUp != 0, Addresses: []string{}}
		for _, address := range addrs {
			if prefix, err := netip.ParsePrefix(address.String()); err == nil {
				item.Addresses = append(item.Addresses, prefix.String())
				for _, b := range p.Bindings {
					if item.Up && b.Interface == nic.Name && b.Address == prefix.Addr().Unmap().String() {
						active[nic.Name] = append(active[nic.Name], b)
					}
				}
			}
		}
		result = append(result, item)
	}
	return result, active, nil
}

func combine(operator string, clauses []string) string {
	return "(" + strings.Join(clauses, " "+operator+" ") + ")"
}

func ports(protocol, address string, singles []uint16, ranges []portRange) string {
	if len(singles)+len(ranges) == 0 {
		return ""
	}
	directions := make([]string, 0, 2)
	for _, direction := range []string{"src", "dst"} {
		var inputs []string
		for _, port := range singles {
			inputs = append(inputs, direction+" port "+strconv.Itoa(int(port)))
		}
		for _, entry := range ranges {
			inputs = append(inputs, fmt.Sprintf("%s portrange %d-%d", direction, entry.From, entry.To))
		}
		directions = append(directions, "("+direction+" host "+address+" and "+combine("or", inputs)+")")
	}
	return "(" + protocol + " and " + combine("or", directions) + ")"
}

func overlapping(a, b []portRange) bool {
	return slices.ContainsFunc(a, func(left portRange) bool {
		return slices.ContainsFunc(b, func(right portRange) bool { return left.From <= right.To && right.From <= left.To })
	})
}

func profileExpression(profile string, bindings []binding) (string, error) {
	var clauses []string
	for _, b := range bindings {
		var transport []string
		switch profile {
		case "sip", "sip_rtp_rtcp":
			transport = []string{ports("tcp", b.Address, b.SIPTCP, nil), ports("udp", b.Address, b.SIPUDP, nil)}
			if profile == "sip_rtp_rtcp" {
				transport = append(transport, ports("udp", b.Address, nil, b.RTP), ports("udp", b.Address, nil, b.RTCP))
			}
		case "rtp", "rtcp":
			if overlapping(b.RTP, b.RTCP) {
				return "", errors.New("RTP e RTCP compartilham portas configuradas")
			}
			selected := b.RTP
			if profile == "rtcp" {
				selected = b.RTCP
			}
			transport = []string{ports("udp", b.Address, nil, selected)}
		case "tcp", "udp":
			transport = []string{"(" + profile + " and host " + b.Address + ")"}
		case "icmp":
			transport = []string{"((icmp or icmp6) and host " + b.Address + ")"}
		case "general":
			return "", nil
		}
		transport = slices.DeleteFunc(transport, func(value string) bool { return value == "" })
		if len(transport) > 0 {
			clauses = append(clauses, combine("or", transport))
		}
	}
	if len(clauses) == 0 {
		return "", errors.New("perfil não configurado na interface")
	}
	return combine("or", clauses), nil
}

func restricted(profile string) bool {
	return profile == "rtp" || profile == "rtcp" || profile == "sip_rtp_rtcp" || profile == "tcp" || profile == "udp" || profile == "general"
}

func (p policy) expression(req *captureRequest, full bool, active map[string][]binding) (string, error) {
	if req.Node != p.Node || !slices.Contains(profiles, req.Profile) {
		return "", errors.New("nó ou perfil inválido")
	}
	if !full && (restricted(req.Profile) || req.Interface == "any") {
		return "", errPermission
	}
	if req.Profile == "general" && !p.AllowGeneral {
		return "", errPermission
	}
	bindings := active[req.Interface]
	if req.Interface == "any" {
		if !p.AllowAny {
			return "", errPermission
		}
		for _, list := range active {
			bindings = append(bindings, list...)
		}
	}
	if len(bindings) == 0 {
		return "", errors.New("interface não autorizada ou inativa")
	}
	if req.Duration == 0 {
		req.Duration = p.DefaultSeconds
	}
	if req.MaxBytes == 0 {
		req.MaxBytes = p.DefaultBytes
	}
	if req.Duration < 1 || req.Duration > p.MaxSeconds || req.MaxBytes < 24 || req.MaxBytes > p.MaxBytes {
		return "", errors.New("limite fora da política do nó")
	}
	base, err := profileExpression(req.Profile, bindings)
	if err != nil {
		return "", err
	}
	var clauses []string
	if base != "" {
		clauses = append(clauses, base)
	}
	for _, field := range []struct {
		qualifier string
		value     *string
	}{
		{"src host ", &req.Filters.SourceIP}, {"dst host ", &req.Filters.DestinationIP}, {"host ", &req.Filters.HostIP},
	} {
		if *field.value == "" {
			continue
		}
		address, err := canonicalIP(*field.value)
		if err != nil {
			return "", err
		}
		*field.value = address
		clauses = append(clauses, field.qualifier+address)
	}
	if req.Filters.CIDR != "" {
		prefix, err := netip.ParsePrefix(req.Filters.CIDR)
		if err != nil {
			return "", errors.New("CIDR inválido")
		}
		req.Filters.CIDR = prefix.Masked().String()
		clauses = append(clauses, "net "+req.Filters.CIDR)
	}
	if port := req.Filters.SourcePort; port != 0 {
		clauses = append(clauses, fmt.Sprintf("src port %d", port))
	}
	if port := req.Filters.DestinationPort; port != 0 {
		clauses = append(clauses, fmt.Sprintf("dst port %d", port))
	}
	if req.Filters.PortFrom != 0 || req.Filters.PortTo != 0 {
		if req.Filters.PortFrom == 0 || req.Filters.PortFrom > req.Filters.PortTo {
			return "", errors.New("intervalo de portas inválido")
		}
		clauses = append(clauses, fmt.Sprintf("portrange %d-%d", req.Filters.PortFrom, req.Filters.PortTo))
	}
	switch req.Filters.Protocol {
	case "tcp", "udp":
		clauses = append(clauses, req.Filters.Protocol)
	case "icmp":
		clauses = append(clauses, "(icmp or icmp6)")
	case "":
	default:
		return "", errors.New("protocolo inválido")
	}
	if len(clauses) == 0 {
		return "", nil
	}
	return combine("and", clauses), nil
}
