// Modelo: resultado da varredura - plantas, pisos (de baixo para cima) e diagnosticos.

import { FileDown, Layers } from "lucide-react";
import { DiagList, DiagPills, Empty, Metric, PageHeader } from "../components/ui";
import { useApp } from "../store";

export function Model() {
  const { project, setPage } = useApp();
  const scan = project?.scan ?? null;

  if (!scan) {
    return (
      <div className="h-full">
        <PageHeader title="Modelo" />
        <Empty icon={<Layers size={22} />} title="Nada varrido ainda" hint="Importe a pasta de um edificio TQS para ver plantas e pisos." />
      </div>
    );
  }

  return (
    <div>
      <PageHeader
        title={scan.name}
        subtitle={`${scan.folder}`}
        actions={<button className="btn btn-primary" onClick={() => setPage("convert")}><FileDown size={15} /> Exportar E2K</button>}
      />
      <div className="space-y-5 p-6">
        <div className="grid grid-cols-4 gap-3">
          <Metric value={scan.plans.length} label="Plantas" />
          <Metric value={scan.pisos.length} label="Pisos" accent />
          <Metric value={`${scan.base_elevation.toFixed(2)} m`} label="Cota da base" />
          <Metric value={scan.concrete.length} label="Classes de concreto" />
        </div>

        <section>
          <div className="mb-2 flex items-center justify-between">
            <div className="label">Plantas</div>
          </div>
          <div className="card overflow-hidden">
            <table className="w-full text-[13px]">
              <thead>
                <tr className="border-b border-line text-left text-muted">
                  <th className="px-3 py-2 font-medium">Tag</th>
                  <th className="px-3 py-2 font-medium">Pavimento</th>
                  <th className="px-3 py-2 font-medium">LDF</th>
                  <th className="px-3 py-2 font-medium">LST</th>
                  <th className="px-3 py-2 font-medium">Fundacao</th>
                </tr>
              </thead>
              <tbody>
                {scan.plans.map((p) => (
                  <tr key={p.tag} className="border-b border-line last:border-0">
                    <td className="px-3 py-2 font-semibold">{p.tag}</td>
                    <td className="px-3 py-2">{p.name}</td>
                    <td className="px-3 py-2 text-muted">{p.ldf}</td>
                    <td className="px-3 py-2 text-muted">{p.lst ?? "—"}</td>
                    <td className="px-3 py-2">{p.is_base ? "sim" : "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        <section>
          <div className="label mb-2">Pisos (de baixo para cima)</div>
          <div className="card overflow-hidden">
            <table className="w-full text-[13px]">
              <thead>
                <tr className="border-b border-line text-left text-muted">
                  <th className="px-3 py-2 font-medium">#</th>
                  <th className="px-3 py-2 font-medium">Story</th>
                  <th className="px-3 py-2 font-medium">Cota (m)</th>
                  <th className="px-3 py-2 font-medium">Pe-direito (m)</th>
                  <th className="px-3 py-2 font-medium">Planta</th>
                  <th className="px-3 py-2 font-medium">Pilares / Vigas / Lajes</th>
                </tr>
              </thead>
              <tbody>
                {scan.pisos.map((p) => (
                  <tr key={p.index} className="border-b border-line last:border-0">
                    <td className="num px-3 py-2">{p.index}</td>
                    <td className="px-3 py-2 font-medium">{p.story_name}</td>
                    <td className="num px-3 py-2">{p.elevation.toFixed(2)}</td>
                    <td className="num px-3 py-2">{p.height.toFixed(2)}</td>
                    <td className="px-3 py-2">{p.plan_tag}</td>
                    <td className="px-3 py-2 text-muted">
                      {[p.materials.pilares, p.materials.vigas, p.materials.lajes].map((m) => m ?? "—").join(" / ")}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        <section>
          <div className="mb-2 flex items-center justify-between">
            <div className="label">Diagnosticos da varredura</div>
            <DiagPills counts={scan.diag_counts} />
          </div>
          <div className="card p-4">
            <DiagList items={scan.diagnostics} hideInfo />
          </div>
        </section>
      </div>
    </div>
  );
}
