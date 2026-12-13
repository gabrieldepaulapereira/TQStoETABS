"""Mapeamento StructuralModel(s) -> EtabsDescription (ARCHITECTURE.md 11.1).

Politicas de representacao (pilar-frame x parede, secoes, materiais, nomes) vivem aqui;
nenhuma regra geometrica. Os modelos de entrada devem ja ter passado pelo geometry_engine.

`EtabsMapper` acumula varias plantas: cada planta gera objetos (definidos uma vez) e os
atribui aos pavimentos que a usam, com a secao/material de cada pavimento. Pontos sao
compartilhados entre plantas por coordenada (mesmo ponto nos varios pavimentos).
"""

from __future__ import annotations

import math
from collections import Counter
import re
import unicodedata
from dataclasses import replace

from ...domain.building import ConcreteClass
from ...domain.config import Config
from ...domain.diagnostics import Diagnostic, DiagnosticCollector, Source
from ...domain.elements import CircleSection, ColumnKind, RectSection, SupportKind
from .slab_split import SplitOptions, concave_quad, subdivide
from ...domain.geometry import (Point, distance_point_to_polygon_boundary, open_polygon, point_in_polygon,
                               polygon_area_signed)
from ...domain.model import StructuralModel
from .description import (EArea, EAreaLoad, EAssign, EFrame, EFrameSection, EGrid, ELineLoad, ELoadPattern,
                          EMaterial, EPoint, ERestraint, EShellSection, EStory, EtabsDescription)


def ascii_name(text: str) -> str:
    """Nomes do E2K sem acentos e sem aspas."""
    norm = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    return norm.replace('"', "'").strip()


def concrete_e_modulus_nbr6118(fck_mpa: float, alpha_e: float = 1.0) -> float:
    """Ecs (MPa) pela NBR 6118:2014 item 8.2.8: Eci = alphaE*5600*sqrt(fck); Ecs = alphai*Eci."""
    eci = alpha_e * 5600.0 * math.sqrt(fck_mpa)
    alpha_i = min(1.0, 0.8 + 0.2 * fck_mpa / 80.0)
    return alpha_i * eci


def _fck_from_name(name: str) -> float | None:
    m = re.fullmatch(r"C(\d+(?:\.\d+)?)", name.strip().upper())
    return float(m.group(1)) if m else None


def _cm(v: float) -> str:
    n = round(v * 100, 1)
    return str(int(n)) if abs(n - int(n)) < 1e-9 else f"{n:g}".replace(".", "_")


def etabs_column_angle(tqs_angle_deg: float) -> float:
    """Angulo do ETABS para a direcao ANG do TQS (mod 180)."""
    return tqs_angle_deg % 180.0


def etabs_column_rect(length: float, width: float, tqs_angle_deg: float) -> tuple[float, float, float]:
    """(D, B, angulo) do pilar retangular no ETABS.

    No ETABS a altura D (t3) fica ao longo do eixo local 2 do pilar, que aponta para +X com angulo 0 e gira com o
    angulo. No TQS o lado L fica ao longo de ANG e o B perpendicular. D e a maior dimensao (como nos modelos do
    escritorio: NEXUS C1 = D 1,00 B 0,60 ANG 90 para o P8 do TQS com 0,60 em X e 1,00 em Y), com o angulo apontando
    para ela. Antes era D = B do TQS com angulo = ANG: todo pilar retangular saia girado 90 graus (Infinity: 226)."""
    if length >= width:
        return length, width, etabs_column_angle(tqs_angle_deg)
    return width, length, etabs_column_angle(tqs_angle_deg + 90.0)


class PointIndex:
    """Indice espacial simples (celulas de 1 m) para os pontos de corte de parede de todos os pisos."""

    def __init__(self, pts: list[Point], cell: float = 1.0) -> None:
        self.cell = cell
        self.cells: dict[tuple[int, int], list[Point]] = {}
        for p in pts:
            self.cells.setdefault((math.floor(p.x / cell), math.floor(p.y / cell)), []).append(p)

    def near_segment(self, a: Point, b: Point, pad: float) -> list[Point]:
        c = self.cell
        x0, x1 = sorted((a.x, b.x))
        y0, y1 = sorted((a.y, b.y))
        out: list[Point] = []
        for i in range(math.floor((x0 - pad) / c), math.floor((x1 + pad) / c) + 1):
            for j in range(math.floor((y0 - pad) / c), math.floor((y1 + pad) / c) + 1):
                out.extend(self.cells.get((i, j), ()))
        return out


def _split_at_nodes(seg, model: StructuralModel, tol: float, extra: PointIndex | None = None,
                    min_spacing: float = 0.0) -> list[tuple[Point, Point, float]]:
    """Divide a linha de eixo nos nos estruturais que caem sobre ela (juntas explicitas viga/laje/parede) e,
    com `extra`, nos pontos de corte vindos de TODOS os pavimentos (regra "de fora a fora"). Os nos do proprio
    piso sao cortes obrigatorios; um corte de outro piso so entra se ficar a >= min_spacing dos demais (evita
    lascas quando o mesmo encontro se desloca alguns cm entre pisos)."""
    ux, uy = seg.end.x - seg.start.x, seg.end.y - seg.start.y
    length = math.hypot(ux, uy)
    if length < tol:
        return [(seg.start, seg.end, seg.thickness)]
    ux, uy = ux / length, uy / length

    def params_of(points) -> list[float]:
        out = []
        for n in points:
            wx, wy = n.x - seg.start.x, n.y - seg.start.y
            t = wx * ux + wy * uy
            if abs(wx * uy - wy * ux) <= tol and tol < t < length - tol:
                out.append(round(t, 6))
        return out

    cuts = sorted(set([0.0, length] + params_of(n.point for n in model.structural_nodes())))
    if extra is not None:
        for t in sorted(set(params_of(extra.near_segment(seg.start, seg.end, tol)))):
            if all(abs(t - c) >= max(min_spacing, tol) for c in cuts):
                cuts.append(t)
                cuts.sort()
    out = []
    for a, b in zip(cuts, cuts[1:]):
        if b - a > tol:
            out.append((Point(seg.start.x + ux * a, seg.start.y + uy * a),
                        Point(seg.start.x + ux * b, seg.start.y + uy * b), seg.thickness))
    return out


def _trim_stubs(pieces: list[tuple[Point, Point, float]], model: StructuralModel, tol: float,
                stub_max: float) -> tuple[list[tuple[Point, Point, float]], list[float]]:
    """Remove pedacos terminais curtos cuja extremidade livre nao tem no nem outra lamina (toco de canto)."""
    anchors = [n.point for n in model.structural_nodes()]

    def anchored(p: Point, ends: list[Point]) -> bool:
        if any(p.distance_to(q) <= tol for q in anchors):
            return True
        return sum(1 for q in ends if q.distance_to(p) <= tol) > 1

    trimmed: list[float] = []
    changed = True
    while changed and len(pieces) > 1:
        changed = False
        ends = [p for piece in pieces for p in piece[:2]]
        for i, piece in enumerate(pieces):
            a, b = piece[0], piece[1]
            length = a.distance_to(b)
            if length <= stub_max and (not anchored(a, ends) or not anchored(b, ends)):
                del pieces[i]
                trimmed.append(length)
                changed = True
                break
    return pieces, trimmed


def split_ring(names: tuple[str, ...]) -> list[tuple[str, ...]]:
    """Contorno de laje -> aneis simples: remove pontos consecutivos repetidos e separa o contorno nos
    pontos em que ele se toca (vertice repetido nao consecutivo = 'pinça'). A area total se conserva."""
    ring = [n for i, n in enumerate(names) if n != names[i - 1]] if names else []
    out: list[tuple[str, ...]] = []
    stack: list[str] = []
    for n in ring:
        if n in stack:                         # fecha um laco: do primeiro n ate aqui
            i = stack.index(n)
            loop = stack[i:]
            if len(loop) >= 3:
                out.append(tuple(loop))
            del stack[i + 1:]
        else:
            stack.append(n)
    if len(stack) >= 3:
        out.append(tuple(stack))
    return out


def insert_touching(names: tuple[str, ...], xy: dict[str, tuple[float, float]], tol: float) -> tuple[str, ...]:
    """Vertice do contorno sobre uma aresta nao adjacente (toque em T): insere-o na aresta, para que
    split_ring separe o contorno nesse ponto (o ETABS recusa o contorno que se toca)."""
    ring = list(names)
    for _ in range(len(names)):
        changed = False
        n = len(ring)
        for i in range(n):
            a, b = ring[i], ring[(i + 1) % n]
            ax, ay = xy[a]; bx, by = xy[b]
            L2 = (bx - ax) ** 2 + (by - ay) ** 2
            if L2 < 1e-12:
                continue
            for v in set(ring):
                if v in (a, b):
                    continue
                vx, vy = xy[v]
                t = ((vx - ax) * (bx - ax) + (vy - ay) * (by - ay)) / L2
                if 1e-6 < t < 1 - 1e-6 and abs((vx - ax) * (by - ay) - (vy - ay) * (bx - ax)) / L2 ** 0.5 <= tol:
                    ring.insert(i + 1, v)
                    changed = True
                    break
            if changed:
                break
        if not changed:
            break
    return tuple(ring)


def _segments_cross(a: Point, b: Point, c: Point, d: Point) -> bool:
    def o(p, q, r):
        return (q.x - p.x) * (r.y - p.y) - (q.y - p.y) * (r.x - p.x)
    return o(a, b, c) * o(a, b, d) < -1e-12 and o(c, d, a) * o(c, d, b) < -1e-12


def ring_self_intersects(pts: list[Point]) -> bool:
    n = len(pts)
    for i in range(n):
        for j in range(i + 2, n):
            if i == 0 and j == n - 1:
                continue
            if _segments_cross(pts[i], pts[(i + 1) % n], pts[j], pts[(j + 1) % n]):
                return True
    return False


