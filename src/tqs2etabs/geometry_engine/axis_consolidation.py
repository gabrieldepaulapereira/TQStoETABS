"""Eixos comuns: vigas, pilares e paredes quase colineares vao para uma mesma linha (Gabriel 2026-12-13).

"Eu simplifico bastante os modelos, deixo os eixos na maioria das vezes alinhados entre os pilares e
vigas. Eu so preciso que vc tome uma decisao e me coloque em um log". Roda depois da ortogonalizacao
(trechos ja em X/Y), separadamente para linhas horizontais (coordenada Y) e verticais (coordenada X).

Itens de uma direcao:
- corrida de viga: trechos retos na direcao, ligados por no, na mesma coordenada;
- pilar-frame: centroide;
- lamina de parede paralela a direcao: linha media;
- ponta de parede perpendicular (o fim do pilar-parede "vertical" casa com o alinhamento horizontal,
  movendo o pilar inteiro sem encurtar).

Ligacoes (distancia transversal <= axis_snap_max):
- corrida x pilar: o pilar apoia um no da corrida ou fica dentro do vao da corrida;
- corrida x parede: vaos se sobrepoem ou se tocam;
- corrida x corrida: em sequencia (vaos nao sobrepostos, folga <= axis_snap_gap) ou ligadas por um
  trecho curto perpendicular (o "dente" da viga); corridas paralelas lado a lado nunca se juntam;
- ponta de parede x corrida/parede: a ponta cai dentro do vao.

Decisao por grupo: a coordenada com mais pilares/paredes (fixos pesam mais); sem pilar/parede, a da
corrida mais longa. Nenhum item anda mais que axis_snap_max; item fixo (parede ja posicionada, pilar
decidido em planta anterior da prumada) nao anda. Vertices de laje sobre o que andou acompanham. Cada
movimento vira ChangeRecord e o resumo por planta vira INFO.
"""

from __future__ import annotations

import math
import os
from collections import defaultdict
from dataclasses import dataclass, field, replace

from ..domain.config import Config
from ..domain.diagnostics import ChangeRecord, DiagnosticCollector, Source
from ..domain.elements import SupportKind
from ..domain.model import StructuralModel
from .common import StepResult, fmt, round_to
from .multi_story import LOCK_FLAG, translate_column

RULE = "office-common-axis"
EPS = 1e-4


@dataclass
class _Item:
    kind: str                 # run | col | wall | wend
    ref: str                  # id da viga(s) / pilar
    c: float                  # coordenada transversal
    lo: float                 # vao ao longo da direcao
    hi: float
    nodes: set = field(default_factory=set)
    movable: bool = True
    length: float = 0.0


def consolidate_axes(model: StructuralModel, config: Config) -> StepResult:
    """Repete sem os alinhamentos que zerariam uma laje (a laje e suas cargas nunca somem)."""
    exclude: set = set()
    for _ in range(6):
        res, bad = _consolidate_once(model, config, exclude)
        if not bad:
            return res
        exclude |= bad
    return _consolidate_once(model, config, exclude, force=True)[0]


