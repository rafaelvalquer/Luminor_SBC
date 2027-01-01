package main

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"io/fs"
	"net/http"
	"regexp"
	"time"

	"github.com/go-chi/chi/v5"
	"github.com/rafaelvalquer/Luminor_SBC/internal/auth"
	"github.com/rafaelvalquer/Luminor_SBC/internal/configuration"
)

const registrationPath = "/api/v1/sip/trunks/{id}/registration"
const registrationSocket = "/run/luminor-registrant-admin/control.sock"

var (
	registrationID   = regexp.MustCompile("^[a-z][a-z0-9_-]{0,31}$")
	registrationUser = regexp.MustCompile("^[a-zA-Z0-9_.+~-]{1,64}$")
	registerAuthUser = regexp.MustCompile("^[!-~]{1,64}$")
	registerPassword = regexp.MustCompile("^[ -~]{1,64}$")
)

type registrationInput struct {
	User     string  `json:"user"`
	AuthUser string  `json:"auth_user"`
	Password *string `json:"password,omitempty"`
	Expiry   int     `json:"expiry"`
	Enabled  *bool   `json:"enabled,omitempty"`
}

type registrationWriteInput struct {
	registrationInput
	ExpectedActiveDeployment *int64 `json:"expected_active_deployment_id,omitempty"`
}

type registrationBrokerInput struct {
	registrationInput
	CreateOnly bool `json:"create_only,omitempty"`
}

type registrationStatus struct {
	Available  bool   `json:"available"`
	Configured bool   `json:"configured"`
	User       string `json:"user,omitempty"`
	AuthUser   string `json:"auth_user,omitempty"`
	Expiry     int    `json:"expiry,omitempty"`
	Enabled    *bool  `json:"enabled,omitempty"`
	Status     string `json:"status"`
	Reason     string `json:"reason,omitempty"`
}

type registrantWrite func(context.Context, int64, int64, func() error) error

func registerSIPRegistrations(router chi.Router, broker *http.Client, identity auth.Store) {
	store := configuration.Store{Pool: identity.Pool}
	router.With(requirePermission(identity, "config:read")).Get(registrationPath, registrationHandler(broker, nil))
	router.With(requirePermission(identity, "config:deploy")).Put(registrationPath, registrationHandler(broker, store.WithRegistrantWrite))
}

func registrationHandler(broker *http.Client, write registrantWrite) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Cache-Control", "no-store")
		id := chi.URLParam(r, "id")
		if !registrationID.MatchString(id) {
			jsonResponse(w, http.StatusBadRequest, map[string]string{"error": "Identificador de trunk inválido."})
			return
		}
		if write == nil {
			ctx, cancel := context.WithTimeout(r.Context(), 10*time.Second)
			defer cancel()
			reply, code, err := registrationRequest(ctx, broker, id, http.MethodGet, nil)
			if err != nil || code != http.StatusOK {
				reason := "runtime_unavailable"
				if errors.Is(err, fs.ErrNotExist) {
					reason = "not_provisioned"
				}
				reply = registrationStatus{Status: "unavailable", Reason: reason}
			}
			jsonResponse(w, http.StatusOK, reply)
			return
		}
		if r.TLS == nil {
			jsonResponse(w, http.StatusUpgradeRequired, map[string]string{"error": "Configure o REGISTER pelo HTTPS do Console."})
			return
		}
		var input registrationWriteInput
		decoder := json.NewDecoder(http.MaxBytesReader(w, r.Body, 2048))
		decoder.DisallowUnknownFields()
		if decoder.Decode(&input) != nil || !errors.Is(decoder.Decode(&struct{}{}), io.EOF) ||
			!registrationUser.MatchString(input.User) || !registerAuthUser.MatchString(input.AuthUser) ||
			(input.Password != nil && !registerPassword.MatchString(*input.Password)) ||
			input.Expiry < 60 || input.Expiry > 3600 ||
			(input.ExpectedActiveDeployment != nil && (*input.ExpectedActiveDeployment <= 0 || input.Password == nil)) {
			jsonResponse(w, http.StatusBadRequest, map[string]string{"error": "Confira os usuários, a senha e a expiração de 60 a 3600 segundos."})
			return
		}
		actor, ok := r.Context().Value(principalKey{}).(auth.Principal)
		if !ok {
			authError(w, auth.ErrUnauthorized)
			return
		}
		// A registration write can include a compensating database and MI update.
		if err := http.NewResponseController(w).SetWriteDeadline(time.Now().Add(35 * time.Second)); err != nil && !errors.Is(err, http.ErrNotSupported) {
			jsonResponse(w, http.StatusServiceUnavailable, map[string]string{"error": "Não foi possível preparar a gravação do REGISTER."})
			return
		}
		// Keep the deployment guard until the local write finishes even if the browser disconnects.
		ctx, cancel := context.WithTimeout(context.WithoutCancel(r.Context()), 30*time.Second)
		defer cancel()
		var reply registrationStatus
		var code int
		var expected int64
		if input.ExpectedActiveDeployment != nil {
			expected = *input.ExpectedActiveDeployment
		}
		brokerInput := registrationBrokerInput{registrationInput: input.registrationInput, CreateOnly: expected != 0}
		err := write(ctx, actor.ID, expected, func() error {
			var requestErr error
			reply, code, requestErr = registrationRequest(ctx, broker, id, http.MethodPut, &brokerInput)
			return requestErr
		})
		switch {
		case errors.Is(err, configuration.ErrDeploymentUnavailable):
			jsonResponse(w, http.StatusConflict, map[string]string{"error": "O REGISTER requer uma revisão SIP aplicada e nenhuma publicação em andamento."})
		case err != nil || code >= 500:
			jsonResponse(w, http.StatusServiceUnavailable, map[string]string{"error": "Executor de REGISTER indisponível. Consulte o estado observado antes de tentar de novo."})
		case code == http.StatusUnprocessableEntity || code == http.StatusConflict:
			jsonResponse(w, code, map[string]string{"error": "Confira o vínculo do trunk, usuário SIP, credencial e expiração."})
		case code == http.StatusNotFound:
			jsonResponse(w, code, map[string]string{"error": "O trunk não está habilitado para REGISTER neste nó."})
		case code == http.StatusNoContent:
			w.WriteHeader(code)
		case code == http.StatusOK:
			jsonResponse(w, code, reply)
		default:
			jsonResponse(w, http.StatusServiceUnavailable, map[string]string{"error": "Resposta indisponível do executor de REGISTER."})
		}
	}
}

func registrationRequest(ctx context.Context, client *http.Client, id, method string, input *registrationBrokerInput) (registrationStatus, int, error) {
	var state registrationStatus
	var body []byte
	if input != nil {
		var err error
		body, err = json.Marshal(input)
		if err != nil {
			return state, 0, err
		}
	}
	req, err := http.NewRequestWithContext(ctx, method, "http://localhost/v1/registrations/"+id, bytes.NewReader(body))
	if err != nil {
		return state, 0, err
	}
	req.Header.Set("Content-Type", "application/json")
	response, err := client.Do(req)
	if err != nil {
		return state, 0, err
	}
	defer response.Body.Close()
	if response.StatusCode == http.StatusOK {
		// Decode only public fields. A broker diagnostic or additional field never becomes part of the API.
		if err := json.NewDecoder(io.LimitReader(response.Body, 4096)).Decode(&state); err != nil {
			return registrationStatus{}, 0, err
		}
	}
	return state, response.StatusCode, nil
}
