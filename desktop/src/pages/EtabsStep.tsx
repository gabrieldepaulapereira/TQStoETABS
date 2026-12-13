// Importar no ETABS: via COM (automatico, em desenvolvimento) ou abrindo o .e2k gerado manualmente.

import { Blocks, FileDown, FolderOpen } from "lucide-react";
import { revealPath } from "../lib/files";
import { Empty, PageHeader } from "../components/ui";
import { useApp } from "../store";

export function EtabsStep() {
  const { project, convertResult } = useApp();
  const outputPath = convertResult?.output_path ?? project?.lastConvert?.outputPath ?? null;
  if (!project?.scan) return <Empty icon={<Blocks size={22} />} title="Nada para enviar ao ETABS" hint="Gere e exporte o modelo primeiro." />;

  return (
    <div>
      <PageHeader title="Importar no ETABS" subtitle="Leve o modelo para o ETABS automaticamente ou pelo arquivo .e2k." />
      <div className="grid grid-cols-2 gap-4 p-6">
        <div className="card p-5">
          <Blocks size={22} style={{ color: "var(--accent)" }} />
          <div className="mt-2 text-[15px] font-semibold">Automático (via COM)</div>
          <p className="mt-1 text-[12.5px] text-muted">Abre o ETABS e importa o modelo direto, sem arquivo intermediário. Também relê e valida contra o modelo gerado.</p>
          <button className="btn mt-3" disabled>Importar via COM — em breve</button>
        </div>
        <div className="card p-5">
          <FileDown size={22} style={{ color: "var(--accent)" }} />
          <div className="mt-2 text-[15px] font-semibold">Pelo arquivo .e2k</div>
          <p className="mt-1 text-[12.5px] text-muted">No ETABS: File → Import → ETABS .e2k Text File, e aponte o arquivo gerado.</p>
          {outputPath ? (
            <button className="btn mt-3" onClick={() => revealPath(outputPath)}><FolderOpen size={15} /> Abrir pasta do .e2k</button>
          ) : (
            <button className="btn mt-3" disabled>Gere o .e2k primeiro</button>
          )}
        </div>
      </div>
    </div>
  );
}
