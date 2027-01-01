package main

import (
	"context"
	"crypto/rand"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"sync"
	"time"

	"github.com/rafaelvalquer/Luminor_SBC/internal/network"
	"github.com/rafaelvalquer/Luminor_SBC/internal/networkconfig"
)

const confirmationWindow = 90 * time.Second
const stateDir = "/var/lib/luminor-network-admin"
const controlSocket = "/run/luminor-network-admin/control.sock"

type journal struct {
	Confirmed networkconfig.Configuration  `json:"confirmed"`
	Proposal  *networkconfig.Configuration `json:"proposal,omitempty"`
	Operation *networkconfig.Operation     `json:"operation,omitempty"`
	Actor     int64                        `json:"actor,omitempty"`
}
type diskRecord struct {
	Content json.RawMessage `json:"content"`
	Hash    string          `json:"sha256"`
}
type executor struct {
	mu       sync.Mutex
	record   journal
	filename string
	ready    bool
	reason   string
	wake     chan struct{}
	dns      dnsSystem
}

func emptyConfiguration() networkconfig.Configuration {
	return networkconfig.Configuration{Interfaces: []networkconfig.Interface{}, Routes: []networkconfig.Route{}}
}

func loadJournal(path string) (journal, error) {
	encoded, err := os.ReadFile(path)
	if errors.Is(err, os.ErrNotExist) {
		return journal{Confirmed: emptyConfiguration()}, nil
	}
	if err != nil {
		return journal{}, err
	}
	var saved diskRecord
	var record journal
	if json.Unmarshal(encoded, &saved) != nil || fmt.Sprintf("%x", sha256.Sum256(saved.Content)) != saved.Hash || json.Unmarshal(saved.Content, &record) != nil {
		return journal{}, errors.New("registro de rede corrompido")
	}
	record.Confirmed, err = networkconfig.Normalize(record.Confirmed)
	if err != nil {
		return journal{}, err
	}
	if record.Proposal != nil {
		next, err := networkconfig.Normalize(*record.Proposal)
		if err != nil || record.Operation == nil {
			return journal{}, errors.New("proposta de rede persistida inválida")
		}
		record.Proposal = &next
	}
	return record, nil
}

func (ex *executor) save(next journal) error {
	content, err := json.Marshal(next)
	if err != nil {
		return err
	}
	encoded, err := json.Marshal(diskRecord{Content: content, Hash: fmt.Sprintf("%x", sha256.Sum256(content))})
	if err != nil {
		return err
	}
	dir := filepath.Dir(ex.filename)
	f, err := os.CreateTemp(dir, ".network-")
	if err != nil {
		return err
	}
	defer os.Remove(f.Name())
	if _, err = f.Write(encoded); err == nil {
		err = f.Sync()
	}
	if closeErr := f.Close(); err == nil {
		err = closeErr
	}
	if err != nil {
		return err
	}
	if err = os.Rename(f.Name(), ex.filename); err != nil {
		return err
	}
	root, err := os.Open(dir)
	if err != nil {
		return err
	}
	defer root.Close()
	if err = root.Sync(); err != nil {
		return err
	}
	ex.record = next
	return nil
}

func (ex *executor) transition(status, message string) error {
	next := ex.record
	op := *next.Operation
	op.Status = status
	op.Error = message
	next.Operation = &op
	return ex.save(next)
}

func (ex *executor) audit(action string, record journal, config *networkconfig.Configuration) error {
	entry := struct {
		At       time.Time                    `json:"at"`
		Event    string                       `json:"event"`
		ID       string                       `json:"operation_id"`
		Actor    int64                        `json:"actor_id"`
		Revision string                       `json:"confirmed_revision"`
		Proposal *networkconfig.Configuration `json:"proposal,omitempty"`
	}{time.Now().UTC(), action, record.Operation.ID, record.Actor, networkconfig.Revision(record.Confirmed), config}
	path := filepath.Join(filepath.Dir(ex.filename), "audit.jsonl")
	if info, err := os.Stat(path); err == nil && info.Size() >= 4<<20 {
		if err := os.Rename(path, path+".1"); err != nil {
			return err
		}
	}
	file, err := os.OpenFile(path, os.O_WRONLY|os.O_CREATE|os.O_APPEND, 0600)
	if err != nil {
		return err
	}
	defer file.Close()
	if err := json.NewEncoder(file).Encode(entry); err != nil {
		return err
	}
	return file.Sync()
}