class EtabsMapper:
    """Acumula plantas/pavimentos e produz a EtabsDescription."""

    def __init__(self, config: Config, title: str, concrete_catalog: dict[str, ConcreteClass] | None = None) -> None:
        self.config = config
        self.opt = config.etabs
        self.title = ascii_name(title) or "tqs2etabs"
        self.catalog = concrete_catalog or {}
        self.diag = DiagnosticCollector()
        self.notes: list[str] = []
        self.stories: list[EStory] = []
        self.base: EStory | None = None
        self.materials: dict[str, EMaterial] = {}
        self.frame_sections: dict[str, EFrameSection] = {}
        self.shell_sections: dict[str, EShellSection] = {}
        self.points: dict[str, EPoint] = {}
        self.point_stories: dict[str, set[str]] = {}
        self._by_coord: list[tuple[Point, float, str]] = []
        self._beam_at: dict[tuple, str] = {}
        self._next_point = 1
        self.node_to_point: dict[str, str] = {}
        self.frames: list[EFrame] = []
        self.areas: list[EArea] = []
        self.absorbed: list[tuple[str, str, str]] = []
        self.restraints: list[ERestraint] = []
        self.piers: list[str] = []
        self.grids: dict[tuple[str, float], EGrid] = {}
        self.tol = config.tolerances.node_merge
        self.area_loads: list[EAreaLoad] = []
        self.line_loads: list[ELineLoad] = []
        self.cut_index: PointIndex | None = None        # cortes de parede de todos os pisos (set_wall_cuts)
        self._pier_legs: dict[str, list[tuple[int, int, Point, Point]]] = {}   # prumada -> (perna, trecho, a, b)

    def set_wall_cuts(self, pts: list[Point]) -> None:
        self.cut_index = PointIndex(pts)

    # ------------------------------------------------------------ piers por perna
    def _leg_labels(self, col, legs: list) -> list[str]:
        """Pier por perna (rotulo provisorio "base#num#trecho", resolvido em _resolve_piers):
        - cada linha de parede da prumada e uma perna, numerada no 1o piso em que aparece (sentido anti-horario a
          partir da maior perna) e mantida ao longo da prumada (mesma linha -> mesmo numero);
        - perna <= pier_leg_merge_max junta-se a perna principal ligada;
        - trechos da mesma linha separados por abertura sao trechos distintos do mesmo numero (A, B ...)."""
        base = ascii_name(col.name)
        reg = self._pier_legs.setdefault(base, [])          # (num, trecho, a, b)
        lim = self.config.policy.pier_leg_merge_max
        tolp = max(self.tol, 0.05)

        def unit(a: Point, b: Point):
            L = a.distance_to(b) or 1.0
            return (b.x - a.x) / L, (b.y - a.y) / L

        def same_line(seg, a: Point, b: Point) -> bool:
            u, v = unit(seg.start, seg.end), unit(a, b)
            if abs(u[0] * v[1] - u[1] * v[0]) > 0.05:
                return False
            mid = Point((seg.start.x + seg.end.x) / 2, (seg.start.y + seg.end.y) / 2)
            return abs((mid.x - a.x) * v[1] - (mid.y - a.y) * v[0]) <= max(seg.thickness / 2, 0.15)

        def overlaps(seg, a: Point, b: Point) -> bool:
            v = unit(a, b)
            t = lambda p: (p.x - a.x) * v[0] + (p.y - a.y) * v[1]
            lo, hi = sorted((t(seg.start), t(seg.end)))
            return min(hi, a.distance_to(b)) - max(lo, 0.0) > -tolp

        main = [i for i, s in enumerate(legs) if s.length > lim + 1e-9] or list(range(len(legs)))
        keys: list[str | None] = [None] * len(legs)
        c = col.centroid
        longest = max(main, key=lambda i: legs[i].length)
        ang0 = math.atan2((legs[longest].start.y + legs[longest].end.y) / 2 - c.y,
                          (legs[longest].start.x + legs[longest].end.x) / 2 - c.x)

        def ccw(i: int) -> float:
            sg = legs[i]
            a = math.atan2((sg.start.y + sg.end.y) / 2 - c.y, (sg.start.x + sg.end.x) / 2 - c.x)
            return (a - ang0) % (2 * math.pi)
        for i in sorted(main, key=lambda i: (ccw(i), -legs[i].length)):
            sg = legs[i]
            hit = next(((n, k) for n, k, a, b in reg if same_line(sg, a, b) and overlaps(sg, a, b)), None)
            if hit is None:
                num = next((n for n, k, a, b in reg if same_line(sg, a, b)), None)
                if num is None:
                    num = max((n for n, *_ in reg), default=0) + 1
                k = max((k for n, k, *_ in reg if n == num), default=0) + 1
                reg.append((num, k, sg.start, sg.end))
                hit = (num, k)
            keys[i] = f"{base}#{hit[0]}#{hit[1]}"
        for i, sg in enumerate(legs):                       # pernas curtas -> perna principal ligada
            if keys[i] is not None:
                continue
            j = min(main, key=lambda j: min(p.distance_to(q) for p in (sg.start, sg.end)
                                            for q in (legs[j].start, legs[j].end)))
            keys[i] = keys[j]
        return keys

    def _resolve_piers(self) -> None:
        """Rotulos finais: P11 (prumada de uma perna), P11-1, P11-2 ..., P11-1A/P11-1B (trechos separados por
        abertura, em ordem ao longo da linha)."""
        final: dict[str, str] = {}
        for base, reg in self._pier_legs.items():
            nums = sorted({n for n, *_ in reg})
            for n in nums:
                parts = [(k, a, b) for m, k, a, b in reg if m == n]
                a0, b0 = parts[0][1], parts[0][2]
                L = a0.distance_to(b0) or 1.0
                v = ((b0.x - a0.x) / L, (b0.y - a0.y) / L)
                order = sorted(parts, key=lambda t: min((p.x - a0.x) * v[0] + (p.y - a0.y) * v[1] for p in t[1:]))
                for pos, (k, _, _) in enumerate(order):
                    letter = chr(ord("A") + pos) if len(parts) > 1 else ""
                    label = base if (len(nums) == 1 and not letter) else f"{base}-{n}{letter}"
                    final[f"{base}#{n}#{k}"] = label
        self.piers = list(dict.fromkeys(final.get(p, p) for p in self.piers))
        self.areas = [replace(a, assignments=tuple(replace(x, pier=final.get(x.pier, x.pier)) for x in a.assignments))
                      if a.kind == "PANEL" else a for a in self.areas]

    # ------------------------------------------------------------ pavimentos
    def add_story(self, name: str, elevation: float, height: float, similar_to: str | None = None) -> str:
        sname = ascii_name(name)
        self.stories.append(EStory(sname, height, elevation, False, similar_to, similar_to is None))
        return sname

    def set_base(self, elevation: float) -> None:
        self.base = EStory(self.opt.base_story_name, 0.0, round(elevation, 4), True)

    # ---------------------------------------------------------- materiais
    def material(self, name: str | None) -> str:
        key = (name or self.opt.default_material).upper()
        if key not in self.materials:
            fck = _fck_from_name(key)
            if fck is None:
                self.diag.warning("EXP-W-MATERIAL", f"fck nao reconhecido em '{name}'; usando {self.opt.default_material}",
                                  Source.EXPORTER)
                return self.material(self.opt.default_material)
            cat = self.catalog.get(key)
            if key in self.opt.e_overrides and self.opt.e_overrides[key]:
                e_mpa, src = float(self.opt.e_overrides[key]), "escolha do usuario"
            elif cat and cat.e_secant_mpa:
                e_mpa, src = cat.e_secant_mpa, "CONCRETO.DAT"
            else:
                e_mpa, src = concrete_e_modulus_nbr6118(fck), "NBR 6118 8.2.8"
            self.materials[key] = EMaterial(key, fck, round(e_mpa * 1000, 0), self.opt.concrete_unit_weight, source=src)
        return key

    def circle_section(self, diameter: float, mat: str) -> str:
        name = f"C{_cm(diameter)}-{mat}"
        self.frame_sections.setdefault(name, EFrameSection(name, mat, round(diameter, 4), round(diameter, 4), "Column",
                                                           "Concrete Circle"))
        return name

    def frame_section(self, kind: str, depth: float, width: float, mat: str) -> str:
        prefix = {"Beam": "B", "LB": "LB"}.get(kind, "C")
        name = f"{prefix}{_cm(width)}X{_cm(depth)}-{mat}"
        self.frame_sections.setdefault(name, EFrameSection(name, mat, round(depth, 4), round(width, 4),
                                                           "Beam" if kind == "LB" else kind))
        return name

    def cr_wall_section(self, thickness: float, mat: str) -> str:
        """Parede de viga-parede/outrigger: propriedade fissurada '-CR' (modificadores f/m no template)."""
        name = f"W{_cm(thickness)}-{mat}-CR"
        self.shell_sections.setdefault(name, EShellSection(name, mat, round(thickness, 4), "Wall", "ShellThin"))
        return name

    def shell_section(self, kind: str, thickness: float, mat: str, modeling: str) -> str:
        suffix = "" if kind == "Wall" else ("-SH" if modeling == "ShellThin" else "-M")
        name = f"{'W' if kind == 'Wall' else 'S'}{_cm(thickness)}-{mat}{suffix}"
        self.shell_sections.setdefault(name, EShellSection(name, mat, round(thickness, 4), kind, modeling))
        return name

    # -------------------------------------------------------------- pontos
    def point_for_coord(self, p: Point, key: str | None, stories: tuple[str, ...],
                        preferred_name: str | None = None, dz: float = 0.0) -> str:
        for q, qdz, name in self._by_coord:
            if abs(qdz - dz) <= 1e-6 and q.distance_to(p) <= self.tol:
                self.point_stories[name].update(stories)
                if key:
                    self.node_to_point.setdefault(key, name)
                return name
        if preferred_name and preferred_name not in self.points:
            name = preferred_name
        else:
            while str(self._next_point) in self.points:
                self._next_point += 1
            name = str(self._next_point)
        if name.isdigit():
            self._next_point = max(self._next_point, int(name) + 1)
        self.points[name] = EPoint(name, p.x, p.y, key, (), round(dz, 4))
        self.point_stories[name] = set(stories)
        self._by_coord.append((p, round(dz, 4), name))
        if key:
            self.node_to_point[key] = name
        return name

    # -------------------------------------------------------------- planta
    def add_plan(self, model: StructuralModel, story_names: tuple[str, ...], plan_key: str = "",
                 materials_by_story: dict[str, dict[str, str]] | None = None, name_prefix: str = "",
                 restrain_base: bool = False) -> None:
        """Cria os objetos da planta e os atribui a `story_names` (de baixo para cima)."""
        opt, cfg = self.opt, self.config
        mats = materials_by_story or {}

        def node_key(nid: str) -> str:
            return f"{plan_key}:{nid}" if plan_key else nid

        def point_for_node(nid: str) -> str:
            n = model.node(nid)
            preferred = None if plan_key else (re.sub(r"\D", "", nid) or nid)
            return self.point_for_coord(n.point, node_key(nid), story_names, preferred)

        if opt.include_beams or opt.include_slabs:
            for n in model.structural_nodes():
                point_for_node(n.id)
        skipped = [k for k, on in (("pilares", opt.include_columns), ("vigas", opt.include_beams),
                                   ("lajes", opt.include_slabs), ("cargas", opt.export_loads)) if not on]
        if skipped and (note := f"Elementos nao importados por escolha do usuario: {', '.join(skipped)}") not in self.notes:
            self.notes.append(note)

        def mat_for(story: str, kind: str, explicit: str | None) -> str:
            if explicit:
                return self.material(explicit)
            return self.material(mats.get(story, {}).get(kind))

        # ------------------------------------- vigas-parede (outrigger / LB em casca) e divisao vertical
        pol = cfg.policy
        heights = [st.height for st in self.stories if st.name in story_names and st.height > 0]
        h_min = min(heights) if heights else 0.0
        shell_segs: dict[tuple[str, int], object] = {}
        if opt.include_beams and h_min > 0:
            # diagonais de pavimento rigido/treliça (vigas inclinadas PSUP/PINF em X ou V, sobrepostas em planta):
            # o escritorio modela o vao como parede -CR (GT L-23/L-46: W60-C70-CR)
            def dfs_range(b_):
                d_ = [v for v in ((b_.tqs_attrs or {}).get("dfs_nodes") or []) if v is not None]
                return (max(d_) - min(d_)) / 100.0 if len(d_) >= 2 else 0.0
            incl = {bid: b_ for bid, b_ in model.beams.items() if (b_.tqs_attrs or {}).get("inclined")
                    and dfs_range(b_) >= 1.0}
            plan_use: dict[frozenset, set[str]] = {}
            for bid, b_ in incl.items():
                for sg in b_.segments:
                    plan_use.setdefault(frozenset((sg.start_node_id, sg.end_node_id)), set()).add(bid)
            braces = {bid for ids in plan_use.values() if len(ids) > 1 for bid in ids}
            seen_brace: set[frozenset] = set()
            for beam in model.beams.values():
                title = str((beam.tqs_attrs or {}).get("title") or "")
                for k, seg in enumerate(beam.segments, start=1):
                    if beam.id in braces:
                        key_ = frozenset((seg.start_node_id, seg.end_node_id))
                        if key_ in seen_brace:          # o par em X/V ocupa o mesmo vao: uma parede so
                            self.diag.info("EXP-I-BRACE-MERGED", f"{plan_key or 'planta'}: diagonal {beam.id} trecho {k} "
                                           "no mesmo vao de outra: uma parede -CR so", Source.EXPORTER, refs=(beam.id,))
                            shell_segs[(beam.id, k)] = None
                            continue
                        seen_brace.add(key_)
                        shell_segs[(beam.id, k)] = replace(seg, depth=max(seg.depth, h_min))
                    elif seg.depth >= pol.shell_beam_min_depth or title.upper().startswith("OUT"):
                        shell_segs[(beam.id, k)] = seg
        levels: list[float] = []                       # dz abaixo do topo do pavimento, decrescente
        if shell_segs:
            mand = {round(sg.depth, 3) for sg in shell_segs.values() if sg is not None and sg.depth < h_min - pol.level_merge}
            n = max(pol.outrigger_wall_divisions, pol.wall_vertical_divisions)
            unif = {round(h_min * i / n, 3) for i in range(1, n)}
            levels = sorted(mand | {u for u in unif if all(abs(u - m) >= pol.level_merge for m in mand)}, reverse=True)
            self.notes.append(f"{plan_key or 'planta'}: {len(shell_segs)} trecho(s) de viga-parede (-CR); paredes do "
                              f"pavimento divididas na vertical em {len(levels) + 1} faixas (dz {levels})")
        elif pol.wall_vertical_divisions > 1 and h_min > 0:
            n = pol.wall_vertical_divisions
            levels = sorted({round(h_min * i / n, 3) for i in range(1, n)}, reverse=True)

        def bands(top_dz_limit: float | None = None) -> list[tuple[float | None, float]]:
            """Faixas (dz_baixo, dz_cima); dz_baixo None = pavimento de baixo. top_dz_limit: so faixas acima disso."""
            lv = [x for x in levels if top_dz_limit is None or x < top_dz_limit - 1e-6]
            lows: list[float | None] = [top_dz_limit if top_dz_limit is not None else None] + lv
            highs = lv + [0.0]
            return list(zip(lows, highs))

        def add_panel(name: str, pa: Point, pb: Point, assigns, source: str, top_dz_limit: float | None = None):
            bs = bands(top_dz_limit)
            for j, (lo, hi) in enumerate(bs, start=1):
                if lo is None:
                    a0 = self.point_for_coord(pa, None, story_names)
                    b0 = self.point_for_coord(pb, None, story_names)
                    fl = (1, 1)
                else:
                    a0 = self.point_for_coord(pa, None, story_names, dz=lo)
                    b0 = self.point_for_coord(pb, None, story_names, dz=lo)
                    fl = (0, 0)
                a1 = self.point_for_coord(pa, None, story_names, dz=hi)
                b1 = self.point_for_coord(pb, None, story_names, dz=hi)
                nm = name if len(bs) == 1 else f"{name}-v{j}"
                self.areas.append(EArea(nm, "PANEL", (a0, b0, b1, a1), assigns, source,
                                        None if (lo is None and hi == 0.0) else fl + (0, 0)))
                if lo is None:
                    base_points.update((a0, b0))

        # ---------------------------------------------------- pilares/paredes
        base_points: set[str] = set()
        for col in (model.columns.values() if opt.include_columns else ()):
            oname = f"{name_prefix}{ascii_name(col.name)}"
            if col.kind_hint == ColumnKind.WALL:
                if not col.axes:
                    self.diag.error("EXP-E-WALL-NO-AXES", f"Pilar {col.id} sem linhas de eixo; nao exportado",
                                    Source.EXPORTER, refs=(col.id,))
                    continue
                legs = list(col.axes)
                labels = self._leg_labels(col, legs) if opt.assign_piers else [None] * len(legs)
                pieces = []
                for seg, lab in zip(legs, labels):
                    for pa, pb, th in (_split_at_nodes(seg, model, self.tol, self.cut_index, cfg.policy.wall_cut_min_spacing)
                                       if opt.split_walls_at_nodes
                                       else [(seg.start, seg.end, seg.thickness)]):
                        pieces.append((pa, pb, th, lab))
                pieces, trimmed = _trim_stubs(pieces, model, self.tol, cfg.tolerances.trim_wall_stub_max)
                for t in trimmed:
                    self.notes.append(f"{plan_key or 'planta'}: toco de parede {col.id} de {t:.2f} m sem no eliminado")
                for pa, pb, _, _ in pieces:
                    if pa.distance_to(pb) < cfg.policy.wall_sliver_warn:
                        self.diag.warning("EXP-W-WALL-SLIVER", f"{plan_key or 'planta'}: parede {col.id} com painel de "
                                          f"{pa.distance_to(pb) * 100:.0f} cm (corte de outro piso/no muito proximo); "
                                          "mantido - conferir", Source.EXPORTER, refs=(col.id,))
                for k, (pa, pb, thick, pier) in enumerate(pieces, start=1):
                    if pier and pier not in self.piers:
                        self.piers.append(pier)
                    assigns = tuple(EAssign(s, self.shell_section("Wall", thick, mat_for(s, "pilares", col.fck), "ShellThin"), pier)
                                    for s in story_names)
                    name = f"{oname}-{k}" if len(pieces) > 1 else oname
                    add_panel(name, pa, pb, assigns, col.id)
            else:
                dec = cfg.tolerances.rounding_decimals
                c = Point(round(col.centroid.x, dec), round(col.centroid.y, dec))
                p = self.point_for_coord(c, None, story_names)
                dupc = self._beam_at.get((plan_key, "col", p))
                if dupc is not None:
                    self.diag.warning("EXP-W-COLUMN-DUPLICATE", f"{plan_key or 'planta'}: pilar {col.id} com o mesmo centro "
                                      f"de {dupc} (pilares sobrepostos no TQS; o ETABS so aceita um): nao exportado",
                                      Source.EXPORTER, refs=(col.id,))
                    continue
                self._beam_at[(plan_key, "col", p)] = oname
                sec_geom = col.section
                if isinstance(sec_geom, CircleSection):
                    assigns = tuple(EAssign(s, self.circle_section(sec_geom.diameter, mat_for(s, "pilares", col.fck)))
                                    for s in story_names)
                    self.frames.append(EFrame(oname, "COLUMN", p, p, assigns, 0.0, 5, "", col.id))
                    base_points.add(p)
                    continue
                if isinstance(sec_geom, RectSection):
                    D, B, angle = etabs_column_rect(sec_geom.length, sec_geom.width, sec_geom.angle_deg)
                    dims = (D, B)
                else:
                    side = math.sqrt(col.area)
                    dims = (side, side)
                    angle = 0.0
                    self.diag.warning("EXP-W-POLY-FRAME", f"Pilar {col.id} poligonal como frame: secao quadrada equivalente",
                                      Source.EXPORTER, refs=(col.id,))
                assigns = tuple(EAssign(s, self.frame_section("Column", dims[0], dims[1], mat_for(s, "pilares", col.fck)))
                                for s in story_names)
                self.frames.append(EFrame(oname, "COLUMN", p, p, assigns, angle, 5, "", col.id))
                base_points.add(p)
        if restrain_base:
            for p in sorted(base_points, key=lambda s: (len(s), s)):
                self.restraints.append(ERestraint(p, opt.base_story_name, opt.base_restraint))

        # ---------------------------------------------------------- vigas
        pol = cfg.policy

        def unit_vec(a: Point, b: Point):
            L = a.distance_to(b)
            return ((b.x - a.x) / L, (b.y - a.y) / L) if L > 1e-12 else None

        def wall_axis_at(col, pt: Point):
            """Eixo da parede mais proximo do ponto (o no de apoio da viga)."""
            best = None
            for ax in col.axes:
                ux, uy = ax.end.x - ax.start.x, ax.end.y - ax.start.y
                L = math.hypot(ux, uy)
                if L < 1e-9:
                    continue
                t = min(max(((pt.x - ax.start.x) * ux + (pt.y - ax.start.y) * uy) / (L * L), 0.0), 1.0)
                d = pt.distance_to(Point(ax.start.x + ux * t, ax.start.y + uy * t))
                if best is None or d < best[0]:
                    best = (d, ax)
            return best[1] if best else None

        def angle_deg(u, v) -> float:
            c = abs(u[0] * v[0] + u[1] * v[1])
            return math.degrees(math.acos(min(1.0, c)))

        def end_info(beam, node_id: str, inward: Point):
            """('wall', col, ang) | ('frame', col, 0) | ('beam', outra, ang) | ('free', None, 0)."""
            pt = model.node(node_id).point
            u = unit_vec(pt, inward)
            sups = [x for x in beam.supports if x.node_id == node_id]
            for x in sups:
                if x.kind == SupportKind.COLUMN and x.ref_id in model.columns:
                    col = model.columns[x.ref_id]
                    if col.kind_hint == ColumnKind.WALL and col.axes and u:
                        ax = wall_axis_at(col, pt)
                        return ("wall", col, angle_deg(u, unit_vec(ax.start, ax.end)) if ax else 90.0)
                    return ("frame", col, 0.0)
            for x in sups:
                if x.kind == SupportKind.ON_BEAM and x.ref_id in model.beams and u:
                    other = model.beams[x.ref_id]
                    ang = 90.0
                    for sg in other.segments:
                        if node_id in (sg.start_node_id, sg.end_node_id):
                            v = unit_vec(model.node(sg.start_node_id).point, model.node(sg.end_node_id).point)
                            if v:
                                ang = min(ang, angle_deg(u, v))
                    return ("beam", other, ang)
            return ("free", None, 0.0)

        seg_at: dict[str, list] = {}
        for b_ in model.beams.values():
            for sg in b_.segments:
                seg_at.setdefault(sg.start_node_id, []).append((b_.id, sg))
                seg_at.setdefault(sg.end_node_id, []).append((b_.id, sg))

        def wall_end_ok(beam, info, far_idx: int) -> bool:
            """Extremidade em parede (perpendicular) so articula se a viga nao continua alem da outra ponta:
            nos modelos do escritorio, parede + viga que segue colinear (ou pilar-frame) na outra ponta = 3-5%
            articuladas; parede + apoio em viga (T) = 97%; parede + parede = 80%."""
            if info[0] != "wall" or pol.wall_release_if_continuous:
                return True
            seg = beam.segments[far_idx]
            far = seg.end_node_id if far_idx == -1 else seg.start_node_id
            near = seg.start_node_id if far_idx == -1 else seg.end_node_id
            u = unit_vec(model.node(near).point, model.node(far).point)
            fi = end_info(beam, far, model.node(near).point)
            if fi[0] == "frame":
                return False
            # cruzamento no meio do caminho: outra viga passa pelo no (continua dos dois lados) -> no ETABS do
            # escritorio a barra junto a parede termina ali e segue colinear (3% articuladas)
            mids = [sg.end_node_id for sg in beam.segments[:-1]]
            for n in mids:
                for bid in {b for b, _ in seg_at.get(n, ())} - {beam.id}:
                    if sum(1 for b, _ in seg_at.get(n, ()) if b == bid) >= 2:
                        return False
            if fi[0] in ("wall",) or not u:
                return True
            if fi[0] == "beam" and fi[2] > pol.collinear_angle_tol:
                return True                                   # apoiada em viga (T)
            for bid, sg in seg_at.get(far, ()):
                if bid == beam.id:
                    continue
                v = unit_vec(model.node(sg.start_node_id).point, model.node(sg.end_node_id).point)
                if v and angle_deg(u, v) <= pol.collinear_angle_tol:
                    return False                              # continua colinear em outra viga
            return True

        def office_release(info) -> bool:
            kind, _, ang = info
            if kind == "wall":
                return ang > pol.release_wall_angle            # chega na casca a mais de 45 graus do plano
            if kind == "beam":
                return ang > pol.collinear_angle_tol           # viga sobre viga (nao continuacao colinear)
            return False

        rules = opt.release_rules
        for (bid, k), seg in shell_segs.items():
            if seg is None:
                continue
            beam = model.beams[bid]
            pa_, pb_ = model.node(seg.start_node_id).point, model.node(seg.end_node_id).point
            if pa_.distance_to(pb_) < self.tol:
                continue
            from ...domain.elements import AxisSegment as _Ax
            pieces = _split_at_nodes(_Ax(pa_, pb_, seg.width), model, self.tol, self.cut_index, pol.wall_cut_min_spacing)
            full = seg.depth >= h_min - pol.level_merge
            mat_s = {s: mat_for(s, "vigas", None) for s in story_names}
            assigns = tuple(EAssign(s, self.cr_wall_section(seg.width, mat_s[s])) for s in story_names)
            base = f"{name_prefix}{ascii_name(beam.name)}" + (f"-{k}" if len(beam.segments) > 1 else "")
            for q, (qa, qb, _) in enumerate(pieces, start=1):
                add_panel(base if len(pieces) == 1 else f"{base}-{q}", qa, qb, assigns, beam.id,
                          None if full else round(seg.depth, 3))
            for nid in (seg.start_node_id, seg.end_node_id):
                for x in beam.supports:
                    if x.node_id == nid and x.kind == SupportKind.COLUMN and x.ref_id in model.columns \
                            and model.columns[x.ref_id].kind_hint == ColumnKind.COLUMN and not full:
                        self.diag.warning("EXP-W-SHELL-BEAM-FRAME", f"{plan_key or 'planta'}: viga-parede {beam.id} "
                                          f"apoiada no pilar-frame {x.ref_id}: a borda inferior nao tem no no pilar "
                                          "(conferir a ligacao)", Source.EXPORTER, refs=(beam.id, x.ref_id))
            self.diag.info("EXP-I-SHELL-BEAM", f"{plan_key or 'planta'}: {beam.id} trecho {k} ({_cm(seg.width)}x"
                           f"{_cm(seg.depth)}) modelado como parede -CR (sem pier)", Source.EXPORTER, refs=(beam.id,))
        for beam in (model.beams.values() if opt.include_beams else ()):
            multi = len(beam.segments) > 1
            for k, seg in enumerate(beam.segments, start=1):
                if (beam.id, k) in shell_segs:
                    continue
                if seg.depth <= 0 or seg.width <= 0:
                    self.diag.error("EXP-E-BEAM-SECTION", f"{beam.id} trecho {k} sem secao; nao exportado",
                                    Source.EXPORTER, refs=(beam.id,))
                    continue
                if point_for_node(seg.start_node_id) == point_for_node(seg.end_node_id):
                    self.diag.warning("EXP-W-BEAM-ZERO", f"{plan_key or 'planta'}: {beam.id} trecho {k} de comprimento "
                                      "zero (nos coincidentes) nao exportado (o ETABS o criaria sem secao)",
                                      Source.EXPORTER, refs=(beam.id,))
                    continue
                pa_, pb_ = model.node(seg.start_node_id).point, model.node(seg.end_node_id).point
                info_i = end_info(beam, seg.start_node_id, pb_)
                info_j = end_info(beam, seg.end_node_id, pa_)
                # LB: as duas extremidades em parede e vao livre / altura < lb_span_depth_max (ACI 318)
                is_lb = False
                if info_i[0] == "wall" and info_j[0] == "wall":
                    clear = pa_.distance_to(pb_)
                    for inf in (info_i, info_j):
                        if inf[2] > 45.0:                     # chega perpendicular: desconta meia espessura
                            ax = wall_axis_at(inf[1], pa_ if inf is info_i else pb_)
                            clear -= (ax.thickness / 2) if ax else 0.0
                    is_lb = clear / seg.depth < pol.lb_span_depth_max
                parts = []
                # viga ligando duas paredes (pelas 2 extremidades) trabalha como portico/ligacao: continua.
                # (modelos do escritorio: NT 9/13 articuladas com 1 extremidade em parede, 4/6 continuas com 2)
                both_walls = info_i[0] == "wall" and info_j[0] == "wall"
                if rules == "office" and not is_lb and not (both_walls and pol.wall_to_wall_continuous):
                    if k == 1 and office_release(info_i) and wall_end_ok(beam, info_i, -1):
                        parts += ["M2I", "M3I"]
                    if k == len(beam.segments) and office_release(info_j) and wall_end_ok(beam, info_j, 0):
                        parts += ["M2J", "M3J"]
                if rules in ("office", "tqs") and (opt.apply_releases or rules == "tqs"):
                    if beam.release_start and k == 1 and "M3I" not in parts:
                        parts += ["M2I", "M3I"]
                    if beam.release_end and k == len(beam.segments) and "M3J" not in parts:
                        parts += ["M2J", "M3J"]
                rel = " ".join(parts)
                name = f"{name_prefix}{ascii_name(beam.name)}" + (f"-{k}" if multi else "")
                pi_, pj_ = point_for_node(seg.start_node_id), point_for_node(seg.end_node_id)
                dup = self._beam_at.get((plan_key, frozenset((pi_, pj_))))
                if dup is not None:
                    self.diag.warning("EXP-W-BEAM-DUPLICATE", f"{plan_key or 'planta'}: {name} sobre o mesmo trecho de "
                                      f"{dup} (vigas sobrepostas no TQS; o ETABS so aceita uma): nao exportada",
                                      Source.EXPORTER, refs=(beam.id,))
                    continue
                self._beam_at[(plan_key, frozenset((pi_, pj_)))] = name
                kind_sec = "LB" if is_lb else "Beam"
                assigns = tuple(EAssign(s, self.frame_section(kind_sec, seg.depth, seg.width, mat_for(s, "vigas", None)))
                                for s in story_names)
                self.frames.append(EFrame(name, "BEAM", point_for_node(seg.start_node_id), point_for_node(seg.end_node_id),
                                          assigns, 0.0, opt.beam_cardinal_point, rel, beam.id))
        if rules != "tqs" and not opt.apply_releases and any(b.release_start or b.release_end for b in model.beams.values()):
            note = ("ARE/ARD do TQS nao aplicados (etabs.apply_releases = false); releases pelas regras do "
                    "escritorio (viga sobre viga, chegada em parede a mais de 45 graus).")
            if note not in self.notes:
                self.notes.append(note)

        # ------------------------------------- guarda: cascas de parede lado a lado (proibido)
        allax = [(c.id, ax) for c in model.columns.values() if c.kind_hint == ColumnKind.WALL for ax in c.axes]
        side: set[tuple[str, str]] = set()
        for i in range(len(allax)):
            ci, a1 = allax[i]
            u = (a1.end.x - a1.start.x, a1.end.y - a1.start.y)
            L1 = math.hypot(*u)
            if L1 < 1e-9:
                continue
            u = (u[0] / L1, u[1] / L1)
            for j in range(i + 1, len(allax)):
                cj, a2 = allax[j]
                v = (a2.end.x - a2.start.x, a2.end.y - a2.start.y)
                L2 = math.hypot(*v)
                if L2 < 1e-9 or abs(u[0] * v[1] - u[1] * v[0]) / L2 > 1e-3:
                    continue
                off = abs((a2.start.x - a1.start.x) * u[1] - (a2.start.y - a1.start.y) * u[0])
                if off <= self.tol or off >= (a1.thickness + a2.thickness) / 2 - self.tol:
                    continue                    # colineares (mesma linha) ou sem sobreposicao de espessura
                t0 = sorted(((a2.start.x - a1.start.x) * u[0] + (a2.start.y - a1.start.y) * u[1],
                             (a2.end.x - a1.start.x) * u[0] + (a2.end.y - a1.start.y) * u[1]))
                if min(t0[1], L1) - max(t0[0], 0.0) > 0.10:
                    side.add(tuple(sorted((ci, cj))))
        for ci, cj in sorted(side):
            self.diag.warning("EXP-W-WALL-SIDE-BY-SIDE", f"{plan_key or 'planta'}: cascas paralelas sobrepostas em planta "
                              f"({ci} x {cj}): duas paredes lado a lado - conferir (o escritorio usa uma so)",
                              Source.EXPORTER, refs=(ci, cj))

        # ---------------------------------------------------------- lajes
        wall_axes = [ax for c in model.columns.values() if c.kind_hint == ColumnKind.WALL for ax in c.axes]

        def on_wall(pt: Point) -> bool:
            for ax in wall_axes:
                ux, uy = ax.end.x - ax.start.x, ax.end.y - ax.start.y
                L = math.hypot(ux, uy)
                if L < 1e-9:
                    continue
                wx, wy = pt.x - ax.start.x, pt.y - ax.start.y
                t = (wx * ux + wy * uy) / L
                if abs(wx * uy - wy * ux) / L <= max(self.tol, ax.thickness / 2) and -self.tol <= t <= L + self.tol:
                    return True
            return False

        core_slabs: list[str] = []
        # linhas de apoio para a subdivisao das lajes (vigas, incluindo as em casca, e eixos de parede)
        split_sup: list = []
        if cfg.policy.slab_subdivision == "office":
            for bm in model.beams.values():
                for sg in bm.segments:
                    a_, b_ = model.node(sg.start_node_id).point, model.node(sg.end_node_id).point
                    split_sup.append(((a_.x, a_.y), (b_.x, b_.y), sg.width))
            split_sup += [((ax.start.x, ax.start.y), (ax.end.x, ax.end.y), ax.thickness) for ax in wall_axes]
        split_opt = SplitOptions(tol=self.tol, max_convex_vertices=cfg.policy.slab_max_convex_vertices,
                                 min_piece_area=cfg.policy.slab_min_piece_area,
                                 min_piece_width=cfg.policy.slab_min_piece_width,
                                 reflex_cuts=cfg.policy.slab_reflex_cuts, jog_max=cfg.policy.slab_jog_max,
                                 max_vertices=cfg.policy.slab_max_vertices,
                                 inclined_cuts=cfg.policy.slab_inclined_cuts)
        split_stats: Counter = Counter()
        reg_dA = [0.0, 0.0]                        # variacao de area pela regularizacao, area original
        split_slabs = 0
        for slab in (model.slabs.values() if opt.include_slabs else ()):
            modeling = "Membrane" if (slab.is_stair and cfg.policy.stair_area_type == "membrane") else "ShellThin"
            if cfg.policy.core_slab_membrane and wall_axes and not slab.is_stair:
                ring = [model.node(e.start_node_id).point for e in slab.edges]
                pol = cfg.policy
                if abs(polygon_area_signed(ring)) <= pol.core_slab_max_area:
                    per = on_len = 0.0
                    long_open = False
                    for p, q in zip(ring, ring[1:] + ring[:1]):
                        L = p.distance_to(q)
                        k = max(2, int(L / 0.1))
                        f = sum(on_wall(Point(p.x + (q.x - p.x) * i / k, p.y + (q.y - p.y) * i / k))
                                for i in range(k + 1)) / (k + 1)
                        per += L
                        on_len += f * L
                        if (1 - f) * L > pol.core_slab_max_open_edge:
                            long_open = True
                    if per > 0 and on_len / per >= pol.core_slab_min_wall_fraction and not long_open:
                        modeling = "Membrane"
                        core_slabs.append(slab.id)
            keyholes: list[tuple[str, ...]] = []
            raw = tuple(point_for_node(e.start_node_id) for e in slab.edges)
            rings = split_ring(insert_touching(raw, {q: (self.points[q].x, self.points[q].y) for q in raw}, self.tol))
            if len(rings) > 1:
                # laco de orientacao contraria ao principal = "dobra" do contorno: sobrepoe a laje -> descartado
                def _sa(r):
                    return sum(self.points[r[i - 1]].x * self.points[r[i]].y - self.points[r[i]].x * self.points[r[i - 1]].y
                               for i in range(len(r))) / 2
                main = max(rings, key=lambda r: abs(_sa(r)))
                keep = [r for r in rings if r is main or _sa(r) * _sa(main) > 0]
                inv = [r for r in rings if r not in keep]
                if inv:
                    # laco invertido = furo ligado ao contorno externo por um "corte" (contorno em fechadura):
                    # vira OPENING da laje (area liquida igual a do TQS)
                    keyholes.extend(inv)
                    self.diag.info("EXP-I-SLAB-KEYHOLE", f"{plan_key or 'planta'}: {slab.id} contorno em fechadura: "
                                   f"{len(inv)} furo(s) ({', '.join(f'{abs(_sa(r)):.2f}' for r in inv)} m2) exportado(s) "
                                   "como abertura", Source.EXPORTER, refs=(slab.id,))
                rings = keep
                # lascas da pinca (contorno do TQS que se toca): triangulo ou < area minima -> descartadas
                flaps = [r for r in rings if r is not main and (len(set(r)) <= 3 or abs(_sa(r)) < cfg.policy.slab_min_piece_area)]
                if flaps:
                    self.diag.warning("EXP-W-SLAB-SLIVER-DROPPED", f"{plan_key or 'planta'}: {slab.id} contorno se toca e "
                                      f"deixa {len(flaps)} lasca(s) ({', '.join(f'{abs(_sa(r)):.2f}' for r in flaps)} m2, "
                                      "triangulo/menor que a area minima): descartada(s)", Source.EXPORTER, refs=(slab.id,))
                    rings = [r for r in rings if not any(r is f for f in flaps)]
            if keyholes and len(rings) == 1:
                # anel (ex. varanda curva em volta da torre): em vez de contorno externo + abertura, o anel e aberto
                # em duas metades simples por um segundo corte radial; cada metade e subdividida normalmente
                halves = _open_ring(rings[0], keyholes, {q: (self.points[q].x, self.points[q].y)
                                                        for r_ in rings + keyholes for q in r_})
                if halves:
                    rings = halves
                    keyholes = []
                    self.diag.info("EXP-I-SLAB-RING-OPENED", f"{plan_key or 'planta'}: {slab.id} em anel: aberta em "
                                   "2 metades por corte radial (sem abertura; area igual a do TQS)", Source.EXPORTER,
                                   refs=(slab.id,))
            if not rings:
                self.diag.error("EXP-E-SLAB", f"{slab.id} com menos de 3 vertices; nao exportada", Source.EXPORTER,
                                refs=(slab.id,))
                continue
            sname = f"{name_prefix}{ascii_name(slab.name)}"
            if len(rings) > 1:
                self.diag.info("EXP-I-SLAB-SPLIT", f"{plan_key or 'planta'}: {slab.id} com contorno que se toca em um "
                               f"ponto: exportada como {len(rings)} lajes simples (mesma area)", Source.EXPORTER,
                               refs=(slab.id,))
            assigns = tuple(EAssign(s, self.shell_section("Slab", slab.thickness, mat_for(s, "lajes", None), modeling))
                            for s in story_names)
            panels: list[tuple[str, ...]] = []
            for pts in rings:
                xy = [Point(self.points[q].x, self.points[q].y) for q in pts]
                if ring_self_intersects(xy) and len(pts) > 4:
                    # bico do TQS (vertice que passa do apoio e volta, ex.: no do pilar fora da face): tirar UM vertice
                    # se isso desfaz o cruzamento com pouca mudanca de area (pequena simplificacao, com log)
                    A0 = abs(polygon_area_signed(xy))
                    best = None
                    n_ = len(pts)
                    combos = [(k,) for k in range(n_)]
                    combos += [(i, j) for i in range(n_) for j in range(i + 1, n_)] if n_ > 5 else []
                    for ks in combos:                       # 1 vertice; se nao basta, 2 (bico dos dois lados)
                        if best is not None and len(ks) > len(best[0]):
                            break
                        xy2 = [q for i_, q in enumerate(xy) if i_ not in ks]
                        if ring_self_intersects(xy2):
                            continue
                        dA = abs(abs(polygon_area_signed(xy2)) - A0)
                        if A0 > 0 and dA / A0 <= 0.02 and (best is None or dA < best[1]):
                            best = (ks, dA)
                    if best is not None:
                        ks = best[0]
                        self.diag.warning("EXP-W-SLAB-SPIKE-REMOVED", f"{plan_key or 'planta'}: {slab.id} contorno se cruzava "
                                          "(vertice que passa do apoio e volta: " + ", ".join(f"({xy[k].x:.2f}, {xy[k].y:.2f})"
                                                                                               for k in ks)
                                          + f"): {len(ks)} vertice(s) retirado(s), area {best[1]:.3f} m2 diferente",
                                          Source.EXPORTER, refs=(slab.id,))
                        pts = tuple(q for i_, q in enumerate(pts) if i_ not in ks)
                        xy = [q for i_, q in enumerate(xy) if i_ not in ks]
                if ring_self_intersects(xy):
                    un = _untangle([(q.x, q.y) for q in xy], cfg.policy.slab_min_piece_area)
                    if un is not None:
                        main_lp, dropped = un
                        pts = tuple(dict.fromkeys(self.point_for_coord(Point(round(x, 4), round(y, 4)), None, story_names)
                                                  for x, y in main_lp))
                        xy = [Point(self.points[q].x, self.points[q].y) for q in pts]
                    if un is not None and len(pts) >= 3 and not ring_self_intersects(xy):
                        self.diag.warning("EXP-W-SLAB-UNTANGLED", f"{plan_key or 'planta'}: contorno da laje se cruzava: "
                                          f"cortado no cruzamento, laco(s) descartado(s) de "
                                          f"{', '.join(f'{a_:.2f}' for a_ in dropped)} m2 (bico do contorno do TQS). "
                                          f"ETABS: area '{sname}'; TQS: laje {slab.id} da planta {plan_key or '-'}",
                                          Source.EXPORTER, refs=(slab.id,))
                    else:
                        self.diag.error("EXP-E-SLAB-SELF-INTERSECT", f"{plan_key or 'planta'}: contorno da laje se cruza e nao "
                                        "foi possivel simplificar mantendo a geometria (o ETABS recusa) - verificar. "
                                        f"ETABS: area '{sname}'; TQS: laje {slab.id} da planta {plan_key or '-'}",
                                        Source.EXPORTER, refs=(slab.id,))
                        panels.append(pts)
                        continue
                if split_sup is not None and cfg.policy.slab_subdivision == "office" and not slab.is_stair:
                    # laje em fechadura (anel em volta de furo, ex. varanda curva): o corte segue o furo, que pode ser
                    # inclinado -> corte inclinado liberado so nesta laje
                    sr = subdivide([(q.x, q.y) for q in xy], split_sup,
                                   replace(split_opt, inclined_cuts="any") if keyholes else split_opt)
                    if sr.jogs:
                        split_stats["degraus achatados"] += sr.jogs
                        reg_dA[0] += sr.area_after - sr.area_before
                        reg_dA[1] += sr.area_before
                    if len(sr.pieces) > 1 or sr.jogs:
                        mapped = [tuple(self.point_for_coord(Point(round(x, 4), round(y, 4)), None, story_names)
                                        for x, y in pc) for pc in sr.pieces]
                        bad = [m_ for m_ in mapped if len(set(m_)) < 3 or ring_self_intersects(
                            [Point(self.points[q].x, self.points[q].y) for q in m_])
                            or concave_quad([(self.points[q].x, self.points[q].y) for q in m_])]
                        if bad:
                            self.diag.warning("EXP-W-SLAB-SUBDIV-REVERTED", f"{plan_key or 'planta'}: {slab.id} subdivisao "
                                              f"gerou {len(bad)} painel(is) invalido(s) apos casar os pontos: exportada "
                                              "com o contorno do TQS", Source.EXPORTER, refs=(slab.id,))
                            panels.append(pts)
                            continue
                        split_slabs += 1
                        split_stats.update(sr.cuts)
                        panels.extend(mapped)
                        continue
                panels.append(pts)
            if keyholes and len(panels) > 1:
                # fechadura subdividida: painel dentro do furo sobreporia as lajes do miolo -> sai; a abertura so fica
                # se algum painel restante ainda atravessar o furo
                holes_xy = [[Point(self.points[q].x, self.points[q].y) for q in kh] for kh in keyholes]

                def _cent(ids):
                    pp = [self.points[q] for q in dict.fromkeys(ids)]
                    return Point(sum(p_.x for p_ in pp) / len(pp), sum(p_.y for p_ in pp) / len(pp))
                inside = [pn for pn in panels if any(point_in_polygon(_cent(pn), h) for h in holes_xy)]
                # painel retirado com vertice fora do furo (> 5 cm): parte dele era laje de verdade -> aviso (nao some
                # area em silencio)
                # painel retirado que passa da borda do furo: recortado pelo furo, a parte de fora fica (laje real)
                recut, lost = [], 0.0
                for pn in inside:
                    pxy = [Point(self.points[q].x, self.points[q].y) for q in dict.fromkeys(pn)]
                    if _area_outside(pxy, holes_xy) < 0.05:
                        continue
                    rest = [[(p_.x, p_.y) for p_ in pxy]]
                    for h in holes_xy:
                        nxt = []
                        for r_ in rest:
                            pcs = _subtract(r_, [(p_.x, p_.y) for p_ in h])
                            nxt.extend(pcs if pcs is not None else [r_])
                        rest = nxt
                    rest = [r_ for r_ in rest if not any(point_in_polygon(
                        Point(sum(x for x, _ in r_) / len(r_), sum(y for _, y in r_) / len(r_)), h) for h in holes_xy)]
                    mp = self._map_pieces(rest, story_names) if rest else None
                    if mp:
                        recut.extend(mp)
                    else:
                        lost += _area_outside(pxy, holes_xy)
                if recut:
                    self.diag.info("EXP-I-SLAB-KEYHOLE-RECUT", f"{plan_key or 'planta'}: {slab.id} em fechadura: "
                                   f"{len(recut)} painel(is) recortado(s) na borda do furo (a parte fora do furo fica)",
                                   Source.EXPORTER, refs=(slab.id,))
                if lost > 0.5:
                    self.diag.warning("EXP-W-SLAB-KEYHOLE-STRADDLE", f"{plan_key or 'planta'}: {slab.id} em fechadura: "
                                      f"~{lost:.1f} m2 de laje fora do furo nao puderam ser recortados - conferir a "
                                      "area da laje no ETABS", Source.EXPORTER, refs=(slab.id,))
                if inside:
                    panels = [pn for pn in panels if pn not in inside] + recut
                    still = [kh for kh, h in zip(keyholes, holes_xy) if any(
                        point_in_polygon(_cent(pn), h) or any(point_in_polygon(Point(self.points[q].x, self.points[q].y), h)
                                                              and q not in kh for q in pn) for pn in panels)]
                    self.diag.info("EXP-I-SLAB-KEYHOLE-SPLIT", f"{plan_key or 'planta'}: {slab.id} em fechadura subdividida: "
                                   f"{len(inside)} painel(is) dentro do furo retirado(s) (evita laje sobreposta ao miolo)"
                                   + "; abertura dispensada (o anel ja contorna o furo)", Source.EXPORTER, refs=(slab.id,))
                    # a abertura do ETABS corta tambem as lajes do miolo: com o anel ja subdividido ela sai
                    keyholes = []
            for r, pts in enumerate(panels, start=1):
                xy = [(self.points[q].x, self.points[q].y) for q in pts]
                if concave_quad(xy):
                    # o ETABS recusa area de 4 nos concava: no ponto medio do maior lado (geometria inalterada)
                    i = max(range(4), key=lambda k: (xy[(k + 1) % 4][0] - xy[k][0]) ** 2 + (xy[(k + 1) % 4][1] - xy[k][1]) ** 2)
                    mid = Point(round((xy[i][0] + xy[(i + 1) % 4][0]) / 2, 4), round((xy[i][1] + xy[(i + 1) % 4][1]) / 2, 4))
                    pts = pts[:i + 1] + (self.point_for_coord(mid, None, story_names),) + pts[i + 1:]
                    self.diag.info("EXP-I-SLAB-CONCAVE-QUAD", f"{plan_key or 'planta'}: {slab.id} e quadrilatero concavo "
                                   "(o ETABS nao cria): ponto intermediario no maior lado, geometria inalterada",
                                   Source.EXPORTER, refs=(slab.id,))
                # painel triangular (ou quase): tratado depois das cargas em _merge_triangles
                self.areas.append(EArea(sname if len(panels) == 1 else f"{sname}-{r}", "FLOOR", pts, assigns, slab.id))
            for k, hpts in enumerate(keyholes, start=1):
                self.areas.append(EArea(f"{sname}-K{k}", "OPENING", hpts,
                                        tuple(EAssign(s, "") for s in story_names), slab.id))
            for k, hole in enumerate(slab.holes, start=1):
                hpts = tuple(self.point_for_coord(p, None, story_names) for p in hole)
                hpts = tuple(q for i_, q in enumerate(hpts) if q != hpts[i_ - 1])   # sem ponto repetido / fechamento
                hxy = {q: (self.points[q].x, self.points[q].y) for q in hpts}
                loops = _simple_loops(_insert_touching(hpts, hxy))   # furo que toca a si mesmo: um laco por abertura
                if len(loops) > 1:
                    self.diag.info("EXP-I-OPENING-SPLIT", f"{plan_key or 'planta'}: abertura {k} de {slab.id} toca a si "
                                   f"mesma; dividida em {len(loops)} aberturas (o ETABS recusa contorno com ponto repetido)",
                                   Source.EXPORTER, refs=(slab.id,))
                clean = []
                for lp in loops:
                    lp = _clean_ring(list(lp), hxy)            # sem volta sobre a propria linha / vertices alinhados
                    a_ = abs(polygon_area_signed([Point(*hxy[q]) for q in lp])) if len(lp) >= 3 else 0.0
                    if a_ < cfg.policy.opening_min_area:
                        self.diag.info("EXP-I-OPENING-SMALL", f"{plan_key or 'planta'}: abertura {k} de {slab.id} com "
                                       f"{a_:.3f} m2 (furo de passagem) ignorada (< {cfg.policy.opening_min_area} m2)",
                                       Source.EXPORTER, refs=(slab.id,))
                        continue
                    if len(lp) == 4 and concave_quad([hxy[q] for q in lp]):
                        # o ETABS recusa quadrilatero concavo: dois triangulos pela diagonal do vertice reentrante
                        i0 = _reflex_index([hxy[q] for q in lp])
                        clean.append((lp[i0], lp[(i0 + 1) % 4], lp[(i0 + 2) % 4]))
                        clean.append((lp[i0], lp[(i0 + 2) % 4], lp[(i0 + 3) % 4]))
                        self.diag.info("EXP-I-OPENING-CONCAVE", f"{plan_key or 'planta'}: abertura {k} de {slab.id} e "
                                       "quadrilatero concavo: lancada como 2 triangulos (mesma area)", Source.EXPORTER,
                                       refs=(slab.id,))
                        continue
                    clean.append(tuple(lp))
                loops = clean
                for j, lp in enumerate(loops, start=1):
                    self.areas.append(EArea(f"{sname}-O{k}" + (f"-{j}" if len(loops) > 1 else ""), "OPENING", lp,
                                            tuple(EAssign(s, "") for s in story_names), slab.id))

        if split_slabs:
            self.diag.info("EXP-I-SLAB-SUBDIV", f"{plan_key or 'planta'}: {split_slabs} laje(s) subdividida(s) no padrao "
                           f"do escritorio; cortes: " + ", ".join(f"{k} {v}" for k, v in split_stats.most_common())
                           + (f"; contorno levado aos eixos dos apoios: {reg_dA[0]:+.2f} m2 "
                              f"({100 * reg_dA[0] / reg_dA[1]:+.1f}% da area dessas lajes)" if reg_dA[1] else ""),
                           Source.EXPORTER)
        if core_slabs:
            self.diag.warning("EXP-W-CORE-MEMBRANE", f"{plan_key or 'planta'}: lajes cercadas por paredes (nucleo) "
                              f"pre-marcadas como Membrane: {', '.join(core_slabs)} - CONFIRMAR em planta",
                              Source.EXPORTER, refs=tuple(core_slabs))

        # ---------------------------------------------------------- cargas
        if opt.export_loads:
            self._fill_openings(name_prefix, plan_key)
            self._add_loads(model, story_names, name_prefix, plan_key, tuple(core_slabs))
        # ---------------------------------------------------------- lajes triangulares (proibidas no escritorio)
        if cfg.policy.merge_triangular_slabs:
            self._merge_triangles(name_prefix, plan_key)
        else:
            self._warn_triangles(name_prefix, plan_key)

        # ---------------------------------------------------------- grids
        for g in model.grids:
            key = (g.direction, round(g.coordinate, 4))
            self.grids.setdefault(key, EGrid(g.label, g.direction, g.coordinate))
        unused = [n.id for n in model.nodes.values() if not n.is_structural]
        if unused:
            self.diag.info("EXP-I-NODES-SKIPPED", f"{plan_key or 'planta'}: {len(unused)} nos de carga/orfaos nao exportados",
                           Source.EXPORTER)

    # -------------------------------------------------------------- cargas
    def _add_loads(self, model: StructuralModel, story_names: tuple[str, ...], name_prefix: str, plan_key: str,
                   core_slabs: tuple[str, ...] = ()) -> None:
        """Cargas do LDF no criterio do escritorio (caso 3 -> permanente adicional, caso 4 -> acidental; tf -> kN):

        - ADI (laje) -> carga uniforme nos paineis da laje;
        - DIS / DIP sobre viga -> carga linear na mesma viga (DIP: trecho parcial entre os dois nos);
        - DIP sobre laje (alvenaria) -> media do pavimento: sum(q.L) / area das lajes que recebem alvenaria,
          uniforme nessas lajes; laje do nucleo fica com a propria carga (fora da media);
        - ARE (regiao) -> carga uniforme nos paineis, proporcional a area de intersecao (forca conservada)."""
        opt = self.opt
        pol = self.config.policy
        fmt = lambda v: f"{v:.2f}"   # noqa: E731
        by_number = {lc.number: lc for lc in model.load_cases}
        mapping = {}
        if 3 in by_number:
            mapping[3] = opt.pattern_dead_extra
        if 4 in by_number:
            mapping[4] = opt.pattern_live
        if not mapping and 1 in by_number:
            mapping[1] = opt.pattern_dead_extra
            self.notes.append(f"{plan_key or 'planta'}: LDF sem casos 3/4; caso 1 (total) exportado como {opt.pattern_dead_extra}")
        if not mapping:
            return
        area_names: dict[str, list[str]] = {}
        panels: dict[str, list[Point]] = {}
        for a in self.areas:
            if a.kind == "FLOOR" and a.name.startswith(name_prefix):
                area_names.setdefault(a.source, []).append(a.name)
                panels[a.name] = [Point(self.points[q].x, self.points[q].y) for q in a.points]
        beam_frames: dict[str, list[tuple[str, Point, Point]]] = {}
        for f in self.frames:
            if f.kind == "BEAM" and f.name.startswith(name_prefix):
                pi, pj = self.points[f.point_i], self.points[f.point_j]
                beam_frames.setdefault(f.source, []).append((f.name, Point(pi.x, pi.y), Point(pj.x, pj.y)))
        slab_area = {sid: sum(abs(polygon_area_signed(panels[n])) for n in names) for sid, names in area_names.items()}
        stats: Counter = Counter()

        def put_area(aname, pattern, value, src):
            for s in story_names:
                self.area_loads.append(EAreaLoad(aname, s, pattern, round(value, 4), src))

        rings_all = list(panels.values())

        def inside_any(q: Point) -> bool:
            return any(point_in_polygon(q, r) for r in rings_all)
        facade: dict[str, bool] = {}
        for lst in beam_frames.values():
            for fname, p_, q_ in lst:
                L = p_.distance_to(q_)
                if L < 1e-6 or not opt.pattern_facade:
                    facade[fname] = False
                    continue
                nx, ny = -(q_.y - p_.y) / L, (q_.x - p_.x) / L
                sides = []
                for sg in (1, -1):
                    hits = [inside_any(Point(p_.x + t * (q_.x - p_.x) + sg * nx * opt.facade_probe,
                                             p_.y + t * (q_.y - p_.y) + sg * ny * opt.facade_probe)) for t in (0.25, 0.5, 0.75)]
                    sides.append(any(hits))
                facade[fname] = sides.count(True) == 1

        def put_line(fname, pattern, value, src, r0=0.0, r1=1.0):
            if pattern == opt.pattern_dead_extra and facade.get(fname):
                pattern = opt.pattern_facade
                stats["fachada"] += 1
            for s in story_names:
                self.line_loads.append(ELineLoad(fname, s, pattern, round(value, 4), src, round(r0, 6), round(r1, 6)))

        def dseg(q: Point, a: Point, b: Point) -> float:
            L2 = (b.x - a.x) ** 2 + (b.y - a.y) ** 2
            if L2 < 1e-12:
                return q.distance_to(a)
            t = max(0.0, min(1.0, ((q.x - a.x) * (b.x - a.x) + (q.y - a.y) * (b.y - a.y)) / L2))
            return math.hypot(a.x + t * (b.x - a.x) - q.x, a.y + t * (b.y - a.y) - q.y)

        def dip_on_slab(sid: str, a: Point, b: Point):
            """DIP de laje: sobre uma viga (vai para a viga), no bordo livre da laje (viga DM) ou no interior (media)."""
            mid = Point((a.x + b.x) / 2, (a.y + b.y) / 2)
            for bid, lst in beam_frames.items():
                for _, p_, q_ in lst:
                    if dseg(mid, p_, q_) <= 0.15 and dseg(a, p_, q_) <= 0.15 + a.distance_to(b) and \
                            min(dseg(a, p_, q_), dseg(b, p_, q_)) <= 0.15:
                        return ("beam", bid)
            for aname in area_names.get(sid, ()):
                r = panels[aname]
                for i in range(len(r)):
                    if dseg(mid, r[i - 1], r[i]) <= 0.15 and dseg(a, r[i - 1], r[i]) <= 0.15 and dseg(b, r[i - 1], r[i]) <= 0.15:
                        nx, ny = _nrm(r[i - 1], r[i], opt.facade_probe)
                        if not inside_any(Point(mid.x + nx, mid.y + ny)) or not inside_any(Point(mid.x - nx, mid.y - ny)):
                            return ("edge", self.shell_sections[self._area_section(aname)].material)
            return ("interior", None)

        def on_beam(bid, a, b, value, pattern, src) -> float:
            """Carga parcial entre a e b (projecao no eixo de cada barra da viga). Devolve o comprimento carregado."""
            tot = 0.0
            for fname, p, q in beam_frames.get(bid, ()):
                L = p.distance_to(q)
                if L < 1e-9:
                    continue
                ux, uy = (q.x - p.x) / L, (q.y - p.y) / L
                ta = ((a.x - p.x) * ux + (a.y - p.y) * uy) / L
                tb = ((b.x - p.x) * ux + (b.y - p.y) * uy) / L
                r0, r1 = max(0.0, min(ta, tb)), min(1.0, max(ta, tb))
                if r1 - r0 < 1e-4:
                    continue
                put_line(fname, pattern, value, src, 0.0 if r0 < 1e-4 else r0, 1.0 if r1 > 1 - 1e-4 else r1)
                tot += (r1 - r0) * L
            return tot

        skipped: dict[str, int] = {}
        for number, pattern in mapping.items():
            masonry: dict[str, float] = {}             # laje -> sum(q.L) (kN) de DIP sobre a laje
            for it in by_number[number].items:
                value = it.value * opt.tf_to_kn
                src = f"{plan_key}:{it.element_id} caso {number}"
                if it.kind == "ADI" and it.element_id in area_names:
                    pat = opt.pattern_live_nr if (number == 4 and opt.pattern_live_nr and value >= opt.live_nr_min - 1e-9) \
                        else pattern
                    for aname in area_names[it.element_id]:
                        put_area(aname, pat, value, src)
                    stats["ADI"] += 1
                elif it.kind == "ADI" and it.element_id in model.slabs:
                    # laje toda em furo (shaft): a carga vai, pela area de intersecao, para as lajes que existem no
                    # contorno dela (forca conservada); sem laje embaixo -> nao exportada (nota)
                    sl_ = model.slabs[it.element_id]
                    reg = [model.node(e.start_node_id).point for e in sl_.edges]
                    A_reg = abs(polygon_area_signed(reg))
                    got = 0.0
                    for aname, ring in panels.items():
                        inter = _clip_area(reg, ring)
                        A_p = abs(polygon_area_signed(ring))
                        if inter > 1e-4 and A_p > 1e-6:
                            put_area(aname, pattern, value * inter / A_p, src + " (laje toda em furo)")
                            got += inter
                    if got > 1e-4:
                        stats["ADI-shaft"] += 1
                        self.diag.info("EXP-I-LOAD-SHAFT", f"{plan_key or 'planta'}: carga ADI da laje {it.element_id} "
                                       f"(toda em furo no TQS) aplicada em {fmt(got)} de {fmt(A_reg)} m2 de laje "
                                       "existente no mesmo lugar", Source.EXPORTER, refs=(it.element_id,))
                    else:
                        skipped[f"ADI ({it.element_id} toda em furo)"] = skipped.get(f"ADI ({it.element_id} toda em furo)", 0) + 1
                elif it.kind == "DIS" and it.element_id in beam_frames:
                    for fname, _, _ in beam_frames[it.element_id]:
                        put_line(fname, pattern, value, src)
                    stats["DIS"] += 1
                elif it.kind == "DIP" and len(it.node_ids) == 2 and it.element_id in beam_frames:
                    a, b = model.node(it.node_ids[0]).point, model.node(it.node_ids[1]).point
                    if on_beam(it.element_id, a, b, value, pattern, src) > 0:
                        stats["DIP-viga"] += 1
                    else:
                        skipped["DIP (fora da viga)"] = skipped.get("DIP (fora da viga)", 0) + 1
                elif it.kind == "DIP" and len(it.node_ids) == 2 and (
                        it.element_id in area_names or it.element_id in model.slabs):
                    a, b = model.node(it.node_ids[0]).point, model.node(it.node_ids[1]).point
                    sid = it.element_id
                    if sid not in area_names:
                        # laje toda em furo (shaft): a carga vai para a laje que existe no ponto (ou fica sem laje)
                        mid = Point((a.x + b.x) / 2, (a.y + b.y) / 2)
                        host = next((an for an, r in panels.items() if point_in_polygon(mid, r)), None)
                        if host is None:
                            skipped[f"DIP ({sid} toda em furo, fora de laje)"] = \
                                skipped.get(f"DIP ({sid} toda em furo, fora de laje)", 0) + 1
                            continue
                        sid = next(x.source for x in self.areas if x.name == host)
                        stats["DIP-shaft"] += 1
                    where = dip_on_slab(sid, a, b)
                    if where[0] == "beam" and on_beam(where[1], a, b, value, pattern, src + " (DIP de laje sobre a viga)") > 0:
                        stats["DIP-laje-sobre-viga"] += 1
                    elif where[0] == "edge":
                        dm = self._dummy_beam(a, b, story_names, name_prefix, it.element_id, where[1])
                        put_line(dm, opt.pattern_facade or pattern, value, src + " (bordo livre: viga DM)")
                        stats["DM"] += 1
                    else:
                        masonry[sid] = masonry.get(sid, 0.0) + value * a.distance_to(b)
                elif it.kind == "ARE" and it.region is not None:
                    reg = list(open_polygon(it.region, tol=1e-9))
                    A_reg = abs(polygon_area_signed(reg))
                    got = 0.0
                    for aname, ring in panels.items():
                        inter = _clip_area(reg, ring)
                        A_p = abs(polygon_area_signed(ring))
                        if inter > 1e-4 and A_p > 1e-6:
                            put_area(aname, pattern, value * inter / A_p, src)
                            got += inter
                    if got > 1e-4:
                        stats["ARE"] += 1
                        if A_reg > 1e-6 and abs(got - A_reg) / A_reg > 0.02:
                            self.diag.info("EXP-I-LOAD-ARE", f"{plan_key or 'planta'}: regiao de carga {it.element_id} "
                                           f"({fmt(value)} kN/m2, {fmt(A_reg)} m2): {fmt(got)} m2 sobre lajes; o resto "
                                           "cai fora das lajes e nao e aplicado", Source.EXPORTER)
                    else:
                        skipped["ARE (fora das lajes)"] = skipped.get("ARE (fora das lajes)", 0) + 1
                else:
                    key = f"{it.kind} ({it.element_id} ausente)"
                    skipped[key] = skipped.get(key, 0) + 1
            if masonry:
                core = {sid for sid in masonry if sid in core_slabs}
                dens = {sid: masonry[sid] / slab_area[sid] for sid in masonry if slab_area.get(sid, 0) > 1e-6}
                recv = [sid for sid in dens if sid not in core and dens[sid] >= pol.masonry_min_density]
                light = [sid for sid in dens if sid not in core and dens[sid] < pol.masonry_min_density]
                for sid in core:
                    if sid in dens:
                        for aname in area_names[sid]:
                            put_area(aname, pattern, dens[sid], f"{plan_key}:{sid} alvenaria (nucleo) caso {number}")
                if not recv:                                   # so alvenaria leve: todas recebem
                    recv, light = light, []
                tot_q = sum(masonry[sid] for sid in recv) + sum(masonry[sid] for sid in light)   # forca conservada
                tot_a = sum(slab_area[sid] for sid in recv)
                if tot_a > 1e-6:
                    avg = tot_q / tot_a
                    for sid in recv:
                        for aname in area_names[sid]:
                            put_area(aname, pattern, avg, f"{plan_key}:{sid} alvenaria media caso {number}")
                    self.diag.info("EXP-I-LOAD-MASONRY", f"{plan_key or 'planta'}: alvenaria sobre laje (caso {number}): "
                                   f"{fmt(tot_q)} kN / {fmt(tot_a)} m2 = {fmt(avg)} kN/m2 em {len(recv)} laje(s)"
                                   + (f"; {len(light)} laje(s) com pouca alvenaria (< {fmt(pol.masonry_min_density)} "
                                      f"kN/m2) so com a permanente padrao (a alvenaria delas entra na media): {', '.join(sorted(light))}" if light else "")
                                   + (f"; nucleo com carga propria: {', '.join(sorted(core))}" if core else ""),
                                   Source.EXPORTER, refs=tuple(sorted(recv)))

        for kind, n in skipped.items():
            self.notes.append(f"{plan_key or 'planta'}: {n} carga(s) {kind} nao exportadas")

    def _load_patterns(self) -> tuple[ELoadPattern, ...]:
        pats = [ELoadPattern("DEAD", "Dead", 1.0, 1.0)]
        used = {l.pattern for l in self.area_loads} | {l.pattern for l in self.line_loads}
        o = self.opt
        for name, kind, mass in ((o.pattern_dead_extra, "Super Dead", 1.0), (o.pattern_facade, "Super Dead", 1.0),
                                 (o.pattern_live, o.pattern_live_type, o.mass_live_factor),
                                 (o.pattern_live_nr, "Live", o.mass_live_factor)):
            if name and name in used and all(p.name != name for p in pats):
                pats.append(ELoadPattern(name, kind, 0.0, mass))
        return tuple(pats)

    def _fill_openings(self, name_prefix: str, plan_key: str | None) -> None:
        """Abertura do ETABS corta QUALQUER laje embaixo dela no pavimento (testado no 23.3.1: carga da laje de baixo
        vai a zero). Furo de laje do TQS que contem outra laje (rebaixo, miolo) nao pode virar abertura: a abertura sai,
        os paineis da propria laje dentro do furo saem e o painel que envolve o furo e cortado em pecas pelo eixo do
        furo (padrao do escritorio: nenhuma abertura sobre laje)."""
        xy = lambda a: [(self.points[q].x, self.points[q].y) for q in a.points]        # noqa: E731
        mine = [a for a in self.areas if a.name.startswith(name_prefix)]
        floors = [a for a in mine if a.kind == "FLOOR"]
        drop: set[str] = set()
        add: list[EArea] = []
        for o in [a for a in mine if a.kind == "OPENING"]:
            H = xy(o)
            Hp = [Point(x, y) for x, y in H]
            st = {e.story for e in o.assignments}

            def inside(a):
                c = xy(a)
                cx, cy = sum(p[0] for p in c) / len(c), sum(p[1] for p in c) / len(c)
                return point_in_polygon(Point(cx, cy), Hp) and st & {e.story for e in a.assignments}
            cov = [a for a in floors if a.name not in drop and inside(a)]
            other = [a for a in cov if a.source != o.source]
            if not other:
                continue                       # furo sem outra laje dentro: abertura correta
            # painel da propria laje so sai se estiver INTEIRO no furo (shaft com faixa em L em volta: o centroide da
            # faixa cai no furo, mas ela e a laje - Aurora L2..L8)
            own_in = [a for a in cov if a.source == o.source and all(
                point_in_polygon(Point(x_, y_), Hp) or distance_point_to_polygon_boundary(Point(x_, y_), Hp) <= 0.01
                for x_, y_ in xy(a))]
            hosts = [a for a in floors if a.source == o.source and a.name not in drop and a not in own_in
                     and st & {e.story for e in a.assignments} and _overlaps(xy(a), H)]
            cuts = []
            for a in hosts:
                sts = tuple(e.story for e in a.assignments)
                mapped = None
                Hs = _snap_to_edges(H, xy(a), 0.05)       # furo a < 5 cm da borda: encosta (sem lasca)
                for fn in (_cut_hole, _subtract):
                    pcs = fn(xy(a), Hs)
                    mapped = self._map_pieces(pcs, sts) if pcs else None
                    if mapped:
                        break
                if not mapped:
                    cuts = None
                    break
                cuts.append((a, mapped))
            names = ", ".join(sorted({a.name for a in other})[:4]) + ("..." if len(other) > 4 else "")
            if cuts is None:
                self.diag.warning("EXP-W-OPENING-OVER-SLAB", f"{plan_key or 'planta'}: abertura '{o.name}' (TQS: furo da "
                                  f"laje {o.source}) cobre a(s) laje(s) {names}; nao foi possivel cortar o painel em volta "
                                  "do furo: abertura mantida, o ETABS corta a laje de baixo - verificar", Source.EXPORTER,
                                  refs=(o.source,))
                continue
            drop.add(o.name)
            drop.update(a.name for a in own_in)
            for a, pcs in cuts:
                drop.add(a.name)
                for i, pts in enumerate(pcs, start=1):
                    add.append(replace(a, name=f"{a.name}-C{i}", points=pts))
            self.diag.info("EXP-I-OPENING-FILLED", f"{plan_key or 'planta'}: furo da laje {o.source} contem a(s) laje(s) "
                           f"{names} (rebaixo/miolo): abertura '{o.name}' retirada (o ETABS cortaria a laje de baixo); "
                           f"{len(own_in)} painel(is) dentro do furo retirado(s), {len(cuts)} painel(is) cortado(s) em "
                           "volta do furo", Source.EXPORTER, refs=(o.source,))
        if drop or add:
            self.areas = [a for a in self.areas if a.name not in drop] + add

    def _map_pieces(self, pcs, sts):
        """Pecas (coordenadas) -> nos; cada anel limpo (sem ponto repetido, bico ou vertice alinhado) e simples,
        com area > 0,01 m2 e sem quadrilatero concavo. None se alguma peca falhar."""
        out = []
        for pc in pcs:
            ids = [self.point_for_coord(Point(round(x, 4), round(y, 4)), None, sts) for x, y in pc]
            xyd = {q: (self.points[q].x, self.points[q].y) for q in ids}
            r = _clean_ring(ids, xyd)
            if len(r) < 3 or len(set(r)) != len(r):
                return None
            ring = [xyd[q] for q in r]
            if ring_self_intersects([Point(*q) for q in ring]) or abs(_sarea(ring)) < 0.01:
                return None
            if len(r) == 4 and concave_quad(ring):
                return None
            if _has_sliver(ring, 0.05) or _touches_itself(ring, 0.005):
                return None
            out.append(tuple(r))
        return out

    def _triangles(self, name_prefix: str) -> list[EArea]:
        xy = lambda q: (self.points[q].x, self.points[q].y)   # noqa: E731
        return [a for a in self.areas if a.kind == "FLOOR" and a.name.startswith(name_prefix)
                and len(_corners([xy(q) for q in dict.fromkeys(a.points)])) <= 3]

    def _tri_ref(self, a: EArea, plan_key: str) -> str:
        return (f"ETABS: area '{a.name}' (pavimento(s) {a.assignments[0].story}"
                + (f"..{a.assignments[-1].story}" if len(a.assignments) > 1 else "")
                + f"); TQS: laje {a.source} da planta {plan_key or '-'}")

    def _warn_triangles(self, name_prefix: str, plan_key: str) -> None:
        for t in self._triangles(name_prefix):
            self.diag.warning("EXP-W-SLAB-TRIANGLE", f"{plan_key or 'planta'}: painel triangular (proibido em casca no "
                              f"escritorio) - verificar. {self._tri_ref(t, plan_key)}", Source.EXPORTER, refs=(t.source,))

    def _merge_triangles(self, name_prefix: str, plan_key: str) -> None:
        """Painel triangular (3 cantos, ou quadrilatero com vertice a < 1 cm da reta dos vizinhos, que o ETABS reduz a
        triangulo) e fundido com o painel vizinho que divide um lado com ele: primeiro outro pedaco da mesma laje do
        TQS, depois o vizinho de mesma secao que da o contorno com menos cantos. A uniao e feita pelos nos existentes
        (a laje continua tocando as mesmas vigas/paredes; viga no lado comum fica dentro da area e o ETABS corta a
        malha nela). Carga de area: media ponderada pela area (forca conservada). Sem vizinho valido: aviso."""
        xy = lambda q: (self.points[q].x, self.points[q].y)   # noqa: E731

        def area(r):
            return abs(sum(xy(r[i - 1])[0] * xy(r[i])[1] - xy(r[i])[0] * xy(r[i - 1])[1] for i in range(len(r)))) / 2
        for t in self._triangles(name_prefix):
            if t not in self.areas:
                continue
            tr = list(dict.fromkeys(t.points))
            best = None
            loads_of = lambda nm: sorted((ld.story, ld.pattern, round(ld.value, 3))   # noqa: E731
                                         for ld in self.area_loads if ld.area == nm)
            t_loads = loads_of(t.name)
            for nb in self.areas:
                if nb is t or nb.kind != "FLOOR" or not nb.name.startswith(name_prefix) \
                        or [a.story for a in nb.assignments] != [a.story for a in t.assignments]:
                    continue
                nr = list(dict.fromkeys(nb.points))
                cxy = {q: xy(q) for q in set(tr) | set(nr)}
                u, shared = _union_rings(tr, nr, cxy, 0.01)
                if u is None or shared < 0.05:
                    continue
                c = _corners([cxy[q] for q in u])
                if len(c) < 4 or ring_self_intersects([Point(*cxy[q]) for q in u]) \
                        or (len(u) == 4 and concave_quad([cxy[q] for q in u])):
                    continue
                # preferencia: mesma laje do TQS > mesma secao > mesma carga > menos cantos > lado comum maior
                key = (nb.source == t.source, nb.assignments == t.assignments, loads_of(nb.name) == t_loads,
                       -len(c), shared)
                if best is None or key > best[0]:
                    best = (key, nb, tuple(u), len(c))
            if best is None:
                self.diag.warning("EXP-W-SLAB-TRIANGLE", f"{plan_key or 'planta'}: painel triangular (proibido em casca no "
                                  "escritorio) sem vizinho de mesma secao para fundir - verificar. "
                                  + self._tri_ref(t, plan_key), Source.EXPORTER, refs=(t.source,))
                continue
            _, nb, u, nc = best
            At, An = area(tr), area(list(dict.fromkeys(nb.points)))
            merged = replace(nb, points=u)
            self.areas[self.areas.index(nb)] = merged
            self.areas.remove(t)
            self.absorbed.append((t.source, t.name, nb.name))
            # cargas de area: media ponderada (forca conservada)
            tot: dict[tuple[str, str], list] = {}
            keep = []
            for ld in self.area_loads:
                if ld.area in (t.name, nb.name):
                    e = tot.setdefault((ld.story, ld.pattern), [0.0, 0.0, []])
                    e[0 if ld.area == t.name else 1] += ld.value
                    e[2].append(ld.source)
                else:
                    keep.append(ld)
            changed = []
            for (st, pat), (vt, vn, srcs) in tot.items():
                v = (vt * At + vn * An) / (At + An)
                keep.append(EAreaLoad(nb.name, st, pat, round(v, 4), " + ".join(dict.fromkeys(srcs))))
                if abs(vt - vn) > 1e-6:
                    changed.append(f"{pat} {vt:.2f}/{vn:.2f} -> {v:.2f}")
            self.area_loads = keep
            sec_note = "" if nb.assignments == t.assignments else \
                f"; secao {t.assignments[0].section} -> {nb.assignments[0].section} (CONFERIR espessura)"
            self.diag.warning("EXP-W-SLAB-TRIANGLE-MERGED", f"{plan_key or 'planta'}: painel triangular ({At:.2f} m2) "
                              f"fundido com '{nb.name}' (laje {nb.source} do TQS, {An:.2f} m2): contorno com {nc} cantos"
                              + sec_note
                              + (f"; cargas (kN/m2) {'; '.join(sorted(set(changed)))}" if changed else "")
                              + f". {self._tri_ref(t, plan_key)}", Source.EXPORTER, refs=(t.source, nb.source))

    def _area_section(self, aname: str) -> str:
        for a in self.areas:
            if a.name == aname:
                return a.assignments[0].section
        raise KeyError(aname)

    def _dummy_beam(self, a: Point, b: Point, story_names: tuple[str, ...], name_prefix: str, src: str, mat: str) -> str:
        """Viga dummy (secao DM, 20x20, rigidez 0,1 e sem massa/peso) para carga linear sem viga no TQS (fachada)."""
        self.frame_sections.setdefault("DM", EFrameSection("DM", mat, 0.2, 0.2, "Beam"))
        pa = self.point_for_coord(Point(round(a.x, 4), round(a.y, 4)), None, story_names)
        pb = self.point_for_coord(Point(round(b.x, 4), round(b.y, 4)), None, story_names)
        if not hasattr(self, "_dm_seen"):
            self._dm_seen: dict[tuple, str] = {}
        key = (frozenset((pa, pb)), story_names)
        if key in self._dm_seen:                      # mesma borda em outro caso de carga: a mesma viga DM
            return self._dm_seen[key]
        self._n_dm = getattr(self, "_n_dm", 0) + 1
        name = f"{name_prefix}DM{self._n_dm}"
        self.frames.append(EFrame(name, "BEAM", pa, pb, tuple(EAssign(s, "DM") for s in story_names), 0.0,
                                  self.opt.beam_cardinal_point, "", src))
        self._dm_seen[key] = name
        self.diag.info("EXP-I-DUMMY-BEAM", f"{name}: viga DM no bordo livre da laje {src} para carga linear sem viga "
                       "(criterio do escritorio)", Source.EXPORTER, refs=(src,))
        return name

    # ------------------------------------------------------------ resultado
    def _final_ring_cleanup(self) -> None:
        """Ultima limpeza de laje/abertura antes de gravar: ponto na mesma coordenada de seu vizinho e ponta que volta
        sobre a propria linha (lasca de largura zero) - o ETABS recusa a area (EX_CENTRAL GARAGEM1.L13-1). Vertices
        alinhados ficam (conexao com vigas)."""
        out = []
        for a in self.areas:
            if a.kind not in ("FLOOR", "OPENING"):
                out.append(a); continue
            xy = {q: (self.points[q].x, self.points[q].y) for q in a.points}
            same = lambda q1, q2: math.dist(xy[q1], xy[q2]) < 0.008      # noqa: E731  (e2k grava em cm)
            r = [q for i, q in enumerate(a.points) if not same(q, a.points[i - 1])]
            changed = True
            while changed and len(r) > 3:
                changed = False
                for i in range(len(r)):
                    p0, p1, p2 = xy[r[i - 1]], xy[r[i]], xy[r[(i + 1) % len(r)]]
                    u = (p1[0] - p0[0], p1[1] - p0[1]); v = (p2[0] - p1[0], p2[1] - p1[1])
                    nu, nv = math.hypot(*u), math.hypot(*v)
                    if nu < 0.008 or nv < 0.008 or (abs(u[0] * v[1] - u[1] * v[0]) / (nu * nv) < 2e-3
                                                     and u[0] * v[0] + u[1] * v[1] < 0):
                        del r[i]; changed = True
                        break
                    # mesma coordenada fora de sequencia: o anel encosta em si mesmo -> fica (outra regra trata)
            if len(r) < 3:
                self.diag.warning("EXP-W-AREA-DEGENERATE", f"{a.name}: contorno sem area apos limpeza; nao exportada",
                                  Source.EXPORTER, refs=(a.source,))
                continue
            if len(r) != len(a.points):
                self.diag.info("EXP-I-AREA-CLEANED", f"{a.name}: {len(a.points) - len(r)} ponto(s) repetido(s)/ponta de "
                               "largura zero retirado(s) do contorno (o ETABS recusaria a area)", Source.EXPORTER,
                               refs=(a.source,))
                a = replace(a, points=tuple(r))
            out.append(a)
        self.areas = out

    def build(self) -> tuple[EtabsDescription, tuple[Diagnostic, ...]]:
        if self.config.policy.ignore_vertical_offsets:
            self.notes.append("DFS de vigas e lajes ignorado: tudo no nivel do pavimento (decisao 18.5).")
        assert self.base is not None, "set_base() nao chamado"
        self._resolve_piers()
        self._final_ring_cleanup()
        stories = tuple(sorted(self.stories, key=lambda s: -s.elevation)) + (self.base,)
        points = tuple(EPoint(p.name, p.x, p.y, p.source_node,
                              tuple(sorted(self.point_stories[p.name], key=lambda n: -self._story_elev(n))), p.dz)
                       for p in self.points.values())
        points, dx, dy = self._shift_to_origin(points)
        grids = self._renamed_grids(points, dx, dy)
        template = self._template(tuple(s.name for s in stories if not s.is_base))
        if template is not None:
            self.notes.extend(template.notes)
        desc = EtabsDescription(
            title=self.title, units=("KN", "M", "C"), stories=stories, grid_system=self.opt.grid_system,
            grids=grids, materials=tuple(self.materials.values()),
            frame_sections=tuple(self.frame_sections.values()), shell_sections=tuple(self.shell_sections.values()),
            points=points, frames=tuple(self.frames), areas=tuple(self.areas), restraints=tuple(self.restraints),
            piers=tuple(self.piers), notes=tuple(self.notes), node_to_point=dict(self.node_to_point),
            load_patterns=self._load_patterns(), area_loads=_merge_area_loads(self.area_loads),
            line_loads=_merge_line_loads(self.line_loads),
            template=template, origin_shift=(dx, dy), absorbed=tuple(self.absorbed))
        self._load_summary(desc)
        self.diag.info("EXP-I-SUMMARY", "ETABS description: " + ", ".join(f"{k}={v}" for k, v in desc.counts().items()),
                       Source.EXPORTER)
        return desc, self.diag.as_tuple()

    def _load_summary(self, desc: EtabsDescription) -> None:
        """Carga total por pavimento e padrao (kN): area x valor das cargas de area + comprimento carregado x valor
        das cargas lineares. Para conferir caso a caso (ex.: permanente de garagem do TQS x valor usual)."""
        if not desc.area_loads and not desc.line_loads:
            return
        pmap = {p.name: (p.x, p.y) for p in desc.points}
        area_of = {}
        for a in desc.areas:
            xy = [pmap[q] for q in a.points]
            area_of[a.name] = abs(sum(xy[i - 1][0] * xy[i][1] - xy[i][0] * xy[i - 1][1] for i in range(len(xy)))) / 2
        len_of = {}
        for f in desc.frames:
            (xi, yi), (xj, yj) = pmap[f.point_i], pmap[f.point_j]
            len_of[f.name] = math.hypot(xj - xi, yj - yi)
        tot: dict[str, Counter] = {}
        for ld in desc.area_loads:
            tot.setdefault(ld.story, Counter())[ld.pattern] += ld.value * area_of.get(ld.area, 0.0)
        for ld in desc.line_loads:
            tot.setdefault(ld.story, Counter())[ld.pattern] += ld.value * len_of.get(ld.frame, 0.0) * (ld.rd_end - ld.rd_start)
        order = [s.name for s in desc.stories]
        pats = sorted({p for c in tot.values() for p in c})
        grand = Counter()
        for st in sorted(tot, key=lambda n: order.index(n) if n in order else 1e9):
            grand.update(tot[st])
            self.diag.info("EXP-I-LOAD-STORY", f"cargas do pavimento {st} (kN): "
                           + ", ".join(f"{p} {tot[st][p]:.0f}" for p in pats), Source.EXPORTER)
        self.diag.info("EXP-I-LOAD-TOTAL", "cargas totais do modelo (kN): " + ", ".join(f"{p} {grand[p]:.0f}" for p in pats),
                       Source.EXPORTER)

    def _story_elev(self, name: str) -> float:
        for s in self.stories:
            if s.name == name:
                return s.elevation
        return -1e9

    def _shift_to_origin(self, points: tuple[EPoint, ...]) -> tuple[tuple[EPoint, ...], float, float]:
        """Translada o modelo para que (0,0) seja o canto inferior esquerdo do perimetro (todos os pontos:
        pilares, vigas e lajes). Devolve os pontos transladados e o deslocamento aplicado."""
        if not self.opt.origin_at_min_corner or not points:
            return points, 0.0, 0.0
        dec = self.config.tolerances.rounding_decimals
        dx = -round(min(p.x for p in points), dec)
        dy = -round(min(p.y for p in points), dec)
        if abs(dx) < 10 ** -dec and abs(dy) < 10 ** -dec:
            return points, 0.0, 0.0
        moved = tuple(replace(p, x=round(p.x + dx, dec), y=round(p.y + dy, dec)) for p in points)
        self.notes.append(f"Origem movida para o canto inferior esquerdo: X{dx:+.2f} m, Y{dy:+.2f} m.")
        self.diag.info("EXP-I-ORIGIN", f"Modelo transladado para (0,0) no canto inferior esquerdo "
                       f"(dx={dx:.3f} m, dy={dy:.3f} m)", Source.EXPORTER)
        return moved, dx, dy

    def _renamed_grids(self, points: tuple[EPoint, ...] = (), dx: float = 0.0, dy: float = 0.0) -> tuple[EGrid, ...]:
        """Grids de varias plantas unidos por coordenada e renomeados em ordem crescente.
        Com `bounding_grids`, acrescenta um grid em cada extremo do perimetro (pontos de qualquer
        elemento: pilar, viga ou laje) para que nada fique fora da malha de eixos."""
        from ...geometry_engine.grids import grid_label
        naming = self.config.grids
        dec = self.config.tolerances.rounding_decimals
        shift = {"X": dx, "Y": dy}
        out = []
        for direction in ("X", "Y"):
            coords = sorted(round(k[1] + shift[direction], dec) for k in self.grids if k[0] == direction)
            merged: list[float] = []
            for c in coords:
                if merged and c - merged[-1] <= self.config.tolerances.coordinate_cluster:
                    continue
                merged.append(c)
            if self.opt.bounding_grids and points:
                vals = [p.x for p in points] if direction == "X" else [p.y for p in points]
                for limit in (round(min(vals), dec), round(max(vals), dec)):
                    if not merged or min(abs(limit - c) for c in merged) > naming.boundary_tolerance:
                        merged.append(limit)
                        self.diag.info("EXP-I-GRID-BOUND", f"Grid de extremo criado em {direction}={limit:.2f} m "
                                       "(perimetro da estrutura)", Source.EXPORTER)
                merged = sorted(merged)
            style = naming.x_style if direction == "X" else naming.y_style
            prefix = naming.x_prefix if direction == "X" else naming.y_prefix
            for i, c in enumerate(merged):
                out.append(EGrid(grid_label(style, prefix, i, naming.start_index), direction, c))
        return tuple(out)

    def _template(self, story_names: tuple[str, ...]):
        """Le e resolve o .e2k de referencia, quando configurado."""
        if not self.opt.template_path:
            return None
        from .template import load_template, prepare_template
        try:
            tpl = load_template(self.opt.template_path)
        except OSError as exc:
            self.diag.error("TPL-E-READ", f"Template nao pode ser lido ({self.opt.template_path}): {exc}",
                            Source.EXPORTER)
            return None
        plan, diags = prepare_template(
            tpl, story_names, tuple(p.name for p in self._load_patterns()),
            definitions=self.opt.template_definitions, analysis=self.opt.template_analysis,
            combos=self.opt.template_combos,
            prefer_ours_materials=tuple(k for k, v in self.opt.e_overrides.items() if v))
        self.diag.items.extend(diags)
        return plan


