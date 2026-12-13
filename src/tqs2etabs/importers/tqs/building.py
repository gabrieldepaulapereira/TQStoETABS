"""Varredura da pasta de um edificio TQS -> BuildingDefinition.

Fontes (ver docs/BUILDING_FILES.md). Nenhum LDF/LST do TQS e lido:
- <pasta>/EDIFICIO.DAT                   pilares do edificio (secoes por planta)
- <pasta>/<planta>/EDIFICIO.DAT          vigas, lajes, contornos e cargas de cada planta
- <pasta>/EDIFICIO.BDE                   plantas, pisos, cota e pe-direito (replicacao do tipo)
- <pasta>/TABCAR.DAT                     cargas nomeadas
- <pasta>/ESPACIAL/RESEST2.TXT           fck por piso e tipo de elemento (pilares/vigas/lajes)
- <pasta>/CONCRETO.DAT                   catalogo de classes de concreto com E do projeto
Planta so com pilares NAS = planta de fundacao (base do modelo). Ver importers/tqs/dat_source.py.
"""

from __future__ import annotations

import re
from dataclasses import replace
import unicodedata
from pathlib import Path
from typing import Callable

from .story_naming import DEFAULT_TABLE, story_names
from ...domain.building import BuildingDefinition, ConcreteClass, PisoDefinition, PlanDefinition
from ...domain.config import Config
from ...domain.diagnostics import DiagnosticCollector, Source
from .common import read_tqs_text
from .dat_source import DatSourceError, open_building

def plan_tag(folder_name: str) -> str:
    norm = unicodedata.normalize("NFKD", folder_name).encode("ascii", "ignore").decode("ascii")
    norm = re.sub(r"^\d+\s*-\s*", "", norm)          # "0 - Fundacao" -> "Fundacao"
    tag = re.sub(r"[^A-Za-z0-9]", "", norm).upper()
    return tag[:10] or "PLAN"


def read_concrete_catalog(path: Path) -> dict[str, ConcreteClass]:
    """CONCRETO.DAT: blocos 'Cxx' seguidos de 8 linhas numericas comentadas."""
    lines = [l.split("//")[0].strip() for l in read_tqs_text(path).splitlines()]
    out: dict[str, ConcreteClass] = {}
    i = 0
    while i < len(lines):
        if re.fullmatch(r"C\d+", lines[i]):
            vals = []
            j = i + 1
            while j < len(lines) and len(vals) < 8:
                if lines[j]:
                    try:
                        vals.append(float(lines[j]))
                    except ValueError:
                        break
                j += 1
            if len(vals) >= 6:
                out[lines[i]] = ConcreteClass(lines[i], vals[0], vals[4] or None, vals[5] or None,
                                              foundation_only=len(vals) > 7 and vals[7] == 1)
            i = j
        else:
            i += 1
    return out


def read_resest_materials(path: Path) -> dict[int, dict[str, str]]:
    """RESEST2.TXT: 'Piso k: titulo' seguido de linhas Pilares/Vigas/Lajes com fck na ultima coluna."""
    out: dict[int, dict[str, str]] = {}
    current: int | None = None
    for line in read_tqs_text(path).splitlines():
        m = re.match(r"^Piso\s+(\d+)\s*:", line)
        if m:
            current = int(m.group(1))
            out.setdefault(current, {})
            continue
        cells = line.split("\t")
        if current is not None and cells and cells[0].strip().lower() in ("pilares", "vigas", "lajes"):
            nums = [c.strip() for c in cells[1:] if c.strip()]
            if nums and re.fullmatch(r"\d+(\.\d+)?", nums[-1]):
                out[current][cells[0].strip().lower()] = f"C{int(float(nums[-1]))}"
    return out


ProgressFn = Callable[[float, str], None]