func (ex *executor) auditResult(action string, record journal) {
	if err := ex.audit(action, record, nil); err != nil {
		slog.Error("auditoria local de rede indisponível", "event", action, "id", record.Operation.ID, "error", err)
	}
}

func (ex *executor) rollback() {
	ex.mu.Lock()
	before := ex.record
	if before.Proposal == nil {
		ex.mu.Unlock()
		return
	}
	if err := ex.transition(networkconfig.StatusRollingBack, before.Operation.Error); err != nil {
		slog.Error("falha ao registrar retorno antes da restauração", "error", err)
	}
	ex.mu.Unlock()
	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	err := errors.Join(reconcileBase(ctx, before.Confirmed.Base, before.Proposal.Base),
		reconcile(ctx, before.Confirmed, before.Confirmed, *before.Proposal, true),
		ex.dns.reconcile(before.Confirmed.DNS, before.Proposal.DNS))
	cancel()
	ex.mu.Lock()
	defer ex.mu.Unlock()
	if err != nil {
		_ = ex.transition(networkconfig.StatusUnknown, "Retorno inconclusivo. O servidor repetirá a restauração.")
		if before.Operation.Status != networkconfig.StatusUnknown {
			ex.auditResult("rollback_inconclusivo", before)
		}
		slog.Error("retorno de rede inconclusivo", "id", before.Operation.ID, "actor", before.Actor, "error", err)
		return
	}
	next := ex.record
	next.Proposal = nil
	op := *next.Operation
	op.Status = networkconfig.StatusRolledBack
	if before.Operation.Error != "" {
		op.Error = before.Operation.Error
	}
	next.Operation = &op
	if err := ex.save(next); err != nil {
		slog.Error("retorno executado sem persistência do resultado", "id", op.ID, "error", err)
		return
	}
	slog.Info("configuração anterior restaurada e verificada", "id", op.ID, "actor", before.Actor)
	ex.auditResult("retorno_verificado", next)
}

func (ex *executor) check() {
	ex.mu.Lock()
	record := ex.record
	if record.Proposal == nil {
		ex.mu.Unlock()
		return
	}
	op := record.Operation
	if op.Status != networkconfig.StatusApplying {
		ex.mu.Unlock()
		if op.Status != networkconfig.StatusAwaitingConfirmation || op.Deadline == nil || !time.Now().Before(*op.Deadline) {
			ex.rollback()
		}
		return
	}
	ex.mu.Unlock()
	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	err := reconcileBase(ctx, record.Proposal.Base, record.Confirmed.Base)
	if err == nil {
		err = reconcile(ctx, *record.Proposal, record.Confirmed, *record.Proposal, false)
	}
	if err == nil {
		err = ex.dns.reconcile(record.Proposal.DNS, record.Confirmed.DNS)
	}
	cancel()
	ex.mu.Lock()
	if err == nil {
		err = ex.transition(networkconfig.StatusAwaitingConfirmation, "")
	}
	if err != nil {
		slog.Error("aplicação de rede falhou", "id", op.ID, "actor", record.Actor, "error", err)
		_ = ex.transition(networkconfig.StatusRollingBack, "Aplicação parcial ou divergente. Retornando à configuração anterior.")
		ex.auditResult("aplicacao_inconclusiva", record)
	} else {
		ex.auditResult("aplicacao_verificada_aguardando_confirmacao", record)
	}
	ex.mu.Unlock()
	if err != nil {
		ex.rollback()
	}
}

func (ex *executor) worker() {
	ticker := time.NewTicker(time.Second)
	defer ticker.Stop()
	for {
		select {
		case <-ex.wake:
		case <-ticker.C:
		}
		ex.check()
		ex.retryStartup()
	}
}

