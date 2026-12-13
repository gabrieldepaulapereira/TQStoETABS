// Tipos do contrato com o motor (engine/). Espelham os dicts serializados em engine/services.py.

export type Level = "INFO" | "WARNING" | "ERROR";
export type DiagCounts = Record<Level, number>;

export interface Health {
  ok: boolean;
  version: string;
  core_version: string;
  uptime_s: number;
  cpus: number;
  jobs_running: number;
  pid: number;
}

export interface Settings {
  workers: number | null;
  workers_active: number;
  cpus: number;
  decimal_separator: string;
  recent: string[];
}

export interface Diagnostic {
  level: Level;
  code: string;
  message: string;
  source: string;
  location: string | null;
  refs: string[];
  action: string | null;
  text: string;
}

export interface PlanDef {
  tag: string;
  name: string;
  folder: string;
  ldf: string;
  lst: string | null;
  is_base: boolean;
}

export interface PisoDef {
  index: number;
  title: string;
  story_name: string;
  elevation: number;
  height: number;
  plan_tag: string;
  materials: Record<string, string>;
}

export interface Building {
  name: string;
  folder: string;
  base_elevation: number;
  base_plan_tag: string | null;
  plans: PlanDef[];
  pisos: PisoDef[];
  concrete: { name: string; fck_mpa: number; foundation_only: boolean }[];
  sources: Record<string, string>;
  diagnostics: Diagnostic[];
  diag_counts: DiagCounts;
}

// Geometria em planta do modelo E2K (metros; origem no canto inferior esquerdo). Objetos sao definidos
// uma vez pelos pontos e atribuidos a um ou mais pavimentos (campo `stories`).
export interface GeoStory { name: string; elevation: number; height: number; is_base: boolean }
export interface GeoPoint { name: string; x: number; y: number; stories: string[]; dz: number }
export interface GeoFrame { name: string; kind: "BEAM" | "COLUMN"; i: string; j: string; stories: string[]; section: string | null }
export interface GeoArea { name: string; kind: "PANEL" | "FLOOR" | "OPENING"; points: string[]; stories: string[]; pier: string | null }
export interface GeoGrid { label: string; dir: string; coord: number }
export interface Geometry {
  stories: GeoStory[];
  points: GeoPoint[];
  frames: GeoFrame[];
  areas: GeoArea[];
  grids: GeoGrid[];
}

export interface ConvertResult {
  output_path: string | null;
  has_errors: boolean;
  building: { name: string; plans: number; pisos: number };
  counts: {
    stories: number;
    points: number;
    frames: number;
    walls: number;
    slabs: number;
    piers: number;
    grids: number;
    materials: number;
    frame_sections: number;
    shell_sections: number;
  };
  plans: { tag: string; stories: string[]; columns: number; beams: number; slabs: number; aligned: number }[];
  diagnostics: Diagnostic[];
  diag_counts: DiagCounts;
  not_exported?: NotExported[];
  geometry?: Geometry;
}

/** Elemento do TQS sem objeto no E2K (incorporated=false: NAO importado por problema). */
export interface NotExported {
  plan: string;
  stories: string[];
  kind: string;
  element: string;
  incorporated: boolean;
  reason: string;
  code: string;
}

// Criterios de modelagem configuraveis (knobs que o motor ja aceita via config). Espelha engine S._EXPOSED_ETABS.
export interface Criteria {
  default_material: string;   // fck de vigas/lajes quando o TQS nao traz (fallback)
  diaphragm: string;          // "SRD" (semirrigido) | "" (nenhum)
  office_modifiers: boolean;  // modificadores de secao do escritorio
  base_restraint: string;     // "UX UY UZ" (rotulado) | "UX UY UZ RX RY RZ" (engastado)
  include_columns: boolean;
  include_beams: boolean;
  include_slabs: boolean;
  template_path: string;      // .e2k de referencia ("" = nenhum)
}

export type JobStatus = "queued" | "running" | "done" | "error" | "cancelled";

export interface Job<T = unknown> {
  id: string;
  kind: string;
  status: JobStatus;
  progress: number; // 0..1; -1 = indeterminado
  message: string;
  error: string | null;
  created: number;
  started: number | null;
  finished: number | null;
  elapsed_s: number;
  result?: T;
}