def build_description(model: StructuralModel, config: Config) -> tuple[EtabsDescription, tuple]:
    """Caso de uma planta / um pavimento (fluxo `export`)."""
    story_obj = next(iter(model.stories.values()))
    if story_obj.elevation is None or story_obj.height is None:
        elev, height = 0.0, 3.0
    else:
        elev, height = story_obj.elevation, story_obj.height
    title = f"{model.project.building or ''} - {model.project.plan_name or ''}".strip(" -")
    mapper = EtabsMapper(config, title)
    if story_obj.elevation is None:
        mapper.diag.warning("EXP-W-STORY", "Cota/pe-direito desconhecidos: usando cota 0 e altura 3,0 m", Source.EXPORTER)
    story_name = mapper.add_story(story_obj.name, elev, height)
    mapper.set_base(elev - height)
    mapper.notes.append(f"Vigas e lajes com material {config.etabs.default_material} (config); "
                        "fck de vigas/lajes nao existe no LDF/LST.")
    mapper.add_plan(model, (story_name,), plan_key="", restrain_base=True)
    return mapper.build()


def _clip_area(subject: list[Point], clip: list[Point]) -> float:
    """Area da intersecao de um poligono qualquer com um poligono CONVEXO (Sutherland-Hodgman)."""
    if len(clip) < 3 or len(subject) < 3:
        return 0.0
    sgn = 1.0 if polygon_area_signed(clip) > 0 else -1.0
    out = list(subject)
    for i in range(len(clip)):
        a, b = clip[i - 1], clip[i]
        inp, out = out, []
        if not inp:
            break

        def inside(p):
            return sgn * ((b.x - a.x) * (p.y - a.y) - (b.y - a.y) * (p.x - a.x)) >= -1e-12

        def cut(p, q):
            d1 = (b.x - a.x) * (p.y - a.y) - (b.y - a.y) * (p.x - a.x)
            d2 = (b.x - a.x) * (q.y - a.y) - (b.y - a.y) * (q.x - a.x)
            t = d1 / (d1 - d2) if abs(d1 - d2) > 1e-15 else 0.0
            return Point(p.x + t * (q.x - p.x), p.y + t * (q.y - p.y))
        for j in range(len(inp)):
            p, q = inp[j - 1], inp[j]
            if inside(q):
                if not inside(p):
                    out.append(cut(p, q))
                out.append(q)
            elif inside(p):
                out.append(cut(p, q))
    return abs(polygon_area_signed(out)) if len(out) >= 3 else 0.0


