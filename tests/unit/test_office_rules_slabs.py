"""Regras do escritorio (2026-12-12) para lajes e retornos de pilar-parede, medidas nos modelos de referencia."""

from tqs2etabs.domain.elements import AxisSegment
from tqs2etabs.domain.geometry import Point
from tqs2etabs.exporters.etabs.slab_split import SplitOptions, area, regularize, subdivide
from tqs2etabs.geometry_engine.column_axes import merge_side_by_side, return_axis


def _rect(x0, y0, x1, y1):
    return (Point(x0, y0), Point(x1, y0), Point(x1, y1), Point(x0, y1))


# ------------------------------------------------------------ retornos e paredes lado a lado
def test_stubby_lip_axis_is_perpendicular_to_contact_face():
    # alma vertical 0,26 x 3,0 e aba de 0,40 (alem da face) x 0,50 de espessura, encostada pela esquerda
    web = _rect(-0.26, -3.0, 0.0, 0.21)
    lip = _rect(0.0, -0.29, 0.40, 0.21)
    ax = return_axis(lip, [web], 0.005)
    assert ax is not None
    assert abs(ax.start.y - ax.end.y) < 1e-9                  # horizontal (o lado maior, 0,50, e vertical)
    assert abs(ax.thickness - 0.50) < 1e-9 and abs(ax.length - 0.40) < 1e-9


def test_square_lip_follows_contact_and_long_wall_keeps_long_side_rule():
    base = _rect(-2.37, -11.22, 2.37, -10.84)
    lip = _rect(-2.37, -10.84, -2.07, -10.54)                # 30 x 30 em cima da alma: retorno vertical
    ax = return_axis(lip, [base], 0.005)
    assert ax is not None and abs(ax.start.x - ax.end.x) < 1e-9
    assert return_axis(base, [lip], 0.005) is None            # lamina alongada: regra do lado maior


def test_side_by_side_laminas_become_one_wall():
    # parede de 30 cm com rebaixo: decomposicao deu 19 cm + 11 cm lado a lado (o escritorio usa uma so)
    a = AxisSegment(Point(-2.28, -8.86), Point(-2.28, 0.45), 0.19)
    b = AxisSegment(Point(-2.13, -3.78), Point(-2.13, 0.30), 0.11)
    c = AxisSegment(Point(-2.13, -8.86), Point(-2.13, -6.28), 0.11)
    segs, n = merge_side_by_side([a, b, c], 0.005)
    assert n == 2 and len(segs) == 1
    s = segs[0]
    assert abs(s.thickness - 0.30) < 1e-6 and abs(s.start.x + 2.225) < 1e-6
    assert abs(min(s.start.y, s.end.y) + 8.86) < 1e-6 and abs(max(s.start.y, s.end.y) - 0.45) < 1e-6


# ------------------------------------------------------------ subdivisao de lajes
def test_internal_beam_always_splits_and_area_is_kept():
    R = [(0, 0), (10, 0), (10, 6), (0, 6)]
    r = subdivide(R, [((4, 0), (4, 6), 0.2), ((0, 3), (2, 3), 0.2)])   # viga atravessando + viga que morre
    assert len(r.pieces) == 3 and all(len(p) == 4 for p in r.pieces)
    assert abs(sum(abs(area(p)) for p in r.pieces) - 60) < 1e-6


def test_reentrant_corner_cut_only_on_beam_alignment():
    L = [(0, 0), (10, 0), (10, 5), (5, 5), (5, 10), (0, 10)]
    assert len(subdivide(L, []).pieces) == 1                  # sem viga alinhada: dente fica (painel em L)
    r = subdivide(L, [((5, 5), (5, 10), 0.2)])                # viga chega no canto: corta no alinhamento
    assert len(r.pieces) == 2 and all(len(p) == 4 for p in r.pieces)
    strict = subdivide(L, [], SplitOptions(reflex_cuts="all"))  # opcao: so quadrilateros
    assert len(strict.pieces) == 2


def test_no_triangle_is_ever_created():
    # trapezio: a unica forma de cortar no canto reentrante geraria triangulo -> corte recusado
    T = [(0, 0), (6, 0), (6, 4), (3, 1), (0, 4)]
    r = subdivide(T, [], SplitOptions(reflex_cuts="all"))
    assert all(len(p) >= 4 for p in r.pieces)


def test_column_notch_on_outline_is_flattened_to_support_line():
    # contorno contorna a face de um pilar (dente de 25 cm) sobre a linha de uma viga em y = 0
    ring = [(0, 0), (4, 0), (4, 0.25), (4.5, 0.25), (4.5, 0), (10, 0), (10, 6), (0, 6)]
    p, n = regularize(ring, [((0, 0), (10, 0))], 0.5, 0.01)
    assert n >= 1 and len(p) == 4
    assert abs(abs(area(p)) - 60) < 1e-6                     # a laje cresce sobre o pilar (0,125 m2)


def test_concave_quad_is_detected():
    from tqs2etabs.exporters.etabs.slab_split import concave_quad
    assert not concave_quad([(0, 0), (4, 0), (4, 3), (0, 3)])
    # quina reentrante (seta): o ETABS nao cria area de 4 nos assim
    assert concave_quad([(0, 0), (4, 0), (1, 1), (0, 4)])
    assert not concave_quad([(0, 0), (4, 0), (4, 3), (2, 4), (0, 3)])


