"""Comparacao 2: modelo GERADO x modelo de REFERENCIA do escritorio (feito a mao), ambos lidos do ETABS.

Equivalencia ESTRUTURAL, nao textual: nomes de objetos, numeracao de pontos e malha diferem entre os dois, entao
o casamento e geometrico:
- pavimentos por cota (tol `story_tol`);
- translacao em planta estimada (origem do gerado e o canto inferior esquerdo; a da referencia e livre) pela
  mediana das diferencas dos centroides dos piers de mesmo nome; sem piers comuns, pelos eixos de mesmo rotulo;
  sem isso, pelo canto inferior esquerdo das paredes/barras. O metodo e o residuo sao relatados;
- paredes e vigas como COMPRIMENTO UNICO EM PLANTA por linha (trechos colineares fundidos), para nao depender da
  malha (a referencia pode subdividir paineis na horizontal ou na vertical);
- pier gerado <-> pier(s) da referencia pela sobreposicao das paredes em planta;
- lajes por area em planta.

Toda divergencia e relatada (WARNING), nunca corrigida. As tolerancias estao nos parametros, documentadas.
As revisoes TQS e ETABS de um par podem nao ser a mesma: divergencia aqui nao e, por si, erro do conversor.
"""

from __future__ import annotations

import math
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Iterable

from ..domain.diagnostics import Diagnostic, DiagnosticCollector, Source
from ..exporters.etabs.snapshot import EtabsSnapshot, SArea, SFrame

V = Source.VALIDATION


# =============================================================================== geometria de linhas
@dataclass
class LineSet:
    """Segmentos em planta agrupados por reta suporte; comprimento unico = uniao dos intervalos."""

    ang_tol_deg: float = 1.0
    off_tol: float = 0.05
    groups: dict[tuple[int, int], list[tuple[float, float, object]]] = field(default_factory=lambda: defaultdict(list))

    def _key(self, x1: float, y1: float, x2: float, y2: float) -> tuple[tuple[int, int], float, float]:
        th = math.atan2(y2 - y1, x2 - x1) % math.pi
        if th > math.pi - math.radians(self.ang_tol_deg) / 2:
            th = 0.0
        c, s = math.cos(th), math.sin(th)
        d = -s * x1 + c * y1
        t1, t2 = c * x1 + s * y1, c * x2 + s * y2
        key = (round(math.degrees(th) / self.ang_tol_deg), round(d / self.off_tol))
        return key, min(t1, t2), max(t1, t2)

    def add(self, x1: float, y1: float, x2: float, y2: float, tag: object = None) -> None:
        if math.hypot(x2 - x1, y2 - y1) < 1e-4:
            return
        key, a, b = self._key(x1, y1, x2, y2)
        self.groups[key].append((a, b, tag))

    @staticmethod
    def _union(iv: Iterable[tuple[float, float]]) -> list[tuple[float, float]]:
        out: list[list[float]] = []
        for a, b in sorted(iv):
            if out and a <= out[-1][1] + 1e-4:
                out[-1][1] = max(out[-1][1], b)
            else:
                out.append([a, b])
        return [(a, b) for a, b in out]

    def length(self) -> float:
        return sum(b - a for iv in self.groups.values() for a, b in self._union((x, y) for x, y, _ in iv))

    def overlap(self, x1: float, y1: float, x2: float, y2: float) -> tuple[float, Counter]:
        """Comprimento do segmento coberto por este conjunto + comprimento coberto por tag."""
        key, a, b = self._key(x1, y1, x2, y2)
        by_tag: Counter = Counter()
        cover: list[tuple[float, float]] = []
        for dk in (-1, 0, 1):
            for dd in (-1, 0, 1):
                k = ((key[0] + dk) % round(180 / self.ang_tol_deg), key[1] + dd)
                for p, q, tag in self.groups.get(k, ()):
                    lo, hi = max(a, p), min(b, q)
                    if hi > lo + 1e-4:
                        cover.append((lo, hi))
                        by_tag[tag] += hi - lo
        return sum(q - p for p, q in self._union(cover)), by_tag


def _translate_frames(fs: list[SFrame], dx: float, dy: float) -> list[tuple[float, float, float, float, SFrame]]:
    return [(f.xi + dx, f.yi + dy, f.xj + dx, f.yj + dy, f) for f in fs]