def _consolidate_once(model: StructuralModel, config: Config, exclude: set, force: bool = False):
    pol = config.policy
    if not getattr(pol, "axis_snap", True):
        return StepResult("consolidate_axes", model, (), (), {"moved": {}}), set()
    tol = pol.axis_snap_max
    tol_run = pol.axis_snap_beams
    tol_wall = pol.axis_snap_wall_move
    max_ang = pol.ortho_max_angle
    gap = pol.axis_snap_gap
    diag = DiagnosticCollector()
    N = model.nodes

    def P(n):
        q = N[n]; return (q.x, q.y)

    segs = []
    for b in model.beams.values():
        for s in b.segments:
            if s.start_node_id in N and s.end_node_id in N and s.start_node_id != s.end_node_id:
                segs.append((s.start_node_id, s.end_node_id, b.id))

    walls = {c.id: c for c in model.columns.values() if c.axes}
    frames = {c.id: c for c in model.columns.values() if not c.axes}
    col_nodes: dict[str, set[str]] = defaultdict(set)
    for b in model.beams.values():
        for sp in b.supports:
            if sp.kind == SupportKind.COLUMN and sp.ref_id in model.columns and sp.node_id in N:
                col_nodes[sp.ref_id].add(sp.node_id)
    for c in model.columns.values():
        if c.reference_node_id in N:
            col_nodes[c.id].add(c.reference_node_id)
    node_owner_col = {n: cid for cid, ns in col_nodes.items() for n in ns}

    def locked(cid):
        return LOCK_FLAG in model.columns[cid].flags

    # deslocamento final por no e por pilar, nas duas direcoes
    dnode: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0])
    dcol: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0])
    node_key: dict[str, set] = defaultdict(set)              # no -> alinhamentos que o moveram
    n_excl = 0
    changes: list[ChangeRecord] = []
    log_lines: list[str] = []
    n_groups = 0; skipped = 0

    for d, k in (("H", 1), ("V", 0)):
        a = 1 - k                                             # coordenada ao longo
        # ---------------------------------------------------------- corridas de viga
        par: dict[str, str] = {}

        def f(x):
            par.setdefault(x, x)
            while par[x] != x:
                par[x] = par[par[x]]; x = par[x]
            return x
        dir_segs = []
        perp_short = []
        for i, j, bid in segs:
            pi, pj = P(i), P(j)
            if abs(pi[k] - pj[k]) <= 0.001 and abs(pi[a] - pj[a]) > 0.001:
                dir_segs.append((i, j, bid)); par[f(i)] = f(j)
            elif (getattr(pol, "orthogonalize", True) and abs(pi[a] - pj[a]) > 0.001 and abs(pi[k] - pj[k]) <= tol
                  and math.degrees(math.atan2(abs(pi[k] - pj[k]), abs(pi[a] - pj[a]))) <= max_ang
                  and i in node_owner_col and j in node_owner_col and node_owner_col[i] != node_owner_col[j]):
                # viga pouco inclinada entre dois pilares/paredes (a ortogonalizacao travou: 2 apoios fixos)
                dir_segs.append((i, j, bid)); par[f(i)] = f(j)
            elif abs(pi[a] - pj[a]) <= 0.001 and 0.001 < abs(pi[k] - pj[k]) <= tol_run:
                perp_short.append((i, j))
        runs: dict[str, _Item] = {}
        wsum: dict[str, list[float]] = {}
        for i, j, bid in dir_segs:
            r = f(i)
            it = runs.get(r)
            pi, pj = P(i), P(j)
            if it is None:
                it = runs[r] = _Item("run", bid, pi[k], min(pi[a], pj[a]), max(pi[a], pj[a]))
                wsum[r] = [0.0, 0.0]
            it.lo = min(it.lo, pi[a], pj[a]); it.hi = max(it.hi, pi[a], pj[a])
            it.nodes |= {i, j}
            L = abs(pi[a] - pj[a])
            it.length += L
            wsum[r][0] += L * (pi[k] + pj[k]) / 2; wsum[r][1] += L
            it.c = wsum[r][0] / wsum[r][1]
            if bid not in it.ref.split(","):
                it.ref += "," + bid
        items: list[_Item] = list(runs.values())
        # ---------------------------------------------------------- pilares e paredes
        for cid, c in frames.items():
            ce = c.centroid
            xs = [p.x for p in c.outline]; ys = [p.y for p in c.outline]
            lo, hi = (min(xs), max(xs)) if a == 0 else (min(ys), max(ys))
            items.append(_Item("col", cid, (ce.x, ce.y)[k], lo, hi, set(col_nodes.get(cid, ())),
                               not locked(cid)))
        for cid, c in walls.items():
            # nucleo / parede composta (L, U) fica fixa: so lamina unica anda
            mov = not locked(cid) and getattr(pol, "axis_snap_walls", True) and len(c.axes) == 1
            for ax in c.axes:
                s_, e_ = (ax.start.x, ax.start.y), (ax.end.x, ax.end.y)
                if abs(s_[k] - e_[k]) <= 0.001:
                    items.append(_Item("wall", cid, s_[k], min(s_[a], e_[a]), max(s_[a], e_[a]),
                                       set(col_nodes.get(cid, ())), mov, ax.length))
                elif abs(s_[a] - e_[a]) <= 0.001:              # lamina perpendicular: as duas pontas
                    for q in (s_, e_):
                        items.append(_Item("wend", cid, q[k], q[a] - ax.thickness / 2, q[a] + ax.thickness / 2,
                                           set(), mov))
        # ---------------------------------------------------------- ligacoes
        n_it = len(items)
        up = list(range(n_it))

        def g(x):
            while up[x] != x:
                up[x] = up[up[x]]; x = up[x]
            return x

        def link(x, y):
            up[g(x)] = g(y)
        run_of_node = {}
        for idx, it in enumerate(items):
            if it.kind == "run":
                for n in it.nodes:
                    run_of_node[n] = idx
        by_kind = defaultdict(list)
        for idx, it in enumerate(items):
            by_kind[it.kind].append(idx)
        # pilar/parede que apoia no da corrida
        for idx, it in enumerate(items):
            if it.kind in ("col", "wall"):
                for n in it.nodes:
                    r = run_of_node.get(n)
                    if r is not None and abs(items[r].c - it.c) <= tol:
                        if it.kind == "wall" and not (items[r].lo <= it.hi + gap and it.lo <= items[r].hi + gap):
                            continue
                        link(idx, r)
        # dente perpendicular curto entre corridas
        for i, j in perp_short:
            ri, rj = run_of_node.get(i), run_of_node.get(j)
            if ri is not None and rj is not None and ri != rj:
                A, B = items[ri], items[rj]
                if min(A.hi, B.hi) - max(A.lo, B.lo) <= gap:     # em sequencia, nao lado a lado
                    link(ri, rj)
        # proximidade geometrica (ordenado pela coordenada transversal)
        order = sorted(range(n_it), key=lambda x: items[x].c)
        for p_ in range(n_it):
            x = order[p_]; X = items[x]
            for q_ in range(p_ + 1, n_it):
                y = order[q_]; Y = items[y]
                if Y.c - X.c > tol:
                    break
                kinds = {X.kind, Y.kind}
                ov = min(X.hi, Y.hi) - max(X.lo, Y.lo)          # >0 sobreposicao; <0 folga
                if kinds == {"run"}:
                    if -gap <= ov <= 0.05 and 0.001 < abs(X.c - Y.c) <= tol_run:
                        link(x, y)
                elif "run" in kinds:
                    other = X if X.kind != "run" else Y
                    if other.kind == "col":
                        # pilar dentro do vao da corrida (a viga passa pelo pilar)
                        if ov >= -0.05:
                            link(x, y)
                    elif other.kind == "wall":
                        if ov >= -gap:
                            link(x, y)
                    elif other.kind == "wend":
                        if ov >= -0.05:
                            link(x, y)
                elif kinds <= {"wall", "wend"} and ("wend" in kinds) and X.ref != Y.ref:
                    if ov >= -0.05:
                        link(x, y)
        groups = defaultdict(list)
        for idx in range(n_it):
            groups[g(idx)].append(idx)
        # ---------------------------------------------------------- decisao
        for members in groups.values():
            if len(members) < 2:
                continue
            cs = {round(items[m].c, 3) for m in members}
            if len(cs) < 2:
                continue
            key = (d, tuple(sorted(f"{items[m].kind}:{items[m].ref}:{items[m].c:.3f}" for m in members)))
            if key in exclude:
                n_excl += 1
                continue
            # prioridade (lexicografica): fixo > parede > pilar > comprimento de viga
            score: dict[float, list[float]] = defaultdict(lambda: [0, 0, 0, 0.0])
            for m in members:
                it = items[m]
                kk = next((v for v in score if abs(v - it.c) <= 0.01), round(it.c, 3))   # < 1 cm: mesmo eixo
                sc = score[kk]
                if not it.movable:
                    sc[0] += 1
                elif it.kind in ("wall", "wend"):
                    sc[1] += 1
                elif it.kind == "col":
                    sc[2] += 1
                else:
                    sc[3] += it.length
            fixed_cs = set()                                 # eixos fixos (a menos de 1 cm = o mesmo eixo)
            for m in members:
                if not items[m].movable and not any(abs(items[m].c - v) <= 0.01 for v in fixed_cs):
                    fixed_cs.add(round(items[m].c, 3))
            target = max(score, key=lambda v: (tuple(score[v]), -v))
            # dentro do mesmo eixo (< 1 cm) vale a coordenada do eixo de parede, depois a do pilar
            near = sorted((0 if items[m].kind in ("wall", "wend") else 1 if items[m].kind == "col" else 2, items[m].c)
                          for m in members if abs(items[m].c - target) <= 0.01)
            if near:
                target = near[0][1]
            target = round_to(target, config.tolerances.rounding_decimals)
            if len(fixed_cs) > 1:
                skipped += 1
                if os.environ.get("TQS2ETABS_DEBUG_AXIS"):
                    print("AXIS-DEBUG", d, sorted(fixed_cs), [(items[m].kind, items[m].ref, round(items[m].c, 3),
                                                             items[m].movable) for m in members])
            # pontas de parede: a mesma parede tem de andar o mesmo tanto em todas as suas pontas/laminas
            wall_moves: dict[str, set[float]] = defaultdict(set)
            moving = []
            for m in members:
                it = items[m]
                dv = target - it.c
                if abs(dv) <= EPS:
                    continue
                if not it.movable or abs(dv) > (tol_wall if it.kind in ("wall", "wend") else tol) + 1e-9:
                    continue
                if len(fixed_cs) > 1:
                    # varios fixos: cada item vai para o fixo mais proximo, se dentro da tolerancia
                    near = min(fixed_cs, key=lambda v: abs(v - it.c))
                    dv = near - it.c
                    if abs(dv) <= EPS or abs(dv) > tol:
                        continue
                if it.kind in ("wall", "wend"):
                    wall_moves[it.ref].add(round(dv, 4))
                moving.append((m, dv))
            bad_walls = {w for w, s in wall_moves.items() if len(s) > 1}
            moving = [(m, dv) for m, dv in moving if not (items[m].kind in ("wall", "wend") and items[m].ref in bad_walls)]
            # viga presa: nao sai de pilar/parede que fica fora do alvo (nao andou ou anda para outro lado)
            final_c = {m: items[m].c for m in members}
            for m, dv in moving:
                final_c[m] = items[m].c + dv
            pinned = set()
            for m, dv in moving:
                if items[m].kind != "run":
                    continue
                for o in members:
                    O = items[o]
                    if O.kind in ("col", "wall") and O.nodes & items[m].nodes and \
                            abs(final_c[o] - (items[m].c + dv)) > 0.01:
                        pinned.add(m)
            if pinned:
                skipped += 1
            moving = [(m, dv) for m, dv in moving if m not in pinned]
            if not moving:
                continue
            n_groups += 1
            desc = []
            for m, dv in moving:
                it = items[m]
                if it.kind == "run":
                    for n in it.nodes:
                        dnode[n][k] = it.c + dv - P(n)[k]
                        node_key[n].add(key)
                    desc.append(f"viga {it.ref.split(',')[0]}{'...' if ',' in it.ref else ''} {dv:+.2f}")
                else:
                    if abs(dcol[it.ref][k]) > EPS and abs(dcol[it.ref][k] - dv) > EPS:
                        continue
                    dcol[it.ref][k] = dv
                    for n in col_nodes.get(it.ref, ()):
                        if it.kind == "col":                 # pilar-frame: no vai para o eixo
                            dnode[n][k] = it.c + dv - P(n)[k]
                            node_key[n].add(key)
                        elif n not in run_of_node:           # parede: rigido; no de viga segue a viga
                            dnode[n][k] = dv
                            node_key[n].add(key)
                    desc.append(f"{'pilar' if it.kind == 'col' else 'parede'} {it.ref} {dv:+.2f}")
            log_lines.append(f"{'Y' if d == 'H' else 'X'}={target:.2f}: " + ", ".join(sorted(set(desc))[:8])
                             + (" ..." if len(set(desc)) > 8 else ""))

    if not dnode and not dcol:
        return StepResult("consolidate_axes", model, (), diag.as_tuple(), {"moved": {}}), set()

    # trecho curvo/inclinado (arco de canto) entre corridas que andaram: anda inteiro (translacao = soma
    # dos movimentos das pontas quando sao ortogonais; senao interpolado ao longo do arco)
    adj: dict[str, list[str]] = defaultdict(list)
    for i, j, _ in segs:
        adj[i].append(j); adj[j].append(i)

    def is_hv(i, j):
        pi, pj = P(i), P(j)
        return abs(pi[0] - pj[0]) <= 0.001 or abs(pi[1] - pj[1]) <= 0.001
    seen_c: set[tuple[str, str]] = set()
    n_curves = 0
    for i, j, _ in segs:
        if is_hv(i, j) or (i, j) in seen_c:
            continue
        chain = [i, j]
        for _ in range(2):                                   # estende nos dois sentidos por nos de grau 2
            while True:
                end, prev = chain[-1], chain[-2]
                nb = [q for q in adj[end] if q != prev]
                if len(adj[end]) != 2 or len(nb) != 1 or is_hv(end, nb[0]) or nb[0] in chain:
                    break
                chain.append(nb[0])
            chain.reverse()
        for u, v in zip(chain, chain[1:]):
            seen_c.add((u, v)); seen_c.add((v, u))
        A, B = chain[0], chain[-1]
        dA, dB = list(dnode.get(A, [0.0, 0.0])), list(dnode.get(B, [0.0, 0.0]))
        if max(map(abs, dA + dB)) <= EPS or len(chain) < 3:
            continue
        orthoAB = (abs(dA[0]) <= EPS and abs(dB[1]) <= EPS) or (abs(dA[1]) <= EPS and abs(dB[0]) <= EPS)
        n_curves += 1
        if orthoAB:
            D = [dA[0] + dB[0], dA[1] + dB[1]]
            for n in chain:
                dnode[n] = list(D)
                node_key[n] |= node_key[A] | node_key[B]
        else:
            Ls = [0.0]
            for u, v in zip(chain, chain[1:]):
                Ls.append(Ls[-1] + math.dist(P(u), P(v)))
            for n, l in zip(chain[1:-1], Ls[1:-1]):
                t = l / Ls[-1] if Ls[-1] > 0 else 0.5
                dnode[n] = [dA[0] + t * (dB[0] - dA[0]), dA[1] + t * (dB[1] - dA[1])]
                node_key[n] |= node_key[A] | node_key[B]
    if n_curves:
        log_lines.append(f"{n_curves} trecho(s) curvo(s)/inclinado(s) acompanharam as vigas retas (arco transladado inteiro)")

    # vertices de laje (nos sem viga) sobre elementos que andaram acompanham
    seg_nodes = {n for i, j, _ in segs for n in (i, j)}
    slab_nodes = {e.start_node_id for s in model.slabs.values() for e in s.edges if e.start_node_id in N}
    lines = []                                                # (p0, p1, d0, d1)
    for i, j, _ in segs:
        if i in dnode or j in dnode:
            lines.append((P(i), P(j), dnode.get(i, [0, 0]), dnode.get(j, [0, 0])))
    for cid, dv in dcol.items():
        c = model.columns[cid]
        for ax in c.axes:
            lines.append(((ax.start.x, ax.start.y), (ax.end.x, ax.end.y), dv, dv))
    for n in slab_nodes - seg_nodes - set(dnode):
        q = P(n)
        for p0, p1, d0, d1 in lines:
            L2 = (p1[0] - p0[0]) ** 2 + (p1[1] - p0[1]) ** 2
            if L2 < 1e-12:
                continue
            t = ((q[0] - p0[0]) * (p1[0] - p0[0]) + (q[1] - p0[1]) * (p1[1] - p0[1])) / L2
            if not (-0.001 <= t <= 1.001):
                continue
            dist = abs((p1[0] - p0[0]) * (q[1] - p0[1]) - (p1[1] - p0[1]) * (q[0] - p0[0])) / math.sqrt(L2)
            if dist <= 0.02:
                dnode[n] = [d0[0] + t * (d1[0] - d0[0]), d0[1] + t * (d1[1] - d0[1])]
                break

    # nenhuma laje pode colapsar
    def ring_area(sl, use):
        r = []
        for e in sl.edges:
            if e.start_node_id not in N:
                continue
            x, y = P(e.start_node_id)
            if use and e.start_node_id in dnode:
                x += dnode[e.start_node_id][0]; y += dnode[e.start_node_id][1]
            r.append((x, y))
        return abs(sum(r[i - 1][0] * r[i][1] - r[i][0] * r[i - 1][1] for i in range(len(r)))) / 2 if len(r) >= 3 else 0
    bad: set = set()
    for sid, sl in model.slabs.items():
        a0 = ring_area(sl, False)
        if a0 > 1e-4 and any(e.start_node_id in dnode for e in sl.edges) and ring_area(sl, True) < 0.3 * a0:
            ks = set().union(*(node_key.get(e.start_node_id, set()) for e in sl.edges))
            if ks - exclude and not force:
                bad |= ks
            else:
                diag.warning("AXIS-W-SLAB-SHRINK", f"Laje {sid}: area {a0:.2f} -> {ring_area(sl, True):.2f} m2 com o "
                             "eixo comum: conferir", Source.ENGINE, refs=(sid,))
    if bad:
        return None, bad
    if n_excl:
        diag.info("AXIS-I-KEPT", f"{n_excl} alinhamento(s) nao feito(s): zeraria(m) a area de laje estreita entre os "
                  "eixos (laje e cargas mantidas como no TQS)", Source.ENGINE)

    dec = config.tolerances.rounding_decimals
    new_nodes = dict(N)
    moved: dict[str, float] = {}
    for n, (dx, dy) in dnode.items():
        nd = N[n]
        x, y = round(nd.x + dx, dec), round(nd.y + dy, dec)
        if abs(x - nd.x) < EPS and abs(y - nd.y) < EPS:
            continue
        new_nodes[n] = replace(nd, x=x, y=y)
        moved[n] = math.hypot(x - nd.x, y - nd.y)
        changes.append(ChangeRecord(n, "node", f"({fmt(nd.x)}, {fmt(nd.y)})", f"({fmt(x)}, {fmt(y)})",
                                    f"eixo comum: no movido {moved[n]:.3f} m", RULE, "consolidate_axes", tol))
    new_cols = dict(model.columns)
    col_desc = []
    for cid, (dx, dy) in dcol.items():
        if abs(dx) < EPS and abs(dy) < EPS:
            continue
        c = model.columns[cid]
        new_cols[cid] = translate_column(c, dx, dy)
        what = "parede" if cid in walls else "pilar"
        col_desc.append((cid, math.hypot(dx, dy)))
        changes.append(ChangeRecord(cid, "column", f"centro ({fmt(c.centroid.x)}, {fmt(c.centroid.y)})",
                                    f"centro ({fmt(c.centroid.x + dx)}, {fmt(c.centroid.y + dy)})",
                                    f"{what} movido(a) dx={dx:+.2f} dy={dy:+.2f} m para o eixo comum com as vigas "
                                    "(secao e comprimento mantidos)", RULE, "consolidate_axes", tol))
    diag.info("AXIS-I-SUMMARY",
              f"Eixos comuns: {n_groups} alinhamento(s); {len(moved)} no(s), "
              f"{sum(1 for c, _ in col_desc if c not in walls)} pilar(es) e {sum(1 for c, _ in col_desc if c in walls)} "
              f"parede(s) movidos (max {max([v for _, v in col_desc] + list(moved.values()) + [0]):.2f} m)"
              + (f"; {skipped} grupo(s) com 2 eixos fixos" if skipped else ""), Source.ENGINE)
    for ln in log_lines:
        diag.info("AXIS-I-LINE", ln, Source.ENGINE)
    new_model = replace(model, nodes=new_nodes, columns=new_cols, diagnostics=model.diagnostics + diag.as_tuple(),
                        changes=model.changes + tuple(changes))
    return StepResult("consolidate_axes", new_model, tuple(changes), diag.as_tuple(), {"moved": moved}), set()
