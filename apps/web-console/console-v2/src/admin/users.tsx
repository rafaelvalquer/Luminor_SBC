import { useEffect, useRef, useState, type FormEvent } from "react";
import { APIError, request } from "../../../src/api";
import { Data, errorMessage, useResource, type Access } from "../../../src/resources";
import { Button, Check, Field, Modal, Pagination, Select } from "../design/controls";
import { DataTable, Notice, Panel, Status } from "../design/operations";

type User = { id: number; username: string; role: string; enabled: boolean };
type UserPage = { users: User[]; next_after?: number };
type Role = { name: string; permissions: string[] };
const roleNames: Record<string, string> = { admin: "Administrador", operator: "Operador", viewer: "Consulta" };

function CreateUser({ access, roles, close, created }: {
  access: Access; roles: Role[]; close: () => void; created: (user: User) => void;
}) {
  const [role, setRole] = useState(roles.some(({ name }) => name === "viewer") ? "viewer" : roles[0]?.name ?? "");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const active = useRef<AbortController | null>(null);
  useEffect(() => () => active.current?.abort(), []);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (active.current) return;
    const form = event.currentTarget;
    const input = new FormData(form);
    const password = String(input.get("password") ?? "");
    const size = new TextEncoder().encode(password).length;
    if (size < 15 || size > 256 || /[\r\n\u0000]/.test(password)) {
      setError("A senha deve ter entre 15 e 256 bytes UTF-8, sem quebras de linha.");
      return;
    }
    const controller = new AbortController();
    active.current = controller;
    setError("");
    setPending(true);
    (form.elements.namedItem("password") as HTMLInputElement).value = "";
    try {
      const user = await request<User>("/users", { token: access.token, method: "POST", signal: controller.signal,
        body: { username: String(input.get("username") ?? ""), password, role } });
      if (!controller.signal.aborted) created(user);
    } catch (failure) {
      if (controller.signal.aborted) return;
      if (failure instanceof APIError && failure.status === 401) access.expire();
      else setError(failure instanceof APIError && failure.status === 409 ? "O nome de usuário já existe." : errorMessage(failure));
    } finally {
      active.current = null;
      if (!controller.signal.aborted) setPending(false);
    }
  }

  return <Modal title="Criar usuário" close={close}>
    <form onSubmit={submit} className="stack" aria-busy={pending}>
      <Field label="Nome de usuário" name="username" pattern={"[a-z][a-z0-9_.\\-]{2,63}"} minLength={3} maxLength={64}
        disabled={pending} autoComplete="off" required />
      <Select label="Papel" value={role} options={roles.map(({ name }) => ({ value: name, label: roleNames[name] ?? name }))}
        onChange={setRole} disabled={pending} />
      <Field label="Senha inicial" name="password" type="password" autoComplete="new-password"
        hint="15 a 256 bytes UTF-8" maxLength={256} disabled={pending} required />
      <Check label="Confirmo a criação com o papel selecionado" required disabled={pending} />
      {error && <Notice tone="danger">{error}</Notice>}
      <Button tone="primary" type="submit" busy={pending}>Criar usuário</Button>
    </form>
  </Modal>;
}

export function Users({ access, refresh }: { access: Access; refresh: number }) {
  const [cursors, setCursors] = useState<number[]>([]);
  const [open, setOpen] = useState(false);
  const [generation, setGeneration] = useState(0);
  const [notice, setNotice] = useState("");
  const cursor = cursors.at(-1) ?? 0;
  const page = useResource<UserPage>(access, `/users?after=${cursor}&limit=25`, refresh + generation);
  const roles = useResource<Role[]>(access, "/roles", refresh);
  const options = roles && "data" in roles ? roles.data : [];
  return <>
    <Panel title="Usuários cadastrados" actions={<Button tone="primary" disabled={!options.length} onClick={() => setOpen(true)}>Novo usuário</Button>}>
      {notice && <Notice tone="success">{notice}</Notice>}
      <Data resource={page}>{({ users, next_after }) => <>
        <DataTable label="Usuários" rows={users} rowKey={(user) => String(user.id)} columns={[
          { id: "user", label: "Usuário", cell: (user) => user.username },
          { id: "role", label: "Papel", cell: (user) => roleNames[user.role] ?? user.role },
          { id: "enabled", label: "Estado", cell: (user) => <Status tone={user.enabled ? "success" : "unknown"}>
            {user.enabled ? "Ativo" : "Desabilitado"}</Status> },
        ]} />
        <Pagination previous={cursor ? () => setCursors(cursors.slice(0, -1)) : undefined}
          next={next_after ? () => setCursors([...cursors, next_after]) : undefined}>
          Página {cursors.length + 1} · {users.length} contas nesta página
        </Pagination>
      </>}</Data>
    </Panel>
    <Panel title="Permissões por papel"><Data resource={roles}>{(entries) => <DataTable label="Permissões" rows={entries}
      rowKey={(entry) => entry.name} columns={[
        { id: "role", label: "Papel", cell: (entry) => roleNames[entry.name] ?? entry.name },
        { id: "permissions", label: "Permissões", cell: (entry) => <div className="inline">{entry.permissions.map((value) => <code key={value}>{value}</code>)}</div> },
      ]} />}</Data></Panel>
    {open && <CreateUser access={access} roles={options} close={() => setOpen(false)} created={(user) => {
      setOpen(false); setGeneration((value) => value + 1); setNotice(`Usuário ${user.username} criado.`);
    }} />}
  </>;
}
