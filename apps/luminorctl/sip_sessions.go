package main

import (
	"context"
	"errors"
	"flag"
	"fmt"
	"io"
	"net/http"
	"os"
	"strconv"
	"time"

	"github.com/rafaelvalquer/Luminor_SBC/internal/sipsessions"
)

func sipSessionsCommand(ctx context.Context, args []string, out, errOut io.Writer, asJSON bool) int {
	return command(ctx, "sip sessions", "[--limit N] [--cursor CURSOR] [--token-file ARQUIVO]", args, out, errOut, asJSON, func(flags *flag.FlagSet) action {
		limit := flags.Int("limit", sipsessions.DefaultLimit, "número máximo de pernas nesta página")
		cursor := flags.String("cursor", "", "cursor devolvido pela página anterior")
		tokenFile := flags.String("token-file", os.Getenv("LUMINOR_TOKEN_FILE"), "arquivo protegido com token autorizado para siptrace:read")
		return func(ctx context.Context, out io.Writer, jsonOutput bool) error {
			query := sipsessions.Query{Limit: *limit, Cursor: *cursor}
			if query.Validate() != nil {
				return usageError("use --limit de 1 a 32 e o cursor devolvido pela página anterior")
			}
			token, err := readAccessToken(*tokenFile)
			if err != nil {
				return sipSessionFailure(out, jsonOutput, "unavailable", "Informe --token-file ou LUMINOR_TOKEN_FILE com um token de acesso protegido.")
			}
			ctx, cancel := context.WithTimeout(ctx, 4*time.Second)
			defer cancel()
			page, status, err := readSIPSessions(ctx, managementAPI+sipsessions.ResourcePath, token, query)
			if err != nil {
				switch status {
				case http.StatusUnauthorized:
					return sipSessionFailure(out, jsonOutput, "unauthorized", "A API recusou o token de acesso.")
				case http.StatusForbidden:
					return sipSessionFailure(out, jsonOutput, "forbidden", "A consulta requer a permissão siptrace:read.")
				case http.StatusConflict:
					return sipSessionFailure(out, jsonOutput, "cursor_expired", "O cursor expirou. Solicite a primeira página novamente.")
				default:
					return sipSessionFailure(out, jsonOutput, "unavailable", "Inventário de diálogos SIP ativos indisponível.")
				}
			}
			if jsonOutput {
				return emit(out, page)
			}
			return renderSIPSessions(out, page)
		}
	})
}

func readSIPSessions(ctx context.Context, target, token string, query sipsessions.Query) (sipsessions.Page, int, error) {
	var page sipsessions.Page
	status, err := apiRequest(ctx, target+"?"+query.Encode(), token, http.MethodGet, nil, &page, sipsessions.MaxPageBytes)
	if err == nil && (status != http.StatusOK || !page.ValidFor(query)) {
		err = errors.New("invalid SIP inventory response")
	}
	return page, status, err
}

func sipSessionFailure(out io.Writer, asJSON bool, status, reason string) error {
	if asJSON {
		if err := emit(out, map[string]any{"schema_version": schemaVersion, "status": status, "reason": reason}); err != nil {
			return err
		}
	}
	return errors.New(reason)
}

func renderSIPSessions(out io.Writer, page sipsessions.Page) error {
	for _, leg := range page.Legs {
		age := "indisponível"
		if leg.AgeSeconds != nil {
			age = strconv.FormatUint(*leg.AgeSeconds, 10) + " s"
		}
		route := leg.Route
		if route == "" {
			route = "indisponível"
		}
		if _, err := fmt.Fprintf(out, "%s %s · sessão %q · Call-ID %q · tags %q/%q · %q → %q · destino %q · rota %q · idade %s\n",
			leg.Direction, leg.State, leg.CallKey, leg.CallID, leg.FromTag, leg.ToTag, leg.FromURI, leg.ToURI, leg.TargetURI, route, age); err != nil {
			return err
		}
	}
	if page.NextCursor != "" {
		_, err := fmt.Fprintf(out, "Use --cursor %s para consultar a próxima página.\n", page.NextCursor)
		return err
	}
	if len(page.Legs) == 0 {
		_, err := fmt.Fprintln(out, "Nenhuma perna nesta página.")
		return err
	}
	return nil
}
