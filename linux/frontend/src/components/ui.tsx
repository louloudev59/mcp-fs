import { useEffect, useRef, useState, type ReactNode } from "react";
import { copyText, formatDuration, STATE_LABELS } from "../format";
import { errorText, useStore } from "../store";
import type { State } from "../types";
import { Icon } from "./Icon";

type Variant = "primary" | "danger" | "ghost" | "default";

interface ButtonProps {
  children?: ReactNode;
  icon?: string;
  variant?: Variant;
  disabled?: boolean;
  label?: string;
  submit?: boolean;
  onClick?: () => unknown;
}

/** Bouton qui attend la fin de son action et signale son échec. */
export function Button({ children, icon, variant = "default", disabled, label, submit, onClick }: ButtonProps) {
  const { toast } = useStore();
  const [busy, setBusy] = useState(false);
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  const run = async () => {
    setBusy(true);
    try {
      await onClick?.();
    } catch (error) {
      toast("error", errorText(error));
    } finally {
      if (mounted.current) setBusy(false);
    }
  };
  return (
    <button
      type={submit ? "submit" : "button"}
      className={`button ${variant} ${children ? "" : "icon-only"}`}
      disabled={disabled || busy}
      aria-busy={busy}
      aria-label={label}
      title={label}
      onClick={onClick ? run : undefined}
    >
      {icon && <Icon name={icon} size={16} />}
      {children}
    </button>
  );
}

/** Demande un second clic avant une action difficile à annuler. */
export function ConfirmButton({ children, onConfirm, icon = "trash" }: { children: string; onConfirm: () => unknown; icon?: string }) {
  const [armed, setArmed] = useState(false);
  useEffect(() => {
    if (!armed) return;
    const timer = setTimeout(() => setArmed(false), 4000);
    return () => clearTimeout(timer);
  }, [armed]);
  return armed ? (
    <Button key="confirm" variant="danger" icon={icon} onClick={onConfirm}>
      Confirmer
    </Button>
  ) : (
    <Button key="arm" variant="ghost" icon={icon} onClick={() => setArmed(true)}>
      {children}
    </Button>
  );
}

export function CopyButton({ text, children }: { text: string; children?: string }) {
  const { toast } = useStore();
  return (
    <Button
      icon="copy"
      variant="ghost"
      label="Copier"
      onClick={async () => {
 await copyText(text);
        toast("success", "Copié");
      }}
    >
      {children}
    </Button>
  );
}

export const Status = ({ state }: { state: State }) => (
  <span className={`status ${state}`}>
    <i />
    {STATE_LABELS[state]}
  </span>
);

export function Uptime({ since }: { since: number | null }) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    if (!since) return;
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [since]);
  return <>{since ? formatDuration(now / 1000 - since) : "—"}</>;
}

export function Page({ title, subtitle, actions, children }: { title: string; subtitle?: string; actions?: ReactNode; children: ReactNode }) {
  return (
    <section className="page">
      <header className="page-header">
 <div>
   <h1>{title}</h1>
   {subtitle && <p>{subtitle}</p>}
        </div>
        <div className="actions">{actions}</div>
      </header>
      {children}
    </section>
  );
}

export function Card({ title, actions, children }: { title?: string; actions?: ReactNode; children: ReactNode }) {
  return (
    <div className="card">
      {(title || actions) && (
 <div className="card-header">
   <h2>{title}</h2>
   <div className="actions">{actions}</div>
        </div>
      )}
      {children}
    </div>
  );
}

export function Field({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <label className="field">
      <span>{label}</span>
      {children}
      {hint && <small>{hint}</small>}
    </label>
  );
}

export function Toggle({ label, checked, onChange, disabled }: { label: string; checked: boolean; onChange: (value: boolean) => unknown; disabled?: boolean }) {
  return (
    <label className="toggle">
      <input type="checkbox" checked={checked} disabled={disabled} onChange={(event) => onChange(event.target.checked)} />
      <i />
      <span>{label}</span>
    </label>
  );
}

export function UrlRow({ label, url }: { label: string; url: string }) {
  return (
    <div className="url-row">
      <span>{label}</span>
      <code>{url}</code>
      <CopyButton text={url} />
    </div>
  );
}

export const Empty = ({ children }: { children: ReactNode }) => <div className="empty">{children}</div>;

export function Modal({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    dialog.current?.showModal();
  }, []);
  return (
    <dialog ref={dialog} className="modal" onCancel={onClose} aria-label={title}>
      <div className="card-header">
        <h2>{title}</h2>
        <Button icon="close" variant="ghost" label="Fermer" onClick={onClose} />
      </div>
      {children}
    </dialog>
  );
}

/** Affiche une clé une seule fois, juste après sa création. */
export function NewKeyModal({ value, onClose }: { value: string; onClose: () => void }) {
  return (
    <Modal title="Ta nouvelle clé" onClose={onClose}>
      <p className="muted">Copie-la maintenant : elle ne sera plus jamais affichée.</p>
      <UrlRow label="Clé" url={value} />
      <div className="form-actions">
        <Button variant="primary" onClick={onClose}>
          J'ai copié la clé
        </Button>
      </div>
    </Modal>
  );
}
