"""Sintaxes do TQS encontradas nos 8 edificios de validacao (2026-12-12) e regras de stories."""

import pytest

from tqs2etabs.domain.config import Config
from tqs2etabs.domain.diagnostics import Level
from tqs2etabs.domain.elements import CircleSection, ColumnKind, SupportKind
from tqs2etabs.domain.geometry import polygon_area
from tqs2etabs.exporters.etabs.mapping import ring_self_intersects, split_ring
from tqs2etabs.domain.geometry import Point
from tqs2etabs.importers.tqs.ldf import parse_ldf_text
from tqs2etabs.importers.tqs.ldf.builder import build_model
from tqs2etabs.importers.tqs.story_naming import story_names

LDF = """\
GEOMETRIA
         1                0.000000,      0.000000
         2              500.000000,      0.000000
         3              500.000000,    400.000000
         4                0.000000,    400.000000
         5              250.000000,      0.000000
         6              250.000000,    400.000000
         7              100.000000,    100.000000
         8              200.000000,    100.000000
         9              200.000000,    200.000000
        10              100.000000,    200.000000
  V1     'VF4'  EIXO     1P1         5CV2          2P2
  V2      EIXO     5RV1      6B
  V3      EIXO     4P3     6RP9       3P4
  P1     'PT1'   1     CON
  P2      2     CON
  P3      4     CON
  P4      3     FUNDACAO
  L1      GRE AREA 200000.00     1     5     2 P2     3     6 LIV     4 P3 -
          ANG 0.000
  L8005  'E5' GRE LANCE 28.00 18.00 8 AREA 26905.67 -
         INC 196.03 137.26 0.00 344.00 14 1 90.00   7 LIV DFS 0.13   8 -
         LIV DFS 0.00   9 LIV DFS 144.00   10 LIV DFS 144.00 ANG 0.000 -
         IDENTESC 'Escada-1'
  BURACO     7;    8;    9;    10;    7;  NVD -1
  VNERV -992.645947, 1211.597243 ANG   0.00000 ESX 15.0000 ESY 15.0000 NVD 208
  CAPITEL  0.0,0.0; 10.0,0.0; 10.0,10.0; 0.0,10.0; 0.0,0.0;  NVD 207
FIM
DIMENSOES
  V1     S1 20.0/60.0 S2 20.0/60.0 EXC -2.50 TOR 6.67 NBC VOL 10000.00 600000.00
  V2     S1 15.0/50.0 INE 0.0 0.00 1.07 1 2 VOL 6000.00 300000.00
  V3     S1 20.0/60.0 S2 20.0/60.0 CPX VOL 10000.00 600000.00
  P1     C 90.000 BASE 0.000000,0.000000 INCLINADO FCK 'C50'
  P2     R 40.000/20.000  ANG 0.000 BASE 20.000000,10.000000 TRV 2 2 HFUN 75.000 FCK 'C30'
  P3     R 40.000/20.000  ANG 0.000 BASE 20.000000,10.000000 ELA RX 0.010 ELA TZ 40000.000 PUNCAO FCK 'C30'
  P4     R 40.000/20.000  ANG 0.000 BASE 20.000000,10.000000 FCK 'C30'
  L1     12.000 PROTENDIDA PAX -1 LARM 2 1
  L8005  15.000 PAX -1 LARM 2 2
FIM
"""


@pytest.fixture(scope="module")
def doc():
    return parse_ldf_text(LDF)


def test_no_lost_elements_and_no_geometry_warnings(doc):
    assert not [d for d in doc.diagnostics if d.level == Level.ERROR]
    noisy = [d for d in doc.diagnostics if d.code.startswith("PARSE-W")]
    assert noisy == [], [d.message for d in noisy]
    assert {d.code for d in doc.diagnostics} >= {"PARSE-I-RIBS", "PARSE-I-CAPITALS"}


