// Ajuda: visao geral do fluxo e dos arquivos TQS consumidos.

import { PageHeader } from "../components/ui";

export function Docs() {
  return (
    <div>
      <PageHeader title="Ajuda" subtitle="Como o Tqs2Etabs converte um edificio do TQS para o ETABS." />
      <div className="max-w-3xl space-y-4 p-6 text-[13.5px] leading-relaxed">
        <section className="card p-5">
          <h2 className="text-[15px] font-semibold">Fluxo (7 etapas)</h2>
          <ol className="mt-2 list-decimal space-y-1 pl-5 text-muted">
            <li><span className="text-[var(--text)]">Importar TQS</span> — aponte a pasta do edificio (subpastas de plantas).</li>
            <li><span className="text-[var(--text)]">Criterios</span> — separador decimal e as regras de modelagem do escritorio.</li>
            <li><span className="text-[var(--text)]">Niveis &amp; materiais</span> — confira plantas, pisos, cotas, pe-direito e diagnosticos.</li>
            <li><span className="text-[var(--text)]">Geracao &amp; avisos</span> — gere o modelo, revise os ajustes de modelagem (antes x depois) e aprove.</li>
            <li><span className="text-[var(--text)]">Visualizacao</span> — camadas, pavimentos e inspecao nas cores do ETABS.</li>
            <li><span className="text-[var(--text)]">Exportar E2K</span> — grave o arquivo do ETABS (libera apos a aprovacao).</li>
            <li><span className="text-[var(--text)]">Importar no ETABS</span> — via COM (em breve) ou pelo arquivo .e2k.</li>
          </ol>
        </section>
        <section className="card p-5">
          <h2 className="text-[15px] font-semibold">Arquivos do TQS</h2>
          <ul className="mt-2 space-y-1 text-muted">
            <li><code>.LDF</code> — fonte geometrica completa (nos em cm, pilares, vigas, lajes, cargas).</li>
            <li><code>.LST</code> — fonte das cotas/pe-direito dos pisos, avisos do TQS e quantidades para validacao cruzada.</li>
          </ul>
          <p className="mt-2 text-muted">O motor de engenharia e o mesmo da CLI/nucleo <code>tqs2etabs</code>, intacto: esta tela apenas o opera.</p>
        </section>
      </div>
    </div>
  );
}
