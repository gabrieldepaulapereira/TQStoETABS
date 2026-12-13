"""Regra: derivar as linhas de eixo dos pilares (ARCHITECTURE.md 10.4).

- Pilar-frame (kind COLUMN): eixo = centroide (sem AxisSegment).
- Parede retangular sem laminas: 1 segmento pela linha media do lado maior.
- Parede com LAMINAS: 1 segmento por lamina; laminas colineares contiguas (ou
  separadas por furo <= wall_opening_merge_max) sao unidas; nos cantos, o segmento
  que termina na face da lamina perpendicular e prolongado ate a linha media dela e
  a lamina atravessada e dividida no encontro (ver join_corners), para que os
  paineis de parede compartilhem uma aresta.
"""

from __future__ import annotations

import math
from dataclasses import replace

from ..domain.config import Config
from ..domain.diagnostics import DiagnosticCollector, Source
from ..domain.elements import AxisSegment, Column, ColumnKind, RectSection
from ..domain.geometry import Point, Polygon, open_polygon
from ..domain.model import StructuralModel
from .common import StepResult, fmt, fmt_pt

_EPS = 1e-6


def lamina_axis(poly: Polygon) -> AxisSegment | None:
    """Linha media do lado maior de um retangulo (qualquer rotacao)."""
    pts = open_polygon(poly, tol=1e-9)
    if len(pts) != 4:
        return None
    e0 = pts[0].distance_to(pts[1])
    e1 = pts[1].distance_to(pts[2])
    if e0 >= e1:   # lados longos: p0-p1 e p2-p3 ; lados curtos: p1-p2 e p3-p0
        a = _mid(pts[3], pts[0])
        b = _mid(pts[1], pts[2])
        return AxisSegment(a, b, round(e1, 6))
    a = _mid(pts[0], pts[1])
    b = _mid(pts[2], pts[3])
    return AxisSegment(a, b, round(e0, 6))


def _seg_dist(q: Point, a: Point, b: Point) -> float:
    ux, uy = b.x - a.x, b.y - a.y
    L2 = ux * ux + uy * uy
    if L2 < 1e-18:
        return q.distance_to(a)
    t = max(0.0, min(1.0, ((q.x - a.x) * ux + (q.y - a.y) * uy) / L2))
    return q.distance_to(Point(a.x + t * ux, a.y + t * uy))


def _touches(side: tuple[Point, Point], other: tuple[Point, ...], tol: float) -> bool:
    """O lado (a, b) do retangulo encosta numa aresta de outra lamina (trecho central do lado sobre ela)."""
    a, b = side
    probes = [Point(a.x + (b.x - a.x) * f, a.y + (b.y - a.y) * f) for f in (0.25, 0.5, 0.75)]
    n = len(other)
    return all(any(_seg_dist(q, other[i], other[(i + 1) % n]) <= tol for i in range(n)) for q in probes)


def return_axis(rect: Polygon, others: list[Polygon], tol: float, stubby_max: float = 2.0) -> AxisSegment | None:
    """Eixo de lamina "atarracada" (lado maior / menor < stubby_max) que encosta em outra lamina por um lado
    so (ou por dois lados opostos): e um retorno/aba, o eixo sai PERPENDICULAR a face de contato (como o
    escritorio desenha os retornos de pilar-parede). None = usar a regra do lado maior."""
    pts = open_polygon(rect, tol=1e-9)
    if len(pts) != 4:
        return None
    e0, e1 = pts[0].distance_to(pts[1]), pts[1].distance_to(pts[2])
    if min(e0, e1) <= 0 or max(e0, e1) / min(e0, e1) >= stubby_max:
        return None
    others_pts = [tuple(open_polygon(o, tol=1e-9)) for o in others]
    contact = [k for k in range(4)
               if any(_touches((pts[k], pts[(k + 1) % 4]), o, tol) for o in others_pts)]
    if len(contact) == 1 or (len(contact) == 2 and (contact[1] - contact[0]) == 2):
        k = contact[0]
        # lado k = face de contato, lado k+2 = face livre: o eixo liga os meios dos dois (perpendicular ao contato)
        a = _mid(pts[k], pts[(k + 1) % 4])
        b = _mid(pts[(k + 2) % 4], pts[(k + 3) % 4])
        thick = pts[k].distance_to(pts[(k + 1) % 4])
        return AxisSegment(a, b, round(thick, 6))
    return None


