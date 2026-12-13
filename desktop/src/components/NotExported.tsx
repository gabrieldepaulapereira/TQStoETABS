// Elementos do TQS que nao tem nenhum objeto no E2K. Regra (Gabriel): o modelo importa mesmo com elemento com
// problema, mas o usuario precisa ver claramente qual elemento NAO foi importado e por que.

import { AlertOctagon } from "lucide-react";
import type { NotExported } from "../api/types";

export function NotExportedPanel({ items, compact = false }: { items: NotExported[] | undefined; compact?: boolean }) {
  const list = items ?? [];
  const lost = list.filter((x) => !x.incorporated);
  const merged = list.filter((x) => x.incorporated);
  if (list.length === 0) return null;
  return (
    <section>
      {lost.length > 0 && (
        <div className="card p-4" style={{ borderColor: "var(--err)", background: "color-mix(in srgb, var(--err) 8%, transparent)" }}>
          <div className="flex items-center gap-2 text-[13px] font-semibold" style={{ color: "var(--err)" }}>
            <AlertOctagon size={16} />
            {lost.length} elemento(s) do TQS NÃO foram importados para o ETABS
          </div>
          <p className="mt-1 text-[12px] text-muted">
            O modelo é exportado sem eles. Confira cada um e, se precisar, modele à mão no ETABS.
          </p>
          <table className="mt-3 w-full text-[12.5px]">
            <thead>
              <tr className="border-b border-line text-left text-muted">
                <th className="py-1.5 pr-3 font-medium" style={{ width: 120 }}>Planta</th>
                <th className="py-1.5 pr-3 font-medium" style={{ width: 150 }}>Elemento</th>
                <th className="py-1.5 pr-3 font-medium">Motivo</th>
              </tr>
            </thead>
            <tbody>
              {lost.map((x, i) => (
                <tr key={i} className="border-b border-line last:border-0 align-top">
                  <td className="mono py-1.5 pr-3">
                    {x.plan}
                    <div className="text-[11px] text-muted">{x.stories.join(", ")}</div>
                  </td>
                  <td className="py-1.5 pr-3 font-semibold">{x.kind} {x.element}</td>
                  <td className="py-1.5 pr-3">
                    {x.reason} <span className="mono text-[11px] text-muted">[{x.code}]</span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {!compact && merged.length > 0 && (
        <details className="card mt-3 p-4 text-[12.5px]">
          <summary className="cursor-pointer text-muted">
            {merged.length} elemento(s) incorporados a outro (não é perda: a geometria e a carga seguem no elemento vizinho)
          </summary>
          <ul className="mt-2 space-y-1">
            {merged.map((x, i) => (
              <li key={i}>
                <span className="mono">{x.plan}</span> · <b>{x.kind} {x.element}</b>: {x.reason}
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}
