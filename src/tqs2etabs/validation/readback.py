"""Comparacao 1 (fecha o risco R1): o que o ETABS LEU do .e2k gerado x o que o tqs2etabs QUIS escrever.

Entrada: a `EtabsDescription` (modelo que o mapper montou) e o `EtabsSnapshot` lido do ETABS por COM depois de
importar o .e2k. Cada objeto e casado por (rotulo, pavimento) — o rotulo no ETABS e o nome escrito no .e2k.
Tolerancia de coordenada: 1 mm (o .e2k e escrito com 4+ decimais em metro). Nada e corrigido aqui.
"""

from __future__ import annotations

import math
from collections import defaultdict

from ..domain.diagnostics import Diagnostic, DiagnosticCollector, Level, Source
from ..exporters.etabs.description import EtabsDescription
from ..exporters.etabs.snapshot import EtabsSnapshot

V = Source.VALIDATION
COORD_TOL = 1e-3
_KIND = {"PANEL": "WALL", "FLOOR": "FLOOR", "OPENING": "OPENING"}
MAX_LISTED = 15          # por codigo; o resto vira contagem (sem esconder: o total sempre aparece)


class _Capped:
    """Agrupa diagnosticos repetitivos por codigo: lista os primeiros e resume o total."""

    def __init__(self, diag: DiagnosticCollector) -> None:
        self.diag = diag
        self.count: dict[tuple[Level, str], int] = defaultdict(int)
        self.first_msg: dict[tuple[Level, str], str] = {}

    def add(self, level: Level, code: str, msg: str, refs: tuple[str, ...] = ()) -> None:
        k = (level, code)
        self.count[k] += 1
        if self.count[k] <= MAX_LISTED:
            self.diag.add(level, code, msg, V, refs=refs)

    def flush(self) -> None:
        for (level, code), n in self.count.items():
            if n > MAX_LISTED:
                self.diag.add(level, code, f"... e mais {n - MAX_LISTED} ocorrencia(s) ({n} no total)", V)


def _same_pts(a: list[tuple[float, float]], b: list[tuple[float, float]], tol: float = COORD_TOL) -> bool:
    if len(set((round(x, 3), round(y, 3)) for x, y in a)) != len(set((round(x, 3), round(y, 3)) for x, y in b)):
        return False
    return all(any(math.dist(p, q) <= tol for q in b) for p in a) and all(any(math.dist(p, q) <= tol for q in a) for p in b)


