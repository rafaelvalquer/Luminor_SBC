package main

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"runtime"
	"slices"
	"testing"

	"github.com/rafaelvalquer/Luminor_SBC/internal/network"
)

func TestNetworkInventoryEndpointIsReadOnly(t *testing.T) {
	if runtime.GOOS != "linux" {
		t.Skip("the Node Agent inventory is deployed on Linux")
	}
	const endpoint = "/v1/network/interfaces"
	agent := handler()
	response := httptest.NewRecorder()
	agent.ServeHTTP(response, httptest.NewRequest(http.MethodGet, endpoint, nil))
	if response.Code != http.StatusOK || response.Header().Get("Cache-Control") != "no-store" {
		t.Fatalf("GET = %d, %v, %s", response.Code, response.Header(), response.Body)
	}
	var inventory network.Inventory
	if err := json.Unmarshal(response.Body.Bytes(), &inventory); err != nil {
		t.Fatal(err)
	}
	rejected := httptest.NewRecorder()
	agent.ServeHTTP(rejected, httptest.NewRequest(http.MethodPost, endpoint, nil))
	if rejected.Code != http.StatusMethodNotAllowed {
		t.Fatalf("POST = %d, want 405", rejected.Code)
	}
	for _, link := range inventory.Interfaces {
		if slices.Contains(link.Flags, "loopback") && link.Index > 0 && link.MTU > 0 && link.Name != "" &&
			slices.Contains(link.Addresses, network.Address{Family: "ipv4", Address: "127.0.0.1", PrefixLength: 8}) {
			return
		}
	}
	t.Fatalf("loopback interface with IPv4 was absent: %+v", inventory)
}
