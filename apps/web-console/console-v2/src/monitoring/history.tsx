import { useState } from "react";
import type { Revision } from "../../../src/api";
import { Data, useResource, type Access } from "../../../src/resources";
import type { RevisionComparison } from "../../../src/revision-comparison";
import { useRouteDeployment } from "../../../src/routing-v2-review";
import { Button, Check, Confirm, Pagination, Select } from "../design/controls";
import { DataTable, Diff, Notice, Panel, ResourceState, Status } from "../design/operations";
import { projectArtifact } from "../configuration/artifact";

type RevisionRow = Revision & { created_by?: number };
type Operation = { id: number; revision_id: number; previous_revision_id?: number; operation: string; status: string };
type Deployments = { active: Operation | null; latest: Operation | null };
type Validation = { id: number; result: string; actor_id?: number; checked_at: string };
const when = new Intl.DateTimeFormat("pt-BR", { dateStyle: "short", timeStyle: "short" });
const states: Record<string, string> = { pending: "Pendente", applying: "Em aplicação", applied: "Aplicada", failed: "Falhou",
  recovery_required: "Requer recuperação" };

function HistoryState({ state }: { state: Deployments }) {
  return <dl className="v2-details">
    <div><dt>Revisão aplicada</dt><dd>{state.active ? `#${state.active.revision_id}` : "Nenhuma registrada"}</dd></div>
    <div><dt>Revisão anterior</dt><dd>{state.active?.previous_revision_id ? `#${state.active.previous_revision_id}` : "—"}</dd></div>
    <div><dt>Última operação</dt><dd>{state.latest ? `#${state.latest.id} · ${states[state.latest.status] ?? state.latest.status}` : "Nenhuma registrada"}</dd></div>
  </dl>;
}