def _mid(p: Point, q: Point) -> Point:
    return Point((p.x + q.x) / 2, (p.y + q.y) / 2)


def _unit(seg: AxisSegment) -> tuple[float, float]:
    dx, dy = seg.end.x - seg.start.x, seg.end.y - seg.start.y
    n = math.hypot(dx, dy)
    return (dx / n, dy / n) if n > 0 else (1.0, 0.0)


def _collinear(a: AxisSegment, b: AxisSegment, tol: float) -> bool:
    ux, uy = _unit(a)
    vx, vy = _unit(b)
    if abs(ux * vy - uy * vx) > 1e-6:
        return False
    # distancia perpendicular de b.start a linha de a
    wx, wy = b.start.x - a.start.x, b.start.y - a.start.y
    return abs(wx * uy - wy * ux) <= tol


def merge_collinear(segments: list[AxisSegment], gap_max: float, tol: float) -> tuple[list[AxisSegment], list[float]]:
    """Une segmentos colineares contiguos ou separados por vao <= gap_max. Devolve os vaos unidos."""
    segs = list(segments)
    gaps: list[float] = []
    changed = True
    while changed:
        changed = False
        for i in range(len(segs)):
            for j in range(i + 1, len(segs)):
                a, b = segs[i], segs[j]
                if not _collinear(a, b, tol):
                    continue
                ux, uy = _unit(a)
                # projecoes sobre a linha de a
                def proj(p: Point) -> float:
                    return (p.x - a.start.x) * ux + (p.y - a.start.y) * uy
                ia = sorted((proj(a.start), proj(a.end)))
                ib = sorted((proj(b.start), proj(b.end)))
                gap = max(ib[0] - ia[1], ia[0] - ib[1])
                if gap > gap_max + tol:
                    continue
                if gap > tol:
                    gaps.append(gap)
                lo, hi = min(ia[0], ib[0]), max(ia[1], ib[1])
                merged = AxisSegment(Point(a.start.x + ux * lo, a.start.y + uy * lo),
                                     Point(a.start.x + ux * hi, a.start.y + uy * hi),
                                     max(a.thickness, b.thickness))
                segs = [s for k, s in enumerate(segs) if k not in (i, j)] + [merged]
                changed = True
                break
            if changed:
                break
    return segs, gaps


def merge_side_by_side(segments: list[AxisSegment], tol: float) -> tuple[list[AxisSegment], int]:
    """Laminas paralelas encostadas face a face ou sobrepostas (parede com nicho/rebaixo de espessura)
    viram UMA parede: espessura = soma, eixo no meio das faces externas, extensao = uniao. O escritorio
    nunca modela duas cascas lado a lado para a mesma parede."""
    segs = list(segments)
    n_merged = 0
    changed = True
    while changed:
        changed = False
        for i in range(len(segs)):
            for j in range(i + 1, len(segs)):
                a, b = segs[i], segs[j]
                ux, uy = _unit(a)
                vx, vy = _unit(b)
                if abs(ux * vy - uy * vx) > 1e-6:
                    continue
                nx, ny = -uy, ux
                da = 0.0
                db = (b.start.x - a.start.x) * nx + (b.start.y - a.start.y) * ny     # afastamento com sinal
                if abs(db - da) > (a.thickness + b.thickness) / 2 + max(tol, 0.005):
                    continue                                                   # nem encostam nem se sobrepoem
                def proj(pt: Point) -> float:
                    return (pt.x - a.start.x) * ux + (pt.y - a.start.y) * uy
                ia = sorted((proj(a.start), proj(a.end)))
                ib = sorted((proj(b.start), proj(b.end)))
                ov = min(ia[1], ib[1]) - max(ia[0], ib[0])
                # sobrepostas ao longo, ou em sequencia com pequeno desvio de eixo (rebaixo de espessura)
                if not (ov > tol or (ov >= -tol and abs(db) <= max(a.thickness, b.thickness) / 2)):
                    continue
                # faces externas: a vai de -ta/2..+ta/2, b de db-tb/2..db+tb/2 (na normal)
                lo_n = min(-a.thickness / 2, db - b.thickness / 2)
                hi_n = max(a.thickness / 2, db + b.thickness / 2)
                off = (lo_n + hi_n) / 2
                lo, hi = min(ia[0], ib[0]), max(ia[1], ib[1])
                ox, oy = a.start.x + nx * off, a.start.y + ny * off
                merged = AxisSegment(Point(ox + ux * lo, oy + uy * lo), Point(ox + ux * hi, oy + uy * hi),
                                     round(hi_n - lo_n, 6))
                segs = [s_ for k, s_ in enumerate(segs) if k not in (i, j)] + [merged]
                n_merged += 1
                changed = True
                break
            if changed:
                break
    return segs, n_merged


