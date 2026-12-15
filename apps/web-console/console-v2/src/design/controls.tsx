import { useEffect, useId, useRef, type ButtonHTMLAttributes, type ChangeEvent,
  type InputHTMLAttributes, type ReactNode } from "react";
import type { Theme } from "./theme";

export function Button({ tone = "normal", busy, children, className = "", ...props }:
  ButtonHTMLAttributes<HTMLButtonElement> & { tone?: "normal" | "primary" | "danger"; busy?: boolean }) {
  return <button {...props} type={props.type ?? "button"} disabled={props.disabled || busy}
    aria-busy={busy || undefined} className={`v2-button v2-button--${tone} ${className}`}>{children}</button>;
}

export function Field({ label, hint, error, ...props }: InputHTMLAttributes<HTMLInputElement> & {
  label: string; hint?: string; error?: string;
}) {
  const uid = useId();
  const id = props.id ?? uid;
  return <div className="v2-field">
    <label htmlFor={id}>{label}</label>
    {hint && <small id={`${id}-hint`}>{hint}</small>}
    <input {...props} id={id} aria-invalid={!!error || undefined}
      aria-describedby={[hint && `${id}-hint`, error && `${id}-error`].filter(Boolean).join(" ") || undefined} />
    {error && <small className="v2-error" id={`${id}-error`}>{error}</small>}
  </div>;
}

export function Select<T extends string>({ label, value, options, onChange, disabled }: {
  label: string; value: T; options: readonly { value: T; label: string }[];
  onChange: (value: T) => void; disabled?: boolean;
}) {
  const id = useId();
  function change(event: ChangeEvent<HTMLSelectElement>) {
    const next = options.find((option) => option.value === event.target.value);
    if (next) onChange(next.value);
  }
  return <div className="v2-field">
    <label htmlFor={id}>{label}</label>
    <select id={id} value={value} onChange={change} disabled={disabled}>
      {options.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
    </select>
  </div>;
}

const themeOptions = [
  { value: "system", label: "Do sistema" }, { value: "light", label: "Claro" }, { value: "dark", label: "Escuro" },
] as const;

export function ThemeControl({ theme, onChange }: { theme: Theme; onChange: (theme: Theme) => void }) {
  return <Select label="Tema" value={theme} onChange={onChange} options={themeOptions} />;
}

export function Check({ label, toggle, ...props }: Omit<InputHTMLAttributes<HTMLInputElement>, "type"> & {
  label: string; toggle?: boolean;
}) {
  return <label className={toggle ? "v2-check v2-switch" : "v2-check"}>
    <input {...props} type="checkbox" role={toggle ? "switch" : undefined} /> {label}
  </label>;
}

export function Dropdown({ label, children }: { label: string; children: ReactNode }) {
  return <details className="v2-dropdown"><summary className="v2-button">{label}</summary>
    <div className="v2-dropdown-panel">{children}</div></details>;
}

export function Tooltip({ label, children }: { label: string; children: string }) {
  const id = useId();
  return <span className="v2-tip"><span tabIndex={0} aria-describedby={id}>{label}</span>
    <span role="tooltip" id={id}>{children}</span></span>;
}

export function Tabs<T extends string>({ label, selected, items, onSelect }: {
  label: string; selected: T; items: readonly { id: T; label: string; content: ReactNode; keepMounted?: boolean }[];
  onSelect: (id: T) => void;
}) {
  const id = useId();
  const tabs = useRef<(HTMLButtonElement | null)[]>([]);
  return <div className="v2-tabs">
    <div role="tablist" aria-label={label}>
      {items.map((item, index) => <button key={item.id} type="button" role="tab" id={`${id}-${item.id}`}
        aria-controls={`${id}-${item.id}-panel`} aria-selected={item.id === selected}
        tabIndex={item.id === selected ? 0 : -1} ref={(node) => { tabs.current[index] = node; }}
        onClick={() => onSelect(item.id)} onKeyDown={(event) => {
          const offsets: Record<string, number> = { ArrowLeft: -1, ArrowRight: 1 };
          const next = event.key === "Home" ? 0 : event.key === "End" ? items.length - 1 :
            event.key in offsets ? (index + offsets[event.key] + items.length) % items.length : undefined;
          if (next === undefined) return;
          event.preventDefault();
          onSelect(items[next].id);
          tabs.current[next]?.focus();
        }}>{item.label}</button>)}
    </div>
    {items.map((item) => <div key={item.id} role="tabpanel" id={`${id}-${item.id}-panel`}
      aria-labelledby={`${id}-${item.id}`} tabIndex={0} hidden={item.id !== selected}>
      {(item.id === selected || item.keepMounted) && item.content}
    </div>)}
  </div>;
}

export function Modal({ title, children, close, drawer = false }: {
  title: string; children: ReactNode; close: () => void; drawer?: boolean;
}) {
  const titleID = useId();
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const node = dialog.current;
    const opener = document.activeElement;
    node?.showModal();
    node?.querySelector<HTMLElement>("[data-dialog-initial]")?.focus();
    return () => {
      node?.close();
      if (opener instanceof HTMLElement && opener.isConnected) opener.focus();
    };
  }, []);
  return <dialog className={`v2-modal${drawer ? " v2-drawer" : ""}`} ref={dialog} aria-labelledby={titleID}
    onCancel={(event) => { event.preventDefault(); close(); }}>
    <header><h2 id={titleID}>{title}</h2><Button onClick={close}>Fechar</Button></header>
    <div className="stack">{children}</div>
  </dialog>;
}

export function Confirm({ title, action, children, close, confirm, disabled }: {
  title: string; action: string; children: ReactNode; close: () => void; confirm: () => void; disabled?: boolean;
}) {
  return <Modal title={title} close={close}>
    {children}
    <div className="inline"><Button data-dialog-initial onClick={close}>Cancelar</Button>
      <Button tone="danger" onClick={confirm} disabled={disabled}>{action}</Button></div>
  </Modal>;
}

export function Breadcrumbs({ items }: { items: readonly { label: string; href?: string }[] }) {
  return <nav className="v2-breadcrumbs" aria-label="Localização"><ol>
    {items.map((item) => <li key={item.label}>{item.href ? <a href={item.href}>{item.label}</a> :
      <span aria-current="page">{item.label}</span>}</li>)}
  </ol></nav>;
}

export function Pagination({ previous, next, children }: {
  previous?: () => void; next?: () => void; children?: ReactNode;
}) {
  return <nav className="inline" aria-label="Paginação">
    <Button disabled={!previous} onClick={previous}>Anterior</Button>
    {children}
    <Button disabled={!next} onClick={next}>Próxima</Button>
  </nav>;
}

export function DateRange({ from, to, onChange }: {
  from: string; to: string; onChange: (start: string, end: string) => void;
}) {
  return <fieldset className="v2-date-range">
    <legend>Período</legend>
    <Field label="De" type="date" value={from} max={to || undefined} required onChange={(e) => onChange(e.target.value, to)} />
    <Field label="Até" type="date" value={to} min={from || undefined} required onChange={(e) => onChange(from, e.target.value)} />
  </fieldset>;
}
