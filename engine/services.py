"""Servicos finos sobre o nucleo `tqs2etabs`: validam a entrada e serializam o resultado para o front.

Nenhuma regra de engenharia aqui. Toda a verdade vem dos casos de uso ja existentes (`scan_building`,
`analyze`, `convert_building_definition`), consumidos como estao.
"""

from __future__ import annotations

import threading
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable

from tqs2etabs.application.analyze import analyze_plan
from tqs2etabs.application.building import convert_building_definition, not_exported
from tqs2etabs.domain.building import BuildingDefinition, PisoDefinition, PlanDefinition
from tqs2etabs.domain.config import Config, load_config
from tqs2etabs.domain.diagnostics import Diagnostic, Level
from tqs2etabs.domain.elements import ColumnKind, RectSection
from tqs2etabs.importers.tqs.building import scan_building


# --------------------------------------------------------------- configuracao
# knobs da tela de Criterios que o motor ja aceita (nome -> tipo); viram overrides sobre o config/default.toml
_EXPOSED_ETABS: dict[str, type] = {
    "default_material": str, "diaphragm": str, "office_modifiers": bool, "base_restraint": str,
    "include_columns": bool, "include_beams": bool, "include_slabs": bool, "template_path": str,
}


def make_config(decimal_separator: str | None = None, overrides: dict[str, Any] | None = None) -> Config:
    """Config do nucleo = config/default.toml + ajustes da tela (separador decimal e os knobs expostos)."""
    cfg = load_config()
    changes: dict[str, Any] = {}
    if decimal_separator and decimal_separator != cfg.etabs.decimal_separator:
        changes["decimal_separator"] = decimal_separator
    for key, typ in _EXPOSED_ETABS.items():
        if overrides is None or overrides.get(key) is None:
            continue
        changes[key] = bool(overrides[key]) if typ is bool else str(overrides[key])
    if changes:
        cfg = replace(cfg, etabs=replace(cfg.etabs, **changes))
    return cfg


def etabs_config_dict(cfg: Config) -> dict[str, Any]:
    """Valores atuais dos knobs expostos na tela de Criterios (padroes do config/default.toml)."""
    return {k: getattr(cfg.etabs, k) for k in _EXPOSED_ETABS}


# --------------------------------------------------------------- serializadores
def diag_dict(d: Diagnostic) -> dict[str, Any]:
    return {
        "level": d.level.value,
        "code": d.code,
        "message": d.message,
        "source": d.source.value,
        "location": d.location,
        "refs": list(d.refs),
        "action": d.action,
        "text": d.format(),
    }


def diag_counts(diags) -> dict[str, int]:
    return {lv.value: sum(1 for d in diags if d.level == lv) for lv in Level}


def _plan_dict(p: PlanDefinition) -> dict[str, Any]:
    return {
        "tag": p.tag,
        "name": p.name,
        "folder": p.folder,
        "source": str(Path(p.dat_path).relative_to(Path(p.building_root))) if p.building_root else p.dat_path,
        "is_base": p.is_base,
    }


def _piso_dict(p: PisoDefinition) -> dict[str, Any]:
    return {
        "index": p.index,
        "title": p.title,
        "story_name": p.story_name,
        "elevation": p.elevation,
        "height": p.height,
        "plan_tag": p.plan_tag,
        "materials": dict(p.materials),
    }


def building_dict(bd: BuildingDefinition) -> dict[str, Any]:
    return {
        "name": bd.name,
        "folder": bd.folder,
        "base_elevation": bd.base_elevation,
        "base_plan_tag": bd.base_plan_tag,
        "plans": [_plan_dict(p) for p in bd.plans.values()],
        "pisos": [_piso_dict(p) for p in bd.pisos],
        "concrete": [
            {"name": c.name, "fck_mpa": c.fck_mpa, "foundation_only": c.foundation_only}
            for c in bd.concrete_catalog.values()
        ],
        "sources": dict(bd.sources),
        "diagnostics": [diag_dict(d) for d in bd.diagnostics],
        "diag_counts": diag_counts(bd.diagnostics),
    }