func (ex *executor) retryStartup() {
	ex.mu.Lock()
	if ex.ready || ex.record.Proposal != nil {
		ex.mu.Unlock()
		return
	}
	record := ex.record
	ex.mu.Unlock()
	if err := ex.restoreConfirmed(record); err != nil {
		return
	}
	ex.mu.Lock()
	defer ex.mu.Unlock()
	ex.ready = true
	ex.reason = ""
}

func respond(w http.ResponseWriter, code int, value any) {
	w.Header().Set("Content-Type", "application/json")
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(code)
	_ = json.NewEncoder(w).Encode(value)
}
func failure(w http.ResponseWriter, code int, message string) {
	respond(w, code, map[string]string{"error": message})
}
func receive(w http.ResponseWriter, r *http.Request, input any) bool {
	decoder := json.NewDecoder(http.MaxBytesReader(w, r.Body, 64<<10))
	decoder.DisallowUnknownFields()
	return decoder.Decode(input) == nil && errors.Is(decoder.Decode(&struct{}{}), io.EOF)
}
func (ex *executor) snapshot(w http.ResponseWriter, code int) {
	policy := qualifiedBase()
	baseReason := ""
	if policy == nil {
		baseReason = "IP e gateway principais protegidos. A troca do acesso de gestão ainda não foi qualificada neste nó."
	}
	respond(w, code, struct {
		Writable       bool                         `json:"writable"`
		Reason         string                       `json:"reason,omitempty"`
		Revision       string                       `json:"revision"`
		Configuration  networkconfig.Configuration  `json:"configuration"`
		Proposal       *networkconfig.Configuration `json:"proposal,omitempty"`
		Operation      *networkconfig.Operation     `json:"operation,omitempty"`
		BaseWritable   bool                         `json:"base_writable"`
		BaseReason     string                       `json:"base_reason,omitempty"`
		BaseInterfaces []string                     `json:"base_interfaces,omitempty"`
		DNS            networkconfig.DNSStatus      `json:"dns"`
	}{
		Writable: ex.ready, Reason: ex.reason, Revision: networkconfig.Revision(ex.record.Confirmed),
		Configuration: ex.record.Confirmed, Proposal: ex.record.Proposal, Operation: ex.record.Operation,
		BaseWritable: ex.ready && policy != nil, BaseReason: baseReason, BaseInterfaces: qualifiedBaseInterfaces(policy),
		DNS: ex.dns.status(ex.ready),
	})
}

