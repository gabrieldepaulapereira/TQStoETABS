// Abertura/gravacao de arquivos via Tauri (dialog + fs). No navegador (dev sem Tauri) degrada com prompt().

import { isTauri } from "../api/engine";

const T2E_FILTER = [{ name: "Projeto Tqs2Etabs", extensions: ["t2e"] }];

/** Seleciona a pasta de um edificio TQS. */
export async function pickFolder(): Promise<string | null> {
  if (!isTauri) {
    const p = window.prompt("Caminho da pasta do edificio (dev sem Tauri):", "");
    return p || null;
  }
  const { open } = await import("@tauri-apps/plugin-dialog");
  const sel = await open({ directory: true, multiple: false, title: "Selecione a pasta do edificio TQS" });
  return typeof sel === "string" ? sel : null;
}

/** Abre um projeto .t2e e devolve o conteudo + caminho. */
export async function openProjectFile(): Promise<{ text: string; path: string } | null> {
  if (!isTauri) return null;
  const { open } = await import("@tauri-apps/plugin-dialog");
  const { readTextFile } = await import("@tauri-apps/plugin-fs");
  const path = await open({ multiple: false, filters: T2E_FILTER, title: "Abrir projeto" });
  if (typeof path !== "string") return null;
  return { text: await readTextFile(path), path };
}

/** Salva um projeto .t2e. Com saveAs ou sem caminho atual, pede o destino. Devolve o caminho salvo. */
export async function saveProjectFile(text: string, current: string | null, suggestedName: string, saveAs: boolean): Promise<string | null> {
  if (!isTauri) return null;
  const { save } = await import("@tauri-apps/plugin-dialog");
  const { writeTextFile } = await import("@tauri-apps/plugin-fs");
  let path = current;
  if (!path || saveAs) {
    const chosen = await save({ defaultPath: `${suggestedName}.t2e`, filters: T2E_FILTER, title: "Salvar projeto" });
    if (!chosen) return null;
    path = chosen;
  }
  await writeTextFile(path, text);
  return path;
}

/** Escolhe o arquivo .e2k de saida da conversao. */
export async function pickE2kOutput(suggestedName: string): Promise<string | null> {
  if (!isTauri) {
    const p = window.prompt("Caminho do .e2k de saida (dev sem Tauri):", `${suggestedName}.e2k`);
    return p || null;
  }
  const { save } = await import("@tauri-apps/plugin-dialog");
  const chosen = await save({
    defaultPath: `${suggestedName}.e2k`,
    filters: [{ name: "Modelo ETABS", extensions: ["e2k", "$et", "e2k"] }],
    title: "Salvar modelo ETABS (.e2k)",
  });
  return chosen ?? null;
}

/** Escolhe um .e2k de referencia (template do escritorio). Devolve o caminho. */
export async function pickE2kInput(): Promise<string | null> {
  if (!isTauri) {
    const p = window.prompt("Caminho do .e2k de referência (dev sem Tauri):", "");
    return p || null;
  }
  const { open } = await import("@tauri-apps/plugin-dialog");
  const path = await open({
    multiple: false,
    filters: [{ name: "Modelo ETABS", extensions: ["e2k", "$et"] }],
    title: "Selecione o .e2k de referência (template)",
  });
  return typeof path === "string" ? path : null;
}

/** Revela um arquivo/pasta no Explorer. */
export async function revealPath(path: string): Promise<void> {
  if (!isTauri) return;
  try {
    const { revealItemInDir } = await import("@tauri-apps/plugin-opener");
    await revealItemInDir(path);
  } catch {
    /* plugin ausente */
  }
}