def geometry_dict(d) -> dict[str, Any]:
    """Serializa a geometria em planta do modelo E2K para o front desenhar (pura leitura do EtabsDescription).

    Coordenadas em metros, origem ja transladada para o canto inferior esquerdo (origin_shift aplicado no
    nucleo). Objetos sao definidos uma vez pelos pontos e atribuidos a um ou mais pavimentos; por isso cada
    frame/area carrega a lista de `stories` em que aparece, e o front filtra pelo pavimento selecionado.
    """
    return {
        "stories": [
            {"name": s.name, "elevation": s.elevation, "height": s.height, "is_base": s.is_base}
            for s in d.stories
        ],
        "points": [
            {"name": p.name, "x": p.x, "y": p.y, "stories": list(p.stories), "dz": p.dz}
            for p in d.points
        ],
        "frames": [
            {
                "name": f.name,
                "kind": f.kind,  # BEAM | COLUMN
                "i": f.point_i,
                "j": f.point_j,
                "stories": [a.story for a in f.assignments],
                "section": f.assignments[0].section if f.assignments else None,
            }
            for f in d.frames
        ],
        "areas": [
            {
                "name": a.name,
                "kind": a.kind,  # PANEL (parede) | FLOOR (laje) | OPENING (abertura)
                "points": list(a.points),
                "stories": [asg.story for asg in a.assignments],
                "pier": a.assignments[0].pier if a.assignments else None,
            }
            for a in d.areas
        ],
        "grids": [
            {"label": g.label, "dir": g.direction, "coord": g.coordinate}
            for g in d.grids
        ],
    }


# --------------------------------------------------------------- casos de uso
def scan(folder: str, cfg: Config) -> dict[str, Any]:
    bd = scan_building(folder, cfg)
    return building_dict(bd)


def analyze_summary(folder: str, plan: str, cfg: Config) -> dict[str, Any]:
    """Resumo de uma planta lida do EDIFICIO.DAT/BDE do edificio <folder>."""
    pd = PlanDefinition(plan, plan, str(Path(folder) / plan), str(Path(folder) / plan / "EDIFICIO.DAT"), folder)
    r = analyze_plan(pd, cfg)
    m = r.model
    n_rect = sum(1 for c in m.columns.values() if isinstance(c.section, RectSection))
    n_wall = sum(1 for c in m.columns.values() if c.kind_hint == ColumnKind.WALL)
    return {
        "project": {
            "building": m.project.building,
            "plan_name": m.project.plan_name,
            "source_files": [str(f) for f in m.project.source_files],
            "tqs_version": m.project.tqs_version,
        },
        "counts": {
            "nodes": len(m.nodes),
            "columns": len(m.columns),
            "columns_rect": n_rect,
            "columns_poly": len(m.columns) - n_rect,
            "columns_shell": n_wall,
            "columns_frame": len(m.columns) - n_wall,
            "beams": len(m.beams),
            "beam_segments": m.beam_segment_count(),
            "slabs": len(m.slabs),
            "load_cases": len(m.load_cases),
        },
        "cross_checks": [
            {
                "element_id": c.element_id,
                "quantity": c.quantity,
                "ldf": c.ldf_value,
                "lst": c.lst_value,
                "unit": c.unit,
                "relative_error": c.relative_error,
                "ok": c.ok(cfg.tolerances.area_check_relative),
            }
            for c in r.cross_checks
        ],
        "diagnostics": [diag_dict(d) for d in m.diagnostics],
        "diag_counts": diag_counts(m.diagnostics),
    }


