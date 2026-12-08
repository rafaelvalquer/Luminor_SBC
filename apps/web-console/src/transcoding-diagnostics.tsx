import { useState } from "react";
import { Data, useResource, type Access } from "./resources";
import { transcodingEngineLabels, type TranscodingEngine } from "./routing-v2-model";

type Instance = {
  engine: TranscodingEngine;
  active_state?: string;
  status: string;
  startup_verified: boolean;
  version?: string;
  library_path?: string;
  library_sha256?: string;
};

const statuses: Record<string, string> = {
  ready: "Biblioteca verificada na partida e NG respondendo",
  not_installed: "Unidade RC.2 ausente",
  not_running: "Unidade RTPengine fora de execução",
  startup_unverified: "Verificação de partida indisponível",
  status_unavailable: "Estado do systemd indisponível",
  state_changed: "A execução mudou durante a consulta",
  network_namespace_mismatch: "Node Agent e RTPengine em namespaces de rede distintos",
  ng_unavailable: "Biblioteca verificada na partida, NG sem resposta",
};

function InstanceDetails({ access, refresh }: { access: Access; refresh: number }) {
  const report = useResource<{ instances: Instance[] }>(access, "/media/transcoding/instances", refresh);
  return <Data resource={report}>{({ instances }) => <div className="route-columns">
    {instances.map((instance) => <section key={instance.engine} className="route-review">
      <h3>{transcodingEngineLabels[instance.engine]}</h3>
      <p>{statuses[instance.status] ?? "Diagnóstico indisponível"}</p>
      <dl>
        <div><dt>Serviço RTPengine</dt><dd>{instance.active_state ?? "Indisponível"}</dd></div>
        {instance.startup_verified && <>
          <div><dt>Versão verificada</dt><dd>{instance.version}</dd></div>
          <div><dt>Biblioteca na partida</dt><dd><code>{instance.library_path}</code></dd></div>
          <div><dt>SHA-256 da biblioteca</dt><dd><code>{instance.library_sha256}</code></dd></div>
        </>}
      </dl>
    </section>)}
  </div>}</Data>;
}

export function TranscodingDiagnostics({ access }: { access: Access }) {
  const [refresh, setRefresh] = useState(0);
  return <div className="route-review">
    <button type="button" onClick={() => setRefresh((value) => value + 1)}>
      {refresh ? "Atualizar diagnóstico das instâncias" : "Consultar diagnóstico das instâncias"}
    </button>
    {refresh > 0 && <InstanceDetails access={access} refresh={refresh} />}
  </div>;
}
