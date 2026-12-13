// Figura "antes x depois" de um ajuste de modelagem: tracejado = como era, solido (cores ETABS) = como ficou,
// vermelho/hachura = removido. Mesmos desenhos do log de importacao. Usado na tela de Geracao & avisos.

import type { Diagnostic } from "../api/types";

const FIG: Record<string, string> = {
  "EXP-W-SLAB-SPIKE": "slab",
  "AXIS-I-LINE": "axis",
  "ORTHO-I-FLAT-BEAM": "ortho",
  "PRU-I-COLUMN-MOVED": "prumada",
  "EXP-I-BRACE-MERGED": "brace",
  "EXP-W-COLUMN-TO-PIER": "pier",
  "EXP-I-LOAD-DM": "load",
  "EXP-I-LOAD-AVG": "load",
  "AXES-W-APPROX": "approx",
};

const TITLES: Record<string, string> = {
  slab: "Bico de laje removido",
  axis: "Viga alinhada ao eixo do pilar",
  ortho: "Viga retificada (ortogonal)",
  prumada: "Pilar movido para a prumada",
  brace: "Diagonais viraram parede (-CR)",
  pier: "Pilar modelado como pier (shell)",
  load: "Viga DM na borda livre (carga)",
  approx: "Parede aproximada por retângulo",
  generic: "Ajuste de modelagem",
};

export function figKind(code: string): string {
  return FIG[code] || "generic";
}
export function adjTitle(code: string): string {
  return TITLES[figKind(code)];
}
/** Um diagnostico e um "ajuste de modelagem" se o motor registrou uma acao, ou se o codigo e conhecido. */
export function isAdjustment(d: Diagnostic): boolean {
  return !!d.action || (d.code ? d.code in FIG : false);
}

const T = 'font-family="IBM Plex Mono,monospace" font-size="11"';
const DEFS =
  "<defs>" +
  '<pattern id="mg" width="20" height="20" patternUnits="userSpaceOnUse"><path d="M20 0H0V20" fill="none" stroke="var(--line)" stroke-width="1"/></pattern>' +
  '<pattern id="mh" width="7" height="7" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><line x1="0" y1="0" x2="0" y2="7" stroke="var(--e-wall)" stroke-width="1.5" opacity=".55"/></pattern>' +
  '</defs><rect width="380" height="240" fill="url(#mg)"/>';