def _wall_segments(areas: list[SArea], dx: float = 0.0, dy: float = 0.0) -> list[tuple[float, float, float, float, SArea]]:
    out = []
    for a in areas:
        x1, y1, x2, y2 = a.plan_segment()
        out.append((x1 + dx, y1 + dy, x2 + dx, y2 + dy, a))
    return out


# =============================================================================== perfil de modelagem
def modeling_profile(s: EtabsSnapshot) -> dict[str, object]:
    """Como o modelo foi montado (independe do outro lado): o que o escritorio faz, em numeros."""
    walls = [a for a in s.areas if a.kind == "WALL"]
    floors = [a for a in s.areas if a.kind == "FLOOR"]
    beams = [f for f in s.frames if f.kind == "BEAM"]
    cols = [f for f in s.frames if f.kind == "COLUMN"]
    elev = {st.name: st for st in s.stories}
    # paineis por pavimento por pier: subdivisao vertical = altura do painel / pe-direito
    vfrac = [((max(a.zs) - min(a.zs)) / elev[a.story].height) for a in walls if a.story in elev and elev[a.story].height > 0]
    sec = s.sections

    def kinds(objs, attr):
        return dict(Counter(getattr(sec.get(o.section), attr, "?") for o in objs).most_common(6))

    col_ratio = []
    for f in cols:
        ss = sec.get(f.section)
        if ss and ss.depth and ss.width:
            col_ratio.append(max(ss.depth, ss.width) / min(ss.depth, ss.width))
    mods = defaultdict(Counter)
    for o, k in [(f, "vigas") for f in beams] + [(f, "pilares-frame") for f in cols] + \
                [(a, "paredes") for a in walls] + [(a, "lajes") for a in floors]:
        ss = sec.get(o.section)
        if ss:
            mods[k][ss.modifiers] += 1
    return {
        "versao_etabs": s.program_version,
        "pavimentos": len(s.stories),
        "base": s.base_elevation,
        "contagens": s.counts(),
        "paineis_parede_por_pier_e_pavimento": round(statistics.mean(
            Counter((a.pier or a.label, a.story) for a in walls).values()), 2) if walls else 0,
        "fracao_vertical_do_painel(1=painel inteiro no PD)": round(statistics.median(vfrac), 3) if vfrac else None,
        "comprimento_mediano_painel_m": round(statistics.median(a.length_xy for a in walls), 3) if walls else None,
        "paredes_sem_pier": sum(1 for a in walls if not a.pier),
        "tipo_modelagem_paredes": kinds(walls, "shape"),
        "tipo_modelagem_lajes": kinds(floors, "shape"),
        "insercao_vigas": dict(Counter(f.cardinal for f in beams).most_common(4)),
        "insercao_lajes": dict(Counter(a.cardinal for a in floors).most_common(4)),
        "vigas_com_liberacao": sum(1 for f in beams if f.released),
        "lajes_com_diafragma": sum(1 for a in floors if a.diaphragm),
        "diafragmas": dict(Counter(a.diaphragm for a in floors if a.diaphragm).most_common(5)),
        "pilares_frame": len(cols),
        "pilares_frame_max_L/B": round(max(col_ratio), 2) if col_ratio else None,
        "restricoes_base": dict(Counter("".join("1" if d else "0" for d in r.dofs) for r in s.restraints).most_common(3)),
        "modificadores": {k: {",".join(f"{v:g}" for v in m): n for m, n in c.most_common(3)} for k, c in mods.items()},
        "materiais_concreto": sorted(m.name for m in s.materials.values() if m.fc),
    }


# =============================================================================== comparacao
@dataclass
class StoryRow:
    gen: str
    ref: str
    elevation: float
    gen_height: float
    ref_height: float
    wall_len: tuple[float, float]
    beam_len: tuple[float, float]
    beam_cov: tuple[float, float]        # % do gerado coberto pela ref; % da ref coberto pelo gerado
    floor_area: tuple[float, float]
    columns: tuple[int, int]
    piers: tuple[int, int]


@dataclass
class PierRow:
    story: str
    gen_pier: str
    ref_piers: str
    gen_len: float
    ref_len: float
    covered: float          # comprimento do pier gerado coberto por paredes da referencia
    gen_t: float
    ref_t: float


