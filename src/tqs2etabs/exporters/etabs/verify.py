"""Validacao pos-exportacao (ARCHITECTURE.md secao 13): rele o .e2k e confere contra o
modelo intermediario normalizado — contagens, coordenadas, conectividade e secoes."""

from __future__ import annotations

from .mapping import _clip_area, _cm, split_ring
from ...domain.geometry import polygon_area_signed

import re

from ...domain.diagnostics import Diagnostic, DiagnosticCollector, Level, Source
from ...domain.model import StructuralModel
from .description import EtabsDescription
from .e2k_reader import E2kModel


def point_eq(desc, key, seg) -> bool:
    """Trecho de comprimento zero (nos coincidentes): nao exportado de proposito (EXP-W-BEAM-ZERO)."""
    try:
        return desc.node_to_point[key(seg.start_node_id)] == desc.node_to_point[key(seg.end_node_id)]
    except KeyError:
        return False


def _line_between(e2k, desc, key, seg) -> bool:
    try:
        ends = {desc.node_to_point[key(seg.start_node_id)], desc.node_to_point[key(seg.end_node_id)]}
    except KeyError:
        return False
    return any(len(ln) > 2 and {ln[1], ln[2]} == ends for ln in e2k.lines.values())


def verify_export(model: StructuralModel, desc: EtabsDescription, e2k: E2kModel,
                  coord_tol: float = 0.0005, plan_key: str = "", name_prefix: str = "",
                  check_counts: bool = True, include_columns: bool = True, include_beams: bool = True,
                  include_slabs: bool = True) -> tuple[Diagnostic, ...]:
    diag = DiagnosticCollector()
    V = Source.VALIDATION

    def key(nid: str) -> str:
        return f"{plan_key}:{nid}" if plan_key else nid

    # pontos: todo no estrutural tem ponto com as mesmas coordenadas (so quando vigas/lajes sao exportadas)
    for n in (model.structural_nodes() if (include_beams or include_slabs) else ()):
        pname = desc.node_to_point.get(key(n.id))
        if pname is None or pname not in e2k.points:
            diag.error("XPT-E-NODE-MISSING", f"No {n.id} sem ponto no E2K", V, refs=(n.id,))
            continue
        x, y = e2k.points[pname]
        dx, dy = desc.origin_shift                  # modelo transladado para a origem no canto inf. esquerdo
        if abs(x - (n.x + dx)) > coord_tol or abs(y - (n.y + dy)) > coord_tol:
            diag.error("XPT-E-COORD", f"No {n.id}: ({n.x + dx}, {n.y + dy}) x E2K ({x}, {y})", V, refs=(n.id,))

    # contagens
    exp = desc.counts()
    if not check_counts:
        exp = {}
    got = {"points": len(e2k.points), "frames": len(e2k.lines), "walls": sum(1 for a in e2k.areas.values() if a[0] == "PANEL"),
           "slabs": sum(1 for n, a in e2k.areas.items() if a[0] == "FLOOR" and n not in e2k.openings),
           "openings": len(e2k.openings), "grids": len(e2k.grids),
           "restraints": len(e2k.restraints), "frame_assignments": len(e2k.line_assigns),
           "area_assignments": len(e2k.area_assigns), "area_loads": len(e2k.area_loads),
           "line_loads": len(e2k.line_loads)}
    for k, v in got.items():
        if exp and exp[k] != v:
            diag.error("XPT-E-COUNT", f"{k}: descricao {exp[k]} x E2K {v}", V)
    # atribuicoes por pavimento
    for fr in (desc.frames if check_counts else ()):
        for asg in fr.assignments:
            if e2k.line_assigns.get((fr.name, asg.story)) != asg.section:
                diag.error("XPT-E-ASSIGN", f"{fr.name}@{asg.story}: secao {e2k.line_assigns.get((fr.name, asg.story))} x {asg.section}", V)
    for a in (desc.areas if check_counts else ()):
        for asg in a.assignments:
            want = "OPENING" if a.kind == "OPENING" else asg.section
            if e2k.area_assigns.get((a.name, asg.story)) != want:
                diag.error("XPT-E-ASSIGN", f"{a.name}@{asg.story}: {e2k.area_assigns.get((a.name, asg.story))} x {want}", V)
    for st in (desc.stories if check_counts else ()):
        if not st.is_base and abs(e2k.stories.get(st.name, -1) - st.height) > 1e-6:
            diag.error("XPT-E-STORY", f"story {st.name}: altura {e2k.stories.get(st.name)} x {st.height}", V)

    # vigas: cada trecho do modelo e uma LINE BEAM entre os pontos certos, com a secao b/h
    # (trechos exportados como parede -CR - viga-parede/outrigger - sao conferidos como paineis)
    shell_beams = {(a.name.split("-v")[0]) for a in desc.areas
                   if a.kind == "PANEL" and a.assignments and a.assignments[0].section.endswith("-CR")}
    for beam in (model.beams.values() if include_beams else ()):
        multi = len(beam.segments) > 1
        for k, seg in enumerate(beam.segments, start=1):
            name = f"{name_prefix}{beam.id}" + (f"-{k}" if multi else "")
            ln = e2k.lines.get(name)
            if ln is None and any(x == name or x.startswith(name + "-") for x in shell_beams):
                continue
            if ln is None and (beam.tqs_attrs or {}).get("inclined") and shell_beams:
                continue                               # diagonal em X/V no mesmo vao de outra: uma parede -CR so
            if ln is None and point_eq(desc, key, seg):
                continue
            if ln is None and _line_between(e2k, desc, key, seg):
                continue                               # viga sobreposta a outra (EXP-W-BEAM-DUPLICATE)
            if ln is None:
                diag.error("XPT-E-BEAM-MISSING", f"{name} nao encontrada no E2K", V, refs=(beam.id,))
                continue
            pi, pj = desc.node_to_point[key(seg.start_node_id)], desc.node_to_point[key(seg.end_node_id)]
            if (ln[1], ln[2]) != (pi, pj):
                diag.error("XPT-E-BEAM-CONN", f"{name}: pontos {ln[1:]} x esperado ({pi}, {pj})", V, refs=(beam.id,))
            sec = e2k.line_sections.get(name, "")
            b, h = _cm(seg.width), _cm(seg.depth)          # mesmo formato do nome (197,5 cm -> "197_5")
            if not (sec.startswith(f"B{b}X{h}") or sec.startswith(f"LB{b}X{h}")):
                diag.error("XPT-E-BEAM-SECTION", f"{name}: secao {sec} x esperado B{b}X{h}", V, refs=(beam.id,))

    # paredes: numero de paineis por pilar = numero de linhas de eixo
    for col in (model.columns.values() if include_columns else ()):
        if not col.axes:
            continue
        cname = f"{name_prefix}{col.id}"
        panels = [a for a in e2k.areas if a == cname or a.startswith(cname + "-")]
        expected_n = sum(1 for a in desc.areas if a.kind == "PANEL" and a.source == col.id and a.name.startswith(cname))
        if len(panels) != expected_n:
            diag.error("XPT-E-WALL-COUNT", f"{col.id}: {len(panels)} paineis x {expected_n} esperados", V, refs=(col.id,))
        for pname in panels:
            kind, pts = e2k.areas[pname]
            xy = [e2k.points.get(q) for q in pts]
            if kind != "PANEL" or len(pts) != 4 or xy[0] != xy[3] or xy[1] != xy[2]:
                diag.error("XPT-E-WALL-CONN", f"{pname}: conectividade de painel invalida {pts}", V, refs=(col.id,))
            pr = e2k.area_piers.get(pname) or ""
            if desc.piers and not (pr == col.name or re.fullmatch(re.escape(col.name) + r"-\d+[A-Z]?", pr)):
                diag.error("XPT-E-WALL-PIER", f"{pname}: pier {e2k.area_piers.get(pname)} x {col.id}", V, refs=(col.id,))

    # lajes: mesmos vertices, mesma ordem
    # lajes: o conjunto de paineis FLOOR de cada laje (contorno do TQS, aneis simples ou subdivisao do
    # escritorio) precisa existir no E2K e somar a area do contorno do modelo (so cortes: area conservada)
    def _a(names):
        xy = [e2k.points[n] for n in names if n in e2k.points]
        return abs(sum(xy[i - 1][0] * xy[i][1] - xy[i][0] * xy[i - 1][1] for i in range(len(xy))) / 2)

    panels_of: dict[str, list[str]] = {}
    for ar in desc.areas:
        if ar.kind == "FLOOR" and ar.name.startswith(name_prefix):
            panels_of.setdefault(ar.source, []).append(ar.name)
    for slab in (model.slabs.values() if include_slabs else ()):
        names = panels_of.get(slab.id, [])
        if not names and slab.holes:
            # laje inteira dentro do furo do TQS (shaft): nao ha laje a exportar
            ring = [model.node(e.start_node_id).point for e in slab.edges]
            A = abs(polygon_area_signed(ring))
            covered = sum(max(_clip_area(ring, list(h)), _clip_area(list(h), ring)) for h in slab.holes)
            if A < 1e-6 or covered >= 0.98 * A:
                diag.info("XPT-I-SLAB-ALL-HOLE", f"{plan_key or 'planta'}: {slab.id}: laje toda dentro do furo (BURACO) do TQS - sem painel "
                          "no ETABS (cargas vao para a laje que existe no lugar)", V, refs=(slab.id,))
                continue
        if not names:
            into = [b for src, t, b in desc.absorbed if src == slab.id and t.startswith(name_prefix)
                    and e2k.areas.get(b) is not None]
            if into:
                diag.info("XPT-I-SLAB-MERGED", f"{plan_key or 'planta'}: {slab.id} (painel triangular) fundida em "
                          f"{', '.join(into)}", V, refs=(slab.id,))
                continue
        if not names or any(e2k.areas.get(n) is None for n in names):
            diag.error("XPT-E-SLAB-MISSING", f"{plan_key or 'planta'}: {slab.id} nao encontrada", V, refs=(slab.id,))
            continue
        if any(e2k.areas[n][0] != "FLOOR" for n in names):
            diag.error("XPT-E-SLAB-CONN", f"{slab.id}: painel que nao e FLOOR", V, refs=(slab.id,))
            continue
        # area pretendida = paineis da descricao (contorno do TQS regularizado/subdividido pelo exportador)
        dpts = {pt.name: (pt.x, pt.y) for pt in desc.points}
        dareas = {x.name: x for x in desc.areas}

        def _da(nm):
            xy = [dpts[q] for q in dareas[nm].points]
            return abs(sum(xy[i - 1][0] * xy[i][1] - xy[i][0] * xy[i - 1][1] for i in range(len(xy))) / 2)
        want = sum(_da(n) for n in names)
        got_a = sum(_a(e2k.areas[n][1]) for n in names)
        if abs(got_a - want) > max(0.01, 1e-3 * want):
            diag.error("XPT-E-SLAB-CONN", f"{slab.id}: paineis somam {got_a:.3f} m2 x contorno {want:.3f} m2", V,
                       refs=(slab.id,))

    # template: patterns/casos/combinacoes previstos precisam estar no arquivo escrito
    if check_counts and desc.template is not None:
        expected = set(desc.template.replaced.get("LOAD PATTERNS", set())) | {p.name for p in desc.load_patterns}
        missing = sorted(expected - set(e2k.load_patterns))
        if missing:
            diag.error("XPT-E-TEMPLATE-PATTERNS", f"load patterns do template ausentes no E2K: "
                       f"{', '.join(missing[:12])}", V)

    # grids e story
    grids = {(g.label, g.direction, round(g.coordinate, 4)) for g in desc.grids}
    got_g = {(l, d, round(c, 4)) for l, d, c in e2k.grids}
    if check_counts and grids != got_g:
        diag.error("XPT-E-GRIDS", f"grids diferem: {sorted(grids ^ got_g)}", V)
    errors = diag.count(Level.ERROR)
    diag.info("XPT-I-SUMMARY", f"Validacao pos-exportacao: {errors} erro(s); "
              + ", ".join(f"{k}={v}" for k, v in got.items()), V)
    return diag.as_tuple()
