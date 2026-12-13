"""Cargas nomeadas do TQS (TABCAR.DAT): 'NOME' [PERM|ACID] [* fator] no LDF (NF usa em todas as plantas)."""

import struct

from tqs2etabs.importers.tqs.ldf import parse_ldf
from tqs2etabs.importers.tqs.tabcar import read_tabcar


def _rec(name: str, desc: str, perm: float, acid: float) -> bytes:
    r = name.encode().ljust(10, b"\0") + desc.encode().ljust(40, b"\0") + struct.pack("<2f", perm, acid)
    return r.ljust(128, b"\0")


def test_named_loads_resolved_from_tabcar(tmp_path):
    (tmp_path / "TABCAR.DAT").write_bytes(b"\0\0" + _rec("APART7", "APARTAMENTO", 0.15, 0.15)
                                          + _rec("TJVAZ15", "ALVENARIA", 0.18, 0.0) + _rec("#APAGADO", "x", 9, 9))
    assert set(read_tabcar(str(tmp_path / "TABCAR.DAT"))) == {"APART7", "TJVAZ15"}
    plan = tmp_path / "Tipo"
    plan.mkdir()
    (plan / "Tipo.LDF").write_text("""\
GEOMETRIA
 1 0,0
 2 600,0
FIM
CARGAS CASO 3
   L1      ADI    'APART7' PERM
   V1      DIP 1 2   'TJVAZ15' * 2.80*1.07
FIM
CARGAS CASO 4
   L1      ADI    'APART7' ACID
FIM
""", encoding="latin-1")
    doc = parse_ldf(plan / "Tipo.LDF")
    by = {lc.number: lc for lc in doc.load_cases}
    adi3 = [i for i in by[3].items if i.kind == "ADI"][0]
    dip3 = [i for i in by[3].items if i.kind == "DIP"][0]
    assert abs(adi3.value - 0.15) < 1e-6 and abs(by[4].items[0].value - 0.15) < 1e-6
    assert abs(dip3.value - 0.18 * 2.80 * 1.07) < 1e-6
