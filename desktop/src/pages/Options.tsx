// Opcoes do aplicativo: separador decimal do E2K e numero de nucleos. Persistido pelo motor (settings.json).

import { useEffect, useState } from "react";
import { api } from "../api/engine";
import type { Settings } from "../api/types";
import { PageHeader } from "../components/ui";
import { useApp } from "../store";

export function Options() {
  const [s, setS] = useState<Settings | null>(null);
  const setDecimal = useApp((st) => st.setDecimal);

  useEffect(() => {
    api.settings().then(setS).catch(() => undefined);
  }, []);

  const patch = async (p: Partial<Pick<Settings, "workers" | "decimal_separator">>) => {
    const next = await api.setSettings(p);
    setS(next);
    if (p.decimal_separator) setDecimal(p.decimal_separator);
  };

  return (
    <div>
      <PageHeader title="Opcoes" subtitle="Preferencias do aplicativo. Os criterios de engenharia ficam no projeto e no template do escritorio." />
      <div className="max-w-2xl space-y-5 p-6">
        <section className="card p-5">
          <div className="text-[14px] font-semibold">Separador decimal do E2K</div>
          <p className="mt-0.5 text-[12.5px] text-muted">O ETABS le os numeros conforme o idioma do Windows. No Brasil (pt-BR), use virgula.</p>
          <div className="seg mt-3">
            {([",", "."] as const).map((sep) => (
              <button key={sep} aria-pressed={s?.decimal_separator === sep} onClick={() => patch({ decimal_separator: sep })}>
                {sep === "," ? "Virgula (1.234,56)" : "Ponto (1,234.56)"}
              </button>
            ))}
          </div>
        </section>

        <section className="card p-5">
          <div className="text-[14px] font-semibold">Nucleos de processamento</div>
          <p className="mt-0.5 text-[12.5px] text-muted">Quantos nucleos o motor pode usar. Automatico usa os {s?.cpus ?? "..."} nucleos logicos.</p>
          <div className="mt-3 flex items-center gap-2">
            <button className={`btn ${!s?.workers ? "btn-primary" : ""}`} onClick={() => patch({ workers: null })}>Automatico</button>
            <input
              className="field num w-24"
              type="number"
              min={1}
              max={s?.cpus ?? 64}
              value={s?.workers ?? ""}
              placeholder={String(s?.workers_active ?? "")}
              onChange={(e) => patch({ workers: e.target.value ? Number(e.target.value) : null })}
            />
            <span className="text-[12.5px] text-muted">ativos: {s?.workers_active ?? "..."}</span>
          </div>
        </section>
      </div>
    </div>
  );
}
