package main

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
)

var linkArgs = []string{"-j", "-d", "-s", "link", "show"}

func routeArgs(family string) []string {
	return []string{"-j", family, "route", "show", "table", "all"}
}

func readNetworkJSON(ctx context.Context, args ...string) (json.RawMessage, error) {
	data, err := boundedCommand(ctx, "/usr/sbin/ip", args...)
	trimmed := bytes.TrimSpace(data)
	if err != nil || len(trimmed) == 0 || trimmed[0] != '[' || !json.Valid(trimmed) {
		return nil, errors.New("inventário iproute2 indisponível")
	}
	return trimmed, nil
}

type linkCounters struct {
	Errors  *uint64 `json:"errors"`
	Dropped *uint64 `json:"dropped"`
}

type linkObservation struct {
	Index     int    `json:"ifindex"`
	Name      string `json:"ifname"`
	OperState string `json:"operstate"`
	Counters  *struct {
		RX linkCounters `json:"rx"`
		TX linkCounters `json:"tx"`
	} `json:"stats64"`
}

func assessLinkCounters(raw json.RawMessage) (string, any, string) {
	var items []linkObservation
	if json.Unmarshal(raw, &items) != nil || len(items) == 0 || len(items) > 128 {
		return "UNKNOWN", nil, "Contadores de interfaces indisponíveis"
	}
	partial, nonzero := false, false
	for _, item := range items {
		if item.Index <= 0 || item.Name == "" || len(item.Name) > 64 {
			return "UNKNOWN", nil, "Inventário de contadores inconsistente"
		}
		if item.Counters == nil {
			partial = true
			continue
		}
		for _, counter := range []*uint64{item.Counters.RX.Errors, item.Counters.RX.Dropped, item.Counters.TX.Errors, item.Counters.TX.Dropped} {
			if counter == nil {
				partial = true
			} else {
				nonzero = nonzero || *counter > 0
			}
		}
	}
	if nonzero {
		return "WARN", items, "Interfaces com erros ou descartes acumulados"
	}
	if partial {
		return "UNKNOWN", items, "Contadores de interfaces parcialmente disponíveis"
	}
	return "PASS", items, "Contadores lidos sem erros ou descartes acumulados"
}

func diagnoseLinkRoutes(ctx context.Context, report *doctorReport) {
	report.check(ctx, "link-counters", "Linux", "rede", "Comparar novas amostras de erros e descartes no namespace da interface.", func(ctx context.Context) (string, any, string) {
		data, _ := readNetworkJSON(ctx, linkArgs...)
		return assessLinkCounters(data)
	})
	for _, family := range []string{"-4", "-6"} {
		report.check(ctx, "routes"+family, "Linux", "rede", "Consultar network check para revisar as tabelas de rotas do namespace.", func(ctx context.Context) (string, any, string) {
			data, err := readNetworkJSON(ctx, routeArgs(family)...)
			var routes []struct {
				Destination string `json:"dst"`
			}
			if err != nil || json.Unmarshal(data, &routes) != nil {
				return "UNKNOWN", nil, "Inventário de rotas indisponível"
			}
			defaults := 0
			for _, route := range routes {
				if route.Destination == "default" {
					defaults++
				}
			}
			evidence := map[string]int{"routes_observed": len(routes), "default_routes_observed": defaults}
			return "PASS", evidence, "Tabelas de rotas enumeradas"
		})
	}
}