def test_titles_and_new_axis_qualifiers(doc):
    assert doc.beams["V1"].title == "VF4" and doc.columns["P1"].title == "PT1"
    assert [a.qualifier for a in doc.beams["V1"].axis] == ["P1", "CV2", "P2"]
    assert [a.qualifier for a in doc.beams["V2"].axis] == ["RV1", "B"]
    assert [a.qualifier for a in doc.beams["V3"].axis] == ["P3", "RP9", "P4"]
    assert doc.beam_dims["V1"].attrs == {"EXC": (-2.5,), "TOR": (6.67,), "NBC": ()}


def test_stair_flight_inc_is_not_read_as_vertices(doc):
    s = doc.slabs["L8005"]
    assert [v.node for v in s.vertices] == [7, 8, 9, 10]      # 14 e 1 do INC nao sao vertices
    assert "INC" in s.flags and "IDENTESC" in s.flags


def test_circular_inclined_column_and_springs(doc):
    d = doc.column_dims["P1"]
    assert d.kind == "C" and d.diameter_cm == 90.0 and d.inclined and d.fck == "C50"
    assert dict(doc.column_dims["P3"].springs) == {"RX": 0.01, "TZ": 40000.0}
    m = build_model(doc, None, Config())
    p1 = m.columns["P1"]
    assert isinstance(p1.section, CircleSection) and p1.section.diameter == pytest.approx(0.9)
    assert p1.kind_hint == ColumnKind.COLUMN and "INCLINADO" in p1.flags
    assert p1.centroid.x == pytest.approx(0.0, abs=1e-9) and p1.centroid.y == pytest.approx(0.0, abs=1e-9)
    assert any(d.code == "BUILD-W-COLUMN-INCLINED" for d in m.diagnostics)


def test_hole_assigned_to_containing_slab_and_stair_flag(doc):
    m = build_model(doc, None, Config())
    assert len(m.slabs["L1"].holes) == 1 and polygon_area(m.slabs["L1"].holes[0]) == pytest.approx(1.0)
    assert m.slabs["L8005"].is_stair
    v2 = m.beams["V2"]
    assert [s.kind for s in v2.supports] == [SupportKind.RECEIVES, SupportKind.FREE]


def test_split_ring_pinch_conserves_area():
    # contorno que se toca em "b": dois quadrados unidos por um vertice
    rings = split_ring(("a", "b", "c", "d", "b", "e", "f", "a"))
    assert sorted(len(r) for r in rings) == [3, 4]
    assert split_ring(("a", "a", "b", "c")) == [("a", "b", "c")]


def test_ring_self_intersection():
    bow = [Point(0, 0), Point(1, 1), Point(1, 0), Point(0, 1)]
    sq = [Point(0, 0), Point(1, 0), Point(1, 1), Point(0, 1)]
    assert ring_self_intersects(bow) and not ring_self_intersects(sq)


def test_story_names_office_rule():
    pisos = [(1, "2oSS", "SS2"), (2, "1oSS", "SS1"), (3, "Terreo", "TER"), (4, "Garagem 01", "G1"),
             (5, "Lazer", "LAZ"), (6, "1o Andar", "PRIM"), (7, "Tipo", "TA"), (8, "Tipo", "TA"), (9, "Tipo", "TA"),
             (10, "Tipo 2", "TB"), (11, "Tipo 2", "TB"), (12, "Cobertura", "COB"), (13, "Fundo Res", "FR")]
    n = story_names(pisos)
    assert [n[i] for i in range(1, 14)] == ["1-SS2", "2-SS1", "3-GF", "4-G1", "5-LEISURE", "6-DIF", "7-TYPA",
                                            "8-TYPA", "9-TYPA", "10-TYPB", "11-TYPB", "12-ROOF", "13-WT-B"]
    one = story_names([(7, "Tipo", "TA"), (8, "Tipo", "TA")])
    assert one == {7: "7-TYP", 8: "8-TYP"}
    assert story_names(pisos, overrides={12: "12-TOP"})[12] == "12-TOP"
