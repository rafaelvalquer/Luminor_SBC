package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"math"
	"net/http"
	"os"
	"strconv"

	"github.com/rafaelvalquer/Luminor_SBC/internal/configuration"
)

const activeOpenSIPSConfig = "/etc/luminor/sbc/opensips.cfg"

type configGeneration struct {
	DeploymentID     int64  `json:"deployment_id,omitempty"`
	RevisionID       int64  `json:"revision_id,omitempty"`
	LatestID         int64  `json:"latest_id,omitempty"`
	LatestRevisionID int64  `json:"latest_revision_id,omitempty"`
	LatestStatus     string `json:"latest_status,omitempty"`
}

func observedConfigGeneration(state configuration.DeploymentState) (configGeneration, bool) {
	var generation configGeneration
	if active := state.Active; active != nil {
		if active.ID <= 0 || active.RevisionID <= 0 || active.Status != "applied" {
			return generation, false
		}
		generation.DeploymentID = active.ID
		generation.RevisionID = active.RevisionID
	}
	if latest := state.Latest; latest != nil {
		if latest.ID <= 0 || latest.ID < generation.DeploymentID || latest.RevisionID <= 0 {
			return generation, false
		}
		switch latest.Status {
		case "pending", "applying", "failed", "recovery_required":
			if latest.ID == generation.DeploymentID {
				return generation, false
			}
		case "applied":
			if latest.ID != generation.DeploymentID || latest.RevisionID != generation.RevisionID {
				return generation, false
			}
		default:
			return generation, false
		}
		generation.LatestID = latest.ID
		generation.LatestRevisionID = latest.RevisionID
		generation.LatestStatus = latest.Status
	}
	return generation, generation.DeploymentID == 0 || generation.LatestID != 0
}

type configInspection struct {
	deployments *configuration.DeploymentState
	artifact    []byte
}

func probeActiveConfig(ctx context.Context, tokenFile string, inspection *configInspection) (string, any, string) {
	token, err := readAccessToken(tokenFile)
	if err != nil {
		return "UNKNOWN", nil, "Arquivo de sessão inseguro, inválido ou indisponível"
	}
	return assessActiveConfig(activeOpenSIPSConfig, inspection, func(path string, result any) error {
		status, err := configurationRequest(ctx, token, http.MethodGet, path, nil, result)
		if err == nil && status != http.StatusOK {
			err = errors.New("resposta administrativa inesperada")
		}
		return err
	})
}

func readConfigGeneration(get func(string, any) error) (configGeneration, *configuration.DeploymentState) {
	var body struct {
		Active json.RawMessage `json:"active"`
		Latest json.RawMessage `json:"latest"`
	}
	var state configuration.DeploymentState
	if err := get("deployments", &body); err != nil ||
		json.Unmarshal(body.Active, &state.Active) != nil ||
		json.Unmarshal(body.Latest, &state.Latest) != nil {
		return configGeneration{}, nil
	}
	generation, valid := observedConfigGeneration(state)
	if !valid {
		return configGeneration{}, nil
	}
	return generation, &state
}

func assessActiveConfig(path string, inspection *configInspection, get func(string, any) error) (string, any, string) {
	generation, state := readConfigGeneration(get)
	inspection.deployments = state
	if state == nil {
		return "UNKNOWN", nil, "Estado administrativo indisponível, inconsistente ou sem permissão config:read"
	}
	switch generation.LatestStatus {
	case "applying", "recovery_required":
		return "UNKNOWN", generation, "Geração administrativa em publicação ou recuperação"
	}
	if generation.RevisionID == 0 {
		return "SKIPPED", generation, "Nenhuma revisão aplicada registrada"
	}

	// The listing returns immutable revision metadata without the rendered configuration.
	versions := "versions"
	if generation.RevisionID < math.MaxInt64 {
		versions += "?before=" + strconv.FormatInt(generation.RevisionID+1, 10)
	}
	var revisions []struct {
		ID             int64  `json:"id"`
		OpenSIPSSHA256 string `json:"opensips_sha256"`
	}
	if err := get(versions, &revisions); err != nil || len(revisions) == 0 || revisions[0].ID != generation.RevisionID {
		return "UNKNOWN", generation, "Metadados da revisão aplicada indisponíveis"
	}
	expected, err := hex.DecodeString(revisions[0].OpenSIPSSHA256)
	if err != nil || len(expected) != sha256.Size {
		return "UNKNOWN", generation, "Checksum administrativo inválido"
	}
	artifact, err := readActiveConfig(path)
	if err != nil {
		return "UNKNOWN", generation, "Arquivo ativo inacessível, inseguro ou alterado durante a leitura"
	}

	current, state := readConfigGeneration(get)
	inspection.deployments = state
	if state == nil {
		return "UNKNOWN", generation, "Geração administrativa não pôde ser reconfirmada"
	}
	if current != generation {
		return "UNKNOWN", generation, "Geração administrativa mudou durante a leitura"
	}
	observed := sha256.Sum256(artifact)
	if !bytes.Equal(observed[:], expected) {
		return "FAIL", generation, "Bytes do arquivo ativo divergem do artefato da revisão aplicada"
	}
	inspection.artifact = artifact
	return "PASS", generation, "Arquivo ativo corresponde ao artefato da revisão aplicada"
}

func readActiveConfig(path string) ([]byte, error) {
	f, err := openProtected(path)
	if err != nil {
		return nil, err
	}
	defer f.Close()
	const limit = configuration.MaxArtifactBytes + 4096
	before, err := f.Stat()
	if err != nil || !before.Mode().IsRegular() || before.Mode().Perm()&0022 != 0 ||
		before.Size() <= 0 || before.Size() > limit {
		return nil, errors.New("arquivo ativo sem metadados válidos")
	}
	data, err := io.ReadAll(io.LimitReader(f, limit+1))
	if err != nil || int64(len(data)) != before.Size() {
		return nil, errors.New("leitura do arquivo ativo incompleta ou acima do limite")
	}
	after, err := os.Lstat(path)
	if err != nil || !os.SameFile(before, after) || before.Size() != after.Size() ||
		before.Mode() != after.Mode() || !before.ModTime().Equal(after.ModTime()) {
		return nil, errors.New("arquivo ativo mudou durante a leitura")
	}
	return data, nil
}
