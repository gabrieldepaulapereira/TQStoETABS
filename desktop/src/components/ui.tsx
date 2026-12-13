// Pecas reutilizaveis do design system: cabecalho de pagina, pilulas de diagnostico, lista de diagnosticos,
// metrica (numero + rotulo) e estado vazio.

import { AlertTriangle, CheckCircle2, Info, XCircle } from "lucide-react";
import type { DiagCounts, Diagnostic } from "../api/types";

export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: string; actions?: React.ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-4 border-b border-line px-6 py-4">
      <div>
        <h1 className="text-[20px] font-semibold leading-tight tracking-tight">{title}</h1>
        {subtitle && <p className="mt-0.5 text-[13px] text-muted">{subtitle}</p>}
      </div>
      {actions && <div className="flex shrink-0 items-center gap-2">{actions}</div>}
    </div>
  );
}

export function DiagPills({ counts }: { counts: DiagCounts }) {
  return (
    <div className="flex items-center gap-1.5">
      <span className={`pill ${counts.ERROR ? "pill-err" : "pill-ok"}`}>
        {counts.ERROR ? <XCircle size={13} /> : <CheckCircle2 size={13} />} {counts.ERROR} erros
      </span>
      <span className={`pill ${counts.WARNING ? "pill-warn" : "pill-ok"}`}>
        <AlertTriangle size={13} /> {counts.WARNING} avisos
      </span>
      <span className="pill pill-ok" style={{ background: "var(--surface2)", color: "var(--muted)" }}>
        <Info size={13} /> {counts.INFO} info
      </span>
    </div>
  );
}

const ICON = { INFO: Info, WARNING: AlertTriangle, ERROR: XCircle } as const;
const COLOR = { INFO: "var(--muted)", WARNING: "var(--warn)", ERROR: "var(--err)" } as const;

export function DiagList({ items, hideInfo = false }: { items: Diagnostic[]; hideInfo?: boolean }) {
  const shown = hideInfo ? items.filter((d) => d.level !== "INFO") : items;
  if (!shown.length) return <p className="text-[13px] text-muted">Nenhum diagnostico{hideInfo ? " relevante" : ""}.</p>;
  return (
    <ul className="flex flex-col gap-1.5">
      {shown.map((d, i) => {
        const Icon = ICON[d.level];
        return (
          <li key={i} className="flex gap-2 text-[12.5px] leading-snug">
            <Icon size={15} className="mt-0.5 shrink-0" style={{ color: COLOR[d.level] }} />
            <span>
              <span className="font-semibold">{d.code}</span>
              {d.location && <span className="text-muted"> [{d.location}]</span>}: {d.message}
              {d.action && <span className="text-muted"> &rarr; {d.action}</span>}
            </span>
          </li>
        );
      })}
    </ul>
  );
}

export function Metric({ value, label, accent }: { value: React.ReactNode; label: string; accent?: boolean }) {
  return (
    <div className="card px-4 py-3">
      <div className="num text-[22px] font-bold leading-none tracking-tight" style={{ color: accent ? "var(--accent)" : "var(--text)" }}>
        {value}
      </div>
      <div className="label mt-1.5">{label}</div>
    </div>
  );
}

export function Empty({ icon, title, hint }: { icon: React.ReactNode; title: string; hint?: string }) {
  return (
    <div className="grid h-full place-items-center p-8">
      <div className="max-w-md text-center">
        <div className="mx-auto mb-3 grid h-12 w-12 place-items-center rounded-full text-muted" style={{ background: "var(--surface2)" }}>
          {icon}
        </div>
        <div className="text-[15px] font-semibold">{title}</div>
        {hint && <p className="mt-1 text-[13px] text-muted">{hint}</p>}
      </div>
    </div>
  );
}
