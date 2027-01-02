package main

import (
	"encoding/json"
	"fmt"

	"github.com/rafaelvalquer/Luminor_SBC/internal/configuration"
)

// The general importer and compiler accept historical priorities. Editing a
// route in Console 2.0 can retain an existing priority or choose one in 0–99.
func invalidRoutePriority(profile map[string]any, base []byte) *configuration.CompilerDiagnostic {
	var previous struct {
		Routing struct {
			Routes []struct {
				ID       string `json:"id"`
				Priority int64  `json:"priority"`
			} `json:"routes"`
		} `json:"routing_v2"`
	}
	historical := make(map[string]int64)
	if json.Unmarshal(base, &previous) == nil {
		for _, route := range previous.Routing.Routes {
			if route.Priority > 99 {
				historical[route.ID] = route.Priority
			}
		}
	}

	plan, _ := profile["routing_v2"].(map[string]any)
	routes, _ := plan["routes"].([]any)
	for index, item := range routes {
		route, ok := item.(map[string]any)
		if !ok {
			continue // Structural diagnostics are produced by the compiler.
		}
		id, _ := route["id"].(string)
		number, _ := route["priority"].(json.Number)
		priority, err := number.Int64()
		if err == nil && priority >= 0 && (priority <= 99 || historical[id] == priority) {
			continue
		}
		return &configuration.CompilerDiagnostic{
			Field:   fmt.Sprintf("routing_v2.routes[%d].priority", index),
			Code:    "invalid_route_priority",
			Message: "Informe uma prioridade inteira de 0 a 99 ou preserve a prioridade histórica desta rota.",
		}
	}
	return nil
}
