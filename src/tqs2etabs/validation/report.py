"""Relatorio de fidelidade (Markdown) da validacao no ETABS: releitura + comparacao com a referencia."""

from __future__ import annotations

import math
from typing import Iterable

from ..domain.diagnostics import Diagnostic, Level
from .reference import ReferenceComparison


def _diag_lines(diags: Iterable[Diagnostic]) -> list[str]:
    return [f"- `{d.level.value}` **{d.code}**: {d.message}" for d in diags]


def _pct(a: float, b: float) -> str:
    if not b:
        return "-"
    return f"{100 * (a - b) / b:+.0f}%"


def format_reference_md(c: ReferenceComparison, title: str = "") -> str:
    out: list[str] = []
    add = out.append
    add(f"## Comparacao com a referencia{': ' + title if title else ''}")
    add("")
    add(f"- Gerado: `{c.gen_source}`")
    add(f"- Referencia: `{c.ref_source}`")
    res = "n/d" if math.isnan(c.offset_residual) else f"{c.offset_residual:.3f} m"
    add(f"- Alinhamento em planta: dx={c.offset[0]:.3f} dy={c.offset[1]:.3f} m — {c.offset_method}; residuo mediano {res}")
    add(f"- Pavimentos casados por cota: {c.stories_matched}; so no gerado: {len(c.stories_gen_only)}; "
        f"so na referencia: {len(c.stories_ref_only)}")
    t = c.totals()
    add("")
    add("| Total (pavimentos casados) | Gerado | Referencia | Dif. |")
    add("|---|---:|---:|---:|")
    for k, lab in (("wall_len", "Paredes em planta (m)"), ("beam_len", "Vigas em planta (m)"), ("floor_area", "Lajes (m2)")):
        a, b = t.get(k, (0, 0))
        add(f"| {lab} | {a:,.1f} | {b:,.1f} | {_pct(a, b)} |")
    add("")
    add("### Por pavimento")
    add("")
    add("| Gerado | Referencia | Cota | PD g/r | Paredes g/r (m) | Vigas g/r (m) | Cobertura vigas g->r / r->g | Lajes g/r (m2) | Pilares-frame g/r | Piers g/r |")
    add("|---|---|---:|---|---|---|---|---|---|---|")
    for r in c.story_rows:
        add(f"| {r.gen} | {r.ref} | {r.elevation:.2f} | {r.gen_height:.2f}/{r.ref_height:.2f} | "
            f"{r.wall_len[0]:.1f}/{r.wall_len[1]:.1f} | {r.beam_len[0]:.1f}/{r.beam_len[1]:.1f} | "
            f"{r.beam_cov[0]:.0f}% / {r.beam_cov[1]:.0f}% | {r.floor_area[0]:.0f}/{r.floor_area[1]:.0f} | "
            f"{r.columns[0]}/{r.columns[1]} | {r.piers[0]}/{r.piers[1]} |")
    if c.stories_gen_only or c.stories_ref_only:
        add("")
        add(f"Pavimentos so no gerado: {', '.join(c.stories_gen_only) or '-'}")
        add("")
        add(f"Pavimentos so na referencia: {', '.join(c.stories_ref_only) or '-'}")
    # piers: um pavimento representativo (o mais baixo com mais piers) + piers problematicos em qualquer pavimento
    add("")
    add("### Piers (pavimento representativo)")
    add("")
    if c.pier_rows:
        by_story: dict[str, list] = {}
        for p in c.pier_rows:
            by_story.setdefault(p.story, []).append(p)
        rep = max(by_story, key=lambda s: len(by_story[s]))
        add(f"Pavimento {rep}:")
        add("")
        add("| Pier gerado | Pier(s) na referencia | Comp. g (m) | Comp. r (m) | Coincidente (m) | e g/r (m) |")
        add("|---|---|---:|---:|---:|---|")
        for p in by_story[rep]:
            add(f"| {p.gen_pier} | {p.ref_piers} | {p.gen_len:.2f} | {p.ref_len:.2f} | {p.covered:.2f} | {p.gen_t:.2f}/{p.ref_t:.2f} |")
    add("")
    add("### Secoes de viga divergentes (gerado sobre referencia, cm)")
    add("")
    if c.beam_section_diffs:
        add("| Gerado | Referencia | Ocorrencias |")
        add("|---|---|---:|")
        for (g, r), n in c.beam_section_diffs.most_common(20):
            add(f"| {g} | {r} | {n} |")
    else:
        add("Nenhuma (onde as vigas coincidem em posicao).")
    add("")
    add("### Perfil de modelagem (como cada modelo foi montado)")
    add("")
    add("| Item | Gerado | Referencia |")
    add("|---|---|---|")
    for k in c.profile_ref:
        if k == "contagens":
            continue
        add(f"| {k} | {_fmt(c.profile_gen.get(k))} | {_fmt(c.profile_ref.get(k))} |")
    ca, cb = c.profile_gen.get("contagens", {}), c.profile_ref.get("contagens", {})
    for k in cb:
        add(f"| contagem: {k} | {ca.get(k)} | {cb.get(k)} |")
    add("")
    add("### Diagnosticos")
    add("")
    out.extend(_diag_lines(c.diagnostics))
    return "\n".join(out)


def _fmt(v: object) -> str:
    if isinstance(v, dict):
        return "; ".join(f"{k}: {_fmt(x)}" for k, x in v.items()) or "-"
    if isinstance(v, (list, tuple)):
        return ", ".join(map(str, v)) or "-"
    return "-" if v is None else str(v).replace("|", "/")


def format_readback_md(diags: tuple[Diagnostic, ...], version: str = "") -> str:
    errors = sum(1 for d in diags if d.level == Level.ERROR)
    out = [f"## Releitura no ETABS {version}".rstrip(), "",
           ("**OK** — o ETABS reproduziu o que o tqs2etabs escreveu." if errors == 0 else
            f"**{errors} erro(s)** — o que o ETABS leu difere do que o tqs2etabs quis escrever."), ""]
    out.extend(_diag_lines(diags))
    return "\n".join(out)
