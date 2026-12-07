package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"time"

	"github.com/rafaelvalquer/Luminor_SBC/internal/auth"
)

const mediaSampleInterval = 5 * time.Second
const mediaStreamLifetime = 30 * time.Second
const mediaStreamLimit = 8

func mediaStream(client *http.Client, authorize func(context.Context, string, string) (auth.Principal, error),
	shutdown context.Context, interval time.Duration) http.HandlerFunc {
	active := make(chan struct{}, mediaStreamLimit)
	return func(w http.ResponseWriter, r *http.Request) {
		ctx, cancel := context.WithTimeout(r.Context(), mediaStreamLifetime)
		defer cancel()
		stop := context.AfterFunc(shutdown, cancel)
		defer stop()
		check := func() error {
			checkCtx, done := context.WithTimeout(ctx, 2*time.Second)
			defer done()
			_, err := authorize(checkCtx, bearerToken(r), "media:read")
			return err
		}
		if err := check(); err != nil {
			authError(w, err)
			return
		}

		select {
		case active <- struct{}{}:
			defer func() { <-active }()
		default:
			w.Header().Set("Retry-After", "5")
			jsonResponse(w, http.StatusTooManyRequests, map[string]string{"error": "media stream limit reached"})
			return
		}

		controller := http.NewResponseController(w)
		writeEvent := func(event string, value any) error {
			if err := controller.SetWriteDeadline(time.Now().Add(2 * time.Second)); err != nil {
				return err
			}
			data, err := json.Marshal(value)
			if err != nil {
				return err
			}
			if _, err := fmt.Fprintf(w, "event: %s\ndata: %s\n\n", event, data); err != nil {
				return err
			}
			if err := controller.Flush(); err != nil {
				return err
			}
			return controller.SetWriteDeadline(time.Time{})
		}

		w.Header().Set("Content-Type", "text/event-stream; charset=utf-8")
		w.Header().Set("Cache-Control", "no-store")
		w.Header().Set("X-Content-Type-Options", "nosniff")
		ticker := time.NewTicker(interval)
		defer ticker.Stop()
		for ctx.Err() == nil {
			sampleCtx, done := context.WithTimeout(ctx, 3*time.Second)
			statistics := mediaStatistics(sampleCtx, client)
			done()
			if ctx.Err() != nil {
				return
			}
			if statistics == nil {
				if err := writeEvent("unavailable", struct{}{}); err != nil {
					return
				}
			} else if err := writeEvent("statistics", statistics); err != nil {
				return
			}
			ticker.Reset(interval)
			select {
			case <-ctx.Done():
				return
			case <-ticker.C:
			}
			if err := check(); err != nil {
				if ctx.Err() != nil {
					return
				}
				switch {
				case errors.Is(err, auth.ErrUnauthorized):
					_ = writeEvent("unauthorized", struct{}{})
				case errors.Is(err, auth.ErrForbidden):
					_ = writeEvent("forbidden", struct{}{})
				default:
					_ = writeEvent("unavailable", struct{}{})
				}
				return
			}
		}
	}
}
