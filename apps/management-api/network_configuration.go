package main

import (
	"bytes"
	"encoding/json"
	"errors"
	"io"
	"net"
	"net/http"
	"net/netip"
	"strconv"

	"github.com/go-chi/chi/v5"
	"github.com/rafaelvalquer/Luminor_SBC/internal/auth"
	"github.com/rafaelvalquer/Luminor_SBC/internal/network"
	"github.com/rafaelvalquer/Luminor_SBC/internal/networkconfig"
)

const networkConfigurationPath = "/api/v1/network/configuration"
const networkExecutorSocket = "/run/luminor-network-admin/control.sock"

type networkManagementTargetsKey struct{}

type networkState struct {
	Writable       bool                         `json:"writable"`
	Reason         string                       `json:"reason,omitempty"`
	Revision       string                       `json:"revision"`
	Configuration  networkconfig.Configuration  `json:"configuration"`
	Proposal       *networkconfig.Configuration `json:"proposal,omitempty"`
	Operation      *networkconfig.Operation     `json:"operation,omitempty"`
	BaseWritable   bool                         `json:"base_writable"`
	BaseReason     string                       `json:"base_reason,omitempty"`
	BaseInterfaces []string                     `json:"base_interfaces,omitempty"`
	DNS            *networkconfig.DNSStatus     `json:"dns,omitempty"`
}

func registerNetworkConfiguration(router chi.Router, agent, local *http.Client, authorize func(http.Handler) http.Handler) {
	read := router.With(authorize)
	read.Get(networkConfigurationPath, func(w http.ResponseWriter, r *http.Request) {
		var inventory network.ObservedInventory
		status, err := agentRequest(r.Context(), agent, "/v1/network/observed", &inventory)
		if err != nil || status != http.StatusOK || inventory.Interfaces == nil || inventory.Routes == nil {
			jsonResponse(w, http.StatusServiceUnavailable, map[string]string{"error": "Inventário observado do Linux indisponível."})
			return
		}
		state := networkState{Reason: "Aplicação remota desabilitada neste nó. O inventário do Linux está disponível para consulta.",
			Configuration: networkconfig.Configuration{Interfaces: []networkconfig.Interface{}, Routes: []networkconfig.Route{}}}
		reply, err := networkExecutorRequest(local, r, http.MethodGet, "", nil, 0)
		if err == nil && reply.StatusCode == http.StatusOK {
			var observed networkState
			if json.NewDecoder(io.LimitReader(reply.Body, maxAgentResponse)).Decode(&observed) == nil {
				state = observed
			}
		}
		if reply != nil {
			reply.Body.Close()
		}
		if state.DNS == nil {
			state.DNS = &networkconfig.DNSStatus{Reason: "A escrita de DNS depende da qualificação do resolvedor desta instalação.", Servers: inventory.DNS}
		}
		if state.DNS.Servers == nil {
			state.DNS.Servers = []string{}
		}
		if r.Context().Value(principalKey{}).(auth.Principal).Role != "admin" {
			state.Writable = false
			state.BaseWritable = false
			state.DNS.Writable = false
			state.DNS.Reason = "Somente administradores podem alterar a configuração de DNS."
			state.Reason = "Somente administradores podem alterar a configuração de rede."
		}
		jsonResponse(w, http.StatusOK, struct {
			networkState
			Inventory network.ObservedInventory `json:"inventory"`
		}{state, inventory})
	})
	for _, action := range []string{"validate", "apply", "confirm"} {
		read.Post(networkConfigurationPath+"/"+action, func(w http.ResponseWriter, r *http.Request) {
			actor := r.Context().Value(principalKey{}).(auth.Principal)
			if actor.Role != "admin" {
				jsonResponse(w, http.StatusForbidden, map[string]string{"error": "Somente administradores podem configurar a rede."})
				return
			}
			var value any = &networkconfig.Request{}
			if action == "confirm" {
				value = &networkconfig.ConfirmRequest{}
			}
			decoder := json.NewDecoder(http.MaxBytesReader(w, r.Body, 64<<10))
			decoder.DisallowUnknownFields()
			if err := decoder.Decode(value); err != nil || !errors.Is(decoder.Decode(&struct{}{}), io.EOF) {
				jsonResponse(w, http.StatusBadRequest, map[string]string{"error": "Configuração de rede inválida."})
				return
			}
			payload, err := json.Marshal(value)
			if err != nil {
				jsonResponse(w, http.StatusBadRequest, map[string]string{"error": "Configuração de rede inválida."})
				return
			}
			reply, err := networkExecutorRequest(local, r, http.MethodPost, "/"+action, payload, actor.ID)
			if err != nil {
				jsonResponse(w, http.StatusServiceUnavailable, map[string]string{"error": "Executor de rede indisponível. Consulte o estado observado antes de tentar novamente."})
				return
			}
			defer reply.Body.Close()
			w.Header().Set("Cache-Control", "no-store")
			w.Header().Set("Content-Type", "application/json")
			w.WriteHeader(reply.StatusCode)
			_, _ = io.Copy(w, io.LimitReader(reply.Body, maxAgentResponse))
		})
	}
}

func networkExecutorRequest(client *http.Client, incoming *http.Request, method, path string, payload []byte, actor int64) (*http.Response, error) {
	request, err := http.NewRequestWithContext(incoming.Context(), method, "http://localhost/v1/configuration"+path, bytes.NewReader(payload))
	if err != nil {
		return nil, err
	}
	request.Header.Set("Content-Type", "application/json")
	if actor > 0 {
		request.Header.Set("X-Luminor-Network-Actor", strconv.FormatInt(actor, 10))
	}
	if targets, ok := incoming.Context().Value(networkManagementTargetsKey{}).(string); ok && incoming.TLS != nil {
		request.Header.Set("X-Luminor-Network-Management-Targets", targets)
	}
	if path == "/confirm" && incoming.TLS != nil {
		if addr, ok := incoming.Context().Value(http.LocalAddrContextKey).(net.Addr); ok {
			host, _, err := net.SplitHostPort(addr.String())
			if ip, parseErr := netip.ParseAddr(host); err == nil && parseErr == nil {
				request.Header.Set("X-Luminor-Network-Local-Address", ip.Unmap().String())
			}
		}
	}
	return client.Do(request)
}
