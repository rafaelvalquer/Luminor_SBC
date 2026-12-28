package main

import (
	"bytes"
	"context"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"net/http"
	"os"
	"runtime"
	"strconv"
	"strings"

	"github.com/rafaelvalquer/Luminor_SBC/internal/configuration"
)

const managementAPI = "http://127.0.0.1:8080/api/v1/"

func runConfig(ctx context.Context, args []string, out, errOut io.Writer, asJSON bool) int {
	if len(args) == 0 {
		fmt.Fprintln(errOut, "Usage: luminorctl config validate|apply|versions|rollback|deployment [options]")
		return 2
	}
	command := args[0]
	flags := flag.NewFlagSet("luminorctl config "+command, flag.ContinueOnError)
	flags.SetOutput(errOut)
	tokenFile := flags.String("token-file", os.Getenv("LUMINOR_TOKEN_FILE"), "file containing the management API access token")
	var restart bool
	var before, expected int64
	var current bool
	switch command {
	case "apply", "rollback":
		flags.Int64Var(&expected, "expected-active", -1, "require the current active deployment ID (0 means none)")
		flags.BoolVar(&restart, "restart", false, "authorize restarting OpenSIPS in the maintenance window")
	case "versions":
		flags.Int64Var(&before, "before", 0, "list versions older than this revision ID")
	case "deployment":
		flags.BoolVar(&current, "current", false, "show active and latest deployment state")
	case "validate":
	default:
		fmt.Fprintln(errOut, "Unknown configuration command")
		return 2
	}
	if err := flags.Parse(args[1:]); err != nil {
		if err == flag.ErrHelp {
			return 0
		}
		return 2
	}
	if expected < -1 || current && flags.NArg() != 0 {
		return 2
	}
	var id int64
	if command == "versions" {
		if flags.NArg() != 0 || before < 0 {
			fmt.Fprintln(errOut, "Invalid versions arguments")
			return 2
		}
	} else if !current {
		var err error
		id, err = strconv.ParseInt(flags.Arg(0), 10, 64)
		if flags.NArg() != 1 || err != nil || id <= 0 {
			fmt.Fprintln(errOut, "A positive revision or deployment ID is required after options")
			return 2
		}
	}
	token, err := readAccessToken(*tokenFile)
	if err != nil {
		fmt.Fprintln(errOut, err)
		return 1
	}
	var versionList []configuration.Revision
	var deploymentState configuration.DeploymentState
	var operation configuration.Deployment
	var validation configuration.Validation
	method, path := http.MethodGet, command
	var payload []byte
	var result any
	switch command {
	case "versions":
		if before > 0 {
			path += "?before=" + strconv.FormatInt(before, 10)
		}
		result = &versionList
	case "deployment":
		path = "deployments/" + strconv.FormatInt(id, 10)
		result = &operation
		if current {
			path = "deployments"
			result = &deploymentState
		}
	case "validate":
		method = http.MethodPost
		payload, _ = json.Marshal(map[string]int64{"revision_id": id})
		result = &validation
	case "apply", "rollback":
		method = http.MethodPost
		if command == "apply" {
			path = "publish"
		}
		input := map[string]any{"revision_id": id, "restart_authorized": restart}
		if expected >= 0 {
			input["expected_active_deployment_id"] = expected
		}
		payload, _ = json.Marshal(input)
		result = &operation
	}
	status, err := configurationRequest(ctx, token, method, path, payload, result)
	if err != nil {
		fmt.Fprintln(errOut, err)
		return 1
	}
	if !validConfigurationResult(command, id, status, current, operation, validation) {
		fmt.Fprintln(errOut, "Resposta administrativa incompatível com a solicitação")
		return 1
	}
	if asJSON {
		if err := writeJSON(out, result); err != nil {
			fmt.Fprintln(errOut, err)
			return 1
		}
	} else {
		switch command {
		case "versions":
			for _, revision := range versionList {
				fmt.Fprintf(out, "%d  %s  %q\n", revision.ID, revision.OpenSIPSSHA256, revision.Description)
			}
		case "validate":
			fmt.Fprintf(out, "Revision %d: %s (validation %d)\n", validation.RevisionID, validation.Result, validation.ID)
		default:
			if current {
				return statusResult(out, deploymentState)
			}
			fmt.Fprintf(out, "Deployment %d: %s (revision %d)\n", operation.ID, operation.Status, operation.RevisionID)
			if command == "apply" || command == "rollback" {
				fmt.Fprintf(out, "Alvo SBC local · solicitação registrada; acompanhe com config deployment %d\n", operation.ID)
			}
		}
	}
	if status >= 400 {
		return 1
	}
	return 0
}

