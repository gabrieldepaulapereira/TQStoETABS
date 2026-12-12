// Exportar E2K: roda a conversao como job (progresso ao vivo + cancelar), mostra contagens e diagnosticos.

import { Ban, Eye, FileDown, FolderOpen, Loader2 } from "lucide-react";
import { pickE2kOutput, revealPath } from "../lib/files";
import { DiagList, DiagPills, Empty, Metric, PageHeader } from "../components/ui";
import { useApp } from "../store";

export function Convert() {
  const { project, runConvert, cancelConvert, convertJob, convertResult, convertError } = useApp();
  const scan = project?.scan ?? null;
  const running = !!convertJob && (convertJob.status === "running" || convertJob.status === "queued");

  if (!scan) {
    return (
      <div className="h-full">
        <PageHeader title="Exportar E2K" />
        <Empty icon={<FileDown size={22} />} title="Nada para exportar" hint="Importe e varra um edificio TQS primeiro." />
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
        subtitle={`${scan.name} - ${scan.plans.length} plantas, ${scan.pisos.length} pisos`}
        actions={
          running ? (
            <button className="btn" onClick={cancelConvert}><Ban size={15} /> Cancelar</button>
          ) : (
            <>
              <button className="btn" onClick={() => runConvert(null)} title="Gera e valida sem salvar arquivo"><Eye size={15} /> Pre-visualizar</button>
              <button className="btn btn-primary" onClick={exportTo}><FileDown size={15} /> Exportar para .e2k</button>
            </>
          )
        }
      />
      <div className="space-y-5 p-6">
        {running && (
          <div className="card p-4">
            <div className="mb-2 flex items-center gap-2 text-[13px]">
              <Loader2 size={15} className="animate-spin" style={{ color: "var(--accent)" }} />
              <span className="font-medium">{convertJob?.message || "Convertendo..."}</span>
            </div>
            <div className="h-2 overflow-hidden rounded-full" style={{ background: "var(--surface2)" }}>
              <div className="h-full rounded-full transition-[width]" style={{ width: `${Math.max(3, (convertJob?.progress ?? 0) * 100)}%`, background: "var(--accent)" }} />
            </div>
          </div>
        )}

        {convertError && (
          <div className="card border-[var(--err)] p-4 text-[13px]" style={{ background: "color-mix(in srgb, var(--err) 8%, transparent)" }}>
            <div className="font-semibold" style={{ color: "var(--err)" }}>Falha na conversao</div>
            <p className="mt-1 whitespace-pre-wrap text-muted">{convertError}</p>
          </div>
        )}

        {convertResult && !running && (
          <>
            <div className="flex items-center justify-between gap-4">
              <DiagPills counts={convertResult.diag_counts} />
              {convertResult.output_path ? (
                <button className="btn" onClick={() => revealPath(convertResult.output_path!)} title={convertResult.output_path}>
                  <FolderOpen size={15} /> Abrir pasta
                </button>
              ) : (
                <span className="text-[12.5px] text-muted">pre-visualizacao (nao salvo)</span>
              )}
            </div>

            <div className="grid grid-cols-4 gap-3">
              <Metric value={convertResult.counts.stories} label="Stories" accent />
              <Metric value={convertResult.counts.points} label="Pontos" />
              <Metric value={convertResult.counts.frames} label="Frames" />
              <Metric value={convertResult.counts.piers} label="Piers" />
              <Metric value={convertResult.counts.walls} label="Walls (shell)" />
              <Metric value={convertResult.counts.slabs} label="Lajes" />
              <Metric value={convertResult.counts.grids} label="Grids" />
              <Metric value={`${convertResult.counts.materials} / ${convertResult.counts.frame_sections + convertResult.counts.shell_sections}`} label="Materiais / secoes" />
            </div>

            <section>
              <div className="label mb-2">Validacao pos-exportacao</div>
              <div className="card p-4"><DiagList items={convertResult.diagnostics} hideInfo /></div>
            </section>
          </>
        )}

        {!convertResult && !running && !convertError && (
          <Empty icon={<FileDown size={22} />} title="Pronto para converter" hint="Pre-visualize para validar, ou exporte direto para um arquivo .e2k." />
        )}
      </div>
    </div>
  );
}
