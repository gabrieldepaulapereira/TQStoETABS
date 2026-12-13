"""Regras do escritorio (2026-12-12) para paredes: prumada, piers por perna, cortes de fora a fora, membrana."""

import pytest

from tqs2etabs.domain.config import Config
from tqs2etabs.domain.elements import ColumnKind
from tqs2etabs.domain.geometry import Point
from tqs2etabs.exporters.etabs.mapping import EtabsMapper, PointIndex, _split_at_nodes
from tqs2etabs.geometry_engine import run_engine
from tqs2etabs.geometry_engine.prumada import harmonize_prumadas, wall_cut_points
from tqs2etabs.importers.tqs.ldf import build_model, parse_ldf_text


def _engine(text: str):
    return run_engine(build_model(parse_ldf_text(text), None, Config()), Config()).model


def _ldf(p1_dims: str, extra_geo: str = "", extra_dims: str = "") -> str:
    return f"""\
GEOMETRIA
         1                0.000000,      0.000000
         2              600.000000,      0.000000
  V1      EIXO     1P1         2N
  P1      1     CON
{extra_geo}FIM
DIMENSOES
  V1     S1 20.0/60.0 VOL 1 1
  P1     {p1_dims}
{extra_dims}FIM
"""


# U com 3 pernas (alma 300 cm, abas 150 cm) e uma aba curta de 40 cm
U_DIMS = """G 0.0,0.0; 300.0,0.0; 300.0,150.0; 280.0,150.0; 280.0,20.0; 20.0,20.0; 20.0,150.0; 0.0,150.0; BASE 0.0,0.0 FCK 'C40'"""


def test_lb_three_is_wall_and_prumada_harmonized():
    wall = _engine(_ldf("R 60.000/20.000  ANG 0.000 BASE 30.000000,10.000000 FCK 'C40'"))   # L/B = 3 -> parede
    assert wall.columns["P1"].kind_hint == ColumnKind.WALL
    frame = _engine(_ldf("R 50.000/20.000  ANG 0.000 BASE 25.000000,10.000000 FCK 'C40'"))  # 2,5 -> frame
    assert frame.columns["P1"].kind_hint == ColumnKind.COLUMN
    out, diag = harmonize_prumadas({"A": wall, "B": frame})
    assert out["B"].columns["P1"].kind_hint == ColumnKind.WALL and len(out["B"].columns["P1"].axes) == 1
    assert any(d.code == "PRU-I-WALL" for d in diag.items)


def test_circular_segment_keeps_frame_with_warning():
    wall = _engine(_ldf("R 60.000/20.000  ANG 0.000 BASE 30.000000,10.000000 FCK 'C40'"))
    circ = _engine(_ldf("C 60.000 BASE 0.000000,0.000000 FCK 'C40'"))
    out, diag = harmonize_prumadas({"A": wall, "B": circ})
    assert out["B"].columns["P1"].kind_hint == ColumnKind.COLUMN
    assert any(d.code == "PRU-W-SHAPE-CHANGE" for d in diag.items)


def _mapper_with(model, story="1-TYP"):
    m = EtabsMapper(Config(), "T")
    m.add_story(story, 3.0, 3.0)
    m.set_base(0.0)
    m.add_plan(model, (story,), plan_key="A", name_prefix="A.")
    return m


def test_piers_per_leg_numbered_and_stable_across_stories():
    model = _engine(_ldf(U_DIMS))
    col = model.columns["P1"]
    assert col.kind_hint == ColumnKind.WALL and len(col.axes) == 3
    m = EtabsMapper(Config(), "T")
    m.add_story("1-TYP", 3.0, 3.0)
    m.add_story("2-TYP", 6.0, 3.0)
    m.set_base(0.0)
    m.add_plan(model, ("1-TYP",), plan_key="A", name_prefix="A.")
    m.add_plan(model, ("2-TYP",), plan_key="B", name_prefix="B.")
    desc, _ = m.build()
    piers = {(a.assignments[0].story, a.assignments[0].pier, round(desc_len(desc, a), 2)) for a in desc.areas
             if a.kind == "PANEL"}
    assert sorted(desc.piers) == ["P1-1", "P1-2", "P1-3"]
    by_story = {}
    for st, p, L in piers:
        by_story.setdefault(st, set()).add((p, L))
    assert by_story["1-TYP"] == by_story["2-TYP"]                 # mesma numeracao nos dois pisos
    longest = max(by_story["1-TYP"], key=lambda t: t[1])
    assert longest[0] == "P1-1"                                    # a maior perna e a 1


