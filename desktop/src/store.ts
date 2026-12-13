// Estado global: projeto em edicao (.t2e), conexao com o motor, varredura da pasta e job de conversao.

import { create } from "zustand";
import { api, EngineError, runJob, type EngineOptions } from "./api/engine";
import type { Building, ConvertResult, Criteria, Health, Job } from "./api/types";

export type Page = "dashboard" | "import" | "criteria" | "levels" | "generate" | "visualize" | "export" | "etabs" | "settings" | "docs";
// Etapas do fluxo (ordem no rail), subconjunto de Page
export const STEPS = ["import", "criteria", "levels", "generate", "visualize", "export", "etabs"] as const;
export type Step = (typeof STEPS)[number];
export type Theme = "light" | "dark";

export interface Project {
  version: 1;
  name: string;
  folder: string | null; // pasta do edificio TQS
  // criterios do projeto: separador decimal + overrides dos knobs (vazio = usa o padrao do motor)
  options: { decimalSeparator: string; criteria?: Partial<Criteria> };
  scan: Building | null; // resultado da varredura (persistido para reabrir sem reprocessar)
  lastConvert: { outputPath: string | null; at: number; counts: ConvertResult["counts"] } | null;
}

function emptyProject(): Project {
  return { version: 1, name: "Novo projeto", folder: null, options: { decimalSeparator: "," }, scan: null, lastConvert: null };
}

/** Opcoes enviadas ao motor: separador decimal + criterios (overrides) do projeto. */
function engineOptions(p: Project): EngineOptions {
  return { decimal_separator: p.options.decimalSeparator, ...(p.options.criteria ?? {}) };
}

interface State {
  health: Health | null;
  engineError: string | null;
  engineConfig: Criteria | null; // padroes dos criterios vindos do motor (GET /config)
  page: Page;
  theme: Theme;

  project: Project | null;
  filePath: string | null;
  dirty: boolean;

  scanBusy: boolean;
  scanError: string | null;
  convertJob: Job | null;
  convertResult: ConvertResult | null;
  convertError: string | null;
  approved: boolean; // ajustes de modelagem revisados e aprovados pelo usuario

  setHealth: (h: Health | null, err?: string | null) => void;
  setEngineConfig: (c: Criteria | null) => void;
  setCriteria: (patch: Partial<Criteria>) => void;
  setPage: (p: Page) => void;
  setTheme: (t: Theme) => void;

  newProject: () => void;
  loadProject: (data: unknown, path: string | null) => void;
  markSaved: (path: string) => void;
  setName: (name: string) => void;
  setDecimal: (sep: string) => void;
  setApproved: (v: boolean) => void;

  scanFolder: (folder: string) => Promise<void>;
  runConvert: (output?: string | null) => Promise<void>;
  cancelConvert: () => Promise<void>;
}

export const useApp = create<State>((set, get) => ({
  health: null,
  engineError: null,
  engineConfig: null,
  page: "dashboard",
  theme: (localStorage.getItem("theme") as Theme) || "dark",

  project: null,
  filePath: null,
  dirty: false,

  scanBusy: false,
  scanError: null,
  convertJob: null,
  convertResult: null,
  convertError: null,
  approved: false,

  setHealth: (health, err = null) => set({ health, engineError: err }),
  setEngineConfig: (engineConfig) => set({ engineConfig }),
  setCriteria: (patch) => {
    const p = get().project;
    if (!p) return;
    set({ project: { ...p, options: { ...p.options, criteria: { ...(p.options.criteria ?? {}), ...patch } } }, dirty: true });
  },
  setPage: (page) => set({ page }),
  setTheme: (theme) => {
    localStorage.setItem("theme", theme);
    document.documentElement.dataset.theme = theme;
    set({ theme });
  },

  newProject: () => set({ project: emptyProject(), filePath: null, dirty: false, page: "import", convertResult: null, convertError: null, scanError: null, approved: false }),
  loadProject: (data, path) => {
    const p = data as Project;
    set({ project: { ...emptyProject(), ...p }, filePath: path, dirty: false, page: "import", convertResult: null, convertError: null, scanError: null, approved: false });
  },
  markSaved: (filePath) => set({ filePath, dirty: false }),
  setName: (name) => set((s) => (s.project ? { project: { ...s.project, name }, dirty: true } : {})),
  setDecimal: (sep) => {
    const p = get().project;
    if (!p) return;
    set({ project: { ...p, options: { ...p.options, decimalSeparator: sep } }, dirty: true });
    api.setSettings({ decimal_separator: sep }).catch(() => undefined);
  },
  setApproved: (approved) => set({ approved }),

  scanFolder: async (folder) => {
    const p = get().project ?? emptyProject();
    set({ scanBusy: true, scanError: null });
    try {
      const scan = await api.scan(folder, engineOptions({ ...p, folder }));
      const name = p.name === "Novo projeto" && scan.name ? scan.name : p.name;
      set({ project: { ...p, name, folder, scan }, dirty: true, scanBusy: false, page: "levels", approved: false, convertResult: null });
    } catch (e) {
      set({ scanBusy: false, scanError: e instanceof EngineError ? e.message : String(e) });
    }
  },

  runConvert: async (output = null) => {
    const p = get().project;
    if (!p?.folder) return;
    // pre-visualizacao (sem arquivo) pede nova aprovacao; exportar o modelo ja aprovado mantem a aprovacao
    const keep = output !== null && get().approved;
    set({ convertError: null, convertResult: null, approved: keep });
    try {
      const res = await runJob<ConvertResult>(
        () => api.startConvert(p.folder!, output, engineOptions(p)),
        (j) => set({ convertJob: j }),
      );
      const lastConvert = { outputPath: res.output_path, at: Date.now(), counts: res.counts };
      set({ convertResult: res, convertJob: null, project: { ...p, lastConvert }, dirty: true });
    } catch (e) {
      set({ convertJob: null, convertError: e instanceof EngineError && e.status === 499 ? null : String((e as Error).message ?? e) });
    }
  },
  cancelConvert: async () => {
    const j = get().convertJob;
    if (j) await api.cancel(j.id);
  },
}));