def _nrm(a: Point, b: Point, d: float) -> tuple[float, float]:
    L = a.distance_to(b)
    return (0.0, 0.0) if L < 1e-12 else (-(b.y - a.y) / L * d, (b.x - a.x) / L * d)


def _merge_area_loads(loads):
    """Uma carga uniforme por area, pavimento e padrao (soma): o ETABS pode substituir em vez de somar linhas repetidas."""
    out: dict = {}
    for al in loads:
        k = (al.area, al.story, al.pattern)
        out[k] = replace(out[k], value=out[k].value + al.value) if k in out else al
    return tuple(out.values())


def _merge_line_loads(loads):
    """Idem para carga uniforme em barra no vao todo; parciais (TRAPF) ficam separadas, como nos e2k do escritorio."""
    out: dict = {}
    for i, ll in enumerate(loads):
        full = ll.rd_start <= 1e-6 and ll.rd_end >= 1 - 1e-6
        k = (ll.frame, ll.story, ll.pattern) if full else i
        out[k] = replace(out[k], value=out[k].value + ll.value) if k in out else ll
    return tuple(out.values())


def _simple_loops(ring):
    """Divide um anel com pontos repetidos em lacos simples (cada laco com >= 3 pontos distintos)."""
    out, stack = [], []
    for q in ring:
        if q in stack:
            i = stack.index(q)
            loop = stack[i:]
            if len(set(loop)) >= 3:
                out.append(tuple(loop))
            stack = stack[:i + 1]
        else:
            stack.append(q)
    if len(set(stack)) >= 3:
        out.append(tuple(stack))
    return out