def join_corners(segments: list[AxisSegment], tol: float) -> list[AxisSegment]:
    """Encontro de laminas perpendiculares (cantos e T):

    1. a extremidade que para na face da lamina perpendicular e prolongada ate a linha
       media dela (a alma do U passa a alcancar a linha media dos bracos);
    2. canto (L, U): se o encontro cai a ate meia espessura da lamina perpendicular de uma
       extremidade, o trecho alem do encontro e so a espessura do canto -> e **removido** e a
       lamina termina exatamente no cruzamento dos eixos (sem toco de parede no modelo analitico);
    3. T / cruzamento interno: a lamina atravessada e dividida no ponto de encontro.
    """
    # passo 1: prolongar extremidades
    extended: list[AxisSegment] = []
    for i, s in enumerate(segments):
        new_start, new_end = s.start, s.end
        u = _unit(s)
        for j, t in enumerate(segments):
            if i == j:
                continue
            v = _unit(t)
            if abs(u[0] * v[1] - u[1] * v[0]) < 1e-6:
                continue
            inter = _intersect_lines(s.start, u, t.start, v)
            if inter is None or not _within_extent(inter, t, s.thickness / 2 + tol):
                continue
            reach = s.thickness / 2 + t.thickness / 2 + tol
            ps = (inter.x - s.start.x) * u[0] + (inter.y - s.start.y) * u[1]
            if ps < 0 and new_start.distance_to(inter) <= reach:
                new_start = inter
            elif ps > s.length and new_end.distance_to(inter) <= reach:
                new_end = inter
        extended.append(AxisSegment(new_start, new_end, s.thickness))
    # passo 2: cantos perdem o toco; cruzamentos internos dividem a lamina
    result: list[AxisSegment] = []
    for i, s in enumerate(extended):
        u = _unit(s)
        lo, hi = 0.0, s.length
        cuts: list[float] = []
        for j, t in enumerate(extended):
            if i == j:
                continue
            v = _unit(t)
            if abs(u[0] * v[1] - u[1] * v[0]) < 1e-6:
                continue
            inter = _intersect_lines(s.start, u, t.start, v)
            if inter is None or not _within_extent(inter, t, s.thickness / 2 + tol):
                continue
            ps = (inter.x - s.start.x) * u[0] + (inter.y - s.start.y) * u[1]
            corner = t.thickness / 2 + tol          # alem do encontro so resta a espessura do canto
            if tol < ps <= corner:
                lo = max(lo, ps)                     # recua o inicio ate o cruzamento dos eixos
            elif s.length - corner <= ps < s.length - tol:
                hi = min(hi, ps)                     # recua o fim ate o cruzamento dos eixos
            elif tol < ps < s.length - tol:
                cuts.append(ps)
        params = [lo] + sorted({round(c, 9) for c in cuts if lo + tol < c < hi - tol}) + [hi]
        for a, b in zip(params, params[1:]):
            if b - a > tol:
                result.append(AxisSegment(Point(s.start.x + u[0] * a, s.start.y + u[1] * a),
                                          Point(s.start.x + u[0] * b, s.start.y + u[1] * b), s.thickness))
    return result


def _within_extent(p: Point, seg: AxisSegment, slack: float) -> bool:
    v = _unit(seg)
    t = (p.x - seg.start.x) * v[0] + (p.y - seg.start.y) * v[1]
    return -slack <= t <= seg.length + slack


