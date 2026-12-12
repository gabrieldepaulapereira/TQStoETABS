// Shell do aplicativo: sidebar de navegacao pelas etapas do fluxo TQS->ETABS, topbar (projeto, abrir/salvar,
// tema) e barra de status (motor, CPUs, job de conversao). Espelha o shell do Walls Design.

import { BookOpen, Building2, FileDown, FolderOpen, Gauge, Layers, Moon, Save, Settings as SettingsIcon, Sun } from "lucide-react";
import { useEffect, type ComponentType } from "react";
import { api, isTauri, waitHealthy } from "./api/engine";
import { openProjectFile, saveProjectFile } from "./lib/files";
import { Dashboard } from "./pages/Dashboard";
import { Import } from "./pages/Import";
import { Model } from "./pages/Model";
import { Convert } from "./pages/Convert";
import { Options } from "./pages/Options";
import { Docs } from "./pages/Docs";
import { useApp, type Page } from "./store";

const NAV: { id: Page; label: string; icon: ComponentType<{ size?: number }> }[] = [
  { id: "dashboard", label: "Inicio", icon: Gauge },
  { id: "import", label: "Importar TQS", icon: FolderOpen },
  { id: "model", label: "Modelo", icon: Layers },
  { id: "convert", label: "Exportar E2K", icon: FileDown },
  { id: "options", label: "Opcoes", icon: SettingsIcon },
  { id: "docs", label: "Ajuda", icon: BookOpen },
];

const PAGES: Record<Page, React.ReactNode> = {
  dashboard: <Dashboard />,
  import: <Import />,
  model: <Model />,
  convert: <Convert />,
  options: <Options />,
  docs: <Docs />,
};

export default function App() {
  const { page, setPage, theme, setTheme, project, dirty, filePath, health, engineError, convertJob } = useApp();
  const setHealth = useApp((s) => s.setHealth);
  const markSaved = useApp((s) => s.markSaved);
  const setName = useApp((s) => s.setName);
  const loadProject = useApp((s) => s.loadProject);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
  }, [theme]);

  useEffect(() => {
    const title = project?.name ? `${project.name} - Tqs2Etabs` : "Tqs2Etabs";
    document.title = title;
    if (isTauri) void import("@tauri-apps/api/window").then((w) => w.getCurrentWindow().setTitle(title)).catch(() => undefined);
  }, [project?.name]);

  // conexao com o motor + batimento periodico
  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const h = await waitHealthy();
        if (alive) setHealth(h);
      } catch (e) {
        if (alive) setHealth(null, `Motor indisponivel: ${(e as Error).message}`);
      }
    })();
    const t = setInterval(async () => {
      try {
        setHealth(await api.health());
      } catch {
        setHealth(null, "Motor desconectado - reconectando...");
        waitHealthy().then((h) => alive && setHealth(h)).catch(() => undefined);
      }
    }, 5000);
    return () => {
      alive = false;
      clearInterval(t);
    };
  }, [setHealth]);

  const doOpen = async () => {
    const f = await openProjectFile();
    if (!f) return;
    try {
      loadProject(JSON.parse(f.text), f.path);
    } catch (e) {
      alert(`Nao foi possivel abrir o projeto: ${(e as Error).message}`);
    }
  };
  const doSave = async (saveAs = false) => {
    if (!project) return;
    const path = await saveProjectFile(JSON.stringify(project, null, 2), filePath, project.name || "projeto", saveAs);
    if (path) markSaved(path);
  };

  return (
    <div className="grid h-full grid-cols-[216px_1fr] grid-rows-[50px_1fr_26px]">
      <aside className="row-span-3 flex flex-col" style={{ background: "var(--side-bg)", color: "var(--side-text)" }}>
        <div className="flex items-center gap-2.5 px-4 pb-3 pt-4">
          <div className="grid h-10 w-10 shrink-0 place-items-center rounded-lg" style={{ background: "var(--accent)" }}>
            <Building2 size={22} />
          </div>
          <div className="min-w-0">
            <div className="text-[17px] font-bold leading-tight tracking-tight">Tqs2Etabs</div>
            <div className="text-[10.5px] font-medium leading-tight" style={{ color: "var(--side-muted)" }}>TQS -&gt; ETABS</div>
          </div>
        </div>
        <nav className="flex-1 px-2">
          {NAV.map((n) => {
            const Icon = n.icon;
            const active = n.id === page;
            return (
              <button
                key={n.id}
                onClick={() => setPage(n.id)}
                className="mb-0.5 flex h-9 w-full items-center gap-2.5 rounded-md px-2.5 text-left text-[13.5px] font-medium transition-colors"
                style={{ background: active ? "rgba(255,255,255,0.14)" : "transparent", color: active ? "#fff" : "var(--side-muted)" }}
              >
                <Icon size={16} />
                {n.label}
              </button>
            );
          })}
        </nav>
        <div className="px-4 py-3 text-[11px]" style={{ color: "var(--side-muted)" }}>
          v{health?.version ?? "..."} &middot; nucleo {health?.core_version ?? "..."}
        </div>
      </aside>

      <header className="flex items-center gap-2 border-b border-line bg-surface px-3">
        <input
          className="field h-8 max-w-[300px] font-semibold"
          value={project?.name ?? ""}
          placeholder="Sem projeto"
          disabled={!project}
          onChange={(e) => setName(e.target.value)}
        />
        {dirty && <span className="text-xs text-muted" title="Alteracoes nao salvas">&bull; nao salvo</span>}
        <div className="flex-1" />
        <button className="btn" onClick={doOpen} title="Abrir projeto"><FolderOpen size={15} /> Abrir</button>
        <button className="btn" onClick={() => doSave(false)} disabled={!project} title="Salvar projeto"><Save size={15} /> Salvar</button>
        <button className="btn w-9 justify-center px-0" onClick={() => setTheme(theme === "dark" ? "light" : "dark")} title="Tema claro/escuro">
          {theme === "dark" ? <Sun size={15} /> : <Moon size={15} />}
        </button>
      </header>

      <main className="min-h-0 min-w-0 overflow-auto">{PAGES[page]}</main>

      <footer className="flex items-center gap-4 border-t border-line bg-surface px-3 text-[11.5px] text-muted">
        <span className="flex items-center gap-1.5">
          <span className="inline-block h-2 w-2 rounded-full" style={{ background: health ? "var(--ok)" : "var(--err)" }} />
          {health ? "Motor conectado" : (engineError ?? "Conectando ao motor...")}
        </span>
        {health && <span>{health.cpus} nucleos</span>}
        {convertJob && (convertJob.status === "running" || convertJob.status === "queued") && (
          <span style={{ color: "var(--accent)" }}>Convertendo... {convertJob.message}</span>
        )}
        <div className="flex-1" />
        <span>{filePath ?? "projeto sem arquivo"}</span>
      </footer>
    </div>
  );
}
