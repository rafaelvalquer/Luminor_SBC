package main

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"slices"
	"strings"
	"time"
)

type administrativeRole struct {
	Name             string   `json:"name"`
	Permissions      []string `json:"permissions"`
	OtherPermissions int      `json:"other_permission_count"`
}

type administrativePolicy struct {
	State      string               `json:"state"`
	Roles      []administrativeRole `json:"roles,omitempty"`
	OtherRoles *int                 `json:"other_role_count,omitempty"`
}

var knownAdministrativeRoles = []string{"admin", "operator", "viewer"}

var knownAdministrativePermissions = []string{
	"config:deploy", "config:read", "config:write", "media:read",
	"network:read", "siptrace:read", "system:read", "users:manage",
}

func observeAdministrativePolicy(ctx context.Context, target, tokenFile string) (*administrativePolicy, error) {
	token, err := readAccessToken(tokenFile)
	if err != nil {
		return &administrativePolicy{State: "credential_unavailable"}, errors.New("credencial para consultar papéis inválida ou indisponível")
	}
	probe, stop := context.WithTimeout(ctx, 750*time.Millisecond)
	defer stop()
	status, data, err := readAPIResponse(probe, target, token, http.MethodGet, nil, 16<<10)
	switch status {
	case http.StatusUnauthorized:
		return &administrativePolicy{State: "unauthorized"}, errors.New("a Management API recusou a sessão para consulta de papéis")
	case http.StatusForbidden:
		return &administrativePolicy{State: "forbidden"}, errors.New("a sessão precisa de users:manage para consultar papéis")
	}
	if err != nil || status != http.StatusOK {
		return &administrativePolicy{State: "unavailable"}, errors.New("consulta local de papéis indisponível")
	}
	result, err := decodeAdministrativePolicy(data)
	if err != nil {
		return &administrativePolicy{State: "invalid_response"}, err
	}
	return result, nil
}

func decodeAdministrativePolicy(data []byte) (*administrativePolicy, error) {
	var received []struct {
		Name        string   `json:"name"`
		Permissions []string `json:"permissions"`
	}
	invalid := errors.New("resposta da Management API inválida para o catálogo de papéis")
	if err := json.Unmarshal(data, &received); err != nil || received == nil {
		return nil, invalid
	}
	otherRoles := 0
	report := &administrativePolicy{State: "observed", OtherRoles: &otherRoles}
	roleNames := make(map[string]bool, len(received))
	for _, item := range received {
		if strings.TrimSpace(item.Name) == "" || item.Permissions == nil || roleNames[item.Name] {
			return nil, invalid
		}
		roleNames[item.Name] = true
		if !slices.Contains(knownAdministrativeRoles, item.Name) {
			otherRoles++
			continue
		}
		role := administrativeRole{Name: item.Name, Permissions: []string{}}
		seen := make(map[string]bool, len(item.Permissions))
		for _, permission := range item.Permissions {
			if strings.TrimSpace(permission) == "" || seen[permission] {
				return nil, invalid
			}
			seen[permission] = true
			if slices.Contains(knownAdministrativePermissions, permission) {
				role.Permissions = append(role.Permissions, permission)
			} else {
				role.OtherPermissions++
			}
		}
		slices.Sort(role.Permissions)
		report.Roles = append(report.Roles, role)
	}
	slices.SortFunc(report.Roles, func(a, b administrativeRole) int { return strings.Compare(a.Name, b.Name) })
	return report, nil
}