def desc_len(desc, area):
    pts = {p.name: p for p in desc.points}
    a, b = pts[area.points[0]], pts[area.points[1]]
    return ((a.x - b.x) ** 2 + (a.y - b.y) ** 2) ** 0.5


def test_short_leg_joins_main_leg_and_single_leg_keeps_plain_name():
    # L com aba de 40 cm (<= 50): um unico pier "P1"
    l_dims = "G 0.0,0.0; 300.0,0.0; 300.0,40.0; 280.0,40.0; 280.0,20.0; 0.0,20.0; BASE 0.0,0.0 FCK 'C40'"
    desc, _ = _mapper_with(_engine(_ldf(l_dims))).build()
    assert desc.piers == ("P1",)


def test_opening_splits_pier_into_a_and_b():
    # duas laminas colineares separadas por vao de 1,5 m (> wall_opening_merge_max = 1,0): P1-1A e P1-1B
    dims = ("G 0.0,0.0; 450.0,0.0; 450.0,20.0; 0.0,20.0; BASE 0.0,0.0 FCK 'C40'\n"
            "     LAMINAS 1 2\n"
            "          0.0,0.0; 150.0,0.0; 150.0,20.0; 0.0,20.0; 0.0,0.0;\n"
            "          300.0,0.0; 450.0,0.0; 450.0,20.0; 300.0,20.0; 300.0,0.0;")
    model = _engine(_ldf(dims))
    assert len(model.columns["P1"].axes) == 2
    desc, _ = _mapper_with(model).build()
    assert sorted(desc.piers) == ["P1-1A", "P1-1B"]


def test_cut_from_other_story_splits_wall_but_not_into_slivers():
    from tqs2etabs.domain.elements import AxisSegment
    seg = AxisSegment(Point(0, 5), Point(6, 5), 0.2)          # linha sem nos deste piso
    model = _engine(_ldf("R 60.000/20.000  ANG 0.000 BASE 30.000000,10.000000 FCK 'C40'"))
    idx = PointIndex([Point(2.0, 5.0), Point(4.0, 5.0), Point(4.1, 5.0)])
    pieces = _split_at_nodes(seg, model, 0.01, idx, min_spacing=0.25)
    cuts = sorted({round(p[0].x, 3) for p in pieces} | {round(p[1].x, 3) for p in pieces})
    assert cuts == [0.0, 2.0, 4.0, 6.0]                         # 4,1 a 10 cm de 4,0: nao vira lasca


def test_wall_cut_points_only_nodes_touching_walls():
    model = _engine(_ldf(U_DIMS, extra_geo="         3              150.000000,    500.000000\n"))
    pts = wall_cut_points({"A": model}, 0.01)
    assert all(p.y < 2.0 for p in pts)                          # no 3 (longe da parede) nao entra


def test_general_polygon_walls_get_axes():
    import math
    from tqs2etabs.domain.geometry import Point
    from tqs2etabs.geometry_engine.column_axes import decompose_general, lamina_axis

    def rot(pts, ang):
        c, s = math.cos(math.radians(ang)), math.sin(math.radians(ang))
        return tuple(Point(x * c - y * s, x * s + y * c) for x, y in pts)
    # parede 3,0 x 0,25 girada 50 graus (Flamboyant): 1 retangulo, eixo de 3,0 m
    rects, how = decompose_general(rot([(0, 0), (3, 0), (3, 0.25), (0, 0.25)], 50))
    assert len(rects) == 1 and how == "rotacionado"
    assert abs(lamina_axis(rects[0]).length - 3.0) < 1e-6
    # T com ruido de 1e-7 (GT P15): decompoe em 2 retangulos
    t = [(0, 0), (0.5, 0), (0.5, 2.7), (0, 2.7), (0, 1.7), (-1.0, 1.7 + 1e-7), (-1.0, 1.0), (0, 1.0)]
    rects, _ = decompose_general(tuple(Point(x, y) for x, y in t))
    assert len(rects) == 2
    # trapezio (ponta chanfrada a 25 graus): retangulo equivalente com a mesma area
    rects, how = decompose_general((Point(0, 0), Point(0.3, 0), Point(0.3, 15.6), Point(0, 15.74)))
    ax = lamina_axis(rects[0])
    assert how == "aproximado" and abs(ax.length * ax.thickness - 0.3 * 15.67) < 1e-3