def convert(folder: str, output: str | None, cfg: Config,
            progress: Callable[[float, str], None] | None = None,
            cancel: threading.Event | None = None) -> dict[str, Any]:
    """Varre a pasta do edificio e gera o E2K, repassando o progresso ao job.

    `cancel` e checado dentro do wrapper de progresso: o JobManager ja levanta JobCancelled quando o evento
    esta setado, entao basta chamar `report(...)` entre as etapas (o que `convert_building_definition` faz).
    """
    report = progress or (lambda f, t: None)
    report(0.02, f"Varrendo a pasta {Path(folder).name}")
    bd = scan_building(folder, cfg)
    result = convert_building_definition(bd, output, cfg, progress=report)
    d = result.description
    c = d.counts()
    all_diags = _building_diagnostics(result)
    return {
        "output_path": str(result.output_path) if result.output_path else None,
        "has_errors": result.has_errors,
        "building": {"name": bd.name, "plans": len(bd.plans), "pisos": len(bd.pisos)},
        "counts": {
            "stories": len(d.stories),
            "points": c["points"],
            "frames": c["frames"],
            "walls": c["walls"],
            "slabs": c["slabs"],
            "piers": c["piers"],
            "grids": len(d.grids),
            "materials": len(d.materials),
            "frame_sections": len(d.frame_sections),
            "shell_sections": len(d.shell_sections),
        },
        "plans": [
            {
                "tag": tag,
                "stories": list(pr.stories),
                "columns": len(pr.normalization.model.columns),
                "beams": len(pr.normalization.model.beams),
                "slabs": len(pr.normalization.model.slabs),
                "aligned": pr.aligned,
            }
            for tag, pr in result.plans.items()
        ],
        "diagnostics": [diag_dict(dg) for dg in all_diags],
        "diag_counts": diag_counts(all_diags),
        # elementos do TQS sem objeto no E2K (incorporated=False: NAO importado por problema)
        "not_exported": [
            {"plan": x.plan, "stories": list(x.stories), "kind": x.kind, "element": x.element,
             "incorporated": x.incorporated, "reason": x.reason, "code": x.code}
            for x in not_exported(result)
        ],
        "geometry": geometry_dict(d),
    }


def _building_diagnostics(result) -> list[Diagnostic]:
    """Diagnosticos do edificio + os de cada planta (motor: eixo comum, ortogonalizacao, lajes...), com a planta no
    local - sao eles que registram os ajustes de modelagem (AXIS-I-LINE, ORTHO-I-FLAT-BEAM...)."""
    out = list(result.diagnostics)
    seen = {(d.code, d.message) for d in out}
    for tag, pr in result.plans.items():
        for d in pr.normalization.engine.model.diagnostics:
            if (d.code, d.message) in seen:
                continue
            seen.add((d.code, d.message))
            out.append(replace(d, location=f"{tag}" + (f" / {d.location}" if d.location else "")))
    return out


# --------------------------------------------------------------- validacao no ETABS (Fase 4)
def validate_etabs(folder: str, output: str | None, reference: str | None, cfg: Config,
                   progress: Callable[[float, str], None] | None = None,
                   cancel: threading.Event | None = None) -> dict[str, Any]:
    """Gera o .e2k, importa no ETABS (instancia propria, oculta) e compara; opcionalmente com a referencia.

    Roda o caso de uso inteiro na thread STA do COM (`engine/etabs_com.py`); o progresso e repassado ao job.
    """
    from tqs2etabs.application.validate_etabs import format_validation_report, validate_in_etabs

    from . import etabs_com

    report = progress or (lambda f, t: None)
    res = etabs_com.run_in_sta(validate_in_etabs, folder, output, reference, cfg, None, None, report)
    out: dict[str, Any] = {
        "e2k_path": str(res.e2k_path),
        "readback_ok": res.readback_ok,
        "etabs_version": res.snapshot.program_version,
        "counts": res.snapshot.counts(),
        "readback": [diag_dict(d) for d in res.readback],
        "readback_counts": diag_counts(res.readback),
        "report_md": format_validation_report(res),
    }
    if res.reference is not None:
        c = res.reference
        out["reference"] = {
            "source": c.ref_source,
            "offset": list(c.offset),
            "offset_method": c.offset_method,
            "stories_matched": c.stories_matched,
            "stories_gen_only": c.stories_gen_only,
            "stories_ref_only": c.stories_ref_only,
            "totals": {k: list(v) for k, v in c.totals().items()},
            "diagnostics": [diag_dict(d) for d in c.diagnostics],
            "diag_counts": diag_counts(c.diagnostics),
        }
    return out