@dataclass
class ReferenceComparison:
    gen_source: str
    ref_source: str
    offset: tuple[float, float]
    offset_method: str
    offset_residual: float
    stories_matched: int
    stories_gen_only: list[str]
    stories_ref_only: list[str]
    story_rows: list[StoryRow]
    pier_rows: list[PierRow]
    beam_section_diffs: Counter
    column_rows: list[tuple[str, str, str, str]]          # (story, gen, ref, observacao)
    profile_gen: dict[str, object]
    profile_ref: dict[str, object]
    diagnostics: tuple[Diagnostic, ...]

    def totals(self) -> dict[str, tuple[float, float]]:
        t: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0])
        for r in self.story_rows:
            for k in ("wall_len", "beam_len", "floor_area"):
                v = getattr(r, k)
                t[k][0] += v[0]
                t[k][1] += v[1]
        return {k: (round(v[0], 2), round(v[1], 2)) for k, v in t.items()}


def _centroids(walls: list[SArea]) -> dict[str, tuple[float, float]]:
    acc: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0, 0.0])
    for a in walls:
        if not a.pier:
            continue
        L = a.length_xy
        x1, y1, x2, y2 = a.plan_segment()
        acc[a.pier][0] += L * (x1 + x2) / 2
        acc[a.pier][1] += L * (y1 + y2) / 2
        acc[a.pier][2] += L
    return {p: (v[0] / v[2], v[1] / v[2]) for p, v in acc.items() if v[2] > 0}


def estimate_offset(gen: EtabsSnapshot, ref: EtabsSnapshot) -> tuple[float, float, str, float]:
    """Translacao (dx, dy) que leva o gerado ao sistema da referencia."""
    cg = _centroids([a for a in gen.areas if a.kind == "WALL"])
    cr = _centroids([a for a in ref.areas if a.kind == "WALL"])
    common = sorted(cg.keys() & cr.keys())
    if len(common) >= 3:
        dxs = [cr[p][0] - cg[p][0] for p in common]
        dys = [cr[p][1] - cg[p][1] for p in common]
        dx, dy = statistics.median(dxs), statistics.median(dys)
        res = statistics.median(math.hypot(cr[p][0] - cg[p][0] - dx, cr[p][1] - cg[p][1] - dy) for p in common)
        if res < 0.5:
            return dx, dy, f"centroides de {len(common)} piers de mesmo nome", res
    gg = {(l, d): c for l, d, c in gen.grids}
    gr = {(l, d): c for l, d, c in ref.grids}
    cx = [gr[k] - gg[k] for k in gg.keys() & gr.keys() if k[1] == "X"]
    cy = [gr[k] - gg[k] for k in gg.keys() & gr.keys() if k[1] == "Y"]
    if len(cx) >= 2 and len(cy) >= 2:
        dx, dy = statistics.median(cx), statistics.median(cy)
        res = statistics.median([abs(c - dx) for c in cx] + [abs(c - dy) for c in cy])
        if res < 0.5:
            return dx, dy, f"{len(cx) + len(cy)} eixos de mesmo rotulo", res

    def corner(s: EtabsSnapshot) -> tuple[float, float]:
        xs = [x for a in s.areas if a.kind == "WALL" for x in a.xs] + [x for f in s.frames for x in (f.xi, f.xj)]
        ys = [y for a in s.areas if a.kind == "WALL" for y in a.ys] + [y for f in s.frames for y in (f.yi, f.yj)]
        return (min(xs), min(ys)) if xs else (0.0, 0.0)

    (gx, gy), (rx, ry) = corner(gen), corner(ref)
    return rx - gx, ry - gy, "canto inferior esquerdo (sem piers/eixos comuns: conferir)", float("nan")