func (ex *executor) handler(w http.ResponseWriter, r *http.Request) {
	ex.mu.Lock()
	defer ex.mu.Unlock()
	if r.Method == http.MethodGet && r.URL.Path == "/v1/configuration" {
		ex.snapshot(w, http.StatusOK)
		return
	}
	if r.Method != http.MethodPost {
		failure(w, http.StatusMethodNotAllowed, "Método inválido.")
		return
	}
	actor, err := strconv.ParseInt(r.Header.Get("X-Luminor-Network-Actor"), 10, 64)
	if err != nil || actor < 1 {
		failure(w, http.StatusForbidden, "Usuário de rede não identificado.")
		return
	}
	if !ex.ready {
		failure(w, http.StatusServiceUnavailable, ex.reason)
		return
	}
	if r.URL.Path == "/v1/configuration/confirm" {
		ex.confirm(w, r, actor)
		return
	}
	if r.URL.Path != "/v1/configuration/validate" && r.URL.Path != "/v1/configuration/apply" {
		failure(w, http.StatusNotFound, "Operação inválida.")
		return
	}
	if ex.record.Proposal != nil {
		failure(w, http.StatusConflict, "Outra operação de rede ainda está em andamento.")
		return
	}
	var input networkconfig.Request
	if !receive(w, r, &input) || input.Configuration.Interfaces == nil || input.Configuration.Routes == nil {
		failure(w, http.StatusBadRequest, "Requisição inválida.")
		return
	}
	if input.Revision != networkconfig.Revision(ex.record.Confirmed) {
		failure(w, http.StatusConflict, "A rede mudou desde a revisão do rascunho.")
		return
	}
	// Clients that predate DNS preserve its setting unless they explicitly edit it.
	if input.Configuration.DNS == nil {
		input.Configuration.DNS = ex.record.Confirmed.DNS
	}
	config, err := networkconfig.Normalize(input.Configuration)
	if err != nil {
		failure(w, http.StatusUnprocessableEntity, err.Error())
		return
	}
	ctx, cancel := context.WithTimeout(r.Context(), 3*time.Second)
	defer cancel()
	inventory, err := network.Observe(ctx)
	if err != nil {
		failure(w, http.StatusServiceUnavailable, "Não foi possível verificar o inventário do Linux.")
		return
	}
	if err = validateLiveContext(ctx, config, ex.record.Confirmed, projectBaseInventory(inventory, config.Base, ex.record.Confirmed.Base)); err != nil {
		failure(w, http.StatusUnprocessableEntity, err.Error())
		return
	}
	if err = validateBase(qualifiedBase(), config.Base, ex.record.Confirmed.Base, inventory); err != nil {
		failure(w, http.StatusUnprocessableEntity, err.Error())
		return
	}
	if err = captureBaseOrigins(ctx, config.Base, ex.record.Confirmed.Base); err != nil {
		failure(w, http.StatusUnprocessableEntity, err.Error())
		return
	}
	if err = validateDefaultContinuity(ex.record.Confirmed, config, inventory); err != nil {
		failure(w, http.StatusUnprocessableEntity, err.Error())
		return
	}
	if err = ex.dns.prepare(config.DNS, ex.record.Confirmed.DNS); err != nil {
		failure(w, http.StatusUnprocessableEntity, err.Error())
		return
	}
	targetAddress := confirmationAddress(config.Base, ex.record.Confirmed.Base)
	if targetAddress != "" && !strings.Contains(" "+r.Header.Get("X-Luminor-Network-Management-Targets")+" ", " "+targetAddress+" ") {
		failure(w, http.StatusUnprocessableEntity, "Prepare o acesso HTTPS direto e o certificado para o novo IP de gestão antes de aplicar.")
		return
	}
	if err = errors.Join(verifyLive(ctx, ex.record.Confirmed), verifyBase(ctx, ex.record.Confirmed.Base),
		ex.dns.verify(ex.record.Confirmed.DNS, config.DNS)); err != nil {
		failure(w, http.StatusConflict, "O Linux diverge da configuração confirmada. O rascunho foi preservado.")
		return
	}
	if r.URL.Path == "/v1/configuration/validate" {
		w.WriteHeader(http.StatusNoContent)
		return
	}
	if input.Revision == networkconfig.Revision(config) {
		failure(w, http.StatusUnprocessableEntity, "A proposta é igual à configuração confirmada.")
		return
	}
	var entropy [16]byte
	if _, err = rand.Read(entropy[:]); err != nil {
		failure(w, http.StatusServiceUnavailable, "Identificador indisponível.")
		return
	}
	deadline := time.Now().Add(confirmationWindow)
	op := &networkconfig.Operation{ID: hex.EncodeToString(entropy[:]), Status: networkconfig.StatusApplying, Deadline: &deadline,
		ConfirmationURL: confirmationURL(targetAddress)}
	next := journal{Confirmed: ex.record.Confirmed, Proposal: &config, Operation: op, Actor: actor}
	if err = ex.audit("proposta_recebida", next, &config); err != nil {
		failure(w, http.StatusServiceUnavailable, "Não foi possível registrar a proposta na auditoria local.")
		return
	}
	if err = ex.save(next); err != nil {
		failure(w, http.StatusServiceUnavailable, "Não foi possível gravar o ponto de retorno.")
		return
	}
	slog.Info("proposta de rede gravada", "id", op.ID, "actor", actor, "before", input.Revision, "proposal", config)
	select {
	case ex.wake <- struct{}{}:
	default:
	}
	ex.snapshot(w, http.StatusAccepted)
}

