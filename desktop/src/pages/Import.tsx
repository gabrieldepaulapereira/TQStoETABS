// Importar TQS: selecionar a pasta do edificio e varrer (scan_building no motor).

import { FolderSearch, Loader2 } from "lucide-react";
import { pickFolder } from "../lib/files";
import { Empty, PageHeader } from "../components/ui";
import { useApp } from "../store";

export function Import() {
  const { project, newProject, scanFolder, scanBusy, scanError, setPage } = useApp();
  const folder = project?.folder ?? null;

  const choose = async () => {
    if (!project) newProject();
    const f = await pickFolder();
    if (f) await scanFolder(f);
  };

  return (
    <div>
      <PageHeader
        title="Importar TQS"
        subtitle="Aponte a pasta do edificio (a que contem EDIFICIO.DAT e EDIFICIO.BDE e as subpastas das plantas, cada uma com seu EDIFICIO.DAT)."
        actions={
          <button className="btn btn-primary" onClick={choose} disabled={scanBusy}>
            {scanBusy ? <Loader2 size={15} className="animate-spin" /> : <FolderSearch size={15} />}
            {folder ? "Trocar pasta" : "Selecionar pasta"}
          </button>
        }
      />
      <div className="p-6">
        {folder && (
          <div className="card mb-4 flex items-center justify-between gap-3 px-4 py-3">
            <div className="min-w-0">
              <div className="label">Pasta do edificio</div>
              <div className="truncate text-[13px]" title={folder}>{folder}</div>
            </div>
            {scanBusy && <span className="flex items-center gap-1.5 text-[12.5px] text-muted"><Loader2 size={14} className="animate-spin" /> varrendo...</span>}
          </div>
        )}

        {scanError && (
          <div className="card border-[var(--err)] p-4 text-[13px]" style={{ background: "color-mix(in srgb, var(--err) 8%, transparent)" }}>
            <div className="font-semibold" style={{ color: "var(--err)" }}>Falha na varredura</div>
            <p className="mt-1 whitespace-pre-wrap text-muted">{scanError}</p>
          </div>
        )}

        {!folder && !scanError && (
          <Empty
            icon={<FolderSearch size={22} />}
            title="Nenhuma pasta selecionada"
            hint="Selecione a pasta do edificio TQS para varrer plantas e pisos."
          />
        )}

        {project?.scan && !scanBusy && (
          <div className="card flex items-center justify-between gap-4 p-4">
            <div>
              <div className="text-[15px] font-semibold">{project.scan.name}</div>
              <div className="text-[13px] text-muted">
                {project.scan.plans.length} plantas &middot; {project.scan.pisos.length} pisos &middot; base {project.scan.base_elevation.toFixed(2)} m
              </div>
            </div>
            <button className="btn btn-primary" onClick={() => setPage("levels")}>Ver o modelo &rarr;</button>
          </div>
        )}
      </div>
    </div>
  );
}