def _insert_touching(ring, xy, tol=1e-3, cand=None):
    """Insere nas arestas os vertices do proprio anel (ou de `cand`) que ficam sobre elas (contorno que toca a si
    mesmo no meio de um lado; lado comum com outra laje)."""
    out = []
    n = len(ring)
    for i in range(n):
        a, b = ring[i], ring[(i + 1) % n]
        (ax, ay), (bx, by) = xy[a], xy[b]
        L2 = (bx - ax) ** 2 + (by - ay) ** 2
        out.append(a)
        if L2 <= 0:
            continue
        on = []
        for q in (ring if cand is None else cand):
            if q in (a, b) or (cand is not None and q in ring):
                continue
            qx, qy = xy[q]
            t = ((qx - ax) * (bx - ax) + (qy - ay) * (by - ay)) / L2
            if 1e-6 < t < 1 - 1e-6 and abs((bx - ax) * (qy - ay) - (by - ay) * (qx - ax)) / L2 ** 0.5 < tol:
                on.append((t, q))
        out.extend(q for _, q in sorted(on))
    return out


def _untangle(xy, min_piece=0.30, max_drop=0.05):
    """Contorno que se cruza: insere os pontos de cruzamento, divide em lacos simples e fica com o laco principal.
    Lacos de orientacao contraria ou menores que `min_piece` sao descartados se somarem <= `max_drop` da area.
    Devolve (laco principal, areas descartadas) ou None."""
    n = len(xy)
    cuts: dict[int, list] = {i: [] for i in range(n)}
    for i in range(n):
        a, b = xy[i], xy[(i + 1) % n]
        for j in range(i + 2, n):
            if i == 0 and j == n - 1:
                continue
            c, d = xy[j], xy[(j + 1) % n]
            den = (b[0] - a[0]) * (d[1] - c[1]) - (b[1] - a[1]) * (d[0] - c[0])
            if abs(den) < 1e-12:
                continue
            t = ((c[0] - a[0]) * (d[1] - c[1]) - (c[1] - a[1]) * (d[0] - c[0])) / den
            u = ((c[0] - a[0]) * (b[1] - a[1]) - (c[1] - a[1]) * (b[0] - a[0])) / den
            if 1e-9 < t < 1 - 1e-9 and 1e-9 < u < 1 - 1e-9:
                p = (round(a[0] + t * (b[0] - a[0]), 4), round(a[1] + t * (b[1] - a[1]), 4))
                cuts[i].append((t, p))
                cuts[j].append((u, p))
    if not any(cuts.values()):
        return None
    seq = []
    for i in range(n):
        seq.append((round(xy[i][0], 4), round(xy[i][1], 4)))
        seq.extend(p for _, p in sorted(cuts[i]))
    loops, cur = [], []
    for p in seq:
        if p in cur:
            k = cur.index(p)
            loops.append(cur[k:])
            cur = cur[:k + 1]
        else:
            cur.append(p)
    loops.append(cur)
    loops = [lp for lp in loops if len(lp) >= 3]

    def sa(r):
        return sum(r[i - 1][0] * r[i][1] - r[i][0] * r[i - 1][1] for i in range(len(r))) / 2
    if not loops:
        return None
    main = max(loops, key=lambda r: abs(sa(r)))
    kept = [r for r in loops if r is main or (sa(r) * sa(main) > 0 and abs(sa(r)) >= min_piece)]
    dropped = [abs(sa(r)) for r in loops if not any(r is k for k in kept)]
    if len(kept) != 1 or sum(dropped) > max_drop * abs(sa(main)):
        return None
    return main, dropped