def scan_building(folder: Path | str, config: Config | None = None,
                  progress: ProgressFn | None = None) -> BuildingDefinition:
    """Varre a pasta do edificio. `progress(fracao, texto)` e chamado a cada etapa (UI)."""
    config = config or Config()
    report = progress or (lambda f, t: None)
    root = Path(folder)
    diag = DiagnosticCollector()
    sources: dict[str, str] = {}
    plans: dict[str, PlanDefinition] = {}
    piso_rows: dict[int, tuple[str, float, float, str]] = {}   # index -> (titulo, cota, pd, plan_tag)
    base_candidates: list[tuple[str, int]] = []

    try:
        src = open_building(root)
    except (DatSourceError, OSError, ValueError) as exc:
        diag.error("BLD-E-NO-DAT", f"Edificio sem EDIFICIO.DAT/EDIFICIO.BDE legiveis: {exc}", Source.PARSER)
        return BuildingDefinition(root.name, str(root), {}, (), 0.0, None, {}, diag.as_tuple(), sources)
    sources["building"] = str(root / "EDIFICIO.DAT")
    sources["levels"] = str(root / "EDIFICIO.BDE")
    names = src.plan_names
    for i, pname in enumerate(names):
        report(0.05 + 0.75 * i / max(len(names), 1), f"Lendo planta {pname} (EDIFICIO.DAT)")
        try:
            dp = src.plan(pname)
        except Exception as exc:  # noqa: BLE001 - planta ilegivel nao derruba o edificio, mas fica visivel
            diag.error("BLD-E-PLAN-DAT", f"Planta {pname}: EDIFICIO.DAT nao lido ({type(exc).__name__}: {exc})",
                       Source.PARSER)
            continue
        ldf, lst = dp.ldf, dp.lst
        if not ldf.nodes and not ldf.columns:
            continue
        tag = plan_tag(pname)
        if tag in plans:
            tag = f"{tag}{len(plans)}"
        statuses = {c.status for c in ldf.columns.values()}
        is_base = not ldf.beams and not ldf.slabs and statuses <= {"NAS"} and bool(ldf.columns)
        plans[tag] = PlanDefinition(tag, pname, str(dp.folder), str(dp.dat_path), str(root), is_base)
        sources[f"plan:{tag}"] = str(dp.dat_path)
        if not dp.info.get("contorno_lajes", "").startswith("literal"):
            diag.warning("BLD-W-SLAB-CONTOUR", f"Planta {pname}: contorno das lajes {dp.info.get('contorno_lajes')}",
                         Source.PARSER, refs=(tag,))
        rows = [r for r in lst.stories if r.height_m > 1e-6] if is_base else list(lst.stories)
        if is_base:
            base_candidates.append((tag, len(ldf.columns)))
        for row in rows:
            if row.index in piso_rows and piso_rows[row.index][3] != tag:
                diag.warning("BLD-W-PISO-DUP", f"Piso {row.index} definido em {piso_rows[row.index][3]} e {tag}",
                             Source.PARSER)
            piso_rows[row.index] = (row.title, row.elevation_m, row.height_m, tag)
            if "TERREO" in row.flags:
                diag.info("BLD-I-TERREO", f"Piso {row.index} ({row.title}) marcado como TERREO no TQS "
                          f"(cota {row.elevation_m} m, PD {row.height_m} m)", Source.PARSER, refs=(tag,))

    if not piso_rows:
        diag.error("BLD-E-NO-PISOS", "Nenhum piso no EDIFICIO.BDE", Source.PARSER)

    # materiais por piso
    report(0.82, "Lendo ESPACIAL/RESEST2.TXT (fck por piso)")
    materials: dict[int, dict[str, str]] = {}
    resest = root / "ESPACIAL" / "RESEST2.TXT"
    if resest.exists():
        materials = read_resest_materials(resest)
        sources["materials"] = str(resest)
        diag.info("BLD-I-MATERIALS", f"fck por piso lido de {resest.name}: " +
                  "; ".join(f"piso {k}: " + ", ".join(f"{e}={c}" for e, c in v.items()) for k, v in sorted(materials.items())),
                  Source.PARSER)
    else:
        diag.warning("BLD-W-NO-RESEST", "ESPACIAL/RESEST2.TXT ausente: fck por piso desconhecido; usando "
                     f"{config.etabs.default_material}", Source.PARSER)
    report(0.9, "Lendo CONCRETO.DAT (modulo de elasticidade)")
    catalog: dict[str, ConcreteClass] = {}
    conc = root / "CONCRETO.DAT"
    if conc.exists():
        catalog = read_concrete_catalog(conc)
        sources["concrete"] = str(conc)
        with_e = {k: v.e_secant_mpa for k, v in catalog.items() if v.e_secant_mpa}
        diag.info("BLD-I-CONCRETE", f"CONCRETO.DAT: {len(catalog)} classes; E definido para {sorted(with_e)}", Source.PARSER)

    default = {"pilares": config.etabs.default_material, "vigas": config.etabs.default_material,
               "lajes": config.etabs.default_material}
    pisos = []
    for idx in sorted(piso_rows):
        title, elev, height, tag = piso_rows[idx]
        mats = dict(default)
        mats.update(materials.get(idx, {}))
        pisos.append(PisoDefinition(idx, title, elev, height, tag, mats))

    # piso(s) de fundacao (PD 0) nao geram story: viram a BASE
    while pisos and pisos[0].height <= 1e-6:
        f = pisos.pop(0)
        diag.info("BLD-I-FOUNDATION-BASE", f"Piso {f.index} '{f.title}' (PD 0) nao gera story: e a BASE do ETABS",
                  Source.PARSER)
    # consistencia das cotas
    for a, b in zip(pisos, pisos[1:]):
        if b.index != a.index + 1:
            diag.warning("BLD-W-PISO-GAP", f"Pisos {a.index} e {b.index} nao sao consecutivos", Source.PARSER)
        if abs((b.elevation - a.elevation) - b.height) > 0.01:
            diag.warning("BLD-W-HEIGHT", f"Piso {b.index}: cota {b.elevation} - {a.elevation} != PD {b.height} "
                         "(adotado o PD)", Source.PARSER)
    # quem manda e o pe-direito: base na cota 0, cotas = soma dos PD
    tqs_base = (pisos[0].elevation - pisos[0].height) if pisos else 0.0
    acc = 0.0
    shifted = []
    for k, p in enumerate(pisos):
        acc = round(acc + p.height, 6)
        if abs((p.elevation - tqs_base) - acc) > 0.01:
            shifted.append(f"{p.index}: TQS {p.elevation - tqs_base:.2f} x PD {acc:.2f}")
        pisos[k] = replace(p, elevation=acc, tqs_elevation=p.elevation)
    if shifted:
        diag.warning("BLD-W-ELEV-PD", f"{len(shifted)} pisos com cota do TQS diferente da soma dos PD (adotada a "
                     f"soma dos PD): " + "; ".join(shifted[:8]) + (" ..." if len(shifted) > 8 else ""), Source.PARSER)
    base_elev = 0.0
    # nomes N-ABREV em ingles
    if config.etabs.english_story_names:
        table = tuple(config.etabs.story_name_table.items()) + DEFAULT_TABLE
        overrides = {int(k): v for k, v in config.etabs.story_name_overrides.items()}
        names = story_names([(p.index, p.title, p.plan_tag) for p in pisos], table, overrides)
        pisos = [replace(p, name=names[p.index]) for p in pisos]
        diag.info("BLD-I-STORY-NAMES", "Stories: " + ", ".join(f"{p.title}->{p.name}" for p in pisos),
                  Source.PARSER)
    base_tag = None
    if base_candidates:
        base_tag = max(base_candidates, key=lambda t: t[1])[0]
        diag.info("BLD-I-BASE", f"Planta de fundacao: {base_tag} (cota da base {base_elev:.2f} m)", Source.PARSER)
    name = src.cadastro.nome or root.name
    report(1.0, f"Edificio '{name}': {len(plans)} plantas, {len(pisos)} pisos")
    diag.info("BLD-I-SUMMARY", f"Edificio '{name}': {len(plans)} plantas, {len(pisos)} pisos "
              f"({pisos[0].elevation if pisos else 0:.2f} a {pisos[-1].elevation if pisos else 0:.2f} m)", Source.PARSER)
    return BuildingDefinition(name, str(root), plans, tuple(pisos), base_elev, base_tag, catalog,
                              diag.as_tuple(), sources)