def compare_readback(desc: EtabsDescription, snap: EtabsSnapshot) -> tuple[Diagnostic, ...]:
    diag = DiagnosticCollector()
    cap = _Capped(diag)
    if snap.open_return_code != 0:
        diag.error("ETB-E-OPEN", f"O ETABS nao abriu o arquivo (codigo {snap.open_return_code})", V)
        return diag.as_tuple()

    # ------------------------------------------------------------------ pavimentos
    want = {s.name: s for s in desc.stories if not s.is_base}
    got = {s.name: s for s in snap.stories}
    base = next((s for s in desc.stories if s.is_base), None)
    if base is not None and abs(base.elevation - snap.base_elevation) > COORD_TOL:
        diag.error("ETB-E-BASE", f"Cota da base: gerado {base.elevation:.3f} x ETABS {snap.base_elevation:.3f}", V)
    for name, s in want.items():
        g = got.get(name)
        if g is None:
            diag.error("ETB-E-STORY-MISSING", f"Pavimento {name} nao existe no ETABS", V, refs=(name,))
            continue
        if abs(g.elevation - s.elevation) > COORD_TOL or abs(g.height - s.height) > COORD_TOL:
            cap.add(Level.ERROR, "ETB-E-STORY", f"{name}: cota/PD gerado {s.elevation:.3f}/{s.height:.3f} x ETABS "
                    f"{g.elevation:.3f}/{g.height:.3f}", (name,))
        if s.height <= COORD_TOL:
            cap.add(Level.ERROR, "ETB-E-STORY-ZERO", f"{name}: pe-direito {s.height:.3f} m — o ETABS nao cria paredes/pilares "
                    "de altura nula neste pavimento", (name,))
        if (s.similar_to or None) != (g.similar_to or None):
            diag.warning("ETB-W-SIMILAR", f"{name}: similar to {s.similar_to} x ETABS {g.similar_to}", V, refs=(name,))
    if any(c == "ETB-E-STORY" for _, c in cap.count):
        diag.info("ETB-I-STORY-CAUSE", "O .e2k escreve so o pe-direito (HEIGHT); o ETABS posiciona cada pavimento em "
                  "base + soma dos PD. Cota divergente = cota do TQS incoerente com a soma dos PD do TQS.", V)
    for name in got.keys() - want.keys():
        diag.error("ETB-E-STORY-EXTRA", f"Pavimento {name} no ETABS sem correspondente no gerado", V, refs=(name,))

    # ------------------------------------------------------------------ grids
    g_want = {(g.label, g.direction): g.coordinate for g in desc.grids}
    g_got = {(l, d): c for l, d, c in snap.grids}
    for k, c in g_want.items():
        if k not in g_got:
            diag.error("ETB-E-GRID", f"Eixo {k[0]} ({k[1]}) ausente no ETABS", V)
        elif abs(g_got[k] - c) > COORD_TOL:
            diag.error("ETB-E-GRID", f"Eixo {k[0]} ({k[1]}): {c:.3f} x ETABS {g_got[k]:.3f}", V)
    for k in g_got.keys() - g_want.keys():
        diag.error("ETB-E-GRID", f"Eixo {k[0]} ({k[1]}) no ETABS sem correspondente", V)

    # ------------------------------------------------------------------ barras
    pts = {p.name: (p.x, p.y) for p in desc.points}
    elev = {s.name: s.elevation for s in desc.stories}
    fr_got = {(f.label, f.story): f for f in snap.frames}
    n_fr_want = 0
    for f in desc.frames:
        if f.kind == "BEAM" and (f.point_i == f.point_j or pts[f.point_i] == pts[f.point_j]):
            cap.add(Level.ERROR, "ETB-E-FRAME-ZERO", f"{f.name}: barra de comprimento zero (pontos {f.point_i}-{f.point_j}); "
                    "o ETABS a cria sem secao", (f.source,))
        for asg in f.assignments:
            n_fr_want += 1
            g = fr_got.get((f.name, asg.story))
            if g is None:
                cap.add(Level.ERROR, "ETB-E-FRAME-MISSING", f"{f.name}@{asg.story} nao foi criado pelo ETABS", (f.source,))
                continue
            if g.section != asg.section:
                cap.add(Level.ERROR, "ETB-E-FRAME-SECTION", f"{f.name}@{asg.story}: secao {asg.section} x ETABS {g.section}", (f.source,))
            if not _same_pts([pts[f.point_i], pts[f.point_j]], [(g.xi, g.yi), (g.xj, g.yj)]):
                cap.add(Level.ERROR, "ETB-E-FRAME-COORD", f"{f.name}@{asg.story}: pontos {pts[f.point_i]}-{pts[f.point_j]} x ETABS "
                        f"({g.xi:.3f},{g.yi:.3f})-({g.xj:.3f},{g.yj:.3f})", (f.source,))
            top = max(g.zi, g.zj)
            if abs(top - elev.get(asg.story, top)) > COORD_TOL:
                cap.add(Level.ERROR, "ETB-E-FRAME-Z", f"{f.name}@{asg.story}: topo em z={top:.3f} x cota {elev[asg.story]:.3f}", (f.source,))
            if f.kind == "BEAM" and g.kind != "BEAM" or f.kind == "COLUMN" and g.kind != "COLUMN":
                cap.add(Level.ERROR, "ETB-E-FRAME-KIND", f"{f.name}@{asg.story}: {f.kind} virou {g.kind} no ETABS", (f.source,))
    want_keys = {(f.name, a.story) for f in desc.frames for a in f.assignments}
    for k in fr_got.keys() - want_keys:
        cap.add(Level.ERROR, "ETB-E-FRAME-EXTRA", f"{k[0]}@{k[1]} existe no ETABS sem correspondente no gerado")

    # ------------------------------------------------------------------ areas
    ar_got = {(a.label, a.story): a for a in snap.areas}
    missing_ar: list = []
    n_ar_want = 0
    for a in desc.areas:
        for asg in a.assignments:
            n_ar_want += 1
            g = ar_got.get((a.name, asg.story))
            if g is None:
                missing_ar.append((a, asg))
                continue
            kind = _KIND.get(a.kind, a.kind)
            if g.kind != kind:
                cap.add(Level.ERROR, "ETB-E-AREA-KIND", f"{a.name}@{asg.story}: {kind} x ETABS {g.kind}", (a.source,))
            if kind != "OPENING" and g.section != asg.section:
                cap.add(Level.ERROR, "ETB-E-AREA-SECTION", f"{a.name}@{asg.story}: secao {asg.section} x ETABS {g.section}", (a.source,))
            if (asg.pier or None) != (g.pier or None):
                cap.add(Level.ERROR, "ETB-E-AREA-PIER", f"{a.name}@{asg.story}: pier {asg.pier} x ETABS {g.pier}", (a.source,))
            want_xy = list(dict.fromkeys(pts[p] for p in a.points))
            got_xy = list(dict.fromkeys(zip(g.xs, g.ys)))
            if not _same_pts(want_xy, got_xy):
                cap.add(Level.ERROR, "ETB-E-AREA-COORD", f"{a.name}@{asg.story}: vertices diferentes do gerado", (a.source,))
    want_keys = {(a.name, s.story) for a in desc.areas for s in a.assignments}
    extra = {k: ar_got[k] for k in ar_got.keys() - want_keys}
    for a, asg in missing_ar:                         # area criada com outro rotulo (o ETABS renomeia, ex.: F1)
        want_xy = list(dict.fromkeys(pts[p] for p in a.points))
        want_nc = _drop_collinear(want_xy)           # o ETABS tira vertice alinhado ao renomear (quase-triangulo)
        hit = next((k for k, g in extra.items() if k[1] == asg.story
                    and (_same_pts(want_xy, got := list(dict.fromkeys(zip(g.xs, g.ys))))
                         or _same_pts(want_nc, _drop_collinear(got)))), None)
        if hit is not None:
            del extra[hit]
            cap.add(Level.INFO, "ETB-I-AREA-RENAMED", f"{a.name}@{asg.story} criada pelo ETABS com o rotulo {hit[0]} "
                    "(mesmos vertices)", (a.source,))
        else:
            cap.add(Level.ERROR, "ETB-E-AREA-MISSING", f"{a.name}@{asg.story} nao foi criada pelo ETABS", (a.source,))
    for k in extra:
        cap.add(Level.ERROR, "ETB-E-AREA-EXTRA", f"{k[0]}@{k[1]} existe no ETABS sem correspondente no gerado")

    # ------------------------------------------------------------------ piers, restricoes, propriedades
    used = {a.pier for a in snap.areas if a.pier}           # o ETABS sempre cria o rotulo padrao "P1" (vazio)
    if set(desc.piers) != used:
        diag.error("ETB-E-PIERS", f"piers so no gerado: {sorted(set(desc.piers) - used)}; "
                   f"so no ETABS: {sorted(used - set(desc.piers))}", V)
    if len(desc.restraints) != len(snap.restraints):
        diag.error("ETB-E-RESTRAINTS", f"restricoes: gerado {len(desc.restraints)} x ETABS {len(snap.restraints)}", V)
    for m in desc.materials:
        g = snap.materials.get(m.name)
        if g is None:
            diag.error("ETB-E-MATERIAL", f"material {m.name} ausente no ETABS", V)
        elif m.e_kn_m2 and abs(g.e - m.e_kn_m2) > 1e-6 * m.e_kn_m2:
            diag.error("ETB-E-MATERIAL", f"{m.name}: E {m.e_kn_m2:.0f} x ETABS {g.e:.0f} kN/m2", V)
    for s in desc.frame_sections:
        g = snap.sections.get(s.name)
        if g is None:
            diag.error("ETB-E-SECTION", f"secao {s.name} ausente no ETABS", V)
        elif abs(g.depth - s.depth) > COORD_TOL or abs(g.width - s.width) > COORD_TOL or g.material != s.material:
            diag.error("ETB-E-SECTION", f"{s.name}: {s.width}x{s.depth} {s.material} x ETABS {g.width}x{g.depth} {g.material}", V)
    for s in desc.shell_sections:
        g = snap.sections.get(s.name)
        if g is None:
            diag.error("ETB-E-SECTION", f"secao {s.name} ausente no ETABS", V)
        elif abs(g.thickness - s.thickness) > COORD_TOL or g.material != s.material:
            diag.error("ETB-E-SECTION", f"{s.name}: e={s.thickness} {s.material} x ETABS e={g.thickness} {g.material}", V)

    cap.flush()
    errors = diag.count(Level.ERROR)
    c = snap.counts()
    diag.info("ETB-I-SUMMARY", f"Releitura no ETABS {snap.program_version}: {errors} erro(s); objetos de barra "
              f"{c['frames']} (esperado {n_fr_want}), areas {c['walls'] + c['floors'] + c['openings'] + c['other_areas']} "
              f"(esperado {n_ar_want}), pavimentos {c['stories']}, piers {c['piers']}, restricoes {c['restraints']}", V)
    return diag.as_tuple()


