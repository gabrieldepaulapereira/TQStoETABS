"""Regras do escritorio (2026-12-12) para vigas: releases, LB, viga-parede (-CR) e saneamentos do E2K."""

from tqs2etabs.domain.config import Config
from tqs2etabs.exporters.etabs.mapping import EtabsMapper, insert_touching, split_ring
from tqs2etabs.geometry_engine import run_engine
from tqs2etabs.importers.tqs.ldf import build_model, parse_ldf_text

WALL_Y = "R 20.000/300.000  ANG 0.000 BASE 10.000000,150.000000 FCK 'C40'"     # parede ao longo de y (L/B = 15)
COL = "R 20.000/40.000  ANG 0.000 BASE 10.000000,20.000000 FCK 'C40'"           # pilar-frame (L/B = 2)


def _model(span_cm: float, p1: str, p2: str, beam: str = "20.0/60.0", extra_beam: str = ""):
    text = f"""\
GEOMETRIA
         1                0.000000,      0.000000
         2              {span_cm:.6f},      0.000000
  V1      EIXO     1P1         2P2
{extra_beam}  P1      1     CON
  P2      2     CON
FIM
DIMENSOES
  V1     S1 {beam} VOL 1 1
{"  V2     S1 20.0/60.0 VOL 1 1" + chr(10) if extra_beam else ""}  P1     {p1}
  P2     {p2}
FIM
"""
    return run_engine(build_model(parse_ldf_text(text), None, Config()), Config()).model


def _build(model, height=3.0):
    m = EtabsMapper(Config(), "T")
    m.add_story("1-TYP", height, height)
    m.set_base(0.0)
    m.add_plan(model, ("1-TYP",), plan_key="A", name_prefix="A.")
    return m.build()


def _beams(desc):
    return {f.name: f for f in desc.frames if f.kind == "BEAM"}


def test_beam_into_wall_plane_released_frame_end_continuous():
    # mantido apos a calibracao de 2026-12-13 (nao articular aqui baixou a concordancia de 82,4% para 81,5%)
    desc, _ = _build(_model(500, WALL_Y, COL))
    v1 = _beams(desc)["A.V1"]
    assert v1.releases == "M2I M3I"                         # chega a 90 graus na parede; no pilar-frame continua
    assert v1.assignments[0].section.startswith("B20X60")


def test_beam_wall_to_wall_long_span_is_released_at_both_walls():
    # parede-parede, as duas perpendiculares: 1963/2459 (80%) articuladas nos 10 modelos do escritorio
    desc, _ = _build(_model(500, WALL_Y, WALL_Y))
    v1 = _beams(desc)["A.V1"]
    assert v1.releases == "M2I M3I M2J M3J" and v1.assignments[0].section.startswith("B20X60")   # vao livre/h = 8 > 3


def test_short_link_beam_between_walls_is_lb_never_released():
    desc, _ = _build(_model(150, WALL_Y, WALL_Y))
    v1 = _beams(desc)["A.V1"]
    assert v1.assignments[0].section.startswith("LB20X60")   # (1,5 - 0,2) / 0,6 = 2,2 < 3 (ACI)
    assert v1.releases == ""


def test_deep_beam_becomes_cr_wall_and_story_walls_split_in_bands():
    desc, _ = _build(_model(500, WALL_Y, WALL_Y, beam="20.0/200.0"))
    assert "A.V1" not in _beams(desc)
    cr = [a for a in desc.areas if a.kind == "PANEL" and a.assignments[0].section.endswith("-CR")]
    assert cr and all(a.assignments[0].pier is None for a in cr)                 # viga-parede sem pier
    pts = {p.name: p for p in desc.points}
    # viga-parede ocupa so os 2 m de cima: nenhum vertice no pavimento de baixo
    assert all(a.flags == (0, 0, 0, 0) for a in cr)
    assert max(pts[q].dz for a in cr for q in a.points) == 2.0
    walls = [a for a in desc.areas if a.kind == "PANEL" and a.assignments[0].pier]
    names = {a.name.rsplit("-v", 1)[0] for a in walls}
    assert all(sum(1 for a in walls if a.name.startswith(n + "-v")) >= 3 for n in names)   # >= 3 faixas


def test_touching_ring_is_split_at_t_contact():
    # d(0,4) -> e(2,2) passa por g(1,3), que tambem e vertice: toque em T (o ETABS recusa)
    xy = {"a": (0, 0), "b": (4, 0), "c": (4, 4), "d": (0, 4), "e": (2, 2), "f": (1, 1), "g": (1, 3)}
    ring = ("a", "b", "c", "d", "e", "f", "g")
    fixed = insert_touching(ring, xy, 0.01)
    assert fixed == ("a", "b", "c", "d", "g", "e", "f", "g")
    assert sorted(len(r) for r in split_ring(fixed)) == [3, 5]   # laco (g,e,f) + contorno principal


def test_duplicate_beam_on_same_segment_exported_once():
    extra = "  V2      EIXO     1P1         2P2\n"
    desc, diags = _build(_model(500, WALL_Y, COL, extra_beam=extra))
    names = set(_beams(desc))
    assert len(names & {"A.V1", "A.V2"}) == 1
    assert any(d.code == "EXP-W-BEAM-DUPLICATE" for d in diags)
