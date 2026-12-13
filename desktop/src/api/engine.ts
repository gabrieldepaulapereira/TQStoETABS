// Cliente do motor local. No app Tauri a porta e o token vem do Rust (comando `engine_info`); no navegador
// (dev sem Tauri) usa VITE_ENGINE_URL (padrao http://127.0.0.1:8765) sem token.

import type { Building, ConvertResult, Criteria, Health, Job, Settings } from "./types";

// opcoes enviadas ao motor no scan/convert: separador decimal + os criterios do projeto (parciais)
export type EngineOptions = { decimal_separator?: string } & Partial<Criteria>;

export const isTauri = typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;

let base = (import.meta.env.VITE_ENGINE_URL as string | undefined) ?? "http://127.0.0.1:8765";
let token = "";
let ready: Promise<void> | null = null;

async function resolve(): Promise<void> {
  if (isTauri) {
    const { invoke } = await import("@tauri-apps/api/core");
    const info = await invoke<{ port: number; token: string }>("engine_info");
    base = `http://127.0.0.1:${info.port}`;
    token = info.token;
  }
}

export function connect(): Promise<void> {
  ready ??= resolve();
  return ready;
}

export class EngineError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

async function call<T>(path: string, init: RequestInit = {}): Promise<T> {
  await connect();
  const r = await fetch(`${base}/api/v1${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", "X-Engine-Token": token, ...(init.headers ?? {}) },
  });
  if (!r.ok) {
    let detail = r.statusText;
    try {
      detail = (await r.json()).detail ?? detail;
    } catch {
      /* corpo nao-JSON */
    }
    throw new EngineError(r.status, String(detail));
  }
  return (await r.json()) as T;
}

const post = <T>(path: string, body: unknown) => call<T>(path, { method: "POST", body: JSON.stringify(body) });

/** Espera o motor responder (leva 1-3 s para subir); no Tauri pede o reinicio se o processo morreu. */
export async function waitHealthy(timeoutMs = 60000): Promise<Health> {
  const t0 = Date.now();
  let tries = 0;
  for (;;) {
    try {
      return await call<Health>("/health");
    } catch (e) {
      if (Date.now() - t0 > timeoutMs) throw e;
      if (isTauri && ++tries % 20 === 0) {
        const { invoke } = await import("@tauri-apps/api/core");
        await invoke("engine_restart");
      }
      await new Promise((r) => setTimeout(r, 300));
    }
  }
}

export const api = {
  health: () => call<Health>("/health"),
  settings: () => call<Settings>("/settings"),
  setSettings: (patch: Partial<Pick<Settings, "workers" | "decimal_separator">>) =>
    call<Settings>("/settings", { method: "PUT", body: JSON.stringify(patch) }),
  config: () => call<Criteria>("/config"),
  scan: (folder: string, options?: EngineOptions) => post<Building>("/scan", { folder, options }),
  analyze: (folder: string, plan: string) => post<unknown>("/analyze", { folder, plan }),
  startConvert: (folder: string, output?: string | null, options?: EngineOptions) => post<Job>("/jobs/convert", { folder, output, options }),
  job: <T>(id: string) => call<Job<T>>(`/jobs/${id}`),
  cancel: (id: string) => call<{ cancelled: boolean }>(`/jobs/${id}`, { method: "DELETE" }),
};

type Listener = (job: Job) => void;
const listeners = new Set<Listener>();
let ws: WebSocket | null = null;

function openSocket(): void {
  if (ws && ws.readyState <= WebSocket.OPEN) return;
  ws = new WebSocket(`${base.replace(/^http/, "ws")}/ws/jobs?token=${encodeURIComponent(token)}`);
  ws.onmessage = (ev) => {
    const msg = JSON.parse(ev.data);
    if (msg.type === "job") listeners.forEach((l) => l(msg.job as Job));
  };
  ws.onclose = () => {
    ws = null;
    if (listeners.size) setTimeout(openSocket, 1000);
  };
}

/** Assina os eventos de jobs (progresso ao vivo pelo WebSocket). Devolve a funcao de cancelamento. */
export async function onJob(l: Listener): Promise<() => void> {
  await connect();
  listeners.add(l);
  openSocket();
  return () => {
    listeners.delete(l);
  };
}

/** Executa um job ate o fim, repassando o progresso; resolve com o resultado ou rejeita em erro/cancelamento. */
export async function runJob<T>(start: () => Promise<Job>, onProgress?: (j: Job) => void): Promise<T> {
  let id = "";
  let settle: ((j: Job) => void) | null = null;
  const done = new Promise<Job>((res) => (settle = res));
  const off = await onJob((j) => {
    if (j.id !== id) return;
    onProgress?.(j);
    if (j.status === "done" || j.status === "error" || j.status === "cancelled") settle?.(j);
  });
  try {
    const job = await start();
    id = job.id;
    onProgress?.(job);
    // rede de seguranca: se um evento do WebSocket se perder, a consulta periodica fecha o job
    const poll = setInterval(async () => {
      try {
        const j = await api.job<T>(id);
        onProgress?.(j);
        if (j.status !== "queued" && j.status !== "running") settle?.(j);
      } catch {
        /* motor reiniciando */
      }
    }, 1500);
    const fin = await done;
    clearInterval(poll);
    if (fin.status === "error") throw new EngineError(500, fin.error ?? "Erro na conversao");
    if (fin.status === "cancelled") throw new EngineError(499, "Conversao cancelada");
    const full = await api.job<T>(id);
    return full.result as T;
  } finally {
    off();
  }
}

export type { ConvertResult };
