// Visualizacao: camadas (liga/desliga), pavimentos, canvas 2D/3D (render em desenvolvimento) e inspetor
// com contagens + diagnosticos. Cores dos elementos = paleta do ETABS (tokens --e-*), por tema.

import { Boxes } from "lucide-react";
import { useState } from "react";
import { Empty } from "../components/ui";
import type { Level } from "../api/types";
import { useApp } from "../store";

const SEV: Record<Level, string> = { ERROR: "var(--err)", WARNING: "var(--warn)", INFO: "var(--faint)" };

export function Visualize() {
  const { project, convertResult } = useApp();
  const scan = project?.scan ?? null;
  const [view, setView] = useState<"2d" | "3d">("2d");
  const [cur, setCur] = useState<number | null>(null);
  const [hidden, setHidden] = useState<Record<string, boolean>>({ aberturas: true, cargas: true, nos: true, grid: true });

  if (!scan) return <Empty icon={<Boxes size={22} />} title="Nada para visualizar" hint="Importe e varra um edifício TQS primeiro." />;

  const c = convertResult?.counts;
  const cols = convertResult ? convertResult.plans.reduce((a, p) => a + p.columns, 0) : null;
  const beams = convertResult ? convertResult.plans.reduce((a, p) => a + p.beams, 0) : null;
  const fmt = (n: number | null | undefined) => (n == null ? "—" : String(n));

  const layers = [
    { k: "pilares", label: "Pilares", color: "var(--e-col)", count: fmt(cols) },
    { k: "vigas", label: "Vigas", color: "var(--e-beam)", count: fmt(beams) },
    { k: "paredes", label: "Paredes · piers", color: "var(--e-wall)", count: fmt(c?.piers) },
    { k: "lajes", label: "Lajes", color: "var(--e-slab)", count: fmt(c?.slabs) },
    { k: "nos", label: "Nós", color: "var(--e-node)", count: fmt(c?.points) },
    { k: "aberturas", label: "Aberturas", color: "var(--e-open)", count: "—" },
    { k: "cargas", label: "Cargas", color: "var(--e-load)", count: "—" },
    { k: "grid", label: "Grid · eixos", color: "var(--muted)", count: fmt(c?.grids) },
  ];
  const toggle = (k: string) => setHidden((h) => ({ ...h, [k]: !h[k] }));

  const diags = convertResult?.diagnostics ?? scan.diagnostics;
  const dc = convertResult?.diag_counts ?? scan.diag_counts;
  const curPiso = cur != null ? scan.pisos.find((p) => p.index === cur) ?? null : null;
  const el = (v: number) => `${v >= 0 ? "+" : ""}${v.toFixed(2)}`;

  return (
    <div className="panes">
      {/* camadas + pavimentos */}
      <div className="pane l">
        <div className="pane-hd"><span>Camadas</span></div>
        <div className="pane-body">
          {layers.map((L) => (
            <div key={L.k} className={`vrow ${hidden[L.k] ? "off" : ""}`} onClick={() => toggle(L.k)}>
              <span className="ck" style={{ background: L.color }} />
              <span className="nm">{L.label}</span>
              <span className="ct mono">{L.count}</span>
              <span className="vis">{hidden[L.k] ? "○" : "◉"}</span>
            </div>
          ))}
          <div className="pane-hd"><span>Pavimentos</span><span className="n">{scan.pisos.length}</span></div>
          {[...scan.pisos].sort((a, b) => b.index - a.index).map((p) => (
            <div key={p.index} className={`srow ${cur === p.index ? "cur" : ""}`} onClick={() => setCur(cur === p.index ? null : p.index)}>
              <span>{p.index} · {p.title}</span>
              <span className="el mono">{el(p.elevation)}</span>
            </div>
          ))}
        </div>
      </div>

      {/* canvas */}
      <div className="pane center">
        <div style={{ position: "absolute", top: 12, left: 12, zIndex: 4 }} className="seg">
          <button aria-pressed={view === "2d"} onClick={() => setView("2d")}>Planta 2D</button>
          <button aria-pressed={view === "3d"} onClick={() => setView("3d")}>Modelo 3D</button>
        </div>
        <div style={{ position: "absolute", top: 12, right: 12, zIndex: 4 }} className="chip mono">
          {curPiso ? `${curPiso.index} · ${curPiso.title} · ${el(curPiso.elevation)}` : "Todos os pisos"}
        </div>
        <svg width="100%" height="100%" style={{ position: "absolute", inset: 0 }} aria-hidden>
          <defs>
            <pattern id="vg" width="22" height="22" patternUnits="userSpaceOnUse">
              <path d="M22 0H0V22" fill="none" stroke="var(--grid)" strokeWidth="1" />
            </pattern>
          </defs>
          <rect width="100%" height="100%" fill="url(#vg)" />
        </svg>
        <div style={{ position: "absolute", inset: 0, display: "grid", placeItems: "center", pointerEvents: "none" }}>
          <div style={{ textAlign: "center", color: "var(--faint)", fontSize: 12.5, maxWidth: 380 }}>
            <div style={{ fontSize: 13.5, color: "var(--muted)", fontWeight: 500 }}>Render do modelo {view === "2d" ? "2D" : "3D"}</div>
            <div style={{ marginTop: 4 }}>
              {convertResult
                ? "A geometria por elemento (nas cores do ETABS) será desenhada aqui — próxima etapa do desenvolvimento."
                : "Gere o modelo na etapa “Geração & avisos” para habilitar a visualização."}
            </div>
          </div>
        </div>
      </div>

      {/* inspetor */}
      <div className="pane r">
        <div className="pane-hd"><span>Modelo</span><span className="n">{convertResult ? "gerado" : "não gerado"}</span></div>
        {convertResult && c ? (
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr" }}>
            <Stat n={c.points} t="Pontos" />
            <Stat n={c.frames} t="Frames" />
            <Stat n={c.piers} t="Piers" accent />
            <Stat n={c.slabs} t="Lajes" />
          </div>
        ) : (
          <div className="px-3.5 py-3 text-[12.5px] text-muted">Gere o modelo para ver as contagens.</div>
        )}

        <div className="pane-hd"><span>Diagnósticos</span></div>
        <div className="flex gap-3 px-3.5 py-2 text-[11.5px]" style={{ color: "var(--muted)", borderBottom: "1px solid var(--border)" }}>
          <span className="flex items-center gap-1.5"><i className="block h-2 w-2 rounded-[2px]" style={{ background: "var(--err)" }} />{dc.ERROR} erros</span>
          <span className="flex items-center gap-1.5"><i className="block h-2 w-2 rounded-[2px]" style={{ background: "var(--warn)" }} />{dc.WARNING} avisos</span>
          <span className="flex items-center gap-1.5"><i className="block h-2 w-2 rounded-[2px]" style={{ background: "var(--faint)" }} />{dc.INFO} infos</span>
        </div>
        <div className="pane-body">
          {diags.length === 0 ? (
            <div className="px-3.5 py-3 text-[12.5px] text-muted">Sem diagnósticos.</div>
          ) : (
            diags.slice(0, 50).map((d, i) => (
              <div key={i} className="flex gap-2.5 px-3.5 py-2 text-[12px] leading-snug" style={{ borderBottom: "1px solid color-mix(in srgb, var(--border) 50%, transparent)" }}>
                <i className="mt-1 block h-2 w-2 shrink-0 rounded-[2px]" style={{ background: SEV[d.level] }} />
                <div>
                  <span className="mono font-medium">{d.code}</span>
                  {d.location && <span className="text-muted"> [{d.location}]</span>} <span className="text-muted">{d.message}</span>
                </div>
              </div>
            ))
          )}
        </div>
      </div>
    </div>
  );
}

function Stat({ n, t, accent }: { n: number; t: string; accent?: boolean }) {
  return (
    <div style={{ padding: "11px 14px", borderBottom: "1px solid var(--border)", borderRight: "1px solid var(--border)" }}>
      <div className="num text-[19px] font-semibold leading-none" style={{ color: accent ? "var(--accent)" : "var(--text)" }}>{n}</div>
      <div className="mt-1 text-[11px] text-muted">{t}</div>
    </div>
  );
}