def _intersect_lines(p: Point, u: tuple[float, float], q: Point, v: tuple[float, float]) -> Point | None:
    den = u[0] * v[1] - u[1] * v[0]
    if abs(den) < 1e-12:
        return None
    wx, wy = q.x - p.x, q.y - p.y
    t = (wx * v[1] - wy * v[0]) / den
    return Point(p.x + u[0] * t, p.y + u[1] * t)


def decompose_rectilinear(poly: Polygon, tol: float = 1e-6) -> list[Polygon]:
    """Decompoe um poligono retilineo (lados paralelos aos eixos) em retangulos.

    Faz a decomposicao por faixas verticais e por faixas horizontais (unindo faixas vizinhas
    com o mesmo intervalo) e devolve a que tiver menos retangulos. Devolve [] se o poligono
    nao for retilineo."""
    pts = open_polygon(poly, tol=1e-9)
    n = len(pts)
    for i in range(n):
        a, b = pts[i], pts[(i + 1) % n]
        if abs(a.x - b.x) > tol and abs(a.y - b.y) > tol:
            return []

    def strips(vertical: bool) -> list[Polygon]:
        coords = sorted({(p.x if vertical else p.y) for p in pts})
        rects: list[tuple[float, float, float, float]] = []      # (c0, c1, lo, hi)
        for c0, c1 in zip(coords, coords[1:]):
            mid = (c0 + c1) / 2
            crossings = []
            for i in range(n):
                a, b = pts[i], pts[(i + 1) % n]
                if vertical:
                    if abs(a.x - b.x) <= tol:
                        continue
                    if min(a.x, b.x) <= mid <= max(a.x, b.x):
                        crossings.append(a.y)
                else:
                    if abs(a.y - b.y) <= tol:
                        continue
                    if min(a.y, b.y) <= mid <= max(a.y, b.y):
                        crossings.append(a.x)
            crossings.sort()
            for lo, hi in zip(crossings[0::2], crossings[1::2]):
                if hi - lo > tol:
                    rects.append((c0, c1, lo, hi))
        merged: list[list[float]] = []
        for c0, c1, lo, hi in rects:          # unir faixas vizinhas com o mesmo intervalo
            for m in merged:
                if abs(m[1] - c0) <= tol and abs(m[2] - lo) <= tol and abs(m[3] - hi) <= tol:
                    m[1] = c1
                    break
            else:
                merged.append([c0, c1, lo, hi])
        out = []
        for c0, c1, lo, hi in merged:
            if vertical:
                out.append((Point(c0, lo), Point(c1, lo), Point(c1, hi), Point(c0, hi)))
            else:
                out.append((Point(lo, c0), Point(hi, c0), Point(hi, c1), Point(lo, c1)))
        return out

    v, h = strips(True), strips(False)
    if not v and not h:
        return []
    if not v:
        return h
    if not h:
        return v
    return v if len(v) <= len(h) else h


def _dominant_angle(pts: list[Point]) -> float:
    """Angulo (graus, 0..90) da direcao dominante dos lados, ponderada pelo comprimento."""
    acc: dict[float, float] = {}
    for i in range(len(pts)):
        a, b = pts[i - 1], pts[i]
        L = a.distance_to(b)
        if L < 1e-9:
            continue
        ang = round(math.degrees(math.atan2(b.y - a.y, b.x - a.x)) % 90.0, 1)
        if ang >= 89.95:
            ang = 0.0
        acc[ang] = acc.get(ang, 0.0) + L
    return max(acc, key=acc.get) if acc else 0.0


def _rot(p: Point, c: Point, ang: float) -> Point:
    ca, sa = math.cos(math.radians(ang)), math.sin(math.radians(ang))
    x, y = p.x - c.x, p.y - c.y
    return Point(c.x + x * ca - y * sa, c.y + x * sa + y * ca)