function DeploymentStatus({ access, refresh, canEdit }: { access: Access; refresh: number; canEdit: boolean }) {
  const deployment = useRouteDeployment(access, canEdit);
  const [confirm, setConfirm] = useState<{ active: number; target: number } | null>(null);
  const [restart, setRestart] = useState(false);
  if (!deployment.enabled) return <PassiveDeployments access={access} refresh={refresh} />;
  const target = deployment.active?.previous_revision_id;
  const active = deployment.active;
  return <Panel title="Implantação">
    <HistoryState state={{ active: active ?? null, latest: deployment.operation ?? null }} />
    {deployment.error && <Notice tone="danger">{deployment.error}</Notice>}
    {deployment.pollError && <Notice tone="warning">{deployment.pollError}</Notice>}
    {deployment.checking && <ResourceState state="loading" />}
    <div className="inline"><Button onClick={deployment.resume} disabled={deployment.pending}>Atualizar publicações</Button>
      {active && target && target !== active.revision_id && <Button tone="danger" disabled={deployment.busy} onClick={() => {
        setRestart(false);
        setConfirm({ active: active.id, target });
      }}>Restaurar revisão #{target}</Button>}</div>
    {confirm && <Confirm title="Confirmar restauração" action="Solicitar restauração" close={() => setConfirm(null)}
      disabled={!restart || deployment.busy || active?.id !== confirm.active} confirm={() => {
        if (active?.id !== confirm.active) return;
        setConfirm(null);
        void deployment.deploy("rollback", confirm.target, restart);
      }}>
      <p>A operação solicita a ativação da revisão #{confirm.target} pelo executor de configuração.</p>
      <Check label="Autorizar reinício da sinalização" checked={restart} onChange={(event) => setRestart(event.target.checked)} />
      {active?.id !== confirm.active && <Notice tone="warning">A revisão ativa mudou durante a confirmação. Abra a operação novamente.</Notice>}
    </Confirm>}
  </Panel>;
}

function PassiveDeployments({ access, refresh }: { access: Access; refresh: number }) {
  const info = useResource<Deployments>(access, "/config/deployments", refresh);
  return <Panel title="Implantação"><Data resource={info}>{(state) => <HistoryState state={state} />}</Data></Panel>;
}

function Comparison({ access, base, target, refresh }: { access: Access; base: number; target: number; refresh: number }) {
  const comparison = useResource<RevisionComparison>(access, `/config/versions/${target}/compare?base=${base}`, refresh);
  return <Data resource={comparison}>{(raw) => {
    const result = projectArtifact(raw);
    return <>
    <p>{result.restart_required ? "Os artefatos diferem e a troca exige reinício da sinalização." : "Os artefatos são idênticos."}</p>
    {result.first_changed_line && <>
      <p>Primeira diferença na linha {result.first_changed_line}</p>
      <Diff before={result.removed.join("\n")} after={result.added.join("\n")} />
    </>}
    </>;
  }}</Data>;
}

function Validations({ access, revision, refresh }: { access: Access; revision: number; refresh: number }) {
  const report = useResource<Validation[]>(access, `/config/versions/${revision}/validations`, refresh);
  return <Panel title={`Validações da revisão #${revision}`}><Data resource={report}>{(items) => <DataTable
    label="Validações registradas" rows={items} rowKey={(entry) => String(entry.id)} columns={[
      { id: "id", label: "Validação", cell: (entry) => `#${entry.id}` },
      { id: "time", label: "Data", cell: (entry) => <time dateTime={entry.checked_at}>{when.format(new Date(entry.checked_at))}</time> },
      { id: "actor", label: "Autor", cell: (entry) => entry.actor_id ? `#${entry.actor_id}` : "—" },
      { id: "result", label: "Resultado", cell: (entry) => <Status tone={entry.result === "approved" ? "success" : "warning"}>
        {entry.result === "approved" ? "Aprovada" : entry.result === "rejected" ? "Recusada" : entry.result}</Status> },
    ]} />}</Data></Panel>;
}

export function History({ access, refresh, canEdit }: { access: Access; refresh: number; canEdit: boolean }) {
  const [cursors, setCursors] = useState<number[]>([]);
  const [base, setBase] = useState("");
  const [target, setTarget] = useState("");
  const [decision, setDecision] = useState(0);
  const cursor = cursors.at(-1);
  const revisions = useResource<RevisionRow[]>(access, `/config/versions${cursor ? `?before=${cursor}` : ""}`, refresh);
  const rows = revisions && "data" in revisions ? revisions.data : [];
  const options = [{ value: "", label: "Selecione uma revisão" }, ...rows.map((revision) => ({ value: String(revision.id), label: `#${revision.id} · ${revision.description}` }))];
  const contains = (id: string) => rows.some((row) => String(row.id) === id);
  const last = rows.at(-1);

  return <>
    <DeploymentStatus access={access} refresh={refresh} canEdit={canEdit} />
    <Panel title="Revisões registradas">
      <p className="muted">Selecione o número de uma revisão para consultar as validações. A ordem de criação não indica qual revisão está aplicada.</p>
      <Data resource={revisions}>{(entries) => <DataTable label="Histórico de configuração" rows={entries} rowKey={(row) => String(row.id)} columns={[
        { id: "id", label: "Revisão", cell: (row) => <Button onClick={() => setDecision(row.id)}>#{row.id}</Button> },
        { id: "description", label: "Descrição", cell: (row) => row.description },
        { id: "author", label: "Autor", cell: (row) => row.created_by ? `#${row.created_by}` : "—" },
        { id: "date", label: "Data", cell: (row) => <time dateTime={row.created_at}>{when.format(new Date(row.created_at))}</time> },
        { id: "hash", label: "SHA-256 do perfil", cell: (row) => <code title={row.profile_sha256}>{row.profile_sha256.slice(0, 12)}…</code> },
      ]} />}</Data>
      <Pagination previous={cursor ? () => setCursors(cursors.slice(0, -1)) : undefined}
        next={last && rows.length === 50 ? () => setCursors([...cursors, last.id]) : undefined}>
        Página {cursors.length + 1} · {rows.length} revisões nesta página
      </Pagination>
    </Panel>
    {decision > 0 && <Validations access={access} revision={decision} refresh={refresh} />}
    {rows.length > 1 && <Panel title="Comparar revisões">
      <div className="v2-filter-row">
        <Select label="Revisão base" value={contains(base) ? base : ""} options={options} onChange={setBase} />
        <Select label="Revisão de destino" value={contains(target) ? target : ""} options={options} onChange={setTarget} />
      </div>
      {contains(base) && base === target && <Notice tone="warning">Escolha duas revisões diferentes.</Notice>}
      {contains(base) && contains(target) && base !== target && <Comparison access={access} base={Number(base)} target={Number(target)} refresh={refresh} />}
    </Panel>}
  </>;
}
