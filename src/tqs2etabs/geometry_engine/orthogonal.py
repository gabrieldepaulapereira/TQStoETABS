"""Ortogonalizacao de vigas e pilares (criterio do escritorio, Gabriel 2026-12-12).

O escritorio mantem eixos ortogonais: viga de borda pouco inclinada no TQS vira reta no
ETABS movendo o pilar/no ate ~0,40 m ("mover o pilar e menos mal que reduzir a secao").
Medido: NEX 92/223 pilares movidos (mediana 0,18 m, max 0,42; vigas inclinadas 392 -> 109),
NT 119/159 (vigas inclinadas 63 -> 1), MAR com fachada curva mantida.

Regra:
- trecho de viga com desvio de 0 < ang <= ortho_max_angle de X ou Y e desvio transversal
  <= ortho_max_move e candidato;
- nos ligados por trechos candidatos quase-horizontais formam um grupo em Y (idem em X);
  todo o grupo vai para uma coordenada comum;
- nos em parede (pilar-parede) sao fixos: grupo com 2 nos fixos em coordenadas diferentes
  nao e alterado;
- sem no fixo, o alvo e a coordenada do no mais "ancorado" (ligado a mais trechos ja
  ortogonais); empate -> mediana;
- nenhum no anda mais que ortho_max_move; curva (polilinha que dobra sempre para o mesmo
  lado em nos sem apoio) nao e tocada;
- pilar-frame anda junto com os nos de viga apoiados nele; vertices de laje sobre o trecho
  acompanham por interpolacao. Toda alteracao vira ChangeRecord (log) e INFO por planta.
"""

from __future__ import annotations

import math
import statistics
from collections import defaultdict
from dataclasses import replace

from ..domain.config import Config
from ..domain.diagnostics import ChangeRecord, DiagnosticCollector, Source
from ..domain.elements import CircleSection, PolygonSection, RectSection, SupportKind
from ..domain.geometry import Point
from ..domain.model import StructuralModel
from .common import StepResult, fmt

RULE = "office-orthogonalize"
EPS = 1e-4


def _ang_dev(a: Point, b: Point) -> tuple[str | None, float]:
    """('H'|'V'|None, desvio em graus do eixo mais proximo)."""
    dx, dy = b.x - a.x, b.y - a.y
    if math.hypot(dx, dy) < 1e-6:
        return None, 0.0
    ang = math.degrees(math.atan2(abs(dy), abs(dx)))     # 0..90
    return ("H", ang) if ang <= 45 else ("V", 90 - ang)


def _translate_section(sec, dx: float, dy: float):
    if isinstance(sec, RectSection):
        return replace(sec, origin=Point(sec.origin.x + dx, sec.origin.y + dy))
    if isinstance(sec, CircleSection):
        return replace(sec, center=Point(sec.center.x + dx, sec.center.y + dy))
    if isinstance(sec, PolygonSection):
        return replace(sec, outline=tuple(Point(p.x + dx, p.y + dy) for p in sec.outline))
    return sec


