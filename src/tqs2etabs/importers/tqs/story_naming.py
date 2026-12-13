"""Nomes de story no padrao do escritorio: "<n>-<ABREV>" em ingles (regra 2026-12-12).

- n = numero do piso no TQS (o piso 0 / Fundacao vira a BASE e nao gera story);
- ABREV vem de uma tabela PT -> EN editavel (padrao abaixo; o usuario sobrescreve por
  `[story_names]` no TOML: regex -> modelo, ou por piso: indice -> nome);
- pavimento-tipo (titulo generico: Tipo, Andar, PAV, so numero) -> TYP; se houver mais de
  uma planta tipo, TYPA, TYPB, ... na ordem de altura.
"""

from __future__ import annotations

import re
import unicodedata

# (regex sobre o titulo normalizado: sem acento, maiusculo) -> modelo; {n} = numero capturado
DEFAULT_TABLE: tuple[tuple[str, str], ...] = (
    (r"^(\d+)\s*O?\s*SS$|^SS\s*-?\s*(\d+)$|^(\d+)\s*O?\s*SUBSOLO$|^SUBSOLO\s*-?\s*0*(\d+)$", "SS{n}"),
    (r"^SUBSOLO$|^SS$", "SS"),
    (r"^T[EE]RREO$|^TERREO$|^GF$|^GROUND", "GF"),
    (r"^MEZ", "MEZ"),
    (r"^(GARAGEM|G)\s*0*(\d+)$", "G{n}"),
    (r"^GARAGEM$", "G"),
    (r"^LAZER", "LEISURE"),
    (r"^TRANSICAO", "TRF"),
    (r"^DIF\w*\.?\s*0*(\d+)$", "DIF{n}"),
    (r"^DIF", "DIF"),
    (r"^MASTER\s*0*(\d+)$", "MASTER{n}"),
    (r"^MASTER", "MASTER"),
    (r"^OUT\w*\s*0*(\d+)$", "OUT{n}"),
    (r"^OUT", "OUT"),
    (r"^TEC", "TEC"),
    (r"^ATICO", "ATTIC"),
    (r"^COBERTURA|^COB\b", "ROOF"),
    (r"^ROOFTOP", "ROOFTOP"),
    (r"^TERRACO", "TERRACE"),
    (r"^BARRILETE", "BARREL"),
    (r"^CASA\s*(DE\s*)?MAQ|^MAQUINAS", "MR"),
    (r"^F\.?\s*RES|^FUNDO\s*RES", "WT-B"),
    (r"^T\.?\s*RES|^TAMPA|^TOPO\s*RES", "WT-T"),
    (r"^FUNDACAO", "FDN"),
    (r"^MALL", "MALL"),
    (r"^SALA", "OFFICE"),
    (r"^RES", "WT"),
    (r"^HELI", "HELIPAD"),
    (r"^PINACULO", "PINNACLE"),
)

TYPICAL_RE = re.compile(r"(TIPO|ANDAR|PAV|TETO|^\d+\s*A\s*\d+|^\d+$)")


def normalize_title(title: str) -> str:
    t = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", t.replace("º", "O").upper()).strip()


def abbreviate(title: str, table: tuple[tuple[str, str], ...] = DEFAULT_TABLE) -> str | None:
    """Abreviatura pela tabela; None se o titulo for generico de pavimento-tipo ou nao casar."""
    t = normalize_title(title)
    for pat, tpl in table:
        m = re.search(pat, t)
        if m:
            num = next((g for g in m.groups() if g and g.isdigit()), "") if m.groups() else ""
            return tpl.replace("{n}", str(int(num)) if num else "")
    return None


def is_typical(title: str) -> bool:
    return bool(TYPICAL_RE.search(normalize_title(title)))


def fallback(title: str) -> str:
    return re.sub(r"[^A-Z0-9]+", "", normalize_title(title))[:10] or "ST"


def story_names(pisos: list[tuple[int, str, str]], table: tuple[tuple[str, str], ...] = DEFAULT_TABLE,
                overrides: dict[int, str] | None = None) -> dict[int, str]:
    """pisos = [(indice, titulo, plan_tag)] em ordem de altura -> {indice: "n-ABREV"}."""
    overrides = overrides or {}
    abbrev: dict[int, str | None] = {}
    typical_plans: list[str] = []
    plan_count: dict[str, int] = {}
    for _, _, tag in pisos:
        plan_count[tag] = plan_count.get(tag, 0) + 1
    for idx, title, tag in pisos:
        a = abbreviate(title, table)
        if a is None and plan_count[tag] >= 2 and (is_typical(title) or plan_count[tag] >= 3):
            if tag not in typical_plans:   # planta repetida: pavimento-tipo
                typical_plans.append(tag)
            a = None                      # resolvido abaixo (TYP / TYPA ...)
        elif a is None and is_typical(title):
            a = "DIF"                     # planta unica com titulo generico (andar diferenciado)
        elif a is None:
            a = fallback(title)
        abbrev[idx] = a
    out: dict[int, str] = {}
    for idx, title, tag in pisos:
        a = abbrev[idx]
        if a is None:
            k = typical_plans.index(tag)
            a = ("TYP" if len(typical_plans) <= 1 else
                 "TYP" + chr(ord("A") + k) if len(typical_plans) <= 26 else f"TYP{k + 1}")
        out[idx] = overrides.get(idx) or f"{idx}-{a}"
    return out
