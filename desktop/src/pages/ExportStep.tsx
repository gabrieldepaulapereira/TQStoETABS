// Exportar E2K: gera/salva o arquivo .e2k e mostra onde ficou + contagens do ultimo modelo gerado.

import { NotExportedPanel } from "../components/NotExported";
import { FileDown, FolderOpen, ShieldCheck } from "lucide-react";
import { pickE2kOutput, revealPath } from "../lib/files";
import { Empty, Metric, PageHeader } from "../components/ui";
import { useApp } from "../store";

export function ExportStep() {
  const { project, convertResult, runConvert, approved, setPage } = useApp();
  const scan = project?.scan ?? null;
  const last = project?.lastConvert ?? null;
  const counts = convertResult?.counts ?? last?.counts ?? null;
  const outputPath = convertResult?.output_path ?? last?.outputPath ?? null;

  if (!scan) return <Empty icon={<FileDown size={22} />} title="Nada para exportar" hint="Importe e gere o modelo primeiro." />;

  if (!approved) {
    return (
      <div className="h-full">
        <PageHeader title="Exportar E2K" subtitle="A exportação libera após a aprovação dos ajustes de modelagem." />
        <div className="grid h-full place-items-center p-8">
          <div className="max-w-md text-center">
            <div className="mx-auto mb-3 grid h-12 w-12 place-items-center rounded-full" style={{ background: "var(--surface2)", color: "var(--muted)" }}>
              <ShieldCheck size={22} />
            </div>
            <div className="text-[15px] font-semibold">Aprove a modelagem primeiro</div>
            <p className="mt-1 text-[13px] text-muted">Revise os ajustes na etapa “Geração &amp; avisos” e aprove para liberar a exportação.</p>
            <button className="btn btn-primary mx-auto mt-4" onClick={() => setPage("generate")}>Ir para Geração &amp; avisos →</button>
          </div>
        </div>
      </div>
    );
  }

  const exportTo = async () => {
    const out = await pickE2kOutput(scan.name || "modelo");
    if (out) await runConvert(out);
  };

  return (
    <div>
      <PageHeader
        title="Exportar E2K"
        subtitle={`${scan.name} — ${scan.plans.length} plantas, ${scan.pisos.length} pisos`}
        actions={<button className="btn btn-primary" onClick={exportTo}><FileDown size={15} /> Exportar para .e2k</button>}
      />
      <div className="space-y-5 p-6">
        {outputPath ? (
          <div className="card flex items-center justify-between gap-4 p-4">
            <div className="min-w-0">
              <div className="text-[13px] font-medium">Arquivo gerado</div>
              <div className="mono mt-0.5 truncate text-[12px] text-muted" title={outputPath}>{outputPath}</div>
            </div>
            <button className="btn shrink-0" onClick={() => revealPath(outputPath)}><FolderOpen size={15} /> Abrir pasta</button>
          </div>
        ) : (
          <p className="text-[13px] text-muted">Nenhum arquivo salvo ainda. Clique em “Exportar para .e2k”.</p>
        )}

        <NotExportedPanel items={convertResult?.not_exported} compact />

        {counts && (
          <div className="grid grid-cols-4 gap-3">
            <Metric value={counts.stories} label="Stories" accent />
            <Metric value={counts.points} label="Pontos" />
            <Metric value={counts.frames} label="Frames" />
            <Metric value={counts.piers} label="Piers" />
          </div>
        )}
      </div>
    </div>
  );
}