def orthogonalize(model: StructuralModel, config: Config) -> StepResult:
    pol = config.policy
    diag = DiagnosticCollector()
    if not getattr(pol, "orthogonalize", True):
        return StepResult("orthogonalize", model, (), (), {"moved": {}})
    max_mv, max_ang = pol.ortho_max_move, pol.ortho_max_angle
    N = model.nodes

    # ---------------------------------------------------------------- topologia
    segs: list[tuple[str, str, str]] = []                    # (no_i, no_j, viga)
    for b in model.beams.values():
        for s in b.segments:
            if s.start_node_id in N and s.end_node_id in N and s.start_node_id != s.end_node_id:
                segs.append((s.start_node_id, s.end_node_id, b.id))
    deg: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for i, j, bid in segs:
        deg[i].append((j, bid)); deg[j].append((i, bid))

    walls = {c.id for c in model.columns.values() if c.axes}
    frames = {c.id: c for c in model.columns.values() if not c.axes}
    node_col: dict[str, str] = {}                            # no de viga -> pilar onde apoia
    fixed: set[str] = set()                                  # fixo nas duas direcoes
    slide: dict[str, tuple[str, float, float]] = {}          # no em parede: (H|V, min, max) livre ao longo do eixo
    on_axis: dict[str, tuple[str, float]] = {}               # no dentro da parede, fora do eixo: (H|V, coord do eixo)

    def wall_node(n: str, cid: str) -> None:
        q = N[n].point
        dirs = []
        for ax in model.columns[cid].axes:
            a_, b_ = ax.start, ax.end
            L2 = (b_.x - a_.x) ** 2 + (b_.y - a_.y) ** 2
            if L2 < 1e-12:
                continue
            t = ((q.x - a_.x) * (b_.x - a_.x) + (q.y - a_.y) * (b_.y - a_.y)) / L2
            dist = abs((b_.x - a_.x) * (q.y - a_.y) - (b_.y - a_.y) * (q.x - a_.x)) / math.sqrt(L2)
            if -0.02 <= t <= 1.02 and dist <= 0.03:
                d_, ang = _ang_dev(a_, b_)
                if d_ is not None and ang <= 0.01:
                    lo, hi = sorted((a_.x, b_.x) if d_ == "H" else (a_.y, b_.y))
                    dirs.append((d_, lo, hi))
                else:
                    dirs.append(("X", 0, 0))
        if not dirs:
            # no dentro da parede mas fora do eixo (viga correndo sobre a lamina): vale o eixo da lamina
            # paralela mais proxima que o contem (desliza nela, na coordenada do eixo)
            best = None
            for ax in model.columns[cid].axes:
                a_, b_ = ax.start, ax.end
                d_, ang = _ang_dev(a_, b_)
                if d_ is None or ang > 0.01:
                    continue
                lo, hi = sorted((a_.x, b_.x) if d_ == "H" else (a_.y, b_.y))
                along, across = (q.x, q.y) if d_ == "H" else (q.y, q.x)
                axc = a_.y if d_ == "H" else a_.x
                dist = abs(across - axc)
                if lo - 0.02 <= along <= hi + 0.02 and dist <= ax.thickness / 2 + 0.02 and (best is None or dist < best[0]):
                    best = (dist, d_, lo, hi, axc)
            if best is not None and n not in fixed:
                slide[n] = best[1:4]
                on_axis[n] = (best[1], best[4])
                return
        if len(dirs) == 1 and dirs[0][0] in ("H", "V") and n not in fixed:
            slide[n] = dirs[0]
        else:
            fixed.add(n); slide.pop(n, None)

    for b in model.beams.values():
        for sp in b.supports:
            if sp.kind == SupportKind.COLUMN and sp.ref_id:
                if sp.ref_id in walls:
                    wall_node(sp.node_id, sp.ref_id)
                elif sp.ref_id in frames:
                    node_col[sp.node_id] = sp.ref_id
    for c in model.columns.values():
        if c.reference_node_id in N and c.id not in walls:
            node_col.setdefault(c.reference_node_id, c.id)
    col_nodes: dict[str, set[str]] = defaultdict(set)
    for n, cid in node_col.items():
        col_nodes[cid].add(n)
    for n, cid in node_col.items():          # pilar ja posicionado em planta anterior da prumada: fixo
        if "axis-locked" in model.columns[cid].flags:
            fixed.add(n)

    def p(n): return N[n].point

    def bends(n: str) -> float:
        """Giro (graus, com sinal) da polilinha de viga num no de grau 2 sem apoio."""
        if len(deg[n]) != 2 or n in node_col or n in fixed or n in slide:
            return 0.0
        a, c = p(deg[n][0][0]), p(deg[n][1][0]); b = p(n)
        u = (b.x - a.x, b.y - a.y); v = (c.x - b.x, c.y - b.y)
        cr = u[0] * v[1] - u[1] * v[0]; dt = u[0] * v[0] + u[1] * v[1]
        turn = math.degrees(math.atan2(cr, dt))
        return turn if abs(turn) <= 30 else 0.0     # canto (viga chegando em outra) nao e curva

    def is_curve(n: str) -> bool:
        """Curva = dois ou mais nos livres seguidos dobrando para o mesmo lado; dobra isolada ("V") nao e curva."""
        t = bends(n)
        if abs(t) <= 0.5:
            return False
        return any(abs(bends(m)) > 0.5 and bends(m) * t > 0 for m, _ in deg[n])

    # viga quase reta (curva muito aberta, flecha <= ortho_flatten_sag em relacao a uma reta X/Y): para o escritorio
    # e reta -> os nos dela nao contam como curva (The Wind V3: 0,25 m em 15 m)
    flat_sag = getattr(config.policy, "ortho_flatten_sag", 0.0)
    flat_list: list = []
    if flat_sag > 0:
        for b in model.beams.values():
            pts = [p(n) for n in b.axis if n in N]
            if len(pts) < 3:
                continue
            xs = [q.x for q in pts]; ys = [q.y for q in pts]
            ex, ey = max(xs) - min(xs), max(ys) - min(ys)
            along, spread = max(ex, ey), min(ex, ey)
            if along >= 3.0 and spread <= flat_sag and spread > 0.005:
                flat_list.append((b, "H" if ex >= ey else "V"))

    flat_ids = {b.id for b, _ in flat_list}

    # trechos candidatos e trechos ja ortogonais por no
    cand: dict[str, list[tuple[str, str]]] = {"H": [], "V": []}
    ortho_count: dict[str, dict[str, int]] = {"H": defaultdict(int), "V": defaultdict(int)}
    for i, j, bid in segs:
        d, ang = _ang_dev(p(i), p(j))
        if d is None:
            continue
        if ang <= 0.01:
            ortho_count[d][i] += 1; ortho_count[d][j] += 1
            continue
        coord = (lambda q: q.y) if d == "H" else (lambda q: q.x)
        if bid in flat_ids:
            continue
        if ang <= max_ang and abs(coord(p(i)) - coord(p(j))) <= max_mv:
            # curva: nos internos que dobram (polilinha de fachada curva) nao entram
            if is_curve(i) or is_curve(j):
                continue
            cand[d].append((i, j))

    delta: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0])
    n_flat = 0; skipped = 0
    for b, d in flat_list:
        k = 1 if d == "H" else 0
        ns = [n for n in dict.fromkeys(b.axis) if n in N]
        sup = {sp.node_id for sp in b.supports if sp.kind == SupportKind.COLUMN}
        anchors = [(on_axis[n][1] if n in on_axis and on_axis[n][0] == d else (p(n).x, p(n).y)[k])
                   for n in ns if n in sup or n in fixed]
        if anchors and max(anchors) - min(anchors) > 0.01:
            skipped += 1                        # dois apoios em eixos diferentes: fica como esta
            continue
        if anchors:
            target = anchors[0]
        else:                                   # sem apoio: o trecho reto mais comprido
            runs: dict[float, float] = defaultdict(float)
            for a_, c_ in zip(ns, ns[1:]):
                qa, qc = p(a_), p(c_)
                if abs((qa.x, qa.y)[k] - (qc.x, qc.y)[k]) < 0.005:
                    runs[round((qa.x, qa.y)[k], 3)] += qa.distance_to(qc)
            if not runs:
                continue
            target = max(runs, key=runs.get)
        mv = {n: target - (p(n).x, p(n).y)[k] for n in ns}
        if max(abs(v) for v in mv.values()) > max_mv + 1e-9:
            skipped += 1
            continue
        for n, v in mv.items():
            if abs(v) > EPS and n not in delta:
                delta[n][k] = v
        n_flat += 1
        diag.info("ORTHO-I-FLAT-BEAM", f"Viga {b.id} quase reta (curva muito aberta, flecha "
                  f"{max(mv.values()) - min(mv.values()):.2f} m): endireitada em {'Y' if d == 'H' else 'X'}="
                  f"{target:.2f} (max {max(abs(v) for v in mv.values()):.2f} m)", Source.ENGINE, refs=(b.id,))
    changes: list[ChangeRecord] = []
    n_groups = {"H": 0, "V": 0}
    for d, k in (("H", 1), ("V", 0)):
        # grupos conexos; pilar-frame junta todos os seus nos de apoio
        parent: dict[str, str] = {}

        def find(x):
            parent.setdefault(x, x)
            while parent[x] != x:
                parent[x] = parent[parent[x]]; x = parent[x]
            return x

        def union(a, b): parent[find(a)] = find(b)
        for i, j in cand[d]:
            union(i, j)
        for cid, ns in col_nodes.items():
            ns = [n for n in ns if n in parent]
            for n in ns[1:]:
                union(ns[0], n)
        groups: dict[str, list[str]] = defaultdict(list)
        for n in list(parent):
            groups[find(n)].append(n)
        for g in groups.values():
            # inclui os demais nos dos pilares do grupo (andam juntos)
            ext = set(g)
            for n in g:
                if n in node_col:
                    ext |= col_nodes[node_col[n]]
            g = sorted(ext)
            act = {n: (p(n).x, p(n).y)[k] for n in g}
            val = {n: (on_axis[n][1] if n in on_axis and on_axis[n][0] == d else act[n]) for n in g}
            # parede, ou no que ja tem viga reta nesta direcao (mover entortaria a outra viga)
            # no em parede ao longo do eixo (H) fica fixo em Y; em eixo V fica fixo em X
            def is_fixed(n):
                if n in fixed or ortho_count[d][n] > 0:
                    return True
                return n in slide and slide[n][0] == d
            fx = {round(val[n], 3) for n in g if is_fixed(n)}
            if len(fx) > 1:
                skipped += 1
                continue
            if fx:
                target = fx.pop()
            else:
                # sem ancora: o no com mais vigas retas na outra direcao (pilar do "vertical"); empate -> mediana
                best = max(ortho_count["V" if d == "H" else "H"][n] for n in g)
                anchors = [val[n] for n in g if ortho_count["V" if d == "H" else "H"][n] == best]
                target = statistics.median(anchors)
                # coordenada de um no real (nada de media inventada)
                target = min((val[n] for n in g), key=lambda v: abs(v - target))
            moves = {n: target - act[n] for n in g if abs(target - act[n]) > EPS}
            if not moves:
                continue
            if max(abs(v) for v in moves.values()) > max_mv + 1e-9:
                skipped += 1
                continue
            # no que desliza na parede: o alvo tem de ficar dentro do eixo da parede
            if any(n in slide and slide[n][0] != d and not (slide[n][1] - 0.02 <= target <= slide[n][2] + 0.02)
                   for n in moves):
                skipped += 1
                continue
            # nenhum outro trecho ligado ao grupo pode ficar mais torto
            def off(i, j, extra_k=None):
                pi, pj = p(i), p(j)
                ci = [pi.x + delta[i][0], pi.y + delta[i][1]] if i in delta else [pi.x, pi.y]
                cj = [pj.x + delta[j][0], pj.y + delta[j][1]] if j in delta else [pj.x, pj.y]
                if extra_k:
                    ci[k] += moves.get(i, 0.0); cj[k] += moves.get(j, 0.0)
                return min(abs(ci[0] - cj[0]), abs(ci[1] - cj[1]))
            touched = [(i, j) for i, j, _ in segs if i in moves or j in moves]
            if any(off(i, j, True) > off(i, j) + 0.01 for i, j in touched):
                skipped += 1
                continue
            n_groups[d] += 1
            for n, v in moves.items():
                delta[n][k] += v

    # vertices de laje (e nos soltos) sobre trechos movidos acompanham por interpolacao
    moved_segs = [(i, j) for i, j, _ in segs if i in delta or j in delta]
    extra: dict[str, tuple[float, float]] = {}
    seg_nodes = {n for i, j, _ in segs for n in (i, j)}
    slab_nodes = {e.start_node_id for s in model.slabs.values() for e in s.edges}
    for n in slab_nodes - seg_nodes - set(delta):
        q = p(n)
        for i, j in moved_segs:
            a, b = p(i), p(j)
            L2 = (b.x - a.x) ** 2 + (b.y - a.y) ** 2
            if L2 < 1e-12:
                continue
            t = ((q.x - a.x) * (b.x - a.x) + (q.y - a.y) * (b.y - a.y)) / L2
            if not (0 < t < 1):
                continue
            dist = abs((b.x - a.x) * (q.y - a.y) - (b.y - a.y) * (q.x - a.x)) / math.sqrt(L2)
            if dist <= 0.02:
                di, dj = delta.get(i, [0, 0]), delta.get(j, [0, 0])
                extra[n] = (di[0] + t * (dj[0] - di[0]), di[1] + t * (dj[1] - di[1]))
                break
    for n, v in extra.items():
        delta[n] = list(v)

    # bordo livre de laje (balanco) pouco inclinado: so vertices exclusivos da laje andam
    free_only = slab_nodes - seg_nodes - set(extra)

    def cur(n):
        q = p(n); dd = delta.get(n, (0.0, 0.0)); return (q.x + dd[0], q.y + dd[1])
    free_edges = []
    for sl in model.slabs.values():
        for e in sl.edges:
            i, j = e.start_node_id, e.end_node_id
            if i == j or i not in N or j not in N or not (i in free_only or j in free_only):
                continue
            free_edges.append((i, j))
    n_free = 0
    for d, k in (("H", 1), ("V", 0)):
        parent2: dict[str, str] = {}

        def find2(x):
            parent2.setdefault(x, x)
            while parent2[x] != x:
                parent2[x] = parent2[parent2[x]]; x = parent2[x]
            return x
        for i, j in free_edges:
            a_, b_ = cur(i), cur(j)
            dd_, ang = _ang_dev(Point(*a_), Point(*b_))
            if dd_ == d and 0.01 < ang <= max_ang and abs(a_[k] - b_[k]) <= max_mv:
                parent2[find2(i)] = find2(j)
        groups2: dict[str, list[str]] = defaultdict(list)
        for n in list(parent2):
            groups2[find2(n)].append(n)
        for g in groups2.values():
            anchors = [cur(n)[k] for n in g if n not in free_only]
            if len({round(v, 3) for v in anchors}) > 1:
                continue
            target = anchors[0] if anchors else statistics.median(cur(n)[k] for n in g)
            mv2 = {n: target - cur(n)[k] for n in g if n in free_only and abs(target - cur(n)[k]) > EPS}
            if not mv2 or max(abs(v) for v in mv2.values()) > max_mv:
                continue
            n_free += 1
            for n, v in mv2.items():
                delta[n][k] += v

    # nenhuma laje pode colapsar (laje quase triangular cujo bordo "endireitado" zera a area): desfaz os
    # movimentos dos vertices exclusivos dessa laje; se ainda colapsar, avisa (nenhuma laje e apagada)
    def ring_area(sl, use_delta=True):
        r = [cur(e.start_node_id) if use_delta else (p(e.start_node_id).x, p(e.start_node_id).y)
             for e in sl.edges if e.start_node_id in N]
        return abs(sum(r[i - 1][0] * r[i][1] - r[i][0] * r[i - 1][1] for i in range(len(r)))) / 2 if len(r) >= 3 else 0.0
    for sid, sl in model.slabs.items():
        a0 = ring_area(sl, False)
        if a0 <= 1e-6 or not any(e.start_node_id in delta for e in sl.edges):
            continue
        if ring_area(sl) >= 0.5 * a0:
            continue
        undone = [e.start_node_id for e in sl.edges if e.start_node_id in free_only and e.start_node_id in delta]
        for n in undone:
            del delta[n]
        a1 = ring_area(sl)
        if a1 < 0.5 * a0:
            diag.warning("ORTHO-W-SLAB-AREA", f"Laje {sid}: area {a0:.2f} -> {a1:.2f} m2 com a ortogonalizacao das vigas "
                         "do contorno (laje quase degenerada no TQS): conferir", Source.ENGINE, refs=(sid,))
        else:
            diag.info("ORTHO-I-SLAB-KEPT", f"Laje {sid}: bordo livre mantido como no TQS (endireitar zerava a area "
                      f"{a0:.2f} m2)", Source.ENGINE, refs=(sid,))

    if not delta:
        return StepResult("orthogonalize", model, (), diag.as_tuple(), {"moved": {}})

    new_nodes = dict(N)
    moved: dict[str, float] = {}
    dec = config.tolerances.rounding_decimals
    for n in list(delta):                      # no fica na grade de arredondamento do motor
        nd = N[n]
        delta[n] = [round(nd.x + delta[n][0], dec) - nd.x, round(nd.y + delta[n][1], dec) - nd.y]
        if abs(delta[n][0]) < EPS and abs(delta[n][1]) < EPS:
            del delta[n]
    if not delta:
        return StepResult("orthogonalize", model, (), diag.as_tuple(), {"moved": {}})
    for n, (dx, dy) in delta.items():
        nd = N[n]
        new_nodes[n] = replace(nd, x=nd.x + dx, y=nd.y + dy)
        moved[n] = math.hypot(dx, dy)
        changes.append(ChangeRecord(n, "node", f"({fmt(nd.x)}, {fmt(nd.y)})", f"({fmt(nd.x + dx)}, {fmt(nd.y + dy)})",
                                    f"viga ortogonalizada: no movido {math.hypot(dx, dy):.3f} m", RULE, "orthogonalize",
                                    max_mv))
    new_cols = dict(model.columns)
    col_moved = []
    for cid, c in frames.items():
        ns = [n for n in col_nodes.get(cid, ()) if n in delta]
        if not ns:
            continue
        dx, dy = delta[ns[0]]
        new_cols[cid] = replace(c, section=_translate_section(c.section, dx, dy))
        col_moved.append((cid, math.hypot(dx, dy)))
        changes.append(ChangeRecord(cid, "column", f"centro ({fmt(c.centroid.x)}, {fmt(c.centroid.y)})",
                                    f"centro ({fmt(c.centroid.x + dx)}, {fmt(c.centroid.y + dy)})",
                                    f"pilar movido {math.hypot(dx, dy):.3f} m para manter a viga ortogonal (secao mantida)",
                                    RULE, "orthogonalize", max_mv))
    dmax = max(moved.values())
    diag.info("ORTHO-I-SUMMARY",
              f"Ortogonalizacao: {n_groups['H']} alinhamento(s) em Y e {n_groups['V']} em X, {n_free} bordo(s) livre(s) "
              f"de laje; {len(moved)} no(s) e "
              f"{len(col_moved)} pilar(es) movido(s), max {dmax:.2f} m"
              + (f"; {skipped} grupo(s) mantido(s) (parede fixa ou movimento > {max_mv:.2f} m)" if skipped else "")
              + (": " + ", ".join(f"{c} {v:.2f} m" for c, v in sorted(col_moved, key=lambda t: -t[1])[:12]) if col_moved else ""),
              Source.ENGINE)
    new_model = replace(model, nodes=new_nodes, columns=new_cols, diagnostics=model.diagnostics + diag.as_tuple(),
                        changes=model.changes + tuple(changes))
    return StepResult("orthogonalize", new_model, tuple(changes), diag.as_tuple(), {"moved": moved})
