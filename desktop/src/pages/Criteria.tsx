// Criterios de importacao: separador decimal e as regras de modelagem do escritorio (informativas por ora).

import { SlidersHorizontal } from "lucide-react";
import { Empty, PageHeader } from "../components/ui";
import { useApp } from "../store";

const RULES = [
  ["Alinhamento pelo eixo", "Sem DFS e sem offset de viga — tudo alinhado pelo eixo comum (viga/pilar ≤ 0,40 m, parede ≤ 0,25 m; núcleo fixo)."],
  ["Prumada", "Eixo de referência pela seção de menor espessura; o pilar segue a maioria dos pisos."],
  ["Viga-parede", "Viga com altura ≥ 2,00 m é modelada como casca (-CR)."],
  ["Lajes", "Até 8 cantos; acima disso, divisão por reta em X/Y. Bico que cruza o contorno é removido (área < 2%)."],
  ["Diafragma e modificadores", "Diafragma SRD semirrígido e modificadores padrão; o template do escritório prevalece quando define."],
];

export function Criteria() {
  const { project, setDecimal } = useApp();
  if (!project) return <Empty icon={<SlidersHorizontal size={22} />} title="Sem projeto" hint="Crie ou abra um projeto para definir os critérios." />;
  const sep = project.options.decimalSeparator;

  return (
    <div>
      <PageHeader title="Critérios de importação" subtitle="Como o TQS é lido e como o modelo ETABS é montado." />
      <div className="space-y-6 p-6">
        <section>
          <div className="label mb-2">Separador decimal do E2K</div>
          <div className="seg">
            <button aria-pressed={sep === ","} onClick={() => setDecimal(",")}>Vírgula (pt-BR)</button>
            <button aria-pressed={sep === "."} onClick={() => setDecimal(".")}>Ponto</button>
          </div>
          <p className="mt-2 text-[12.5px] text-muted">Segue o locale do Windows; o ETABS lê conforme a configuração regional.</p>
        </section>

        <section>
          <div className="label mb-2">Regras de modelagem do escritório</div>
          <div className="card divide-y" style={{ borderColor: "var(--border)" }}>
            {RULES.map(([t, d]) => (
              <div key={t} className="flex gap-4 px-4 py-3" style={{ borderColor: "var(--border)" }}>
                <div className="w-[190px] shrink-0 text-[13px] font-medium">{t}</div>
                <div className="text-[12.5px] text-muted">{d}</div>
              </div>
            ))}
          </div>
          <p className="mt-2 text-[12px]" style={{ color: "var(--faint)" }}>Estas regras serão configuráveis em versões futuras; hoje seguem o padrão calibrado do escritório.</p>
        </section>
      </div>
    </div>
  );
}
