"""Regras do escritorio (Gabriel 2026-12-13): eixo comum viga/pilar/parede, prumada pela secao mais fina,
paineis de laje ate 8 vertices sem corte diagonal."""

import math

from tqs2etabs.domain.config import Config
from tqs2etabs.exporters.etabs.slab_split import SplitOptions, subdivide
from tqs2etabs.geometry_engine import run_engine
from tqs2etabs.geometry_engine.multi_story import thinnest_reference
from tqs2etabs.importers.tqs.ldf import build_model, parse_ldf_text


def _run(text: str):
    cfg = Config()
    return run_engine(build_model(parse_ldf_text(text), None, cfg), cfg).model


# viga de fachada na face dos pilares: eixo da viga a 0,25 m do centroide dos pilares 60x60
FACADE = """\
GEOMETRIA
 1 0,25
 2 500,25
 3 1000,25
 V1 EIXO 1P1 2P2 3P3
 P1 1 CON
 P2 2 CON
 P3 3 CON
FIM
DIMENSOES
 V1 S1 20/50 VOL 1 1
 P1 R 60/60 ANG 0 BASE 30,55 FCK 'C30'
 P2 R 60/60 ANG 0 BASE 30,55 FCK 'C30'
 P3 R 60/60 ANG 0 BASE 30,55 FCK 'C30'
FIM
"""


def test_facade_beam_goes_to_column_axis_with_log():
    m = _run(FACADE)
    ys = {round(m.node(n).y, 3) for n in m.beams["V1"].axis}
    cy = {round(c.centroid.y, 3) for c in m.columns.values()}
    assert len(cy) == 1 and ys == cy                       # viga no eixo dos pilares; pilares parados
    assert any(c.rule == "office-common-axis" for c in m.changes)
    assert any(d.code == "AXIS-I-LINE" and "viga V1" in d.message for d in m.diagnostics)


# viga com "dente" de 10 cm no meio do vao, entre dois pilares no mesmo eixo
JOG = """\
GEOMETRIA
 1 0,0
 2 300,0
 3 300,10
 4 600,10
 V1 EIXO 1P1 2 3 4P2
 P1 1 CON
 P2 4 CON
FIM
DIMENSOES
 V1 S1 20/50 VOL 1 1
 P1 R 40/40 ANG 0 BASE 20,20 FCK 'C30'
 P2 R 40/40 ANG 0 BASE 20,30 FCK 'C30'
FIM
"""


def test_beam_jog_is_straightened_and_collapsed():
    m = _run(JOG)
    pts = [m.node(n).point for n in m.beams["V1"].axis]
    assert {round(p.y, 3) for p in pts} == {0.0}           # P2 tem centroide em y = 0 (BASE 20,30)
    assert all(math.dist((a.x, a.y), (b.x, b.y)) > 0.01 for a, b in zip(pts, pts[1:]))   # dente fundido


def test_curved_corner_slab_is_kept_whole():
    # canto arredondado (arco de 12 pontos): o arco conta como um trecho so -> painel inteiro (Canorte, 2026-12-13)
    arc = [(10 + 5 * math.cos(t), 5 * math.sin(t)) for t in [math.pi / 2 * i / 11 - math.pi / 2 for i in range(12)]]
    poly = [(0.0, -5.0)] + [p for p in arc] + [(0.0, 0.0)]
    res = subdivide(poly, [], SplitOptions(max_vertices=8))
    assert len(res.pieces) == 1
    assert res.cuts["limite de vertices (reta X/Y)"] == 0


def test_angular_slab_over_8_corners_is_split_orthogonally():
    # contorno em escada (12 cantos de verdade): dividido por reta X/Y em pecas de ate 8 cantos
    poly = [(0, 0), (12, 0), (12, 2), (10, 2), (10, 4), (8, 4), (8, 6), (6, 6), (6, 8), (4, 8), (4, 10), (0, 10)]
    poly = [(float(x), float(y)) for x, y in poly]
    res = subdivide(poly, [], SplitOptions(max_vertices=8))
    from tqs2etabs.exporters.etabs.slab_split import _sig_corners
    assert all(_sig_corners(p) <= 8 for p in res.pieces)
    assert abs(sum(abs(_area(p)) for p in res.pieces) - abs(_area(poly))) < 1e-6


def test_inclined_beam_is_not_prolonged_as_diagonal_cut():
    sq = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]
    inclined = [((2.0, 2.0), (5.0, 4.0), 0.2)]             # viga inclinada que morre no meio da laje
    res = subdivide(sq, inclined, SplitOptions())
    assert len(res.pieces) == 1                            # nada de cunha diagonal pelo prolongamento
    res2 = subdivide(sq, inclined, SplitOptions(inclined_cuts="extend"))
    assert len(res2.pieces) == 2


def test_prumada_reference_is_thinnest_section():
    def plan(width_cm):
        return build_model(parse_ldf_text(f"""\
GEOMETRIA
 1 0,0
 2 500,0
 V1 EIXO 1P1 2P2
 P1 1 CON
 P2 2 CON
FIM
DIMENSOES
 V1 S1 20/50 VOL 1 1
 P1 R {width_cm}/{width_cm} ANG 0 BASE 0,0 FCK 'C30'
 P2 R 40/40 ANG 0 BASE 20,20 FCK 'C30'
FIM
"""), None, Config())
    ref = thinnest_reference({"baixo": plan(80), "cima": plan(40)}, Config())
    assert ref["P1"].section.width == 0.40                 # face fixa: o eixo de referencia e o da secao de 40


def _area(p):
    return sum(p[i - 1][0] * p[i][1] - p[i][0] * p[i - 1][1] for i in range(len(p))) / 2


def test_ring_slab_opened_in_two_simple_halves():
    """Laje em anel (fechadura do TQS, ex. varanda em volta da torre): duas metades simples, area do anel conservada,
    sem abertura (a abertura do ETABS cortaria as lajes do miolo)."""
    import math
    from tqs2etabs.domain.geometry import Point
    from tqs2etabs.exporters.etabs.mapping import _open_ring, ring_self_intersects
    xy = {}
    outer, hole = [], []
    for k in range(24):
        t = 2 * math.pi * k / 24
        xy[f"o{k}"] = (10 * math.cos(t), 10 * math.sin(t)); outer.append(f"o{k}")
        xy[f"h{k}"] = (8 * math.cos(-t), 8 * math.sin(-t)); hole.append(f"h{k}")
    halves = _open_ring(tuple(outer), [tuple(hole)], xy)
    assert halves and len(halves) == 2
    sa = lambda r: abs(sum(xy[r[i - 1]][0] * xy[r[i]][1] - xy[r[i]][0] * xy[r[i - 1]][1] for i in range(len(r)))) / 2
    ring = sa(outer) - sa(hole)
    assert abs(sa(halves[0]) + sa(halves[1]) - ring) < 1e-6
    for h in halves:
        assert not ring_self_intersects([Point(*xy[q]) for q in h])
