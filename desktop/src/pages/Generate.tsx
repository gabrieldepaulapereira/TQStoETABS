// Geracao & avisos: roda a primeira geracao (preview, sem salvar), mostra contagens + diagnosticos e a
// tabela de "ajustes de modelagem" com antes x depois. O usuario revisa e APROVA para seguir ao E2K.

import { Ban, CheckCircle2, Eye, Loader2, PlayCircle, ShieldCheck } from "lucide-react";
import { useState } from "react";
import { AdjustmentModal, isAdjustment } from "../components/AdjustmentFigure";
import { NotExportedPanel } from "../components/NotExported";
import { DiagList, DiagPills, Empty, Metric, PageHeader } from "../components/ui";
import type { Diagnostic, Level } from "../api/types";
import { useApp } from "../store";

const SEVCLS: Record<Level, string> = { ERROR: "pill-err", WARNING: "pill-warn", INFO: "pill-ok" };
const SEVTXT: Record<Level, string> = { ERROR: "Erro", WARNING: "Aviso", INFO: "Info" };

export function Generate() {
  const { project, runConvert, cancelConvert, convertJob, convertResult, convertError, approved, setApproved, setPage } = useApp();
  const scan = project?.scan ?? null;
  const running = !!convertJob && (convertJob.status === "running" || convertJob.status === "queued");
  const [fig, setFig] = useState<Diagnostic | null>(null);

  if (!scan) {
    return (
      <div className="h-full">
        <PageHeader title="Geração & avisos" />
        <Empty icon={<PlayCircle size={22} />} title="Nada para gerar" hint="Importe e varra um edifício TQS primeiro." />
      </div>
    );
  }

  const adjustments = (convertResult?.diagnostics ?? []).filter(isAdjustment);
  const lostCount = (convertResult?.not_exported ?? []).filter((x) => !x.incorporated).length;

  return (
    <div>
      <PageHeader
        title="Geração & avisos"
        subtitle="Gera o modelo (sem salvar), lista avisos e os ajustes de modelagem para você revisar e aprovar."
        actions={
          running ? (
            <button className="btn" onClick={cancelConvert}><Ban size={15} /> Cancelar</button>
          ) : (
            <button className="btn btn-primary" onClick={() => runConvert(null)}>
              <PlayCircle size={15} /> {convertResult ? "Gerar de novo" : "Gerar modelo"}
            </button>
          )
        }
      />

      <div className="space-y-5 p-6">
        {running && (
          <div className="card p-4">
            <div className="mb-2 flex items-center gap-2 text-[13px]">
              <Loader2 size={15} className="animate-spin" style={{ color: "var(--accent)" }} />
              <span className="font-medium">{convertJob?.message || "Gerando…"}</span>
            </div>
            <div className="h-2 overflow-hidden rounded-full" style={{ background: "var(--surface2)" }}>
              <div className="h-full rounded-full transition-[width]" style={{ width: `${Math.max(3, (convertJob?.progress ?? 0) * 100)}%`, background: "var(--accent)" }} />
            </div>
          </div>
        )}

        {convertError && (
          <div className="card p-4 text-[13px]" style={{ borderColor: "var(--err)", background: "color-mix(in srgb, var(--err) 8%, transparent)" }}>
            <div className="font-semibold" style={{ color: "var(--err)" }}>Falha na geração</div>
            <p className="mt-1 whitespace-pre-wrap text-muted">{convertError}</p>
          </div>
        )}

        {!convertResult && !running && !convertError && (
          <Empty icon={<PlayCircle size={22} />} title="Pronto para gerar" hint="Gere o modelo para ver contagens, avisos e os ajustes de modelagem." />
        )}

        {convertResult && !running && (
          <>
            <div className="flex items-center justify-between gap-4">
              <DiagPills counts={convertResult.diag_counts} />
              <span className="text-[12.5px] text-muted">pré-visualização (nada salvo ainda)</span>
            </div>

            <NotExportedPanel items={convertResult.not_exported} />

            <div className="grid grid-cols-4 gap-3">
              <Metric value={convertResult.counts.stories} label="Stories" accent />
              <Metric value={convertResult.counts.points} label="Pontos" />
              <Metric value={convertResult.counts.frames} label="Frames" />
              <Metric value={convertResult.counts.piers} label="Piers" />
              <Metric value={convertResult.counts.walls} label="Walls (shell)" />
              <Metric value={convertResult.counts.slabs} label="Lajes" />
              <Metric value={convertResult.counts.grids} label="Grids" />
              <Metric value={`${convertResult.counts.materials} / ${convertResult.counts.frame_sections + convertResult.counts.shell_sections}`} label="Materiais / seções" />
            </div>

            <section>
              <div className="mb-2 flex items-center justify-between">
                <div className="label">Ajustes de modelagem feitos pelo conversor</div>
                <span className="text-[12px] text-muted">{adjustments.length} ajuste(s)</span>
              </div>
              <div className="card overflow-hidden">
                {adjustments.length === 0 ? (
                  <p className="p-4 text-[13px] text-muted">Nenhum ajuste de modelagem foi necessário neste modelo.</p>
                ) : (
                  <table className="w-full text-[13px]">
                    <thead>
                      <tr className="border-b border-line text-left text-muted">
                        <th className="px-3 py-2 font-medium" style={{ width: 86 }}>Sev.</th>
                        <th className="px-3 py-2 font-medium" style={{ width: 180 }}>Código</th>
                        <th className="px-3 py-2 font-medium">Ajuste</th>
                        <th className="px-3 py-2 font-medium" style={{ width: 170 }}>Local</th>
                        <th className="px-3 py-2 font-medium" style={{ width: 120 }}></th>
                      </tr>
                    </thead>
                    <tbody>
                      {adjustments.map((d, i) => (
                        <tr key={i} className="border-b border-line last:border-0 align-top">
                          <td className="px-3 py-2"><span className={`pill ${SEVCLS[d.level]}`}>{SEVTXT[d.level]}</span></td>
                          <td className="mono px-3 py-2 text-[12px] font-medium">{d.code}</td>
                          <td className="px-3 py-2">
                            {d.message}
                            {d.action && <span className="text-muted"> → {d.action}</span>}
                          </td>
                          <td className="mono px-3 py-2 text-[12px] text-muted">{d.location ?? "—"}</td>
                          <td className="px-3 py-2">
                            <button className="detailbtn" onClick={() => setFig(d)}>↗ Ver detalhes</button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </div>
            </section>

            {convertResult.diag_counts.ERROR + convertResult.diag_counts.WARNING > 0 && (
              <section>
                <div className="label mb-2">Avisos e erros</div>
                <div className="card p-4"><DiagList items={convertResult.diagnostics} hideInfo /></div>
              </section>
            )}

            {/* Barra de aprovação */}
            <div className="card flex items-center justify-between gap-4 p-4" style={approved ? { borderColor: "var(--ok)", background: "color-mix(in srgb, var(--ok) 8%, transparent)" } : undefined}>
              {approved ? (
                <>
                  <div className="flex items-center gap-2.5">
                    <CheckCircle2 size={18} style={{ color: "var(--ok)" }} />
                    <div>
                      <div className="text-[13px] font-semibold" style={{ color: "var(--ok)" }}>Modelagem aprovada</div>
                      <div className="text-[12px] text-muted">Você pode visualizar ou exportar o E2K.</div>
                    </div>
                  </div>
                  <div className="flex gap-2">
                    <button className="btn" onClick={() => setApproved(false)}>Revisar de novo</button>
                    <button className="btn" onClick={() => setPage("visualize")}><Eye size={15} /> Visualizar</button>
                    <button className="btn btn-primary" onClick={() => setPage("export")}>Exportar E2K →</button>
                  </div>
                </>
              ) : (
                <>
                  <div className="flex items-center gap-2.5">
                    <ShieldCheck size={18} style={{ color: "var(--muted)" }} />
                    <div>
                      <div className="text-[13px] font-semibold">Revise os ajustes acima</div>
                      <div className="text-[12px] text-muted">
                        Ao aprovar, o modelo fica liberado para a exportação do E2K.
                        {lostCount > 0 && <> Os {lostCount} elemento(s) listados em vermelho <b>não</b> vão para o ETABS.</>}
                      </div>
                    </div>
                  </div>
                  <button className="btn btn-primary" onClick={() => setApproved(true)}>
                    <CheckCircle2 size={15} /> {convertResult.diag_counts.ERROR > 0 || lostCount > 0 ? "Aprovar mesmo assim" : "Aprovar modelagem"}
                  </button>
                </>
              )}
            </div>
            {convertResult.diag_counts.ERROR > 0 && !approved && (
              <p className="text-[12px]" style={{ color: "var(--err)" }}>
                Há {convertResult.diag_counts.ERROR} erro(s) do conversor (lista acima). O modelo pode ser exportado; confira esses
                elementos no ETABS.
              </p>
            )}
          </>
        )}
      </div>

      <AdjustmentModal diag={fig} onClose={() => setFig(null)} />
    </div>
  );
}