def _almost_straight(a, b, c, tol=0.01, ang=1.0):
    """Vertice b quase alinhado com a e c: a menos de `tol` (m) da reta a-c, ou desviando menos de `ang` graus
    seguindo em frente. O ETABS descarta esses vertices (visto: 0,3 a 0,5 grau com 1 a 4 cm de flecha)."""
    (ax, ay), (bx, by), (cx, cy) = a, b, c
    L = ((cx - ax) ** 2 + (cy - ay) ** 2) ** 0.5
    if L > 0 and abs((cx - ax) * (by - ay) - (cy - ay) * (bx - ax)) / L < tol:
        return True
    u = (bx - ax, by - ay); v = (cx - bx, cy - by)
    nu, nv = (u[0] ** 2 + u[1] ** 2) ** 0.5, (v[0] ** 2 + v[1] ** 2) ** 0.5
    if nu == 0 or nv == 0:
        return True
    dot = (u[0] * v[0] + u[1] * v[1]) / (nu * nv)
    cross = abs(u[0] * v[1] - u[1] * v[0]) / (nu * nv)
    return dot > 0 and cross < math.sin(math.radians(ang))


def _drop_collinear(xy, tol=0.01):
    """Tira vertices alinhados com os vizinhos (distancia a reta < tol)."""
    out = list(xy)
    changed = True
    while changed and len(out) > 3:
        changed = False
        for i in range(len(out)):
            (ax, ay), (bx, by), (cx, cy) = out[i - 1], out[i], out[(i + 1) % len(out)]
            if _almost_straight((ax, ay), (bx, by), (cx, cy), tol):
                del out[i]
                changed = True
                break
    return out