def _shrink(H, f=0.02):
    """Vertices do furo puxados 2% para o centro (teste de 'dentro' sem cair na borda)."""
    cx, cy = sum(p[0] for p in H) / len(H), sum(p[1] for p in H) / len(H)
    return [(x + (cx - x) * f, y + (cy - y) * f) for x, y in H]


def _clip_half(R, ax, c, keep_lo, eps=1e-9):
    """Sutherland-Hodgman do anel R contra o semiplano coord[ax] <= c (keep_lo) ou >= c."""
    ins = (lambda p: p[ax] <= c + eps) if keep_lo else (lambda p: p[ax] >= c - eps)
    out = []
    for i in range(len(R)):
        a, b = R[i - 1], R[i]
        if ins(b):
            if not ins(a):
                t = (c - a[ax]) / (b[ax] - a[ax]); out.append(tuple(a[k] + t * (b[k] - a[k]) for k in (0, 1)))
            out.append(b)
        elif ins(a):
            t = (c - a[ax]) / (b[ax] - a[ax]); out.append(tuple(a[k] + t * (b[k] - a[k]) for k in (0, 1)))
    o2 = []
    for p in out:
        if not o2 or math.dist(p, o2[-1]) > 1e-6:
            o2.append(p)
    if len(o2) > 1 and math.dist(o2[0], o2[-1]) <= 1e-6:
        o2.pop()
    return o2


