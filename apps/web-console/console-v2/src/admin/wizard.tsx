import { useRef, useState, type ComponentProps, type FormEvent } from "react";
import type { NetworkInventory } from "../../../src/api";
import { Data, useResource, type Access } from "../../../src/resources";
import { allowedPeerIPv4 } from "../configuration/profile";
import { Button, Field } from "../design/controls";
import { Notice, Panel, Status } from "../design/operations";
import "./admin.css";

type FieldSpec = Pick<ComponentProps<typeof Field>, "name" | "label" | "pattern" | "maxLength" | "hint" | "type" | "min" | "max"> & {
  name: string; ip?: boolean; optional?: boolean;
};
const trunkID = "[a-z][a-z0-9_\\-]{0,31}";
const steps: readonly { title: string; fields?: readonly FieldSpec[] }[] = [
  { title: "Ambiente", fields: [{ name: "environment", label: "Nome do ambiente", maxLength: 80 }] },
  { title: "Nó", fields: [{ name: "node", label: "Identificador do nó", maxLength: 64 }] },
  { title: "Administração", fields: [{ name: "owner", label: "Equipe responsável", maxLength: 80 }] },
  { title: "Inventário de rede" },
  { title: "SIP listeners", fields: [{ name: "listener", label: "Endereço local do listener", ip: true, maxLength: 15 }] },
  { title: "Trunk de entrada", fields: [{ name: "ingress", label: "Identificador de ingresso", pattern: trunkID, maxLength: 32 },
    { name: "ingressAddress", label: "IPv4 de origem", maxLength: 15, ip: true },
    { name: "ingressPort", label: "Porta de ingresso", type: "number", min: 1024, max: 65535 }] },
  { title: "Trunk de saída", fields: [{ name: "egress", label: "Identificador de egresso", pattern: trunkID, maxLength: 32 },
    { name: "egressAddress", label: "IPv4 de destino", maxLength: 15, ip: true },
    { name: "egressPort", label: "Porta de egresso", type: "number", min: 1024, max: 65535 }] },
  { title: "Mídia", fields: [{ name: "media", label: "Nome do perfil de mídia", pattern: trunkID, maxLength: 32 }] },
  { title: "Manipulação numérica", fields: [{ name: "prefix", label: "Prefixo recebido", pattern: "[0-9]{1,15}", maxLength: 15 },
    { name: "replacement", label: "Prefixo de substituição", pattern: "[0-9]{1,15}", maxLength: 15, optional: true }] },
  { title: "Grupos de roteamento", fields: [{ name: "group", label: "Nome do grupo de roteamento", pattern: trunkID, maxLength: 32 }] },
  { title: "Validação" }, { title: "Revisão" }, { title: "Publicação" }, { title: "Testes" },
];

function Inventory({ access }: { access: Access }) {
  const interfaces = useResource<NetworkInventory>(access, "/network/interfaces");
  return <Data resource={interfaces}>{({ interfaces }) => interfaces.length ? <ul className="v2-addresses">
    {interfaces.map((item) => <li key={item.index}>{item.name} · {item.addresses.map((ip) => `${ip.address}/${ip.prefix_length}`).join(", ") || "Sem endereço"}</li>)}
  </ul> : <p>Nenhuma interface disponível.</p>}</Data>;
}

export function Wizard({ access }: { access: Access }) {
  const [step, setStep] = useState(0);
  const [values, setValues] = useState<Record<string, string>>({ ingressPort: "5060", egressPort: "5060" });
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [completed, setCompleted] = useState(false);
  const heading = useRef<HTMLHeadingElement>(null);
  const current = steps[step];

  function move(next: number) {
    setStep(next);
    setCompleted(false);
    setErrors({});
    requestAnimationFrame(() => heading.current?.focus());
  }

  function advance(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const failures: Record<string, string> = {};
    for (const field of current.fields ?? []) {
      const value = values[field.name]?.trim() ?? "";
      if (!value && !field.optional) failures[field.name] = "Preencha este campo.";
      else if (field.ip && !allowedPeerIPv4(value)) failures[field.name] = "Informe um endereço IPv4 privado.";
    }
    if (step === 6 && values.ingress === values.egress) failures.egress = "Escolha um identificador diferente do trunk de ingresso.";
    if (Object.keys(failures).length) { setErrors(failures); return; }
    if (step < steps.length - 1) move(step + 1);
    else setCompleted(true);
  }

  return <div className="v2-wizard-layout">
    <Panel title="Etapas da configuração">
      <ol className="v2-step-list">{steps.map((item, index) => <li key={item.title} aria-current={step === index ? "step" : undefined}>
        <Button disabled={index >= step} onClick={() => move(index)}>{item.title}</Button>
      </li>)}</ol>
    </Panel>
    <section className="v2-panel stack" aria-labelledby="wizard-step-title">
      <div className="inline"><Status tone="info">Rascunho da sessão</Status><span className="muted">Etapa {step + 1} de {steps.length}</span></div>
      <h2 id="wizard-step-title" ref={heading} tabIndex={-1}>{current.title}</h2>
      <form className="stack" onSubmit={advance}>
        {current.fields?.map(({ ip, optional, ...field }) => <Field key={field.name} {...field} value={values[field.name] ?? ""} required={!optional}
          error={errors[field.name]} onChange={(event) => setValues({ ...values, [field.name]: event.target.value })} />)}
        {step === 3 && <><p>Consulte os endereços observados antes de escolher o listener local.</p><Inventory access={access} /></>}
        {step === 10 && <Notice>Os campos do formulário foram verificados. A validação pelo compilador ocorre ao criar e validar uma revisão.</Notice>}
        {step === 11 && <dl className="v2-details">{steps.flatMap((item) => item.fields ?? []).map(({ name, label }) =>
          <div key={name}><dt>{label}</dt><dd>{values[name] || "—"}</dd></div>)}</dl>}
        {step === 12 && <p>Use o Gerenciador de rotas para criar uma revisão, validar o artefato e verificar se o ambiente permite publicação.</p>}
        {step === 13 && <ol><li>Confirme a disponibilidade do listener e do destino em um laboratório isolado.</li>
          <li>Simule o prefixo configurado e confira o destino previsto.</li>
          <li>Valide sinalização e mídia nas duas pernas antes de solicitar ativação.</li></ol>}
        {completed ? <Notice tone="success">Revisão do rascunho concluída nesta sessão.</Notice> :
          <div className="inline"><Button disabled={step === 0} onClick={() => move(step - 1)}>Voltar</Button>
            <Button tone="primary" type="submit">{step === steps.length - 1 ? "Concluir prévia" : "Continuar"}</Button></div>}
      </form>
    </section>
  </div>;
}
