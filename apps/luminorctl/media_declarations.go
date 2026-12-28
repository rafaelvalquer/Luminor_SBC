package main

import (
	"errors"
	"io"
	"net/netip"
	"regexp"
	"slices"
	"strings"

	"github.com/rafaelvalquer/Luminor_SBC/internal/network"
)

var (
	mediaName     = regexp.MustCompile(`^[A-Za-z0-9_.:-]{1,128}$`)
	mediaSelector = regexp.MustCompile(`^[A-Za-z0-9_.-]{1,253}$`)
)

type mediaDeclaration struct {
	Name        string      `json:"name"`
	Selector    string      `json:"local_selector,omitempty"`
	Local       *netip.Addr `json:"local_address,omitempty"`
	Advertised  *netip.Addr `json:"advertised_address,omitempty"`
	AliasOf     string      `json:"alias_of,omitempty"`
	InInventory *bool       `json:"in_local_inventory"`
	InNG        *bool       `json:"in_ng_inventory"`
}

type mediaDeclarations struct {
	Interfaces []mediaDeclaration `json:"interfaces"`
	Overrides  int                `json:"advertised_overrides"`
}

func readMediaDeclarations(path string) (*mediaDeclarations, error) {
	file, err := openProtected(path)
	if err != nil {
		return nil, errors.New("arquivo de configuração de mídia indisponível")
	}
	defer file.Close()
	const limit = 64 << 10
	info, err := file.Stat()
	if err != nil || !info.Mode().IsRegular() || info.Size() <= 0 || info.Size() > limit {
		return nil, errors.New("arquivo de configuração de mídia sem metadados válidos")
	}
	data, err := io.ReadAll(io.LimitReader(file, limit+1))
	if err != nil || len(data) > limit {
		return nil, errors.New("leitura da configuração de mídia indisponível")
	}
	return parseMediaDeclarations(string(data))
}

func parseMediaDeclarations(text string) (*mediaDeclarations, error) {
	var value string
	within, present := false, false
	for line := range strings.SplitSeq(text, "\n") {
		line = strings.TrimSpace(line)
		if strings.HasPrefix(line, "[") {
			within = line == "[rtpengine]"
			continue
		}
		if !within {
			continue
		}
		key, raw, ok := strings.Cut(line, "=")
		if !ok || strings.TrimSpace(key) != "interface" {
			continue
		}
		if present {
			return nil, errors.New("declaração de interfaces de mídia ambígua")
		}
		present, value = true, raw
	}
	entries := strings.Split(strings.TrimSuffix(strings.TrimSpace(value), ";"), ";")
	if !present || len(entries) > 64 {
		return nil, errors.New("declaração de interfaces de mídia ausente ou acima do limite")
	}
	report := &mediaDeclarations{Interfaces: make([]mediaDeclaration, 0, len(entries))}
	for _, entry := range entries {
		row, ok := parseMediaEntry(strings.TrimSpace(entry))
		if !ok {
			return nil, errors.New("formato de interface de mídia sem projeção suportada")
		}
		if row.AliasOf != "" && !slices.ContainsFunc(report.Interfaces, func(target mediaDeclaration) bool {
			return target.AliasOf == "" && target.Name == row.AliasOf
		}) {
			return nil, errors.New("alias de mídia sem interface lógica anterior")
		}
		if row.Advertised != nil {
			report.Overrides++
		}
		report.Interfaces = append(report.Interfaces, row)
	}
	return report, nil
}

func parseMediaEntry(entry string) (mediaDeclaration, bool) {
	if alias, target, ok := strings.Cut(entry, "="); ok {
		row := mediaDeclaration{Name: strings.TrimSpace(alias), AliasOf: strings.TrimSpace(target)}
		return row, mediaName.MatchString(row.Name) && mediaName.MatchString(row.AliasOf)
	}
	name, value, named := strings.Cut(entry, "/")
	if !named {
		name, value = "default", entry
	}
	selector, rawAdvertisement, override := strings.Cut(value, "!")
	row := mediaDeclaration{Name: name, Selector: selector}
	if !mediaName.MatchString(name) {
		return row, false
	}
	if _, err := netip.ParseAddr(selector); err == nil {
		local, ok := mediaIP(selector)
		if !ok {
			return row, false
		}
		row.Local = &local
	} else if !mediaSelector.MatchString(selector) {
		return row, false
	}
	if override {
		addr, ok := mediaIP(rawAdvertisement)
		if !ok || row.Local != nil && row.Local.BitLen() != addr.BitLen() {
			return row, false
		}
		row.Advertised = &addr
	}
	return row, true
}

func mediaIP(value string) (netip.Addr, bool) {
	addr, err := netip.ParseAddr(value)
	addr = addr.Unmap()
	return addr, err == nil && addr.Zone() == "" && !addr.IsUnspecified() && !addr.IsMulticast()
}

func (report *mediaDeclarations) compare(inventory *network.Inventory, bindings []mediaBinding) {
	addresses := localInterfaceAddresses(inventory)
	for i := range report.Interfaces {
		row := &report.Interfaces[i]
		if row.Local != nil {
			if addresses != nil {
				present := addresses[*row.Local]
				row.InInventory = &present
			}
			if bindings != nil {
				present := slices.ContainsFunc(bindings, func(binding mediaBinding) bool {
					return binding.Name == row.Name && binding.Address.Unmap().WithZone("") == *row.Local
				})
				row.InNG = &present
			}
		} else if inventory != nil && row.Selector != "" && row.Selector != "any" {
			if slices.ContainsFunc(inventory.Interfaces, func(link network.Interface) bool { return link.Name == row.Selector }) {
				present := true
				row.InInventory = &present
			}
		}
	}
}