def _crossings(R, ax, c):
    return sum(1 for i in range(len(R)) if (R[i - 1][ax] - c) * (R[i][ax] - c) < 0)


def _sarea(R):
    return sum(R[i - 1][0] * R[i][1] - R[i][0] * R[i - 1][1] for i in range(len(R))) / 2


def _cut_hole(P, H, eps=1e-6):
    """Painel P (sem furo) menos o furo H, que esta dentro de P: corta pela reta do centro do furo (x ou y) e devolve
    as 2 pecas simples, ou None se a reta cruzar P/H mais de 2 vezes ou se a area nao fechar."""
    if _sarea(P) < 0: P = P[::-1]
    if _sarea(H) < 0: H = H[::-1]
    target = abs(_sarea(P)) - abs(_sarea(H))
    for ax in (0, 1):
        c = sum(p[ax] for p in H) / len(H)
        if _crossings(P, ax, c) != 2 or _crossings(H, ax, c) != 2:
            continue
        pieces = []
        for lo in (True, False):
            Pi, Hi = _clip_half(P, ax, c, lo), _clip_half(H, ax, c, lo)
            on = lambda p: abs(p[ax] - c) <= 1e-6                     # noqa: E731
            ie = [i for i in range(len(Pi)) if on(Pi[i]) and on(Pi[(i + 1) % len(Pi)])]
            je = [j for j in range(len(Hi)) if on(Hi[j]) and on(Hi[(j + 1) % len(Hi)])]
            if len(ie) != 1 or len(je) != 1:
                pieces = None
                break
            i, j = ie[0], je[0]
            u, v = Pi[i], Pi[(i + 1) % len(Pi)]
            # furo percorrido ao contrario (CW), do ponto do corte junto a u ate o junto a v, sem passar pelo corte
            s0, s1 = Hi[j], Hi[(j + 1) % len(Hi)]
            hr = Hi[::-1]                                             # CW
            k0 = hr.index(s0 if math.dist(s0, u) < math.dist(s1, u) else s1)
            path = [hr[(k0 + m) % len(hr)] for m in range(len(hr))]
            if math.dist(path[-1], v) > math.dist(path[0], v):
                pieces = None
                break
            ring = Pi[:i + 1] + path + Pi[i + 1:]
            ring = [p for k, p in enumerate(ring) if math.dist(p, ring[k - 1]) > eps]
            pieces.append(ring)
        if not pieces or len(pieces) != 2:
            continue
        if abs(sum(abs(_sarea(r)) for r in pieces) - target) > 1e-3 * max(1.0, abs(_sarea(P))):
            continue
        if any(len(r) < 3 or ring_self_intersects([Point(*p) for p in r]) for r in pieces):
            continue
        return pieces
    return None