def test_slab_spike_vertex_is_removed_with_log():
    """Flamboyant L11: o contorno passa do no do pilar e volta (cruza a si mesmo); tirar o vertice desfaz o cruzamento."""
    from tqs2etabs.domain.config import Config
    from tqs2etabs.exporters.etabs import build_description
    from tqs2etabs.geometry_engine import run_engine
    from tqs2etabs.importers.tqs.ldf import build_model, parse_ldf_text
    ldf = """\
GEOMETRIA
 1 0,0
 2 250,0
 3 215,-10
 4 215,500
 5 0,500
 V1 EIXO 4P4 5P5
 V2 EIXO 5P5 1P1
 P1 1 CON
 P4 4 CON
 P5 5 CON
 L1 GRE AREA 107500 1 2 3 4 5 ANG 0.000
FIM
DIMENSOES
 V1 S1 20/60 VOL 1 1
 V2 S1 20/60 VOL 1 1
 P1 R 30/30 ANG 0 BASE 15,15 FCK 'C40'
 P4 R 30/30 ANG 0 BASE 15,15 FCK 'C40'
 P5 R 30/30 ANG 0 BASE 15,15 FCK 'C40'
 L1 12.000 LARM 2 1
FIM
"""
    cfg = Config()
    m = run_engine(build_model(parse_ldf_text(ldf), None, cfg), cfg).model
    desc, diags = build_description(m, cfg)
    codes = [d.code for d in diags]
    assert "EXP-W-SLAB-SPIKE-REMOVED" in codes and "EXP-E-SLAB-SELF-INTERSECT" not in codes


def test_self_touching_opening_is_split_into_simple_loops():
    """Flamboyant L18: abertura cujo contorno passa duas vezes pelo mesmo ponto (o ETABS recusa)."""
    from tqs2etabs.exporters.etabs.mapping import _simple_loops
    loops = _simple_loops(list("abcdefcgh"))
    assert sorted(map(tuple, loops)) == [("a", "b", "c", "g", "h"), ("c", "d", "e", "f")]
    assert _simple_loops(list("abcd")) == [tuple("abcd")]


def test_triangle_union_with_neighbor_keeps_nodes_and_is_not_triangle():
    from tqs2etabs.exporters.etabs.mapping import _corners, _union_rings
    # retangulo 0..8 x 0..10 (vizinho) + faixa triangular em balanco sobre o lado de cima (como NEX GARAGEM01.L2)
    xy = {"a": (0, 0), "b": (8, 0), "c": (8, 10), "d": (0, 10),
          "t1": (1, 10), "t2": (7, 10), "t3": (7.5, 10), "t4": (7.5, 11)}
    tri = ["t1", "t2", "t3", "t4"]                      # t2 colinear: 3 cantos
    assert len(_corners([xy[q] for q in tri])) == 3
    u, shared = _union_rings(tri, ["a", "b", "c", "d"], xy)
    assert u is not None and abs(shared - 6.5) < 1e-9
    assert set(u) >= {"a", "b", "c", "d", "t1", "t3", "t4"} and "t2" not in u   # t2 ficou no lado comum (interno)
    A = abs(sum(xy[u[i - 1]][0] * xy[u[i]][1] - xy[u[i]][0] * xy[u[i - 1]][1] for i in range(len(u)))) / 2
    assert abs(A - (80 + 0.5 * 6.5 * 1)) < 1e-9          # area conservada
    assert len(_corners([xy[q] for q in u])) >= 4


def test_crossed_slab_outline_is_untangled_dropping_spike():
    from tqs2etabs.exporters.etabs.mapping import _untangle
    # NF TERREO.L35: vertice sobe pela viga e volta, cruzando o proprio contorno
    ring = [(35.92, 5.36), (40.37, 5.36), (40.37, 11.15), (40.47, 7.38), (38.95, 7.38), (35.92, 7.43)]
    main, dropped = _untangle(ring)
    assert (40.37, 7.38) in main and (40.37, 11.15) not in main
    assert len(dropped) == 1 and dropped[0] < 0.3
    # contorno muito cruzado (laco grande): nao simplifica
    assert _untangle([(0, 0), (10, 10), (10, 0), (0, 10)]) is None


def test_hole_inside_panel_is_cut_in_two_pieces_with_net_area():
    from tqs2etabs.exporters.etabs.mapping import _cut_hole, _sarea
    pcs = _cut_hole([(0, 0), (10, 0), (10, 10), (0, 10)], [(4, 4), (6, 4), (6, 6), (4, 6)])
    assert pcs is not None and len(pcs) == 2
    assert abs(sum(abs(_sarea(r)) for r in pcs) - 96.0) < 1e-6


def test_hole_partially_over_concave_panel_is_subtracted():
    # GPB PRIMEIROTI L5: furo encostado na borda de um painel concavo (5 vertices)
    from tqs2etabs.exporters.etabs.mapping import _subtract, _sarea
    P = [(15.99, 14.72), (22.7, 14.72), (22.7, 16.79), (23.1, 17.21), (15.99, 17.21)]
    H = [(22.92, 15.32), (21.07, 15.32), (21.07, 16.79), (23.1, 16.79)]
    pcs = _subtract(P, H)
    assert pcs is not None
    assert abs(sum(abs(_sarea(r)) for r in pcs) - (abs(_sarea(P)) - 1.63 * 1.47)) < 1e-3
