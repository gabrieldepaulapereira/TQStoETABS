// Visualizacao: camadas, pavimentos, desenho real do modelo (planta 2D e 3D isometrico) com ferramentas
// de pan / zoom / rotacionar / medir, e inspetor. Cores dos elementos = paleta do ETABS (--e-*).

import { Boxes, Hand, Maximize2, Minus, Move3d, Plus, Ruler } from "lucide-react";
import { useEffect, useMemo, useRef, useState, type PointerEvent as RPointerEvent, type ReactNode, type WheelEvent as RWheelEvent } from "react";
import { Empty } from "../components/ui";
import type { Geometry, Level } from "../api/types";
import { useApp } from "../store";

const SEV: Record<Level, string> = { ERROR: "var(--err)", WARNING: "var(--warn)", INFO: "var(--faint)" };
type Hidden = Record<string, boolean>;

export function Visualize() {
  const { project, convertResult } = useApp();
  const scan = project?.scan ?? null;
  const [view, setView] = useState<"2d" | "3d">("2d");
  const [cur, setCur] = useState<number | null>(null);
  const [hidden, setHidden] = useState<Hidden>({ aberturas: true, cargas: true, nos: true, grid: true });

  if (!scan) return <Empty icon={<Boxes size={22} />} title="Nada para visualizar" hint="Importe e varra um edifício TQS primeiro." />;

  const geo = convertResult?.geometry ?? null;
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
    { k: "aberturas", label: "Aberturas", color: "var(--e-open)", count: fmt(geo ? geo.areas.filter((a) => a.kind === "OPENING").length : null) },
    { k: "cargas", label: "Cargas", color: "var(--e-load)", count: "—" },
    { k: "grid", label: "Grid · eixos", color: "var(--muted)", count: fmt(c?.grids) },
  ];
  const toggle = (k: string) => setHidden((h) => ({ ...h, [k]: !h[k] }));

  const diags = convertResult?.diagnostics ?? scan.diagnostics;
  const dc = convertResult?.diag_counts ?? scan.diag_counts;
  const curPiso = cur != null ? scan.pisos.find((p) => p.index === cur) ?? null : null;
  const el = (v: number) => `${v >= 0 ? "+" : ""}${v.toFixed(2)}`;
  const activeStory = curPiso?.story_name ?? geo?.stories.find((s) => !s.is_base)?.name ?? null;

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
          {view === "3d" ? "Modelo completo" : curPiso ? `${curPiso.index} · ${curPiso.title} · ${el(curPiso.elevation)}` : activeStory ?? "—"}
        </div>

        {geo ? (
          <BuildingCanvas geo={geo} story={activeStory} view={view} hidden={hidden} />
        ) : (
          <>
            <GridBg />
            <div style={{ position: "absolute", inset: 0, display: "grid", placeItems: "center", pointerEvents: "none" }}>
              <div style={{ textAlign: "center", color: "var(--faint)", fontSize: 12.5, maxWidth: 380 }}>
                <div style={{ fontSize: 13.5, color: "var(--muted)", fontWeight: 500 }}>Sem modelo gerado</div>
                <div style={{ marginTop: 4 }}>Gere o modelo na etapa “Geração &amp; avisos” para desenhar a planta e o 3D.</div>
              </div>
            </div>
          </>
        )}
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

// ------------------------------------------------------------------ desenho
function GridBg() {
  return (
    <svg width="100%" height="100%" style={{ position: "absolute", inset: 0 }} aria-hidden>
      <defs>
        <pattern id="vg" width="22" height="22" patternUnits="userSpaceOnUse">
          <path d="M22 0H0V22" fill="none" stroke="var(--grid)" strokeWidth="1" />
        </pattern>
      </defs>
      <rect width="100%" height="100%" fill="url(#vg)" />
    </svg>
  );
}

type Snap = { cx: number; cy: number; wx: number; wy: number; wz: number };