const SHAPES: Record<string, string> = {
  slab:
    '<path d="M70 86 H300 V186 H70 Z" fill="rgba(154,163,174,.07)" stroke="var(--e-slab)" stroke-width="2"/>' +
    '<path d="M150 86 L186 48 L222 86 Z" fill="url(#mh)" stroke="var(--err)" stroke-width="1.3" stroke-dasharray="4 3"/>' +
    '<text x="186" y="40" fill="var(--err)" text-anchor="middle" ' + T + ">removido (bico)</text>" +
    '<text x="186" y="142" fill="var(--text2)" text-anchor="middle" ' + T + ">laje (depois)</text>",
  axis:
    '<line x1="55" y1="130" x2="325" y2="130" stroke="var(--text3)" stroke-width="2" stroke-dasharray="6 4"/>' +
    '<text x="58" y="123" fill="var(--text3)" ' + T + ">viga (antes)</text>" +
    '<line x1="55" y1="158" x2="325" y2="158" stroke="var(--e-beam)" stroke-width="3.5"/>' +
    '<text x="58" y="180" fill="var(--e-beam)" ' + T + ">viga (depois)</text>" +
    '<rect x="178" y="148" width="20" height="20" fill="rgba(31,210,76,.18)" stroke="var(--e-col)" stroke-width="2"/>' +
    '<text x="188" y="206" fill="var(--e-col)" text-anchor="middle" ' + T + ">pilar P12 (eixo)</text>" +
    '<line x1="300" y1="130" x2="300" y2="158" stroke="var(--accent)" stroke-width="1.2"/>' +
    '<text x="306" y="147" fill="var(--accent)" ' + T + ">0,18 m</text>",
  ortho:
    '<rect x="46" y="140" width="18" height="18" fill="rgba(31,210,76,.18)" stroke="var(--e-col)" stroke-width="1.6"/>' +
    '<rect x="316" y="140" width="18" height="18" fill="rgba(31,210,76,.18)" stroke="var(--e-col)" stroke-width="1.6"/>' +
    '<polyline points="55,149 190,172 325,149" fill="none" stroke="var(--text3)" stroke-width="2" stroke-dasharray="6 4"/>' +
    '<text x="190" y="196" fill="var(--text3)" text-anchor="middle" ' + T + ">eixo quebrado (antes)</text>" +
    '<line x1="55" y1="149" x2="325" y2="149" stroke="var(--e-beam)" stroke-width="3.5"/>' +
    '<text x="190" y="128" fill="var(--e-beam)" text-anchor="middle" ' + T + ">viga retificada (depois)</text>",
  prumada:
    '<rect x="104" y="104" width="28" height="28" fill="none" stroke="var(--text3)" stroke-width="1.8" stroke-dasharray="6 4"/>' +
    '<text x="118" y="150" fill="var(--text3)" text-anchor="middle" ' + T + ">antes</text>" +
    '<rect x="210" y="104" width="28" height="28" fill="rgba(31,210,76,.18)" stroke="var(--e-col)" stroke-width="2"/>' +
    '<text x="224" y="150" fill="var(--e-col)" text-anchor="middle" ' + T + ">P9 (prumada)</text>" +
    '<line x1="132" y1="118" x2="206" y2="118" stroke="var(--accent)" stroke-width="1.2"/>' +
    '<path d="M210 118 l-7 -4 v8 z" fill="var(--accent)"/>' +
    '<text x="171" y="110" fill="var(--accent)" text-anchor="middle" ' + T + ">0,22 m</text>",
  brace:
    '<rect x="40" y="78" width="130" height="104" fill="none" stroke="var(--e-beam)" stroke-width="1.5"/>' +
    '<line x1="40" y1="78" x2="170" y2="182" stroke="var(--text3)" stroke-width="1.8" stroke-dasharray="6 4"/>' +
    '<line x1="170" y1="78" x2="40" y2="182" stroke="var(--text3)" stroke-width="1.8" stroke-dasharray="6 4"/>' +
    '<text x="105" y="202" fill="var(--text3)" text-anchor="middle" ' + T + ">diagonais (antes)</text>" +
    '<text x="190" y="135" fill="var(--text2)" text-anchor="middle" font-size="16">&#8594;</text>' +
    '<rect x="210" y="78" width="130" height="104" fill="url(#mh)" stroke="var(--e-wall)" stroke-width="2"/>' +
    '<text x="275" y="202" fill="var(--e-wall)" text-anchor="middle" ' + T + ">parede -CR (depois)</text>",
  pier:
    '<rect x="92" y="108" width="24" height="24" fill="none" stroke="var(--text3)" stroke-width="1.8" stroke-dasharray="6 4"/>' +
    '<text x="104" y="150" fill="var(--text3)" text-anchor="middle" ' + T + ">pilar-frame (antes)</text>" +
    '<text x="190" y="128" fill="var(--text2)" text-anchor="middle" font-size="16">&#8594;</text>' +
    '<rect x="238" y="96" width="24" height="60" fill="url(#mh)" stroke="var(--e-wall)" stroke-width="2"/>' +
    '<text x="250" y="172" fill="var(--e-wall)" text-anchor="middle" ' + T + ">pier-shell (depois)</text>",
  load:
    '<line x1="60" y1="108" x2="320" y2="108" stroke="var(--text3)" stroke-width="1.8" stroke-dasharray="6 4"/>' +
    '<text x="190" y="98" fill="var(--text3)" text-anchor="middle" ' + T + ">borda livre da laje (antes)</text>" +
    '<path d="M95 118 V136 M91 131 L95 137 L99 131 M145 118 V136 M141 131 L145 137 L149 131 M195 118 V136 M191 131 L195 137 L199 131 M245 118 V136 M241 131 L245 137 L249 131 M295 118 V136 M291 131 L295 137 L299 131" stroke="var(--e-load)" stroke-width="1.4" fill="none"/>' +
    '<rect x="60" y="138" width="260" height="10" fill="rgba(232,134,60,.22)" stroke="var(--e-load)" stroke-width="1.6"/>' +
    '<text x="190" y="170" fill="var(--e-load)" text-anchor="middle" ' + T + ">viga DM 20&#215;20 &#183; carga de fachada (depois)</text>",
  approx:
    '<polygon points="60,90 150,78 160,170 70,182" fill="none" stroke="var(--text3)" stroke-width="1.8" stroke-dasharray="6 4"/>' +
    '<text x="110" y="202" fill="var(--text3)" text-anchor="middle" ' + T + ">contorno real (antes)</text>" +
    '<text x="190" y="135" fill="var(--text2)" text-anchor="middle" font-size="16">&#8594;</text>' +
    '<rect x="238" y="82" width="70" height="98" fill="url(#mh)" stroke="var(--e-wall)" stroke-width="2"/>' +
    '<text x="273" y="202" fill="var(--e-wall)" text-anchor="middle" ' + T + ">ret&#226;ngulo equiv. (depois)</text>",
  generic:
    '<rect x="66" y="86" width="108" height="92" fill="none" stroke="var(--text3)" stroke-width="1.8" stroke-dasharray="6 4"/>' +
    '<text x="120" y="200" fill="var(--text3)" text-anchor="middle" ' + T + ">antes</text>" +
    '<text x="190" y="138" fill="var(--text2)" text-anchor="middle" font-size="16">&#8594;</text>' +
    '<rect x="206" y="86" width="108" height="92" fill="rgba(62,123,250,.1)" stroke="var(--accent)" stroke-width="2"/>' +
    '<text x="260" y="200" fill="var(--accent)" text-anchor="middle" ' + T + ">depois</text>",
};

export function AdjustmentModal({ diag, onClose }: { diag: Diagnostic | null; onClose: () => void }) {
  if (!diag) return null;
  const kind = figKind(diag.code ?? "");
  const html = DEFS + (SHAPES[kind] || SHAPES.generic);
  return (
    <div className="modal" onClick={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="modal-card">
        <div className="modal-hd">
          <div>
            <div className="mt">{adjTitle(diag.code ?? "")}</div>
            <div className="ms mono">{diag.code}{diag.location ? ` · ${diag.location}` : ""}</div>
          </div>
          <button className="xbtn" onClick={onClose} aria-label="Fechar">✕</button>
        </div>
        <svg className="figsvg" viewBox="0 0 380 240" preserveAspectRatio="xMidYMid meet" dangerouslySetInnerHTML={{ __html: html }} />
        <div className="leg">
          <span><i className="dash" />Antes (tracejado)</span>
          <span><i className="solid" />Depois</span>
          <span><i className="del" />Removido</span>
        </div>
      </div>
    </div>
  );
}
