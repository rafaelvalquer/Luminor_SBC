package main

import (
	"context"
	"encoding/json"
	"net/http"
	"time"
)

func probeManagementHTTP(ctx context.Context, target string) (string, any, string) {
	probe, stop := context.WithTimeout(ctx, 250*time.Millisecond)
	defer stop()
	status, data, err := readAPIResponse(probe, target, "", http.MethodGet, nil, 512)
	if status >= 200 && status < 300 {
		return "WARN", status, "Resposta de sucesso inesperada na consulta sem credencial à rota protegida"
	}
	if err != nil {
		return "UNKNOWN", nil, "Resposta HTTP local indisponível ou acima do limite"
	}
	if status == http.StatusUnauthorized {
		var rejection struct {
			Error string `json:"error"`
		}
		if json.Unmarshal(data, &rejection) == nil && rejection.Error == "unauthorized" {
			return "PASS", status, "Rota local respondeu e recusou a consulta sem credencial"
		}
	}
	return "UNKNOWN", status, "Resposta HTTP local diferente da recusa esperada"
}
