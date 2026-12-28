package main

import (
	"time"

	"github.com/rafaelvalquer/Luminor_SBC/internal/configuration"
)

type deploymentQueue struct {
	ActiveDeploymentID int64                     `json:"active_deployment_id,omitempty"`
	ActiveRevisionID   int64                     `json:"active_revision_id,omitempty"`
	SlotOccupied       bool                      `json:"slot_occupied"`
	Latest             *deploymentQueueOperation `json:"latest"`
}

type deploymentQueueOperation struct {
	ID          int64      `json:"deployment_id"`
	RevisionID  int64      `json:"revision_id"`
	Operation   string     `json:"operation"`
	Status      string     `json:"status"`
	RequestedAt time.Time  `json:"requested_at"`
	FinishedAt  *time.Time `json:"finished_at,omitempty"`
}

func assessDeploymentQueue(state *configuration.DeploymentState) (string, any, string) {
	if state == nil {
		return "UNKNOWN", nil, "Fila de implantação indisponível, inconsistente ou sem permissão config:read"
	}
	var queue deploymentQueue
	if state.Active != nil {
		queue.ActiveDeploymentID = state.Active.ID
		queue.ActiveRevisionID = state.Active.RevisionID
	}
	latest := state.Latest
	if latest == nil {
		return "PASS", queue, "Nenhuma solicitação de implantação registrada"
	}
	terminal := latest.Status == "applied" || latest.Status == "failed"
	if (latest.Operation != "publish" && latest.Operation != "rollback") || latest.RequestedAt.IsZero() ||
		terminal != (latest.FinishedAt != nil) || (latest.FinishedAt != nil && latest.FinishedAt.IsZero()) {
		return "UNKNOWN", nil, "Metadados de implantação incompletos ou inconsistentes"
	}
	queue.SlotOccupied = !terminal
	queue.Latest = &deploymentQueueOperation{
		ID: latest.ID, RevisionID: latest.RevisionID, Operation: latest.Operation, Status: latest.Status,
		RequestedAt: latest.RequestedAt, FinishedAt: latest.FinishedAt,
	}
	switch latest.Status {
	case "pending":
		return "WARN", queue, "Solicitação de implantação aguardando o executor"
	case "applying":
		return "WARN", queue, "Solicitação de implantação reservada pelo executor"
	case "recovery_required":
		return "FAIL", queue, "Implantação requer recuperação e bloqueia novas solicitações"
	case "failed":
		if state.Active != nil {
			return "WARN", queue, "A última solicitação falhou. A API ainda registra uma revisão aplicada"
		}
		return "FAIL", queue, "A última solicitação falhou e a API registra nenhuma revisão aplicada"
	case "applied":
		return "PASS", queue, "Última solicitação aplicada e fila livre"
	default:
		return "UNKNOWN", nil, "Estado da solicitação de implantação desconhecido"
	}
}
