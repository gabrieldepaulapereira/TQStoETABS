"""Tabela de cargas nomeadas do TQS (TABCAR.DAT, binario, na pasta do edificio).

Registros de 128 bytes a partir do byte 2: nome (ate 8 caracteres, terminado em zero), descricao (40 bytes a partir
do byte 10) e dois float32 little-endian a partir do byte 50: permanente e acidental (tf/m2; nas alvenarias, por
metro de altura: o LDF multiplica pela altura, ex.: 'TJVAZ15' * 2.80). Nome com '#' = registro apagado.
Conferido no NF (NFE-RAR-V26): APART7 = 0,15 / 0,15; TJVAZ15 = 0,18; ESCADA = 0,10 / 0,30.
"""

from __future__ import annotations

import struct
from functools import lru_cache
from pathlib import Path

REC = 128
START = 2


@lru_cache(maxsize=32)
def read_tabcar(path: str) -> dict[str, tuple[float, float]]:
    data = Path(path).read_bytes()
    out: dict[str, tuple[float, float]] = {}
    for i in range(START, len(data) - 57, REC):
        raw = data[i:i + 10].split(b"\0")[0]
        try:
            name = raw.decode("ascii").strip()
        except UnicodeDecodeError:
            continue
        if not name or name.startswith("#") or not all(32 < ord(c) < 127 for c in name):
            continue
        perm, acid = struct.unpack("<2f", data[i + 50:i + 58])
        if not (abs(perm) < 1e4 and abs(acid) < 1e4):
            continue
        out.setdefault(name.upper(), (round(perm, 6), round(acid, 6)))
    return out


def find_tabcar(source_path: str | Path | None) -> dict[str, tuple[float, float]]:
    """TABCAR.DAT da pasta do edificio (sobe ate 3 niveis a partir do LDF)."""
    if not source_path:
        return {}
    p = Path(source_path).resolve().parent
    for _ in range(4):
        for name in ("TABCAR.DAT", "tabcar.dat", "Tabcar.dat"):
            f = p / name
            if f.exists():
                try:
                    return read_tabcar(str(f))
                except OSError:
                    return {}
        p = p.parent
    return {}
