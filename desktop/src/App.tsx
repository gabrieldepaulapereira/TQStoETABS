// Shell do app: top bar (projeto, abrir/salvar, config, tema), rail horizontal das 7 etapas do fluxo
// TQS->ETABS (clicavel, mostra onde voce esta) e barra de status (motor). Sem sidebar de navegacao.

import { FolderOpen, HelpCircle, Moon, Save, Settings as SettingsIcon, Sun } from "lucide-react";
import { useEffect } from "react";
import { api, isTauri, waitHealthy } from "./api/engine";
import { openProjectFile, saveProjectFile } from "./lib/files";
import { Dashboard } from "./pages/Dashboard";
import { Import } from "./pages/Import";
import { Criteria } from "./pages/Criteria";
import { Model } from "./pages/Model";
import { Generate } from "./pages/Generate";
import { Visualize } from "./pages/Visualize";
import { ExportStep } from "./pages/ExportStep";
import { EtabsStep } from "./pages/EtabsStep";
import { Options } from "./pages/Options";
import { Docs } from "./pages/Docs";
import { STEPS, useApp, type Page, type Step } from "./store";

const STEP_LABELS: Record<Step, string> = {
  import: "Importar TQS",
  criteria: "Critérios",
  levels: "Níveis & materiais",
  generate: "Geração & avisos",
  visualize: "Visualização",
  export: "Exportar E2K",
  etabs: "Importar no ETABS",
};

const PAGES: Record<Page, React.ReactNode> = {
  dashboard: <Dashboard />,
  import: <Import />,
  criteria: <Criteria />,
  levels: <Model />,
  generate: <Generate />,
  visualize: <Visualize />,
  export: <ExportStep />,
  etabs: <EtabsStep />,
  settings: <Options />,
  docs: <Docs />,
};

export default function App() {
  const { page, setPage, theme, setTheme, project, dirty, filePath, health, engineError, convertJob, convertResult } = useApp();
  const setHealth = useApp((s) => s.setHealth);
  const setEngineConfig = useApp((s) => s.setEngineConfig);
  const markSaved = useApp((s) => s.markSaved);
  const setName = useApp((s) => s.setName);
  const loadProject = useApp((s) => s.loadProject);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
  }, [theme]);

  useEffect(() => {
    const title = project?.name ? `${project.name} — Tqs2Etabs` : "Tqs2Etabs";
    document.title = title;
    if (isTauri) void import("@tauri-apps/api/window").then((w) => w.getCurrentWindow().setTitle(title)).catch(() => undefined);
  }, [project?.name]);

  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const h = await waitHealthy();
        if (!alive) return;
        setHealth(h);
        try { setEngineConfig(await api.config()); } catch { /* usa padroes locais */ }
      } catch (e) {
        if (alive) setHealth(null, `Motor indisponível: ${(e as Error).message}`);
      }
    })();
    const t = setInterval(async () => {
      try {
        setHealth(await api.health());
      } catch {
        setHealth(null, "Motor desconectado — reconectando…");
        waitHealthy().then((h) => alive && setHealth(h)).catch(() => undefined);
      }
    }, 5000);
    return () => {
      alive = false;
      clearInterval(t);
    };
  }, [setHealth, setEngineConfig]);

  const doOpen = async () => {
    const f = await openProjectFile();
    if (!f) return;
    try {
      loadProject(JSON.parse(f.text), f.path);
    } catch (e) {
      alert(`Não foi possível abrir o projeto: ${(e as Error).message}`);
    }
  };
  const doSave = async () => {
    if (!project) return;
    const path = await saveProjectFile(JSON.stringify(project, null, 2), filePath, project.name || "projeto", false);
    if (path) markSaved(path);
  };

  // milestones alcancados, para marcar etapas concluidas no rail
  const hasScan = !!project?.scan;
  const hasConvert = !!convertResult || !!project?.lastConvert;
  const hasOutput = !!project?.lastConvert?.outputPath;
  const reached = (s: Step): boolean => {
    switch (s) {
      case "import": return !!project?.folder || hasScan;
      case "criteria": return hasScan;
      case "levels": return hasScan;
      case "generate": return hasConvert;
      case "visualize": return hasConvert;
      case "export": return hasOutput;
      case "etabs": return false;
    }
  };

  const running = !!convertJob && (convertJob.status === "running" || convertJob.status === "queued");

  return (
    <div className="shell">
      {/* top bar */}
      <div className="topbar">
        <div className="wm" onClick={() => setPage("dashboard")} title="Início">
          <span className="wm-mk" />
          <b>TQS → ETABS</b>
        </div>
        <div className="topright">
          <input
            className="field h-[28px] max-w-[260px]"
            value={project?.name ?? ""}
            placeholder="Sem projeto"
            disabled={!project}
            onChange={(e) => setName(e.target.value)}
          />
          {dirty && <span className="text-[11px]" style={{ color: "var(--faint)" }}>• não salvo</span>}
          <span className="chip">kN · m</span>
          <button className="btn" onClick={doOpen} title="Abrir projeto"><FolderOpen size={14} /> Abrir</button>
          <button className="btn" onClick={doSave} disabled={!project} title="Salvar projeto"><Save size={14} /> Salvar</button>
          <button className="btn w-8 justify-center px-0" onClick={() => setPage("settings")} title="Configurações"><SettingsIcon size={14} /></button>
          <button className="btn w-8 justify-center px-0" onClick={() => setPage("docs")} title="Ajuda"><HelpCircle size={14} /></button>
          <button className="btn w-8 justify-center px-0" onClick={() => setTheme(theme === "dark" ? "light" : "dark")} title="Tema claro/escuro">
            {theme === "dark" ? <Sun size={14} /> : <Moon size={14} />}
          </button>
        </div>
      </div>

      {/* rail de etapas */}
      <div className="rail">
        {STEPS.map((s, i) => {
          const cls = page === s ? "now" : reached(s) ? "done" : "";
          return (
            <button key={s} className={`step ${cls}`} onClick={() => setPage(s)} disabled={!project && s !== "import"}>
              <span className="sq">{cls === "done" ? "✓" : i + 1}</span>
              <span className="nm">{STEP_LABELS[s]}</span>
              <span className="ix mono">{String(i + 1).padStart(2, "0")}</span>
            </button>
          );
        })}
      </div>

      {/* area de trabalho */}
      <main className="work">{PAGES[page]}</main>

      {/* barra de status */}
      <div className="statusbar">
        <span className="flex items-center gap-1.5">
          <span className="dot" style={{ background: health ? "var(--teal)" : "var(--err)" }} />
          {health ? "Motor conectado" : (engineError ?? "Conectando ao motor…")}
        </span>
        {health && <span className="mono" style={{ color: "var(--faint)" }}>v{health.version} · {health.cpus} núcleos</span>}
        {running && <span style={{ color: "var(--accent)" }}>Gerando… {convertJob?.message}</span>}
        <span className="sep" />
        <span>Unidades: kN · m</span>
        <div className="flex-1" />
        <span className="mono" style={{ color: "var(--faint)" }}>{filePath ?? "projeto sem arquivo"}</span>
      </div>
    </div>
  );
}
