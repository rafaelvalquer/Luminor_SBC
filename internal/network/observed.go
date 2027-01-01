package network

import (
	"bufio"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/netip"
	"os"
	"os/exec"
	"strconv"
	"strings"
)

type ObservedInterface struct {
	Interface
	Kind             string `json:"kind"`
	AdministrativeUp bool   `json:"administrative_up"`
	OperationalState string `json:"operational_state"`
	VLANParent       bool   `json:"vlan_parent"`
	Alias            string `json:"-"`
}

type ObservedRoute struct {
	Destination string `json:"destination"`
	Gateway     string `json:"gateway,omitempty"`
	Interface   string `json:"interface,omitempty"`
	Metric      uint32 `json:"metric"`
	Table       string `json:"table"`
	Protocol    string `json:"protocol,omitempty"`
	Type        string `json:"type,omitempty"`
	Multipath   bool   `json:"-"`
	Advanced    bool   `json:"-"`
}

type ObservedInventory struct {
	Interfaces []ObservedInterface `json:"interfaces"`
	Routes     []ObservedRoute     `json:"routes"`
	DNS        []string            `json:"dns,omitempty"`
}

func ipJSON(ctx context.Context, target any, args ...string) error {
	if ctx.Err() != nil {
		return ctx.Err()
	}
	output, err := exec.CommandContext(ctx, "/usr/sbin/ip", args...).Output()
	if err != nil {
		return fmt.Errorf("inventário iproute2: %w", err)
	}
	return json.Unmarshal(output, target)
}

func Observe(ctx context.Context) (ObservedInventory, error) {
	links, err := CollectInterfaces()
	if err != nil {
		return ObservedInventory{}, err
	}
	var details []struct {
		Name     string `json:"ifname"`
		State    string `json:"operstate"`
		LinkType string `json:"link_type"`
		Alias    string `json:"ifalias"`
		LinkInfo struct {
			Kind string `json:"info_kind"`
		} `json:"linkinfo"`
	}
	if err := ipJSON(ctx, &details, "-j", "-d", "link", "show"); err != nil {
		return ObservedInventory{}, err
	}
	out := ObservedInventory{Interfaces: []ObservedInterface{}, Routes: []ObservedRoute{}, DNS: observedDNS()}
	for _, link := range links.Interfaces {
		for _, detail := range details {
			if detail.Name != link.Name {
				continue
			}
			kind := detail.LinkInfo.Kind
			if kind == "" {
				kind = detail.LinkType
				if kind == "ether" {
					kind = "physical"
				}
			}
			out.Interfaces = append(out.Interfaces, ObservedInterface{
				Interface: link, Kind: kind, OperationalState: strings.ToLower(detail.State),
				AdministrativeUp: strings.Contains("|"+strings.Join(link.Flags, "|")+"|", "|up|"),
				VLANParent:       (kind == "physical" || kind == "veth") && detail.Alias == "",
				Alias:            detail.Alias,
			})
			break
		}
	}
	for _, family := range []int{4, 6} {
		routes, err := observeRoutes(ctx, family)
		if err != nil {
			return ObservedInventory{}, err
		}
		out.Routes = append(out.Routes, routes...)
	}
	return out, nil
}

func (route ObservedRoute) Default() bool {
	return route.Destination == "0.0.0.0/0" || route.Destination == "::/0"
}

func observeRoutes(ctx context.Context, family int) ([]ObservedRoute, error) {
	type hop struct {
		Gateway string `json:"gateway"`
		Device  string `json:"dev"`
	}
	var raw []struct {
		Destination string          `json:"dst"`
		Type        string          `json:"type"`
		Protocol    string          `json:"protocol"`
		Table       json.RawMessage `json:"table"`
		Metric      uint32          `json:"metric"`
		Nexthops    []hop           `json:"nexthops"`
		Flags       []string        `json:"flags"`
		Preference  string          `json:"pref"`
		Source      string          `json:"prefsrc"`
		NexthopID   uint32          `json:"nhid"`
		Metrics     json.RawMessage `json:"metrics"`
		Expires     json.RawMessage `json:"expires"`
		Scope       string          `json:"scope"`
		hop
	}
	if err := ipJSON(ctx, &raw, "-j", "-"+strconv.Itoa(family), "route", "show", "table", "all"); err != nil {
		return nil, err
	}
	out := make([]ObservedRoute, 0, len(raw))
	for _, entry := range raw {
		table := strings.Trim(string(entry.Table), "\"")
		if table == "" {
			table = "main"
		}
		// The local table mirrors host and broadcast addresses. It is not a static routing table.
		if table == "local" || table == "255" {
			continue
		}
		dst := entry.Destination
		switch {
		case dst == "default":
			dst = "0.0.0.0/0"
			if family == 6 {
				dst = "::/0"
			}
		case !strings.Contains(dst, "/"):
			if family == 4 {
				dst += "/32"
			} else {
				dst += "/128"
			}
		}
		hops := entry.Nexthops
		if len(hops) == 0 {
			hops = []hop{entry.hop}
		}
		for _, h := range hops {
			out = append(out, ObservedRoute{Destination: dst, Gateway: h.Gateway, Interface: h.Device,
				Metric: entry.Metric, Table: table, Protocol: entry.Protocol, Type: entry.Type, Multipath: len(entry.Nexthops) != 0,
				Advanced: len(entry.Flags) > 0 || entry.Source != "" || entry.NexthopID != 0 || len(entry.Metrics) > 0 || len(entry.Expires) > 0 ||
					(entry.Preference != "" && entry.Preference != "medium") || (entry.Scope != "" && entry.Scope != "global")})
		}
	}
	return out, nil
}

func observedDNS() []string {
	file, err := os.Open("/etc/resolv.conf")
	if err != nil {
		return nil
	}
	defer file.Close()
	var servers []string
	scanner := bufio.NewScanner(io.LimitReader(file, 64<<10))
	for scanner.Scan() {
		fields := strings.Fields(scanner.Text())
		if len(fields) < 2 || fields[0] != "nameserver" {
			continue
		}
		if ip, err := netip.ParseAddr(fields[1]); err == nil {
			servers = append(servers, ip.String())
		}
		if len(servers) == 3 {
			break
		}
	}
	return servers
}