func validConfigurationResult(command string, id int64, status int, current bool, operation configuration.Deployment, validation configuration.Validation) bool {
	switch command {
	case "apply", "rollback":
		return status == http.StatusAccepted && operation.ID > 0 && operation.RevisionID == id && operation.Status == "pending"
	case "deployment":
		return status == http.StatusOK && (current || operation.ID == id && operation.RevisionID > 0 && operation.Status != "")
	case "validate":
		return validation.ID > 0 && validation.RevisionID == id && validation.Result != "" && (status == http.StatusOK || status >= 400)
	default:
		return status == http.StatusOK
	}
}

func readAccessToken(path string) (string, error) {
	if path == "" {
		return "", fmt.Errorf("set --token-file or LUMINOR_TOKEN_FILE")
	}
	file, err := openProtected(path)
	if err != nil {
		return "", fmt.Errorf("could not open token file")
	}
	defer file.Close()
	stat, statErr := file.Stat()
	if statErr != nil || !stat.Mode().IsRegular() || runtime.GOOS == "linux" && stat.Mode().Perm()&0077 != 0 {
		return "", fmt.Errorf("token file must be a protected regular file")
	}
	data, err := io.ReadAll(io.LimitReader(file, 1025))
	token := strings.TrimSpace(string(data))
	if err != nil || len(data) > 1024 || token == "" || strings.ContainsAny(token, " \t\r\n") {
		return "", fmt.Errorf("invalid token file")
	}
	return token, nil
}

func configurationRequest(ctx context.Context, token, method, path string, payload []byte, result any) (int, error) {
	return apiRequest(ctx, managementAPI+"config/"+path, token, method, payload, result, 128<<10)
}

func apiRequest(ctx context.Context, target, token, method string, payload []byte, result any, limit int64) (int, error) {
	status, data, err := readAPIResponse(ctx, target, token, method, payload, limit)
	if err != nil {
		return status, err
	}
	if status != http.StatusOK && status != http.StatusAccepted {
		if validation, ok := result.(*configuration.Validation); ok && status >= 400 &&
			json.Unmarshal(data, validation) == nil && validation.ID > 0 {
			return status, nil
		}
		return status, fmt.Errorf("management API returned HTTP %d", status)
	}
	return status, json.Unmarshal(data, result)
}

func readAPIResponse(ctx context.Context, target, token, method string, payload []byte, limit int64) (int, []byte, error) {
	request, err := http.NewRequestWithContext(ctx, method, target, bytes.NewReader(payload))
	if err != nil {
		return 0, nil, err
	}
	if token != "" {
		request.Header.Set("Authorization", "Bearer "+token)
	}
	if payload != nil {
		request.Header.Set("Content-Type", "application/json")
	}
	client := http.Client{
		Transport:     &http.Transport{},
		CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
	}
	defer client.CloseIdleConnections()
	response, err := client.Do(request)
	if err != nil {
		return 0, nil, fmt.Errorf("management API unavailable: %w", err)
	}
	defer response.Body.Close()
	status := response.StatusCode
	data, err := io.ReadAll(io.LimitReader(response.Body, limit+1))
	if err != nil {
		return status, nil, err
	}
	if int64(len(data)) > limit {
		return status, nil, fmt.Errorf("management API response exceeds limit")
	}
	return status, data, nil
}

func statusResult(out io.Writer, state configuration.DeploymentState) int {
	for _, item := range []struct {
		label     string
		operation *configuration.Deployment
	}{{"Ativa", state.Active}, {"Mais recente", state.Latest}} {
		if item.operation == nil {
			fmt.Fprintf(out, "%s: nenhuma\n", item.label)
			continue
		}
		fmt.Fprintf(out, "%s: solicitação %d · revisão %d · %q\n", item.label, item.operation.ID, item.operation.RevisionID, item.operation.Status)
	}
	return 0
}