def decompose_general(poly: Polygon, snap: float = 0.02, ang_tol: float = 3.0) -> tuple[list[Polygon], str]:
    """Poligono sem LAMINAS que nao e retilineo nos eixos globais (girado, com pequenos desvios, trapezio).

    1) gira pela direcao dominante; se todos os lados ficam a <= ang_tol dos eixos, agrupa coordenadas
       proximas (snap) e decompoe em retangulos, que voltam girados; 2) senao, quadrilatero
       (trapezio/paralelogramo) vira um retangulo equivalente: eixo entre os meios dos lados curtos,
       espessura = area / comprimento. Devolve (retangulos, 'rotacionado'|'aproximado'|'')."""
    pts = list(open_polygon(poly, tol=1e-9))
    if len(pts) < 4:
        return [], ""
    th = _dominant_angle(pts)
    c = pts[0]
    r = [_rot(q, c, -th) for q in pts]
    ok = True
    for i in range(len(r)):
        a, b = r[i - 1], r[i]
        if a.distance_to(b) < 1e-9:
            continue
        ang = math.degrees(math.atan2(abs(b.y - a.y), abs(b.x - a.x)))
        if min(ang, 90 - ang) > ang_tol:
            ok = False
            break
    if ok:
        def cluster(vals):
            vals = sorted(vals); rep = {}; grp = [vals[0]]
            for v in vals[1:]:
                if v - grp[-1] <= snap:
                    grp.append(v)
                else:
                    m = sum(grp) / len(grp); rep.update({g: m for g in grp}); grp = [v]
            m = sum(grp) / len(grp); rep.update({g: m for g in grp})
            return rep
        cx, cy = cluster([q.x for q in r]), cluster([q.y for q in r])
        rr = [Point(cx[q.x], cy[q.y]) for q in r]
        clean = [q for i, q in enumerate(rr) if q.distance_to(rr[i - 1]) > 1e-9]
        rects = decompose_rectilinear(tuple(clean), tol=1e-6)
        if rects:
            back = [tuple(_rot(q, c, th) for q in rc) for rc in rects]
            return back, ("rotacionado" if th > 0.05 else "")
    if len(pts) == 4:
        e = [(pts[i].distance_to(pts[(i + 1) % 4]), i) for i in range(4)]
        # lados curtos = par oposto de menor soma
        pair = min(((0, 2), (1, 3)), key=lambda pr: e[pr[0]][0] + e[pr[1]][0])
        i0, i1 = pair
        m0 = _mid(pts[i0], pts[(i0 + 1) % 4]); m1 = _mid(pts[i1], pts[(i1 + 1) % 4])
        L = m0.distance_to(m1)
        if L > 1e-6:
            area = abs(sum(pts[i - 1].x * pts[i].y - pts[i].x * pts[i - 1].y for i in range(4))) / 2
            t = area / L
            ux, uy = (m1.x - m0.x) / L, (m1.y - m0.y) / L
            nx, ny = -uy * t / 2, ux * t / 2
            return [(Point(m0.x + nx, m0.y + ny), Point(m1.x + nx, m1.y + ny),
                     Point(m1.x - nx, m1.y - ny), Point(m0.x - nx, m0.y - ny))], "aproximado"
    # qualquer outro (trecho curvo, hexagono): retangulo equivalente na direcao dominante
    xs, ys = [q.x for q in r], [q.y for q in r]
    w, h = max(xs) - min(xs), max(ys) - min(ys)
    area = abs(sum(r[i - 1].x * r[i].y - r[i].x * r[i - 1].y for i in range(len(r)))) / 2
    if min(w, h) < 1e-6 or area < 1e-6:
        return [], ""
    cen = Point((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2)
    if w >= h:
        L, t = w, area / w
        rc = (Point(cen.x - L / 2, cen.y - t / 2), Point(cen.x + L / 2, cen.y - t / 2),
              Point(cen.x + L / 2, cen.y + t / 2), Point(cen.x - L / 2, cen.y + t / 2))
    else:
        L, t = h, area / h
        rc = (Point(cen.x - t / 2, cen.y - L / 2), Point(cen.x + t / 2, cen.y - L / 2),
              Point(cen.x + t / 2, cen.y + L / 2), Point(cen.x - t / 2, cen.y + L / 2))
    return [tuple(_rot(q, c, th) for q in rc)], "aproximado"


def derive_column_axes(model: StructuralModel, config: Config) -> StepResult:
    diag = DiagnosticCollector()
    tol = config.tolerances.coordinate_cluster
    columns: dict[str, Column] = {}
    n_segments = 0
    for cid, col in model.columns.items():
        if col.kind_hint == ColumnKind.COLUMN:
            columns[cid] = replace(col, axes=())
            continue
        laminas = col.laminas
        if not laminas and not isinstance(col.section, RectSection):
            laminas = tuple(decompose_rectilinear(col.section.outline))
            if laminas:
                diag.info("AXES-I-DECOMPOSED", f"Pilar {cid}: poligono sem LAMINAS decomposto em {len(laminas)} retangulo(s)",
                          Source.ENGINE, refs=(cid,))
            else:
                laminas, how = decompose_general(col.section.outline)
                laminas = tuple(laminas)
                if laminas:
                    (diag.warning if how == "aproximado" else diag.info)(
                        "AXES-W-APPROX" if how == "aproximado" else "AXES-I-DECOMPOSED",
                        f"Pilar {cid}: poligono sem LAMINAS ({how or 'com pequenos desvios'}) -> {len(laminas)} "
                        "retangulo(s) equivalente(s)" + (" (eixo entre os meios dos lados curtos, espessura = area/"
                                                          "comprimento)" if how == "aproximado" else ""),
                        Source.ENGINE, refs=(cid,))
        if laminas:
            segs = []
            lost = 0
            rects: list[Polygon] = []
            for lam in laminas:
                if len(open_polygon(lam, tol=1e-9)) == 4:
                    rects.append(lam)
                    continue
                parts = decompose_rectilinear(lam) or decompose_general(lam)[0]   # Z, L, girada
                if parts:
                    rects.extend(parts)
                    diag.info("AXES-I-LAMINA-DECOMPOSED", f"Pilar {cid}: lamina nao retangular decomposta em "
                              f"{len(parts)} retangulo(s)", Source.ENGINE, refs=(cid,))
                else:
                    lost += 1
            for k, r in enumerate(rects):
                ax = return_axis(r, rects[:k] + rects[k + 1:], max(tol, 0.005))
                if ax is not None:
                    diag.info("AXES-I-RETURN", f"Pilar {cid}: lamina {fmt(ax.length)} x {fmt(ax.thickness)} m tratada "
                              "como retorno (eixo perpendicular a face de contato)", Source.ENGINE, refs=(cid,))
                else:
                    ax = lamina_axis(r)
                if ax is not None:
                    segs.append(ax)
            if lost:
                diag.warning("AXES-W-LAMINA", f"Pilar {cid}: {lost} laminas nao retangulares e nao decomponiveis ignoradas",
                             Source.ENGINE, refs=(cid,))
            segs, n_side = merge_side_by_side(segs, tol)
            if n_side:
                diag.info("AXES-I-SIDE-BY-SIDE", f"Pilar {cid}: {n_side} par(es) de laminas paralelas encostadas "
                          "(nicho/rebaixo de espessura) unido(s) numa parede so", Source.ENGINE, refs=(cid,))
            segs, gaps = merge_collinear(segs, config.policy.wall_opening_merge_max, tol)
            for g in gaps:
                diag.info("AXES-I-OPENING-MERGED", f"Pilar {cid}: laminas unidas atraves de vao de {fmt(g)} m (furo)",
                          Source.ENGINE, refs=(cid,), gap=g)
            segs = join_corners(segs, tol)
        elif isinstance(col.section, RectSection):
            sec = col.section
            seg = lamina_axis(sec.polygon)
            segs = [seg] if seg else []
        else:
            diag.error("AXES-E-NO-LAMINAS", f"Pilar {cid} poligonal nao retilineo e sem LAMINAS: eixo indeterminado",
                       Source.ENGINE, refs=(cid,))
            columns[cid] = col
            continue
        n_segments += len(segs)
        columns[cid] = replace(col, axes=tuple(segs))
        diag.info("AXES-I-COLUMN", f"Pilar {cid}: {len(segs)} linha(s) de eixo: " +
                  "; ".join(f"{fmt_pt(s.start)}-{fmt_pt(s.end)} e={fmt(s.thickness)}" for s in segs),
                  Source.ENGINE, refs=(cid,))
    new_model = replace(model, columns=columns, diagnostics=model.diagnostics + diag.as_tuple())
    return StepResult("derive_column_axes", new_model, (), diag.as_tuple(),
                      {"wall_segments": n_segments,
                       "walls": sum(1 for c in columns.values() if c.kind_hint == ColumnKind.WALL),
                       "frame_columns": sum(1 for c in columns.values() if c.kind_hint == ColumnKind.COLUMN)})