function BuildingCanvas({ geo, story, view, hidden }: { geo: Geometry; story: string | null; view: "2d" | "3d"; hidden: Hidden }) {
  const svgRef = useRef<SVGSVGElement | null>(null);
  const pmap = useMemo(() => new Map(geo.points.map((p) => [p.name, p])), [geo]);
  const storyMap = useMemo(() => new Map(geo.stories.map((s) => [s.name, s])), [geo]);
  const show = (k: string) => !hidden[k];

  // camera / navegacao
  const AZ0 = Math.PI / 4, PITCH0 = Math.PI / 6;
  const [k, setK] = useState(1);          // zoom
  const [pan, setPan] = useState({ x: 0, y: 0 }); // translacao (unidades do viewBox)
  const [az, setAz] = useState(AZ0);
  const [pitch, setPitch] = useState(PITCH0);
  const [measure, setMeasure] = useState(false);
  const [mpts, setMpts] = useState<Snap[]>([]);
  const drag = useRef<{ mode: "pan" | "rotate"; x: number; y: number } | null>(null);

  // reset ao trocar de vista; limpa a medicao ao trocar de vista ou pavimento
  useEffect(() => { setK(1); setPan({ x: 0, y: 0 }); setAz(AZ0); setPitch(PITCH0); setMpts([]); }, [view]);
  useEffect(() => { setMpts([]); }, [story]);

  const coords = (names: string[]) => {
    const seen = new Set<string>(); const out: { x: number; y: number }[] = [];
    for (const n of names) { if (seen.has(n)) continue; seen.add(n); const p = pmap.get(n); if (p) out.push({ x: p.x, y: p.y }); }
    return out;
  };

  // ---- construcao da cena (coordenadas de conteudo, antes de pan/zoom) + viewBox estavel ----
  const scene = useMemo(() => {
    const pts = geo.points;
    if (!pts.length) return null;
    if (view === "2d") {
      const minX = Math.min(...pts.map((p) => p.x)), maxX = Math.max(...pts.map((p) => p.x));
      const minY = Math.min(...pts.map((p) => p.y)), maxY = Math.max(...pts.map((p) => p.y));
      const W = Math.max(maxX - minX, 0.001), H = Math.max(maxY - minY, 0.001);
      const m = Math.max(W, H) * 0.06 + 0.4;
      const toC = (x: number, y: number) => ({ cx: x - minX, cy: maxY - y });
      return { vb: [-m, -m, W + 2 * m, H + 2 * m] as const, diag: Math.hypot(W, H), toC, is3d: false };
    }
    // 3d: projecao orbitavel, centrada, viewBox = esfera envolvente (estavel na rotacao)
    const maxElev = Math.max(0, ...geo.stories.map((s) => s.elevation));
    const cx = (Math.min(...pts.map((p) => p.x)) + Math.max(...pts.map((p) => p.x))) / 2;
    const cy = (Math.min(...pts.map((p) => p.y)) + Math.max(...pts.map((p) => p.y))) / 2;
    const cz = maxElev / 2;
    let R = 0.001;
    for (const p of pts) for (const z of [0, maxElev]) R = Math.max(R, Math.hypot(p.x - cx, p.y - cy, z - cz));
    const m = R * 0.08 + 0.4;
    const caz = Math.cos(az), saz = Math.sin(az), cp = Math.cos(pitch), sp = Math.sin(pitch);
    const toC = (x: number, y: number, z = 0) => {
      const dx = x - cx, dy = y - cy, dz = z - cz;
      const xr = dx * caz - dy * saz, yr = dx * saz + dy * caz;
      return { cx: xr, cy: yr * sp - dz * cp };
    };
    return { vb: [-(R + m), -(R + m), 2 * (R + m), 2 * (R + m)] as const, diag: 2 * R, toC, is3d: true };
  }, [geo, view, az, pitch]);

  if (!scene) return <Note text="Sem geometria para desenhar." />;
  if (view === "2d" && !story) return <Note text="Selecione um pavimento para ver a planta." />;
  const { vb, diag, toC } = scene;
  const elev = (name: string) => storyMap.get(name)?.elevation ?? 0;

  // mapeia cliente -> viewBox (considerando o letterbox do preserveAspectRatio meet)
  const fit = () => {
    const r = svgRef.current?.getBoundingClientRect();
    if (!r) return null;
    const s = Math.min(r.width / vb[2], r.height / vb[3]);
    return { r, s, offX: (r.width - vb[2] * s) / 2, offY: (r.height - vb[3] * s) / 2 };
  };
  const toView = (clientX: number, clientY: number) => {
    const f = fit(); if (!f) return null;
    return { vx: vb[0] + (clientX - f.r.left - f.offX) / f.s, vy: vb[1] + (clientY - f.r.top - f.offY) / f.s, s: f.s };
  };

  // candidatos de snap (coordenadas de conteudo + mundo)
  const snaps: Snap[] = useMemo(() => {
    const out: Snap[] = [];
    if (view === "2d") {
      for (const p of geo.points) { const c = toC(p.x, p.y); out.push({ cx: c.cx, cy: c.cy, wx: p.x, wy: p.y, wz: 0 }); }
    } else {
      for (const p of geo.points) for (const s of p.stories) { const z = elev(s); const c = toC(p.x, p.y, z); out.push({ cx: c.cx, cy: c.cy, wx: p.x, wy: p.y, wz: z }); }
    }
    return out;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [geo, view, az, pitch, story]);

  const onPointerDown = (e: RPointerEvent<SVGSVGElement>) => {
    if (measure) {
      const v = toView(e.clientX, e.clientY); if (!v) return;
      const cx = (v.vx - pan.x) / k, cy = (v.vy - pan.y) / k;    // -> conteudo
      let best: Snap | null = null, bd = Infinity;
      for (const s of snaps) { const d = Math.hypot(s.cx - cx, s.cy - cy); if (d < bd) { bd = d; best = s; } }
      if (best) setMpts((m) => (m.length >= 2 ? [best!] : [...m, best!]));
      return;
    }
    (e.target as Element).setPointerCapture?.(e.pointerId);
    const rotate = scene.is3d && e.button === 0 && !e.shiftKey;
    drag.current = { mode: rotate ? "rotate" : "pan", x: e.clientX, y: e.clientY };
  };
  const onPointerMove = (e: RPointerEvent<SVGSVGElement>) => {
    const d = drag.current; if (!d) return;
    const dx = e.clientX - d.x, dy = e.clientY - d.y; d.x = e.clientX; d.y = e.clientY;
    if (d.mode === "rotate") {
      setAz((a) => a + dx * 0.01);
      setPitch((p) => Math.max(-1.45, Math.min(1.45, p + dy * 0.01)));
    } else {
      const f = fit(); const s = f ? f.s : 1;
      setPan((p) => ({ x: p.x + dx / s, y: p.y + dy / s }));
    }
  };
  const endDrag = () => { drag.current = null; };
  const onWheel = (e: RWheelEvent<SVGSVGElement>) => {
    const v = toView(e.clientX, e.clientY); if (!v) return;
    const f = Math.exp(-e.deltaY * 0.0015);
    const k2 = Math.max(0.2, Math.min(40, k * f));
    const c = { x: (v.vx - pan.x) / k, y: (v.vy - pan.y) / k };
    setPan({ x: v.vx - k2 * c.x, y: v.vy - k2 * c.y });
    setK(k2);
  };
  const zoomBtn = (f: number) => {
    const cx = vb[0] + vb[2] / 2, cy = vb[1] + vb[3] / 2;      // zoom no centro
    const k2 = Math.max(0.2, Math.min(40, k * f));
    const c = { x: (cx - pan.x) / k, y: (cy - pan.y) / k };
    setPan({ x: cx - k2 * c.x, y: cy - k2 * c.y }); setK(k2);
  };
  const resetView = () => { setK(1); setPan({ x: 0, y: 0 }); setAz(AZ0); setPitch(PITCH0); };

  // ---- primitivas de desenho ----
  const nodeR = diag * 0.006, cs = diag * 0.012, fs = diag * 0.022;
  const draw: ReactNode[] = [];
  const line = (key: string, a: { cx: number; cy: number }, b: { cx: number; cy: number }, stroke: string, w: number) =>
    <line key={key} x1={a.cx} y1={a.cy} x2={b.cx} y2={b.cy} stroke={stroke} strokeWidth={w} vectorEffect="non-scaling-stroke" strokeLinecap="round" />;

  if (!scene.is3d && story) {
    const framesHere = geo.frames.filter((f) => f.stories.includes(story));
    const areasHere = geo.areas.filter((a) => a.stories.includes(story));
    const poly = (names: string[]) => coords(names).map((p) => { const c = toC(p.x, p.y); return `${c.cx},${c.cy}`; }).join(" ");
    if (show("grid")) geo.grids.forEach((g, i) => {
      // eixo no plano: X = linha vertical em x=coord; Y = linha horizontal em y=coord
      if (g.dir === "X") { const a = toC(g.coord, 0); draw.push(<line key={`gx${i}`} x1={a.cx} y1={vb[1]} x2={a.cx} y2={vb[1] + vb[3]} stroke="var(--grid)" strokeWidth={0.75} vectorEffect="non-scaling-stroke" strokeDasharray="4 4" />); }
      else { const a = toC(0, g.coord); draw.push(<line key={`gy${i}`} x1={vb[0]} y1={a.cy} x2={vb[0] + vb[2]} y2={a.cy} stroke="var(--grid)" strokeWidth={0.75} vectorEffect="non-scaling-stroke" strokeDasharray="4 4" />); }
    });
    if (show("lajes")) areasHere.filter((a) => a.kind === "FLOOR").forEach((a) => draw.push(<polygon key={a.name} points={poly(a.points)} fill="color-mix(in srgb, var(--e-slab) 16%, transparent)" stroke="var(--e-slab)" strokeWidth={0.75} vectorEffect="non-scaling-stroke" />));
    if (show("aberturas")) areasHere.filter((a) => a.kind === "OPENING").forEach((a) => draw.push(<polygon key={a.name} points={poly(a.points)} fill="color-mix(in srgb, var(--e-open) 10%, transparent)" stroke="var(--e-open)" strokeWidth={1} vectorEffect="non-scaling-stroke" strokeDasharray="3 3" />));
    if (show("paredes")) areasHere.filter((a) => a.kind === "PANEL").forEach((a) => {
      const cc = coords(a.points); if (cc.length <= 1) return;
      if (cc.length === 2) { draw.push(line(a.name, toC(cc[0].x, cc[0].y), toC(cc[1].x, cc[1].y), "var(--e-wall)", 3)); }
      else draw.push(<polygon key={a.name} points={poly(a.points)} fill="color-mix(in srgb, var(--e-wall) 18%, transparent)" stroke="var(--e-wall)" strokeWidth={2.5} vectorEffect="non-scaling-stroke" />);
    });
    if (show("vigas")) framesHere.filter((f) => f.kind === "BEAM").forEach((f) => { const pi = pmap.get(f.i), pj = pmap.get(f.j); if (pi && pj) draw.push(line(f.name, toC(pi.x, pi.y), toC(pj.x, pj.y), "var(--e-beam)", 1.75)); });
    if (show("nos")) {
      const used = new Set<string>(); framesHere.forEach((f) => { used.add(f.i); used.add(f.j); }); areasHere.forEach((a) => a.points.forEach((n) => used.add(n)));
      [...used].forEach((n) => { const p = pmap.get(n); if (p) { const c = toC(p.x, p.y); draw.push(<circle key={`nd${n}`} cx={c.cx} cy={c.cy} r={nodeR} fill="var(--e-node)" />); } });
    }
    if (show("pilares")) framesHere.filter((f) => f.kind === "COLUMN").forEach((f) => {
      const p = pmap.get(f.i); if (!p) return;
      if (f.i !== f.j) { const q = pmap.get(f.j); if (q) { draw.push(line(f.name, toC(p.x, p.y), toC(q.x, q.y), "var(--e-col)", 3.5)); return; } }
      const c = toC(p.x, p.y); draw.push(<rect key={f.name} x={c.cx - cs / 2} y={c.cy - cs / 2} width={cs} height={cs} fill="var(--e-col)" stroke="var(--bg)" strokeWidth={0.6} vectorEffect="non-scaling-stroke" />);
    });
  } else {
    // 3D isometrico orbitavel, de baixo p/ cima
    const ordered = [...geo.stories].filter((s) => !s.is_base).sort((a, b) => a.elevation - b.elevation);
    for (const s of ordered) {
      const z = elev(s.name), h = s.height;
      if (show("lajes")) for (const a of geo.areas) {
        if (a.kind !== "FLOOR" || !a.stories.includes(s.name)) continue;
        const cc = coords(a.points); if (cc.length < 3) continue;
        draw.push(<polygon key={`fl${s.name}${a.name}`} points={cc.map((p) => { const c = toC(p.x, p.y, z); return `${c.cx},${c.cy}`; }).join(" ")} fill="color-mix(in srgb, var(--e-slab) 10%, transparent)" stroke="var(--e-slab)" strokeWidth={0.5} vectorEffect="non-scaling-stroke" />);
      }
      if (show("paredes")) for (const a of geo.areas) {
        if (a.kind !== "PANEL" || !a.stories.includes(s.name)) continue;
        const cc = coords(a.points); if (cc.length < 2) continue;
        const p0 = toC(cc[0].x, cc[0].y, z), p1 = toC(cc[1].x, cc[1].y, z), p0b = toC(cc[0].x, cc[0].y, z - h), p1b = toC(cc[1].x, cc[1].y, z - h);
        draw.push(<polygon key={`wl${s.name}${a.name}`} points={`${p0.cx},${p0.cy} ${p1.cx},${p1.cy} ${p1b.cx},${p1b.cy} ${p0b.cx},${p0b.cy}`} fill="color-mix(in srgb, var(--e-wall) 14%, transparent)" stroke="var(--e-wall)" strokeWidth={1} vectorEffect="non-scaling-stroke" />);
      }
      if (show("vigas")) for (const f of geo.frames) {
        if (f.kind !== "BEAM" || !f.stories.includes(s.name)) continue;
        const pi = pmap.get(f.i), pj = pmap.get(f.j); if (!pi || !pj) continue;
        draw.push(line(`bm${s.name}${f.name}`, toC(pi.x, pi.y, z), toC(pj.x, pj.y, z), "var(--e-beam)", 1.1));
      }
      if (show("pilares")) for (const f of geo.frames) {
        if (f.kind !== "COLUMN" || !f.stories.includes(s.name)) continue;
        const p = pmap.get(f.i); if (!p) continue;
        draw.push(line(`cl${s.name}${f.name}`, toC(p.x, p.y, z), toC(p.x, p.y, z - h), "var(--e-col)", 1.6));
      }
    }
  }

  // medicao (por cima de tudo)
  const dist = (a: Snap, b: Snap) => scene.is3d ? Math.hypot(a.wx - b.wx, a.wy - b.wy, a.wz - b.wz) : Math.hypot(a.wx - b.wx, a.wy - b.wy);
  const meas: ReactNode[] = [];
  mpts.forEach((p, i) => meas.push(<circle key={`m${i}`} cx={p.cx} cy={p.cy} r={nodeR * 1.6} fill="none" stroke="var(--accent)" strokeWidth={1.5} vectorEffect="non-scaling-stroke" />));
  if (mpts.length === 2) {
    const [a, b] = mpts;
    meas.push(<line key="ml" x1={a.cx} y1={a.cy} x2={b.cx} y2={b.cy} stroke="var(--accent)" strokeWidth={1.5} vectorEffect="non-scaling-stroke" strokeDasharray="5 3" />);
    const mx = (a.cx + b.cx) / 2, my = (a.cy + b.cy) / 2;
    meas.push(
      <text key="mt" x={mx} y={my - fs * 0.4} fontSize={fs} fill="var(--accent)" stroke="var(--bg)" strokeWidth={fs * 0.12} paintOrder="stroke" textAnchor="middle" style={{ fontWeight: 600 }}>
        {dist(a, b).toFixed(2)} m
      </text>,
    );
  }

  return (
    <>
      <svg
        ref={svgRef}
        width="100%" height="100%"
        viewBox={`${vb[0]} ${vb[1]} ${vb[2]} ${vb[3]}`}
        preserveAspectRatio="xMidYMid meet"
        style={{ position: "absolute", inset: 0, cursor: measure ? "crosshair" : drag.current ? "grabbing" : "grab", touchAction: "none" }}
        onPointerDown={onPointerDown} onPointerMove={onPointerMove} onPointerUp={endDrag} onPointerLeave={endDrag} onWheel={onWheel}
      >
        <g transform={`translate(${pan.x} ${pan.y}) scale(${k})`}>
          {draw}
          {meas}
        </g>
      </svg>

      {/* barra de ferramentas */}
      <div className="vz-tools">
        <button className={`vz-tool ${measure ? "on" : ""}`} title="Medir distância entre dois nós" onClick={() => { setMeasure((m) => !m); setMpts([]); }}><Ruler size={15} /></button>
        {scene.is3d && <button className="vz-tool" title="Girar (arraste) · pan com Shift+arraste" onClick={resetView}><Move3d size={15} /></button>}
        {!scene.is3d && <button className="vz-tool" title="Arraste para mover (pan)" onClick={resetView}><Hand size={15} /></button>}
        <div className="vz-sep" />
        <button className="vz-tool" title="Aproximar" onClick={() => zoomBtn(1.25)}><Plus size={15} /></button>
        <button className="vz-tool" title="Afastar" onClick={() => zoomBtn(0.8)}><Minus size={15} /></button>
        <button className="vz-tool" title="Enquadrar (reset)" onClick={resetView}><Maximize2 size={15} /></button>
      </div>

      {/* dica / leitura de medicao */}
      <div className="vz-hint mono">
        {measure
          ? mpts.length < 2 ? `Medir: clique ${2 - mpts.length} nó(s)` : `Distância: ${dist(mpts[0], mpts[1]).toFixed(2)} m`
          : scene.is3d ? "Arraste: girar · Shift+arraste: mover · roda: zoom" : "Arraste: mover · roda: zoom"}
      </div>
    </>
  );
}

function Note({ text }: { text: string }) {
  return (
    <>
      <GridBg />
      <div style={{ position: "absolute", inset: 0, display: "grid", placeItems: "center", pointerEvents: "none" }}>
        <div style={{ textAlign: "center", color: "var(--faint)", fontSize: 12.5, maxWidth: 360 }}>{text}</div>
      </div>
    </>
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