func (ex *executor) confirm(w http.ResponseWriter, r *http.Request, actor int64) {
	var input networkconfig.ConfirmRequest
	if !receive(w, r, &input) {
		failure(w, http.StatusBadRequest, "Confirmação inválida.")
		return
	}
	record := ex.record
	if record.Operation == nil || input.ID != record.Operation.ID || actor != record.Actor {
		failure(w, http.StatusConflict, "Operação ou administrador diferente da solicitação original.")
		return
	}
	if record.Operation.Status == networkconfig.StatusConfirmed {
		ex.snapshot(w, http.StatusOK)
		return
	}
	if record.Proposal == nil || record.Operation.Status != networkconfig.StatusAwaitingConfirmation || record.Operation.Deadline == nil ||
		!time.Now().Before(*record.Operation.Deadline) {
		failure(w, http.StatusConflict, "A operação não pode ser confirmada neste estado ou o prazo expirou.")
		return
	}
	if next := confirmationAddress(record.Proposal.Base, record.Confirmed.Base); next != "" && r.Header.Get("X-Luminor-Network-Local-Address") != next {
		failure(w, http.StatusConflict, "A confirmação precisa chegar por HTTPS no novo IP de gestão.")
		return
	}
	ctx, cancel := context.WithTimeout(r.Context(), 3*time.Second)
	defer cancel()
	if err := errors.Join(verifyLive(ctx, *record.Proposal), verifyBase(ctx, record.Proposal.Base),
		ex.dns.verify(record.Proposal.DNS, record.Confirmed.DNS)); err != nil || !time.Now().Before(*record.Operation.Deadline) {
		failure(w, http.StatusConflict, "A configuração no Linux divergiu ou o prazo expirou.")
		return
	}
	next := record
	op := *record.Operation
	op.Status = networkconfig.StatusConfirmed
	next.Confirmed = *next.Proposal
	next.Proposal = nil
	next.Operation = &op
	if err := ex.save(next); err != nil {
		failure(w, http.StatusServiceUnavailable, "A confirmação não pôde ser persistida.")
		return
	}
	slog.Info("configuração de rede confirmada", "id", op.ID, "actor", actor, "revision", networkconfig.Revision(next.Confirmed))
	ex.auditResult("confirmacao_persistida", next)
	ex.snapshot(w, http.StatusOK)
}

func main() {
	file := filepath.Join(stateDir, "journal.json")
	record, err := loadJournal(file)
	if err != nil {
		slog.Error("registro de recuperação indisponível", "error", err)
		os.Exit(1)
	}
	ex := &executor{record: record, filename: file, wake: make(chan struct{}, 1), dns: machineDNS()}
	// Reentrada após crash ou reboot nunca mantém uma mudança sem confirmação.
	if record.Proposal != nil {
		ex.rollback()
	} else if err := ex.restoreConfirmed(record); err != nil {
		ex.reason = "A configuração persistida não pôde ser verificada neste nó."
		slog.Error("configuração confirmada indisponível", "error", err)
	}
	ex.ready = ex.reason == ""
	if err = os.Remove(controlSocket); err != nil && !errors.Is(err, os.ErrNotExist) {
		slog.Error("socket de rede indisponível", "error", err)
		os.Exit(1)
	}
	listener, err := net.Listen("unix", controlSocket)
	if err != nil {
		slog.Error("socket de rede indisponível", "error", err)
		os.Exit(1)
	}
	if err = os.Chmod(controlSocket, 0660); err != nil {
		slog.Error("permissão do socket indisponível", "error", err)
		os.Exit(1)
	}
	go ex.worker()
	server := http.Server{Handler: http.HandlerFunc(ex.handler), ReadHeaderTimeout: 2 * time.Second,
		ReadTimeout: 4 * time.Second, WriteTimeout: 8 * time.Second, IdleTimeout: 10 * time.Second, MaxHeaderBytes: 8 << 10}
	slog.Error("executor de rede encerrado", "error", server.Serve(listener))
	os.Exit(1)
}

func (ex *executor) restoreConfirmed(record journal) error {
	return errors.Join(restoreConfirmed(record.Confirmed), ex.dns.recover(record.Confirmed.DNS))
}

func restoreConfirmed(profile networkconfig.Configuration) error {
	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer cancel()
	if verifyLive(ctx, profile) == nil && verifyBase(ctx, profile.Base) == nil {
		return nil
	}
	if err := reconcileBase(ctx, profile.Base, profile.Base); err != nil {
		return err
	}
	return reconcile(ctx, profile, profile, profile, true)
}
