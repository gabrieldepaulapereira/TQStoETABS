// Criterios de importacao: separador decimal + knobs de modelagem que o motor ja aceita (material/E padrao,
// diafragma, modificadores, vinculo da base, o que importar, template .e2k). Os padroes vem do motor
// (GET /config); a tela grava so os overrides no projeto e os envia no scan/convert.

import { FileUp, RotateCcw, SlidersHorizontal, X } from "lucide-react";
import type { ReactNode } from "react";
import { Empty, PageHeader } from "../components/ui";
import type { Criteria as Crit } from "../api/types";
import { pickE2kInput } from "../lib/files";
import { useApp } from "../store";

const FALLBACK: Crit = {
  default_material: "C40", diaphragm: "SRD", office_modifiers: true, base_restraint: "UX UY UZ",
  include_columns: true, include_beams: true, include_slabs: true, template_path: "",
};
const ROTULADO = "UX UY UZ", ENGASTADO = "UX UY UZ RX RY RZ";
const baseName = (p: string) => p.split(/[\\/]/).pop() || p;

const RULES = [
  ["Alinhamento pelo eixo", "Sem DFS e sem offset de viga — tudo alinhado pelo eixo comum (viga/pilar ≤ 0,40 m, parede ≤ 0,25 m; núcleo fixo)."],
  ["Prumada", "Eixo de referência pela seção de menor espessura; o pilar segue a maioria dos pisos."],
  ["Viga-parede", "Viga com altura ≥ 2,00 m é modelada como casca (-CR)."],
  ["Lajes", "Até 8 cantos; acima disso, divisão por reta em X/Y. Bico que cruza o contorno é removido (área < 2%)."],
];

export function Criteria() {
  const { project, engineConfig, setDecimal, setCriteria } = useApp();
  if (!project) return <Empty icon={<SlidersHorizontal size={22} />} title="Sem projeto" hint="Crie ou abra um projeto para definir os critérios." />;

  const sep = project.options.decimalSeparator;
  const base = engineConfig ?? FALLBACK;
  const cr = project.options.criteria ?? {};
  const v = <K extends keyof Crit>(k: K): Crit[K] => (cr[k] ?? base[k]) as Crit[K];
  const overridden = Object.keys(cr).length > 0;
  const tp = String(v("template_path"));

  const pickTemplate = async () => { const f = await pickE2kInput(); if (f) setCriteria({ template_path: f }); };

  return (
    <div>
      <PageHeader
        title="Critérios de importação"
        subtitle="Como o TQS é lido e como o modelo ETABS é montado. Os padrões são os do escritório; ajuste por projeto quando precisar."
        actions={overridden ? <button className="btn" onClick={() => setCriteria(base)}><RotateCcw size={14} /> Restaurar padrões</button> : undefined}
      />
      <div className="space-y-6 p-6">
        {/* separador decimal */}
        <Field label="Separador decimal do E2K" hint="Segue o locale do Windows; o ETABS lê conforme a configuração regional.">
          <div className="seg">
            <button aria-pressed={sep === ","} onClick={() => setDecimal(",")}>Vírgula (pt-BR)</button>
            <button aria-pressed={sep === "."} onClick={() => setDecimal(".")}>Ponto</button>
          </div>
        </Field>

        {/* material padrao */}
        <Field label="Material padrão (vigas e lajes)" hint="fck usado quando o TQS não traz a classe do elemento. Pilares/paredes seguem o RESEST2.TXT/CONCRETO.DAT.">
          <input
            className="field h-[30px] w-[110px] mono uppercase"
            value={String(v("default_material"))}
            onChange={(e) => setCriteria({ default_material: e.target.value.toUpperCase().trim() })}
            placeholder={base.default_material}
          />
        </Field>

        {/* diafragma */}
        <Field label="Diafragma das lajes" hint="Semirrígido (SRD) é o padrão do escritório.">
          <div className="seg">
            <button aria-pressed={v("diaphragm") === "SRD"} onClick={() => setCriteria({ diaphragm: "SRD" })}>Semirrígido (SRD)</button>
            <button aria-pressed={v("diaphragm") === ""} onClick={() => setCriteria({ diaphragm: "" })}>Nenhum</button>
          </div>
        </Field>

        {/* vinculo da base */}
        <Field label="Vínculo da base" hint="Rotulado (UX UY UZ) é o padrão; engastado trava também as rotações.">
          <div className="seg">
            <button aria-pressed={v("base_restraint") === ROTULADO} onClick={() => setCriteria({ base_restraint: ROTULADO })}>Rotulado</button>
            <button aria-pressed={v("base_restraint") === ENGASTADO} onClick={() => setCriteria({ base_restraint: ENGASTADO })}>Engastado</button>
          </div>
        </Field>

        {/* modificadores */}
        <Field label="Modificadores de seção do escritório" hint="Reduções de inércia/rigidez calibradas (vigas, lajes, paredes).">
          <div className="seg">
            <button aria-pressed={v("office_modifiers") === true} onClick={() => setCriteria({ office_modifiers: true })}>Ativos</button>
            <button aria-pressed={v("office_modifiers") === false} onClick={() => setCriteria({ office_modifiers: false })}>Desligados</button>
          </div>
        </Field>

        {/* o que importar */}
        <Field label="Elementos a importar" hint="Desligue para gerar um modelo parcial (ex.: só o esqueleto de pilares e vigas).">
          <div className="flex gap-2">
            {([["include_columns", "Pilares"], ["include_beams", "Vigas"], ["include_slabs", "Lajes"]] as const).map(([k, lb]) => (
              <button key={k} className={`chip ${v(k) ? "chip-on" : ""}`} onClick={() => setCriteria({ [k]: !v(k) } as Partial<Crit>)} style={v(k) ? { borderColor: "var(--accent)", color: "var(--accent)" } : undefined}>
                {v(k) ? "◉" : "○"} {lb}
              </button>
            ))}
          </div>
        </Field>

        {/* template .e2k */}
        <Field label="Template .e2k de referência" hint="Opcional: traz definições, casos e combinações do escritório. Onde o template define, ele prevalece.">
          {tp ? (
            <div className="flex items-center gap-2">
              <span className="mono text-[12.5px]" style={{ color: "var(--text)" }} title={tp}>{baseName(tp)}</span>
              <button className="btn" onClick={pickTemplate}>Trocar</button>
              <button className="btn w-8 justify-center px-0" title="Remover template" onClick={() => setCriteria({ template_path: "" })}><X size={14} /></button>
            </div>
          ) : (
            <button className="btn" onClick={pickTemplate}><FileUp size={14} /> Escolher .e2k…</button>
          )}
        </Field>

        {/* regras informativas (nao configuraveis) */}
        <section>
          <div className="label mb-2">Regras de modelagem do escritório (fixas)</div>
          <div className="card divide-y" style={{ borderColor: "var(--border)" }}>
            {RULES.map(([t, d]) => (
              <div key={t} className="flex gap-4 px-4 py-3" style={{ borderColor: "var(--border)" }}>
                <div className="w-[190px] shrink-0 text-[13px] font-medium">{t}</div>
                <div className="text-[12.5px] text-muted">{d}</div>
              </div>
            ))}
          </div>
          <p className="mt-2 text-[12px]" style={{ color: "var(--faint)" }}>Estas regras seguem o padrão calibrado do escritório e ainda não são configuráveis.</p>
        </section>
      </div>
    </div>
  );
}

function Field({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <section>
      <div className="label mb-2">{label}</div>
      {children}
      {hint && <p className="mt-2 text-[12.5px] text-muted">{hint}</p>}
    </section>
  );
}
