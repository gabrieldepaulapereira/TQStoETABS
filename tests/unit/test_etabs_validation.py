"""Validacao no ETABS sem ETABS: snapshots montados a partir da descricao (releitura ideal) e perturbados,
e modelos sinteticos para a comparacao com referencia (malhas diferentes, translacao, secoes)."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from tqs2etabs.application.building import convert_building
from tqs2etabs.domain.diagnostics import Level
from tqs2etabs.exporters.etabs.snapshot import (EtabsSnapshot, SArea, SFrame, SMaterial, SRestraint, SSection,
                                                SStory)
from tqs2etabs.validation.readback import compare_readback
from tqs2etabs.validation.reference import LineSet, compare_reference, estimate_offset

FIX = Path(__file__).resolve().parents[1] / "fixtures" / "TESTE"
# A fixture TESTE ainda e a pasta antiga (LDF/LST). Com a fonte unica EDIFICIO.DAT/BDE, os testes do edificio
# rodam quando ela tiver EDIFICIO.DAT/BDE (raiz e plantas); ate la ficam pulados, com o motivo no relatorio.
_KIND = {"PANEL": "WALL", "FLOOR": "FLOOR", "OPENING": "OPENING"}


@pytest.fixture(scope="module")
def desc():
    if not (FIX / "EDIFICIO.DAT").exists() or not (FIX / "EDIFICIO.BDE").exists():
        pytest.skip("fixture TESTE sem EDIFICIO.DAT/BDE (fonte unica do conversor)")
    return convert_building(FIX, None).description


def ideal_snapshot(d) -> EtabsSnapshot:
    """O que o ETABS deveria devolver ao importar o .e2k escrito a partir de `d`."""
    up = [s for s in reversed(d.stories)]                      # de baixo para cima, base primeiro
    below = {up[i].name: up[i - 1].elevation for i in range(1, len(up))}
    elev = {s.name: s.elevation for s in d.stories}
    pts = {p.name: (p.x, p.y) for p in d.points}
    snap = EtabsSnapshot(source="ideal", program_version="test",
                         base_elevation=next(s.elevation for s in d.stories if s.is_base))
    snap.stories = [SStory(s.name, s.elevation, s.height, s.master, s.similar_to) for s in up if not s.is_base]
    snap.grids = [(g.label, g.direction, g.coordinate) for g in d.grids]
    snap.materials = {m.name: SMaterial(m.name, "Concrete", m.e_kn_m2, m.fck_mpa * 1000) for m in d.materials}
    for s in d.frame_sections:
        snap.sections[s.name] = SSection(s.name, "FRAME", s.material, depth=s.depth, width=s.width)
    for s in d.shell_sections:
        snap.sections[s.name] = SSection(s.name, s.kind.upper(), s.material, thickness=s.thickness)
    n = 0
    for f in d.frames:
        for a in f.assignments:
            n += 1
            (xi, yi), (xj, yj) = pts[f.point_i], pts[f.point_j]
            zi = below[a.story] if f.kind == "COLUMN" else elev[a.story]
            snap.frames.append(SFrame(str(n), f.name, a.story, a.section, xi, yi, zi, xj, yj, elev[a.story]))
    for ar in d.areas:
        for a in ar.assignments:
            n += 1
            xy = [pts[p] for p in ar.points]
            if ar.kind == "PANEL":
                zs = (below[a.story], below[a.story], elev[a.story], elev[a.story])
            else:
                zs = tuple(elev[a.story] for _ in xy)
            snap.areas.append(SArea(str(n), ar.name, a.story, _KIND[ar.kind],
                                    "None" if ar.kind == "OPENING" else a.section, a.pier,
                                    tuple(x for x, _ in xy), tuple(y for _, y in xy), zs))
    snap.restraints = [SRestraint(r.point, *pts[r.point], snap.base_elevation, (True,) * 6) for r in d.restraints]
    snap.piers = list(d.piers)
    return snap


def codes(diags, level=Level.ERROR):
    return {x.code for x in diags if x.level == level}


def test_ideal_readback_has_no_errors(desc):
    diags = compare_readback(desc, ideal_snapshot(desc))
    assert codes(diags) == set()
    assert any(x.code == "ETB-I-SUMMARY" for x in diags)


def test_readback_detects_moved_frame_wrong_section_and_missing_area(desc):
    snap = ideal_snapshot(desc)
    f0 = snap.frames[0]
    snap.frames[0] = dataclasses.replace(f0, xi=f0.xi + 0.05, section="OUTRA")
    snap.areas.pop(0)
    snap.stories[0] = dataclasses.replace(snap.stories[0], elevation=snap.stories[0].elevation + 0.01)
    c = codes(compare_readback(desc, snap))
    assert {"ETB-E-FRAME-COORD", "ETB-E-FRAME-SECTION", "ETB-E-AREA-MISSING", "ETB-E-STORY"} <= c


def test_readback_detects_lost_pier_and_restraints(desc):
    snap = ideal_snapshot(desc)
    i = next(k for k, a in enumerate(snap.areas) if a.pier)
    snap.areas[i] = dataclasses.replace(snap.areas[i], pier=None)
    snap.restraints = snap.restraints[:-1]
    c = codes(compare_readback(desc, snap))
    assert {"ETB-E-AREA-PIER", "ETB-E-RESTRAINTS"} <= c


def test_open_failure_is_reported(desc):
    snap = ideal_snapshot(desc)
    snap.open_return_code = 1
    assert codes(compare_readback(desc, snap)) == {"ETB-E-OPEN"}


def test_snapshot_json_roundtrip(desc):
    snap = ideal_snapshot(desc)
    back = EtabsSnapshot.from_json(snap.to_json())
    assert back.counts() == snap.counts()
    assert back.frames[3] == snap.frames[3] and back.areas[5] == snap.areas[5]


# ------------------------------------------------------------------ referencia (modelos sinteticos)
def _model(dx=0.0, dy=0.0, split=1, vsplit=1, beam_sec="B20X60", story_h=3.0, pier_names=("P1", "P2", "P3")):
    """3 paredes (piers) + 1 viga + 1 laje num pavimento; a referencia pode subdividir as paredes."""
    s = EtabsSnapshot(source=f"m{dx}{split}", base_elevation=0.0)
    s.stories = [SStory("S1", story_h, story_h)]
    s.sections = {"W25": SSection("W25", "WALL", "C40", "Shell-Thin", thickness=0.25),
                  beam_sec: SSection(beam_sec, "FRAME", "C40", depth=0.6, width=0.2 if beam_sec == "B20X60" else 0.15),
                  "S15": SSection("S15", "SLAB", "C40", "Membrane", thickness=0.15)}
    walls = [((0, 0), (4, 0)), ((0, 0), (0, 3)), ((10, 0), (10, 2))]
    n = 0
    for (p, (a, b)) in zip(pier_names, walls):
        for k in range(split):
            x1 = a[0] + (b[0] - a[0]) * k / split + dx
            y1 = a[1] + (b[1] - a[1]) * k / split + dy
            x2 = a[0] + (b[0] - a[0]) * (k + 1) / split + dx
            y2 = a[1] + (b[1] - a[1]) * (k + 1) / split + dy
            for v in range(vsplit):
                z1, z2 = story_h * v / vsplit, story_h * (v + 1) / vsplit
                n += 1
                s.areas.append(SArea(str(n), f"W{n}", "S1", "WALL", "W25", p, (x1, x2, x2, x1), (y1, y2, y2, y1), (z1, z1, z2, z2)))
    s.frames.append(SFrame("b1", "B1", "S1", beam_sec, 4 + dx, 0 + dy, story_h, 10 + dx, 0 + dy, story_h))
    s.areas.append(SArea("f1", "F1", "S1", "FLOOR", "S15", None, (0 + dx, 10 + dx, 10 + dx, 0 + dx),
                         (0 + dy, 0 + dy, 5 + dy, 5 + dy), (story_h,) * 4))
    s.piers = list(pier_names)
    return s


def test_lineset_union_and_overlap():
    ls = LineSet()
    ls.add(0, 0, 2, 0, "a")
    ls.add(1, 0, 3, 0, "b")
    ls.add(1, 0, 3, 0, "b")          # painel empilhado: nao soma
    assert ls.length() == pytest.approx(3.0)
    cov, tags = ls.overlap(2, 0.02, 5, 0.02)
    assert cov == pytest.approx(1.0) and tags["b"] == pytest.approx(2.0)


def test_offset_from_common_piers():
    dx, dy, method, res = estimate_offset(_model(), _model(dx=12.5, dy=-3.0))
    assert (dx, dy) == pytest.approx((12.5, -3.0)) and "piers" in method and res < 1e-6


def test_reference_equivalent_despite_mesh_and_translation():
    c = compare_reference(_model(), _model(dx=12.5, dy=-3.0, split=3, vsplit=3))
    row = c.story_rows[0]
    assert row.wall_len[0] == pytest.approx(row.wall_len[1])
    assert row.beam_cov == (100.0, 100.0)
    assert row.floor_area == (50.0, 50.0)
    assert all(p.covered == pytest.approx(p.gen_len) for p in c.pier_rows)
    assert not [x for x in c.diagnostics if x.level == Level.WARNING]


def test_reference_reports_section_story_and_missing_wall():
    ref = _model(dx=1.0, beam_sec="B15X60", story_h=3.2)
    ref.areas = [a for a in ref.areas if a.pier != "P3"]
    ref.piers = ["P1", "P2"]
    c = compare_reference(_model(), ref, story_tol=0.5)
    w = {x.code for x in c.diagnostics if x.level == Level.WARNING}
    assert {"REF-W-STORY-HEIGHT", "REF-W-BEAM-SECTION", "REF-W-WALL-LENGTH", "REF-W-PIER-POSITION"} <= w
    p3 = next(p for p in c.pier_rows if p.gen_pier == "P3")
    assert p3.covered == 0.0 and p3.ref_piers == "-"


def test_engine_exposes_etabs_routes():
    pytest.importorskip("fastapi")
    from engine.app import create_app

    paths = {r.path for r in create_app(token="t").routes}
    assert {"/api/v1/etabs/status", "/api/v1/jobs/validate_etabs"} <= paths


def test_readback_flags_zero_length_beam_and_zero_height_story(desc):
    beam = next(f for f in desc.frames if f.kind == "BEAM")
    bad = dataclasses.replace(beam, point_j=beam.point_i)
    top = next(s for s in desc.stories if not s.is_base)
    d2 = dataclasses.replace(desc, frames=tuple(bad if f is beam else f for f in desc.frames),
                             stories=tuple(dataclasses.replace(s, height=0.0) if s is top else s for s in desc.stories))
    c = codes(compare_readback(d2, ideal_snapshot(desc)))
    assert {"ETB-E-FRAME-ZERO", "ETB-E-STORY-ZERO"} <= c


def test_reference_vertical_datum_shift_is_detected(desc):
    gen = ideal_snapshot(desc)
    ref = dataclasses.replace(gen, base_elevation=gen.base_elevation + 4.78,
                              stories=[dataclasses.replace(s, elevation=s.elevation + 4.78) for s in gen.stories])
    c = compare_reference(gen, ref)
    assert "REF-W-DATUM" in codes(c.diagnostics, Level.WARNING)
    assert c.stories_matched == len(gen.stories)
