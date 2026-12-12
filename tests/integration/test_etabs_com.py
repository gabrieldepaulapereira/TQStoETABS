"""Integracao REAL com o ETABS (abre uma instancia propria e oculta; ~30 s).

So roda com TQS2ETABS_ETABS_TESTS=1 numa maquina com ETABS + comtypes, para o `pytest` comum nao abrir o ETABS.
"""

import os
from pathlib import Path

import pytest

from tqs2etabs.domain.diagnostics import Level

pytestmark = pytest.mark.skipif(os.environ.get("TQS2ETABS_ETABS_TESTS") != "1",
                                reason="defina TQS2ETABS_ETABS_TESTS=1 para abrir o ETABS")

FIX = Path(__file__).resolve().parents[1] / "fixtures" / "TESTE"


def test_teste_building_reads_back_identically_in_etabs(tmp_path):
    from tqs2etabs.application.validate_etabs import validate_in_etabs

    res = validate_in_etabs(FIX, tmp_path / "TESTE.e2k")
    errors = [d.format() for d in res.readback if d.level == Level.ERROR]
    assert errors == []
    c = res.snapshot.counts()
    assert (c["stories"], c["frames"], c["piers"], c["restraints"]) == (7, 245, 16, 50)