def _convex(R, eps=1e-9):
    sg = 0
    for i in range(len(R)):
        a, b, c = R[i - 2], R[i - 1], R[i]
        cr = (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0])
        if abs(cr) > eps:
            if sg and (cr > 0) != (sg > 0):
                return False
            sg = cr
    return True


def _clip_line(R, a, b, keep_left, eps=1e-9):
    """Poligono convexo R cortado pela reta a-b: parte a esquerda (keep_left) ou a direita."""
    side = lambda p: ((b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])) * (1 if keep_left else -1)  # noqa: E731
    out = []
    for i in range(len(R)):
        p, q = R[i - 1], R[i]
        sp, sq = side(p), side(q)
        if sq >= -eps:
            if sp < -eps:
                t = sp / (sp - sq); out.append((p[0] + t * (q[0] - p[0]), p[1] + t * (q[1] - p[1])))
            out.append(q)
        elif sp >= -eps:
            t = sp / (sp - sq); out.append((p[0] + t * (q[0] - p[0]), p[1] + t * (q[1] - p[1])))
    o2 = []
    for p_ in out:
        if not o2 or math.dist(p_, o2[-1]) > 1e-6:
            o2.append(p_)
    if len(o2) > 1 and math.dist(o2[0], o2[-1]) <= 1e-6:
        o2.pop()
    return o2 if len(o2) >= 3 and abs(_sarea(o2)) > 1e-6 else None


def _overlaps(P, H):
    """P e H tem interior em comum (teste por vertices recuados e cruzamento de lados)."""
    PP, HH = [Point(*q) for q in P], [Point(*q) for q in H]
    if any(point_in_polygon(Point(*q), PP) for q in _shrink(H)) or any(point_in_polygon(Point(*q), HH) for q in _shrink(P)):
        return True
    for i in range(len(P)):
        a, b = P[i - 1], P[i]
        for j in range(len(H)):
            c, d = H[j - 1], H[j]
            d1 = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
            d2 = (b[0] - a[0]) * (d[1] - a[1]) - (b[1] - a[1]) * (d[0] - a[0])
            d3 = (d[0] - c[0]) * (a[1] - c[1]) - (d[1] - c[1]) * (a[0] - c[0])
            d4 = (d[0] - c[0]) * (b[1] - c[1]) - (d[1] - c[1]) * (b[0] - c[0])
            if d1 * d2 < -1e-9 and d3 * d4 < -1e-9:
                return True
    return False


def _convex_parts(P):
    """Poligono simples CCW -> partes convexas (orelhas reunidas enquanto convexas). None se a triangulacao falhar."""
    R = list(P)
    tris = []
    guard = 0
    while len(R) > 3 and guard < 10 * len(P):
        guard += 1
        for i in range(len(R)):
            a, b, c = R[i - 1], R[i], R[(i + 1) % len(R)]
            if (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]) <= 1e-12:
                continue
            T = [Point(*a), Point(*b), Point(*c)]
            if any(point_in_polygon(Point(*q), T) for q in R if q not in (a, b, c)):
                continue
            tris.append([a, b, c])
            del R[i]
            break
        else:
            return None
    tris.append(R)
    merged = True
    while merged:
        merged = False
        for i in range(len(tris)):
            for j in range(i + 1, len(tris)):
                u = _join(tris[i], tris[j])
                if u is not None and _convex(u):
                    tris[i] = u
                    del tris[j]
                    merged = True
                    break
            if merged:
                break
    return tris


def _open_ring(outer, holes, xy):
    """Contorno externo `outer` com UM furo `holes[0]` (fechadura do TQS, anel em volta de um miolo): devolve duas
    metades simples ligadas por dois cortes contorno->furo (o par de vertices mais proximo e um segundo, o mais oposto
    possivel) ou None. O furo vem em sentido contrario ao contorno, como a borda interna do anel."""
    if len(holes) != 1:
        return None
    o, h = list(outer), list(holes[0])
    P = lambda q: Point(*xy[q])                                       # noqa: E731
    sa = lambda r: sum(xy[r[i - 1]][0] * xy[r[i]][1] - xy[r[i]][0] * xy[r[i - 1]][1] for i in range(len(r))) / 2  # noqa
    total = abs(sa(o)) - abs(sa(h))
    ia, ib = min(((i, j) for i in range(len(o)) for j in range(len(h))),
                 key=lambda ij: P(o[ij[0]]).distance_to(P(h[ij[1]])))
    o = o[ia:] + o[:ia]; h = h[ib:] + h[:ib]                          # o[0]-h[0]: primeiro corte
    n = len(o)
    for c in sorted(range(2, n - 1), key=lambda i: abs(i - n / 2)):
        d = min(range(1, len(h)), key=lambda jj: P(h[jj]).distance_to(P(o[c])))
        A = o[:c + 1] + h[d:] + [h[0]]
        B = o[c:] + [o[0]] + h[:d + 1]
        if len(set(A)) != len(A) or len(set(B)) != len(B):
            continue
        if ring_self_intersects([P(q) for q in A]) or ring_self_intersects([P(q) for q in B]):
            continue
        if abs(abs(sa(A)) + abs(sa(B)) - total) > 0.01 * max(total, 1.0):
            continue
        return [tuple(A), tuple(B)]
    return None


def _area_outside(P, holes, step=0.1):
    """Area (amostrada em grade de `step` m) do poligono P fora de todos os furos."""
    xs = [p.x for p in P]; ys = [p.y for p in P]
    n = 0
    y = min(ys) + step / 2
    while y < max(ys):
        x = min(xs) + step / 2
        while x < max(xs):
            q = Point(x, y)
            if point_in_polygon(q, P) and not any(point_in_polygon(q, h) for h in holes):
                n += 1
            x += step
        y += step
    return n * step * step


def _subtract(P, H):
    """Painel P menos o furo H (qualquer poligono simples): P cortado no prolongamento dos lados de H (padrao do
    escritorio), celulas dentro de H descartadas e vizinhas reunidas enquanto o resultado for convexo. P concavo e antes
    dividido em partes convexas. None se nao der."""
    if _sarea(P) < 0:
        P = P[::-1]
    cells = [list(P)] if _convex(P) else _convex_parts(P)
    if not cells:
        return None
    for j in range(len(H)):
        a, b = H[j - 1], H[j]
        if math.dist(a, b) < 1e-6:
            continue
        nxt = []
        for c in cells:
            for lf in (True, False):
                r = _clip_line(c, a, b, lf)
                if r:
                    nxt.append(r)
        cells = nxt
    HH = [Point(*q) for q in H]
    keep = [c for c in cells if not point_in_polygon(Point(sum(q[0] for q in c) / len(c), sum(q[1] for q in c) / len(c)), HH)]
    merged = True
    while merged:
        merged = False
        for i in range(len(keep)):
            for j in range(i + 1, len(keep)):
                u = _join(keep[i], keep[j])
                if u is not None and _convex(u):
                    keep[i] = u
                    del keep[j]
                    merged = True
                    break
            if merged:
                break
    return [_corners(c, 1e-4) for c in keep]


def _join(A, B, tol=1e-6):
    """Uniao de dois poligonos CCW que dividem um lado inteiro (mesmos 2 vertices), ou None."""
    for i in range(len(A)):
        a0, a1 = A[i], A[(i + 1) % len(A)]
        for j in range(len(B)):
            b0, b1 = B[j], B[(j + 1) % len(B)]
            if math.dist(a0, b1) < tol and math.dist(a1, b0) < tol:
                ring = [A[(i + 1 + k) % len(A)] for k in range(len(A))]          # comeca em a1 ... termina em a0
                ring += [B[(j + 2 + k) % len(B)] for k in range(len(B) - 2)]    # B sem b0,b1
                return ring
    return None


def _snap_to_edges(H, P, tol):
    """Vertices do furo H a menos de tol de um lado do painel P sao projetados sobre ele."""
    out = []
    for q in H:
        best = None
        for i in range(len(P)):
            a, b = P[i], P[(i + 1) % len(P)]
            dx, dy = b[0] - a[0], b[1] - a[1]
            L2 = dx * dx + dy * dy
            if L2 < 1e-12:
                continue
            t = max(0.0, min(1.0, ((q[0] - a[0]) * dx + (q[1] - a[1]) * dy) / L2))
            pr = (a[0] + t * dx, a[1] + t * dy)
            d = math.hypot(q[0] - pr[0], q[1] - pr[1])
            if d <= tol and (best is None or d < best[0]):
                best = (d, pr)
        out.append(best[1] if best else q)
    return out


def _touches_itself(R, tol):
    """Vertice sobre um lado nao vizinho (anel que encosta em si mesmo): o ETABS recusa."""
    n = len(R)
    for i, q in enumerate(R):
        for j in range(n):
            if j in (i, (i - 1) % n):
                continue
            a, b = R[j], R[(j + 1) % n]
            dx, dy = b[0] - a[0], b[1] - a[1]
            L2 = dx * dx + dy * dy
            if L2 < 1e-12:
                continue
            t = ((q[0] - a[0]) * dx + (q[1] - a[1]) * dy) / L2
            if 0 < t < 1 and math.hypot(a[0] + t * dx - q[0], a[1] + t * dy - q[1]) <= tol:
                return True
    return False


def _has_sliver(R, w):
    """Dois lados nao vizinhos antiparalelos, sobrepostos e a menos de w: faixa fina (o ETABS recusa)."""
    n = len(R)
    E = [(R[i], R[(i + 1) % n]) for i in range(n)]
    for i in range(n):
        a, b = E[i]
        ux, uy = b[0] - a[0], b[1] - a[1]
        L = math.hypot(ux, uy)
        if L < 1e-6:
            continue
        ux, uy = ux / L, uy / L
        for j in range(i + 2, n):
            if i == 0 and j == n - 1:
                continue
            c, d = E[j]
            vx, vy = d[0] - c[0], d[1] - c[1]
            M = math.hypot(vx, vy)
            if M < 1e-6 or (ux * vx + uy * vy) / M > -0.995:
                continue
            dist = max(abs((c[0] - a[0]) * uy - (c[1] - a[1]) * ux), abs((d[0] - a[0]) * uy - (d[1] - a[1]) * ux))
            if dist > w:
                continue
            t0, t1 = sorted(((c[0] - a[0]) * ux + (c[1] - a[1]) * uy, (d[0] - a[0]) * ux + (d[1] - a[1]) * uy))
            if min(t1, L) - max(t0, 0.0) > 0.02:
                return True
    return False


def _clean_ring(ring, xy, tol=0.005):
    """Tira do anel vertices repetidos, pontas que voltam sobre a propria linha e vertices alinhados (abertura)."""
    r = [q for i, q in enumerate(ring) if xy[q] != xy[ring[i - 1]]]
    changed = True
    while changed and len(r) > 3:
        changed = False
        for i in range(len(r)):
            a, b, c = xy[r[i - 1]], xy[r[i]], xy[r[(i + 1) % len(r)]]
            u = (b[0] - a[0], b[1] - a[1]); v = (c[0] - b[0], c[1] - b[1])
            nu, nv = math.hypot(*u), math.hypot(*v)
            if nu < 1e-9 or nv < 1e-9 or _almost_straight(a, b, c, tol) or \
                    (abs(u[0] * v[1] - u[1] * v[0]) / (nu * nv) < 1e-3 and u[0] * v[0] + u[1] * v[1] < 0):
                del r[i]
                changed = True
                break
    return r


def _reflex_index(xy):
    """Indice do vertice reentrante de um quadrilatero concavo."""
    s = sum(xy[i - 1][0] * xy[i][1] - xy[i][0] * xy[i - 1][1] for i in range(4))
    for i in range(4):
        a, b, c = xy[i - 1], xy[i], xy[(i + 1) % 4]
        cr = (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0])
        if cr * s < 0:
            return i
    return 0


def _almost_straight(a, b, c, tol=0.01, ang=2.0):
    """Vertice b quase alinhado com a e c: a menos de `tol` (m) da reta a-c, ou desviando menos de `ang` graus
    seguindo em frente. O ETABS descarta esses vertices (visto: 0,3 a 1,1 grau com 1 a 4 cm de flecha)."""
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


def _corners(xy, tol=0.01):
    """Cantos reais do anel: tira, um a um, vertices a menos de `tol` da reta dos vizinhos (o ETABS os descarta)."""
    pts = list(xy)
    changed = True
    while changed and len(pts) > 3:
        changed = False
        for i in range(len(pts)):
            (ax, ay), (bx, by), (cx, cy) = pts[i - 1], pts[i], pts[(i + 1) % len(pts)]
            if _almost_straight((ax, ay), (bx, by), (cx, cy), tol):
                del pts[i]
                changed = True
                break
    return pts


def _union_rings(r1, r2, xy, tol=1e-3):
    """Uniao de dois aneis simples (nomes de ponto) que dividem um trecho de contorno. Devolve (anel, comprimento
    comum) ou (None, 0) se nao ha lado comum ou se a uniao nao e um anel simples (furo, toque em ponto)."""
    def ccw(r):
        a2 = sum(xy[r[i - 1]][0] * xy[r[i]][1] - xy[r[i]][0] * xy[r[i - 1]][1] for i in range(len(r)))
        return list(r) if a2 > 0 else list(reversed(r))
    a = ccw(_insert_touching(list(r1), xy, tol, cand=list(r2)))
    b = ccw(_insert_touching(list(r2), xy, tol, cand=list(r1)))
    ea = [(a[i], a[(i + 1) % len(a)]) for i in range(len(a))]
    eb = [(b[i], b[(i + 1) % len(b)]) for i in range(len(b))]
    sb = set(eb)
    shared = {e for e in ea if (e[1], e[0]) in sb}
    if not shared:
        return None, 0.0
    edges = [e for e in ea if e not in shared] + [e for e in eb if (e[1], e[0]) not in shared]
    nxt: dict = {}
    for p_, q_ in edges:
        if p_ in nxt:
            return None, 0.0
        nxt[p_] = q_
    start = edges[0][0]
    out = [start]
    cur = nxt[start]
    while cur != start:
        if cur not in nxt or len(out) > len(edges):
            return None, 0.0
        out.append(cur)
        cur = nxt[cur]
    if len(out) != len(edges) or len(set(out)) != len(out):
        return None, 0.0
    L = sum(((xy[p_][0] - xy[q_][0]) ** 2 + (xy[p_][1] - xy[q_][1]) ** 2) ** 0.5 for p_, q_ in shared)
    return out, L


def _near_triangle(xy, tol=0.01):
    """Quadrilatero com um vertice a menos de 1 cm da reta dos vizinhos: o ETABS o descarta e cria um triangulo."""
    n = len(xy)
    for i in range(n):
        (ax, ay), (bx, by), (cx, cy) = xy[i - 1], xy[i], xy[(i + 1) % n]
        L = ((cx - ax) ** 2 + (cy - ay) ** 2) ** 0.5
        if L > 0 and abs((cx - ax) * (by - ay) - (cy - ay) * (bx - ax)) / L < tol:
            return True
    return False