def compare_reference(gen: EtabsSnapshot, ref: EtabsSnapshot, story_tol: float = 0.02, col_tol: float = 0.10,
                      max_listed: int = 25, height_tol: float = 0.005) -> ReferenceComparison:
    diag = DiagnosticCollector()
    dx, dy, method, residual = estimate_offset(gen, ref)
    diag.info("REF-I-OFFSET", f"Translacao gerado->referencia: dx={dx:.3f} dy={dy:.3f} m ({method}; residuo mediano "
              f"{residual:.3f} m)", V)
    if math.isnan(residual) or residual > 0.10:
        diag.warning("REF-W-OFFSET", "Alinhamento em planta incerto: as comparacoes por posicao podem estar deslocadas", V)

    # ---------------------------------------------------------------- pavimentos por cota
    gen_st, ref_st = sorted(gen.stories, key=lambda s: s.elevation), sorted(ref.stories, key=lambda s: s.elevation)

    def match(dz: float) -> tuple[list[tuple], set[str]]:
        prs: list[tuple] = []
        usd: set[str] = set()
        for g in gen_st:
            best = min((r for r in ref_st if r.name not in usd), key=lambda r: abs(r.elevation - g.elevation - dz),
                       default=None)
            if best is not None and abs(best.elevation - g.elevation - dz) <= story_tol:
                prs.append((g, best))
                usd.add(best.name)
        return prs, usd

    pairs, used = match(0.0)
    # referencia com outro "zero" vertical: testa as translacoes que casam algum par de pavimentos
    cands = Counter(round(r.elevation - g.elevation, 2) for g in gen_st for r in ref_st)
    dz_best = max((dz for dz, _ in cands.most_common(30)), key=lambda dz: len(match(dz)[0]), default=0.0)
    if len(match(dz_best)[0]) > max(len(pairs), 3) * 1.5:
        pairs, used = match(dz_best)
        diag.warning("REF-W-DATUM", f"Referencia com outra origem vertical: cotas casadas com dz={dz_best:+.2f} m "
                     f"({len(pairs)} pavimentos)", V)
    g_only = [g.name for g in gen_st if g.name not in {p[0].name for p in pairs}]
    r_only = [r.name for r in ref_st if r.name not in used]
    if abs(gen.base_elevation - ref.base_elevation) > story_tol:
        diag.warning("REF-W-BASE", f"Base: gerado {gen.base_elevation:.3f} x referencia {ref.base_elevation:.3f} m", V)
    diag.info("REF-I-STORIES", f"Pavimentos: gerado {len(gen_st)}, referencia {len(ref_st)}, casados por cota {len(pairs)}", V)
    if g_only:
        diag.warning("REF-W-STORY-GEN-ONLY", f"{len(g_only)} pavimento(s) do gerado sem cota correspondente na referencia: "
                     f"{', '.join(g_only[:max_listed])}", V)
    if r_only:
        diag.warning("REF-W-STORY-REF-ONLY", f"{len(r_only)} pavimento(s) da referencia sem cota correspondente no gerado: "
                     f"{', '.join(r_only[:max_listed])}", V)
    for g, r in pairs:
        if abs(g.height - r.height) > height_tol:
            diag.warning("REF-W-STORY-HEIGHT", f"{g.name} x {r.name} (cota {g.elevation:.2f}): PD {g.height:.3f} x {r.height:.3f}", V)

    sec_g, sec_r = gen.sections, ref.sections
    story_rows: list[StoryRow] = []
    pier_rows: list[PierRow] = []
    beam_diffs: Counter = Counter()
    col_rows: list[tuple[str, str, str, str]] = []

    def dims(sec, name):
        s = sec.get(name)
        return (round(s.width, 3), round(s.depth, 3)) if s and s.depth else None

    for g, r in pairs:
        gw = [a for a in gen.areas_on(g.name) if a.kind == "WALL"]
        rw = [a for a in ref.areas_on(r.name) if a.kind == "WALL"]
        gb = [f for f in gen.frames_on(g.name) if f.kind == "BEAM"]
        rb = [f for f in ref.frames_on(r.name) if f.kind == "BEAM"]
        gc = [f for f in gen.frames_on(g.name) if f.kind == "COLUMN"]
        rc = [f for f in ref.frames_on(r.name) if f.kind == "COLUMN"]
        gf = [a for a in gen.areas_on(g.name) if a.kind == "FLOOR"]
        rf = [a for a in ref.areas_on(r.name) if a.kind == "FLOOR"]
        go = sum(a.area_xy for a in gen.areas_on(g.name) if a.kind == "OPENING")
        ro = sum(a.area_xy for a in ref.areas_on(r.name) if a.kind == "OPENING")

        # paredes: comprimento unico e casamento de piers
        Lg, Lr = LineSet(), LineSet()
        for x1, y1, x2, y2, a in _wall_segments(gw, dx, dy):
            Lg.add(x1, y1, x2, y2, a.pier)
        for x1, y1, x2, y2, a in _wall_segments(rw):
            Lr.add(x1, y1, x2, y2, a.pier or "(sem pier)")
        by_pier: dict[str, list] = defaultdict(list)
        for seg in _wall_segments(gw, dx, dy):
            by_pier[seg[4].pier or "(sem pier)"].append(seg)
        ref_pier_len: dict[str, float] = {}
        for p in {a.pier or "(sem pier)" for a in rw}:
            ls = LineSet()
            for x1, y1, x2, y2, a in _wall_segments([a for a in rw if (a.pier or "(sem pier)") == p]):
                ls.add(x1, y1, x2, y2)
            ref_pier_len[p] = ls.length()
        for p, segs in sorted(by_pier.items()):
            ls = LineSet()
            cov_total, tags = 0.0, Counter()
            for x1, y1, x2, y2, a in segs:
                ls.add(x1, y1, x2, y2)
            seen = LineSet()
            for x1, y1, x2, y2, a in segs:
                # cobertura sem dupla contagem de paineis empilhados: so o que ainda nao foi visto
                c_seen, _ = seen.overlap(x1, y1, x2, y2)
                if c_seen >= math.hypot(x2 - x1, y2 - y1) - 1e-4:
                    continue
                c, t = Lr.overlap(x1, y1, x2, y2)
                cov_total += c
                tags.update(t)
                seen.add(x1, y1, x2, y2)
            gl = ls.length()
            refs = [k for k, v in tags.most_common() if v > 0.05]
            gt = statistics.median(sec_g[a.section].thickness for *_, a in segs if a.section in sec_g) if segs else 0.0
            rt_list = [sec_r[a.section].thickness for a in rw if (a.pier or "(sem pier)") in refs[:1] and a.section in sec_r]
            pier_rows.append(PierRow(g.name, p, "+".join(refs) or "-", round(gl, 3),
                                     round(sum(ref_pier_len.get(k, 0.0) for k in refs), 3),
                                     round(min(cov_total, gl), 3), round(gt, 3),
                                     round(statistics.median(rt_list), 3) if rt_list else 0.0))

        # vigas: comprimento unico e cobertura mutua
        Bg, Br = LineSet(), LineSet()
        for x1, y1, x2, y2, f in _translate_frames(gb, dx, dy):
            Bg.add(x1, y1, x2, y2, f)
        for f in rb:
            Br.add(f.xi, f.yi, f.xj, f.yj, f)
        cov_g = sum(Br.overlap(x1, y1, x2, y2)[0] for x1, y1, x2, y2, _ in _translate_frames(gb, dx, dy))
        cov_r = sum(Bg.overlap(f.xi, f.yi, f.xj, f.yj)[0] for f in rb)
        tot_g = sum(f.length_xy for f in gb) or 1.0
        tot_r = sum(f.length_xy for f in rb) or 1.0
        for x1, y1, x2, y2, f in _translate_frames(gb, dx, dy):
            c, tags = Br.overlap(x1, y1, x2, y2)
            if c < 0.5 * f.length_xy or not tags:
                continue
            rf_ = max(tags.items(), key=lambda kv: kv[1])[0]
            dg, dr = dims(sec_g, f.section), dims(sec_r, rf_.section)
            if dg and dr and dg != dr:
                beam_diffs[(f"{dg[0]*100:g}x{dg[1]*100:g}", f"{dr[0]*100:g}x{dr[1]*100:g}")] += 1

        # pilares-frame: casamento por posicao
        for f in gc:
            x, y = f.xi + dx, f.yi + dy
            near = [c for c in rc if math.hypot(c.xi - x, c.yi - y) <= col_tol]
            if near:
                dg, dr = dims(sec_g, f.section), dims(sec_r, near[0].section)
                if dg and dr and sorted(dg) != sorted(dr):
                    col_rows.append((g.name, f"{f.label} {f.section}", f"{near[0].label} {near[0].section}", "secao diferente"))
            else:
                cov, tags = Lr.overlap(x - 0.3, y, x + 0.3, y)
                cov2, tags2 = Lr.overlap(x, y - 0.3, x, y + 0.3)
                if cov + cov2 > 0:
                    t = (tags + tags2).most_common(1)[0][0]
                    col_rows.append((g.name, f"{f.label} {f.section}", f"parede {t}", "frame no gerado, shell na referencia"))
                else:
                    col_rows.append((g.name, f"{f.label} {f.section}", "-", "sem pilar na referencia"))
        for c in rc:
            if not any(math.hypot(c.xi - (f.xi + dx), c.yi - (f.yi + dy)) <= col_tol for f in gc):
                cov, tags = Lg.overlap(c.xi - 0.3, c.yi, c.xi + 0.3, c.yi)
                cov2, tags2 = Lg.overlap(c.xi, c.yi - 0.3, c.xi, c.yi + 0.3)
                obs = (f"frame na referencia, shell no gerado ({(tags + tags2).most_common(1)[0][0]})"
                       if cov + cov2 > 0 else "pilar so na referencia")
                col_rows.append((g.name, "-", f"{c.label} {c.section}", obs))

        story_rows.append(StoryRow(
            g.name, r.name, round(g.elevation, 3), g.height, r.height,
            (round(Lg.length(), 2), round(Lr.length(), 2)),
            (round(Bg.length(), 2), round(Br.length(), 2)),
            (round(100 * cov_g / tot_g, 1), round(100 * cov_r / tot_r, 1)),
            (round(sum(a.area_xy for a in gf) - go, 1), round(sum(a.area_xy for a in rf) - ro, 1)),
            (len(gc), len(rc)),
            (len({a.pier for a in gw if a.pier}), len({a.pier for a in rw if a.pier})),
        ))

    # ---------------------------------------------------------------- diagnosticos-resumo
    def rel(a: float, b: float) -> float:
        return abs(a - b) / max(abs(b), 1e-9)

    for row in story_rows:
        tag = f"{row.gen} x {row.ref} (cota {row.elevation:.2f})"
        if row.wall_len[1] and rel(*row.wall_len) > 0.05:
            diag.warning("REF-W-WALL-LENGTH", f"{tag}: comprimento de parede em planta {row.wall_len[0]:.2f} x {row.wall_len[1]:.2f} m", V)
        if row.beam_len[1] and min(row.beam_cov) < 90:
            diag.warning("REF-W-BEAMS", f"{tag}: vigas {row.beam_len[0]:.1f} x {row.beam_len[1]:.1f} m; cobertura "
                         f"gerado->ref {row.beam_cov[0]:.0f}%, ref->gerado {row.beam_cov[1]:.0f}%", V)
        if row.floor_area[1] and rel(*row.floor_area) > 0.05:
            diag.warning("REF-W-FLOOR-AREA", f"{tag}: area de laje {row.floor_area[0]:.1f} x {row.floor_area[1]:.1f} m2", V)
    for p in pier_rows:
        if p.gen_len and p.covered < 0.9 * p.gen_len:
            diag.warning("REF-W-PIER-POSITION", f"{p.story} pier {p.gen_pier}: so {p.covered:.2f} de {p.gen_len:.2f} m "
                         f"coincidem com paredes da referencia ({p.ref_piers})", V)
        if p.ref_t and abs(p.gen_t - p.ref_t) > 0.005:
            diag.warning("REF-W-PIER-THICKNESS", f"{p.story} pier {p.gen_pier}: espessura {p.gen_t:.2f} x {p.ref_t:.2f} m "
                         f"({p.ref_piers})", V)
    for (dg, dr), n in beam_diffs.most_common(max_listed):
        diag.warning("REF-W-BEAM-SECTION", f"{n} viga(s) {dg} no gerado sobre viga {dr} na referencia", V)
    for st, gname, rname, obs in col_rows[:max_listed]:
        diag.warning("REF-W-COLUMN", f"{st}: {gname} x {rname}: {obs}", V)
    if len(col_rows) > max_listed:
        diag.warning("REF-W-COLUMN", f"... e mais {len(col_rows) - max_listed} ocorrencia(s) de pilar-frame", V)

    return ReferenceComparison(gen.source, ref.source, (dx, dy), method, residual, len(pairs), g_only, r_only,
                               story_rows, pier_rows, beam_diffs, col_rows, modeling_profile(gen),
                               modeling_profile(ref), diag.as_tuple())
