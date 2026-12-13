"""Cargas no criterio do escritorio (2026-12-13): DIP parcial na viga, alvenaria media sobre laje, ARE com forca
conservada, 1 tf = 10 kN."""

from tqs2etabs.domain.config import Config
from tqs2etabs.exporters.etabs import build_description, write_e2k_text
from tqs2etabs.exporters.etabs.mapping import _clip_area
from tqs2etabs.domain.geometry import Point
from tqs2etabs.geometry_engine import run_engine
from tqs2etabs.importers.tqs.ldf import build_model, parse_ldf_text

LDF = """\
GEOMETRIA
 1 0,0
 2 600,0
 3 600,400
 4 0,400
 6 300,400
 7 300,0
 8 300,200
 V1 EIXO 1P1 2P2
 V2 EIXO 2P2 3P3
 V3 EIXO 3P3 4P4
 V4 EIXO 4P4 1P1
 P1 1 CON
 P2 2 CON
 P3 3 CON
 P4 4 CON
 L1 GRE AREA 240000 1 2 P2 3 P3 4 P4 ANG 0.000
FIM
DIMENSOES
 V1 S1 20/60 VOL 1 1
 V2 S1 20/60 VOL 1 1
 V3 S1 20/60 VOL 1 1
 V4 S1 20/60 VOL 1 1
 P1 R 40/40 ANG 0 BASE 20,20 FCK 'C50'
 P2 R 40/40 ANG 0 BASE 20,20 FCK 'C50'
 P3 R 40/40 ANG 0 BASE 20,20 FCK 'C50'
 P4 R 40/40 ANG 0 BASE 20,20 FCK 'C50'
 L1 12.000 LARM 2 1
FIM
CARGAS CASO 3
   V3      DIP 3 6   0.5
   V1      DIS 0.2
   L1      ADI 0.15
   L1      DIP 7 8   0.6
   L1      ARE 0.0,0.0; 300.0,0.0; 300.0,400.0; 0.0,400.0 VAL 0.1
FIM
"""


def _desc():
    cfg = Config()
    m = run_engine(build_model(parse_ldf_text(LDF), None, cfg), cfg).model
    return build_description(m, cfg)


def test_loads_office_criterion():
    desc, _ = _desc()
    # DIP 0,5 tf/m na metade de V3 -> 5 kN/m parcial; DIS 0,2 tf/m -> 2 kN/m na viga toda
    part = [l for l in desc.line_loads if l.value == 5.0]
    assert part and all(l.rd_end - l.rd_start < 0.6 for l in part)
    assert any(abs(l.value - 2.0) < 1e-9 and l.rd_start == 0 and l.rd_end == 1 for l in desc.line_loads)
    # forca total na laje = ADI 1,5x24 + alvenaria 6x2 + ARE 1x12 = 36 + 12 + 12 = 60 kN
    pts = {p.name: p for p in desc.points}
    areas = {a.name: a for a in desc.areas}
    tot = 0.0
    for al in desc.area_loads:
        r = [pts[q] for q in areas[al.area].points]
        A = abs(sum(r[i - 1].x * r[i].y - r[i].x * r[i - 1].y for i in range(len(r)))) / 2
        tot += A * al.value
    assert abs(tot - 60.0) < 0.05
    # viga de borda (laje so de um lado) -> padrao de fachada
    assert {l.pattern for l in desc.line_loads} == {"FACADE"}
    assert {p.name for p in desc.load_patterns} >= {"DEAD", "SDL", "FACADE"}
    text = write_e2k_text(desc, Config().etabs, "loads.e2k")
    assert 'TYPE "TRAPF"' in text and "RDEND" in text


def test_clip_area_concave_subject():
    sq = [Point(0, 0), Point(2, 0), Point(2, 2), Point(0, 2)]
    L = [Point(-1, -1), Point(1, -1), Point(1, 1), Point(3, 1), Point(3, 3), Point(-1, 3)]
    assert abs(_clip_area(L, sq) - 3.0) < 1e-9


def test_line_load_on_free_slab_edge_gets_dummy_beam():
    ldf = LDF.replace(" V2 EIXO 2P2 3P3\n", "").replace(" V2 S1 20/60 VOL 1 1\n", "") \
             .replace("   V3      DIP 3 6   0.5\n", "   L1      DIP 2 3   0.3\n")
    cfg = Config()
    m = run_engine(build_model(parse_ldf_text(ldf), None, cfg), cfg).model
    desc, diags = build_description(m, cfg)
    dm = [f for f in desc.frames if f.assignments[0].section == "DM"]
    assert len(dm) == 1
    assert any(l.frame == dm[0].name and l.pattern == "FACADE" and abs(l.value - 3.0) < 1e-9 for l in desc.line_loads)
    text = write_e2k_text(desc, cfg.etabs, "dm.e2k")
    assert 'FRAMESECTION  "DM"  AMOD' in text and "MMOD 0 WMOD 0" in text


def test_light_masonry_is_not_lost():
    # 0,1 tf/m x 2 m = 2 kN em 24 m2 (0,08 kN/m2 < 0,5): a forca nao pode sumir
    ldf = LDF.replace("   L1      DIP 7 8   0.6\n", "   L1      DIP 7 8   0.1\n")
    cfg = Config()
    m = run_engine(build_model(parse_ldf_text(ldf), None, cfg), cfg).model
    desc, _ = build_description(m, cfg)
    pts = {p.name: p for p in desc.points}
    areas = {a.name: a for a in desc.areas}
    tot = 0.0
    for al in desc.area_loads:
        r = [pts[q] for q in areas[al.area].points]
        tot += abs(sum(r[i - 1].x * r[i].y - r[i].x * r[i - 1].y for i in range(len(r)))) / 2 * al.value
    assert abs(tot - (36.0 + 2.0 + 12.0)) < 0.05


def test_uniform_loads_are_one_per_object_and_pattern():
    """ADI + media de alvenaria na mesma laje (ambas SDL) e DM criada em dois casos: uma linha so, somada."""
    cfg = Config()
    m = run_engine(build_model(parse_ldf_text(LDF), None, cfg), cfg).model
    desc, _ = build_description(m, cfg)
    ka = [(a.area, a.story, a.pattern) for a in desc.area_loads]
    kl = [(l.frame, l.story, l.pattern) for l in desc.line_loads if l.rd_start <= 1e-6 and l.rd_end >= 1 - 1e-6]
    assert len(ka) == len(set(ka)) and len(kl) == len(set(kl))
    dm = [(f.i_point, f.j_point) for f in desc.frames if "DM" in f.name]
    assert len(dm) == len({frozenset(x) for x in dm})
