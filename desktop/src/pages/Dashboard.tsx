// Inicio: criar novo projeto, abrir .t2e, varrer uma pasta recente. Mostra o estado do motor.

import { Clock, FilePlus2, FolderOpen, Rocket } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api/engine";
import { openProjectFile } from "../lib/files";
import { PageHeader } from "../components/ui";
import { useApp } from "../store";

export function Dashboard() {
  const { newProject, loadProject, scanFolder, health } = useApp();
  const [recent, setRecent] = useState<string[]>([]);

  useEffect(() => {
    api.settings().then((s) => setRecent(s.recent)).catch(() => undefined);
  }, [health]);

  const doOpen = async () => {
    const f = await openProjectFile();
    if (f) {
      try {
        loadProject(JSON.parse(f.text), f.path);
      } catch (e) {
        alert(`Nao foi possivel abrir: ${(e as Error).message}`);
      }
    }
  };

  return (
    <div>
      <PageHeader title="Tqs2Etabs" subtitle="Conversor de plantas de formas do TQS (EDIFICIO.DAT/BDE) para modelos analiticos do ETABS (E2K)." />
      <div className="p-6">
        <div className="grid grid-cols-3 gap-3">
          <button className="card flex flex-col items-start gap-2 p-5 text-left transition-colors hover:border-[var(--accent)]" onClick={newProject}>
            <FilePlus2 size={22} style={{ color: "var(--accent)" }} />
            <div className="text-[15px] font-semibold">Novo projeto</div>
            <div className="text-[12.5px] text-muted">Comece do zero e aponte a pasta do edificio TQS.</div>
          </button>
          <button className="card flex flex-col items-start gap-2 p-5 text-left transition-colors hover:border-[var(--accent)]" onClick={doOpen}>
            <FolderOpen size={22} style={{ color: "var(--accent)" }} />
            <div className="text-[15px] font-semibold">Abrir projeto</div>
            <div className="text-[12.5px] text-muted">Reabra um arquivo <code>.t2e</code> salvo.</div>
          </button>
          <div className="card flex flex-col items-start gap-2 p-5">
            <Rocket size={22} style={{ color: health ? "var(--ok)" : "var(--err)" }} />
            <div className="text-[15px] font-semibold">Motor {health ? "pronto" : "conectando..."}</div>
            <div className="text-[12.5px] text-muted">{health ? `v${health.version} - nucleo ${health.core_version} - ${health.cpus} nucleos` : "Aguardando o motor de conversao."}</div>
          </div>
        </div>

        <div className="mt-7">
          <div className="label mb-2 flex items-center gap-1.5"><Clock size={13} /> Pastas recentes</div>
          {recent.length === 0 ? (
            <p className="text-[13px] text-muted">Nenhuma pasta varrida ainda.</p>
          ) : (
            <ul className="flex flex-col gap-1">
              {recent.map((p) => (
                <li key={p}>
                  <button className="w-full truncate rounded-md px-3 py-2 text-left text-[13px] transition-colors hover:bg-[var(--surface2)]" title={p} onClick={() => scanFolder(p)}>
                    {p}
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </div>
  );
}
