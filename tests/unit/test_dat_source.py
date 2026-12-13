"""Fonte EDIFICIO.DAT/BDE: cargas do DAT -> casos do LDF (regras medidas contra os LDF do TQS).

Objetos de carga sinteticos sobre a geometria da planta da fixture (25 - Tipo.LDF), no formato do leitor do DAT.
Um modelo real pode ser varrido com TQS2ETABS_DAT_MODEL=<pasta do edificio com EDIFICIO.DAT/BDE>.
"""

import math
import os
from pathlib import Path

import pytest

from tqs2etabs.domain.diagnostics import DiagnosticCollector
from tqs2etabs.importers.tqs.dat_source import _Hosts, plan_loads


def carga(perm=0.0, acid=0.0, nome="", pd=0.0, parede=0):
    return {"tipo": 0, "indef": 0, "carregs": [{"icaso": 1, "cperm": perm, "cacid": acid, "pd": pd,
                                                 "ialfa": 1 if nome else 0, "iparede": parede, "nomcar": nome,
                                                 "prefixo": "TODAS"}]}


def ident(n):
    return {"ident": {"numelem": n, "prefixo": "", "sufixo": ""}}


def _beam_segment(doc):
    """Primeiro trecho reto e longo (> 2 m) de uma viga com secao conhecida."""
    for name, g in doc.beams.items():
        for k in range(len(g.axis) - 1):
            a, b = doc.nodes[g.axis[k].node], doc.nodes[g.axis[k + 1].node]
            if math.dist(a, b) > 200 and name in doc.beam_dims:
                return name, a, b
    raise AssertionError("fixture sem viga longa")


def _interior_point(doc, hosts):
    """Ponto no interior de uma laje, longe (> 60 cm) de todas as vigas."""
    for name, ring in hosts.slabs.items():
        cx = sum(x for x, _ in ring) / len(ring)
        cy = sum(y for _, y in ring) / len(ring)
        if hosts.slab_at((cx, cy), tol=0) == name and all(
                min(math.dist((cx, cy), a), math.dist((cx, cy), b)) > 60 for s in hosts.beams.values() for a, b, _ in s):
            return name, (cx, cy)
    raise AssertionError("fixture sem laje adequada")


def test_dat_loads_follow_tqs_rules(ldf_doc):
    hosts = _Hosts(ldf_doc)
    vname, a, b = _beam_segment(ldf_doc)
    sname, (cx, cy) = _interior_point(ldf_doc, hosts)
    # linha sobre o eixo da viga, deslocada 1 cm (dentro de bw/2) -> DIP na viga
    ux, uy = (b[0] - a[0]) / math.dist(a, b), (b[1] - a[1]) / math.dist(a, b)
    p1 = (a[0] + 20 * ux - uy, a[1] + 20 * uy + ux)
    p2 = (b[0] - 20 * ux - uy, b[1] - 20 * uy + ux)
    # parede no interior da laje: 'BLOCO' 0,2 tf/m2 de parede x P.D. 2,8 -> 0,56 tf/m
    q1, q2 = (cx - 30, cy), (cx + 30, cy)
    sq = [(cx - 20, cy - 20), (cx + 20, cy - 20), (cx + 20, cy + 20), (cx - 20, cy + 20), (cx - 20, cy - 20)]
    dat = {"objetos": {
        2: [dict(ident(int(sname[1:])), cargalaj=carga(0.1, 0.15))],
        0: [dict(ident(int(vname[1:])), cargavig=carga(0.5))],
        16: [{"pt1": p1, "pt2": p2, "carga": carga(0.3)},
             {"pt1": q1, "pt2": q2, "carga": carga(nome="BLOCO", pd=2.8, parede=1)}],
        17: [{"polig": sq, "carga": carga(acid=0.4)}],
    }}
    tab = {"BLOCO": {"grupo": 1, "perm": 0.2, "acid": 0.0}}
    diag = DiagnosticCollector()
    cases, nodes = plan_loads(ldf_doc, dat, tab, diag, "TIPO")
    by = {c.number: c for c in cases}
    assert set(by) == {1, 3, 4}
    perm = {(i.kind, i.element): i for i in by[3].items}
    assert perm[("ADI", sname)].value == pytest.approx(0.1)
    assert perm[("DIS", vname)].value == pytest.approx(0.5)
    assert perm[("DIP", vname)].value == pytest.approx(0.3)           # linha sobre a viga
    wall = perm[("DIP", sname)]                                         # linha no interior da laje
    assert wall.value == pytest.approx(0.56, abs=1e-6)
    assert [nodes[n] for n in wall.nodes] == [pytest.approx(q1), pytest.approx(q2)]
    assert all(n not in ldf_doc.nodes for n in wall.nodes)              # nos novos, so de carga
    acid = {(i.kind, i.element): i for i in by[4].items}
    assert acid[("ARE", sname)].value == pytest.approx(0.4)
    assert acid[("ADI", sname)].value == pytest.approx(0.15)
    assert ("DIS", vname) not in acid                                   # sem acidental: nao gravado
    total = {(i.kind, i.element): i.value for i in by[1].items}
    assert total[("ADI", sname)] == pytest.approx(0.25)
    assert not [d for d in diag.as_tuple() if d.code == "DAT-W-LOAD-UNPLACED"]


def test_dat_load_outside_structure_is_reported(ldf_doc):
    far = (1e6, 1e6)
    dat = {"objetos": {16: [{"pt1": far, "pt2": (far[0] + 100, far[1]), "carga": carga(1.0)}]}}
    diag = DiagnosticCollector()
    cases, _ = plan_loads(ldf_doc, dat, {}, diag, "TIPO")
    assert all(not c.items for c in cases)
    assert [d.code for d in diag.as_tuple()] == ["DAT-W-LOAD-UNPLACED"]


@pytest.mark.skipif(not os.environ.get("TQS2ETABS_DAT_MODEL"), reason="defina TQS2ETABS_DAT_MODEL=<pasta do edificio>")
def test_scan_real_model_from_dat_only():
    from tqs2etabs.importers.tqs.building import scan_building
    root = Path(os.environ["TQS2ETABS_DAT_MODEL"])
    bd = scan_building(root)
    assert bd.plans and bd.pisos
    assert all(Path(p.dat_path).name == "EDIFICIO.DAT" for p in bd.plans.values())
    assert not [d for d in bd.diagnostics if d.code in ("BLD-E-NO-DAT", "BLD-E-PLAN-DAT")]
