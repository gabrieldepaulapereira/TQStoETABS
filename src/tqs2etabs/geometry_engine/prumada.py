"""Regras por prumada (pilar com o mesmo nome em todos os pisos) - regras do escritorio 2026-12-12.

1. Se algum trecho da prumada e parede (L/B >= 3 ou poligonal), a prumada inteira vira parede;
   excecao: mudanca de forma (ex.: circular) -> mantem frame no trecho e avisa.
2. Pontos de corte das paredes "de fora a fora": um no (viga, laje, parede adjacente) que toca a
   parede em UM pavimento divide essa parede em TODOS os pavimentos (`wall_cut_points`).
"""

from __future__ import annotations

from dataclasses import replace

from ..domain.diagnostics import DiagnosticCollector, Source
from ..domain.elements import CircleSection, ColumnKind, RectSection
from ..domain.geometry import Point
from ..domain.model import StructuralModel
from .column_axes import lamina_axis


def harmonize_prumadas(models: dict[str, StructuralModel]) -> tuple[dict[str, StructuralModel], DiagnosticCollector]:
    diag = DiagnosticCollector()
    wall_names = {c.name for m in models.values() for c in m.columns.values() if c.kind_hint == ColumnKind.WALL}
    out: dict[str, StructuralModel] = {}
    for tag, m in models.items():
        cols = dict(m.columns)
        changed = False
        for cid, c in m.columns.items():
            if c.name not in wall_names or c.kind_hint == ColumnKind.WALL:
                continue
            if isinstance(c.section, CircleSection) or not isinstance(c.section, RectSection):
                diag.warning("PRU-W-SHAPE-CHANGE", f"{tag}: prumada {c.name} e parede em outros pisos, mas aqui a "
                             f"secao muda de forma ({type(c.section).__name__}); mantido como pilar-frame",
                             Source.ENGINE, refs=(c.name,))
                continue
            seg = lamina_axis(c.section.polygon)
            if seg is None:
                continue
            cols[cid] = replace(c, kind_hint=ColumnKind.WALL, axes=(seg,))
            changed = True
            diag.info("PRU-I-WALL", f"{tag}: {c.name} (L/B {c.section.aspect_ratio:.2f}) vira parede porque a prumada "
                      "e parede em outro piso", Source.ENGINE, refs=(c.name,))
        out[tag] = replace(m, columns=cols) if changed else m
    return out, diag


def _on_segment(p: Point, a: Point, b: Point, tol: float) -> bool:
    ux, uy = b.x - a.x, b.y - a.y
    L = (ux * ux + uy * uy) ** 0.5
    if L < tol:
        return False
    wx, wy = p.x - a.x, p.y - a.y
    t = (wx * ux + wy * uy) / L
    return abs(wx * uy - wy * ux) / L <= tol and -tol <= t <= L + tol


def wall_cut_points(models: dict[str, StructuralModel], tol: float) -> list[Point]:
    """Nos estruturais e extremidades de eixo de parede que tocam alguma parede no proprio piso."""
    pts: list[Point] = []
    seen: set[tuple[float, float]] = set()
    for m in models.values():
        axes = [s for c in m.columns.values() if c.kind_hint == ColumnKind.WALL for s in c.axes]
        if not axes:
            continue
        cands = [n.point for n in m.structural_nodes()] + [p for s in axes for p in (s.start, s.end)]
        for p in cands:
            key = (round(p.x / tol), round(p.y / tol))
            if key in seen:
                continue
            if any(_on_segment(p, s.start, s.end, tol) for s in axes):
                seen.add(key)
                pts.append(p)
    return pts
