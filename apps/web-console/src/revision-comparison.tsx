import { useState } from "react";
import type { Revision } from "./api";
import { Data, useResource, type Access } from "./resources";

export type RevisionComparison = {
  base: Revision;
  target: Revision;
  first_changed_line?: number;
  removed: string[];
  added: string[];
  restart_required: boolean;
};

export function RevisionChanges({ comparison }: { comparison: RevisionComparison }) {
  if (!comparison.first_changed_line) return null;
  return (
    <details className="route-examples">
      <summary>Diferenças do artefato a partir da linha {comparison.first_changed_line}</summary>
      <div className="sip-comparison">
        <div><h4>Removidas</h4><pre>{comparison.removed.join("\n")}</pre></div>
        <div><h4>Adicionadas</h4><pre>{comparison.added.join("\n")}</pre></div>
      </div>
    </details>
  );
}

function HistoryComparison({ access, base, target }: { access: Access; base: number; target: number }) {
  const [refresh, setRefresh] = useState(0);
  const comparison = useResource<RevisionComparison>(access, `/config/versions/${target}/compare?base=${base}`, refresh);
  return <>
    <Data resource={comparison}>{(result) => <>
      <p>{result.restart_required ? "Os artefatos comparados são diferentes. A troca exige reinício da sinalização."
        : "Os artefatos comparados são idênticos."}</p>
      <div className="table-scroll" tabIndex={0} role="region" aria-label="Hashes das revisões comparadas">
        <table>
          <thead><tr><th scope="col">Revisão</th><th scope="col">SHA-256 do perfil</th><th scope="col">SHA-256 do artefato</th></tr></thead>
          <tbody>{[result.base, result.target].map((revision) => <tr key={revision.id}>
            <th scope="row">#{revision.id}</th><td><code>{revision.profile_sha256}</code></td>
            <td><code>{revision.opensips_sha256}</code></td>
          </tr>)}</tbody>
        </table>
      </div>
      <RevisionChanges comparison={result} />
    </>}</Data>
    {comparison && "error" in comparison &&
      <button type="button" onClick={() => setRefresh((value) => value + 1)}>Recarregar comparação</button>}
  </>;
}

export function CompareRevisionHistory({ access, revisions }: { access: Access; revisions: Revision[] }) {
  const [base, setBase] = useState(0);
  const [target, setTarget] = useState(0);
  const baseExists = revisions.some(({ id }) => id === base);
  const targetExists = revisions.some(({ id }) => id === target);
  if (revisions.length < 2) return null;

  const options = (exclude: number) => revisions.map(({ id, description }) =>
    <option key={id} value={id} disabled={id === exclude}>#{id} · {description}</option>);

  return <section className="route-review" aria-labelledby="compare-revisions-title">
    <h3 id="compare-revisions-title">Comparar revisões</h3>
    <div className="route-actions">
      <label className="route-revision">Revisão base
        <select value={baseExists ? base : 0} onChange={(event) => setBase(Number(event.currentTarget.value))}>
          <option value={0}>Selecione a revisão base</option>
          {options(target)}
        </select>
      </label>
      <label className="route-revision">Revisão de destino
        <select value={targetExists ? target : 0} onChange={(event) => setTarget(Number(event.currentTarget.value))}>
          <option value={0}>Selecione a revisão de destino</option>
          {options(base)}
        </select>
      </label>
    </div>
    {baseExists && targetExists && base !== target && <HistoryComparison access={access} base={base} target={target} />}
  </section>;
}
