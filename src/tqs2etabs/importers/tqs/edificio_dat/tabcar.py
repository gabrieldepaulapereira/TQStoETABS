"""Leitor da tabela de cargas nomeadas TABCAR.DAT (raiz do edifício) — fonte dos valores de 'NOME' usados
em cargas do EDIFICIO.DAT (m_nomcar com m_ialfa = 1; paredes: 'NOME' * m_pd).

Dois formatos medidos, ambos com 128 bytes iniciais:
- atual (URBAN HAUTE, GARDEN): u32 n_grupos; por grupo u32 n e n entradas [u32 len + nome\\0,
  u32 len + descrição\\0, f64 permanente, f64 acidental];
- antigo (Modelo Programa): registros fixos de 128 bytes a partir de 0x100: u16 grupo (0xFF = fim da
  tabela; o que vem depois é resto de gravação anterior), nome[10], descrição[40], f32 permanente,
  f32 acidental.
Grupo medido: 0 = área (tf/m²), 1 = parede (tf/m² de parede, × altura), 2 = linear (tf/m),
3 = concentrada (tf). Valores conferidos com o LDF (expressões 'NOME' * altura).
"""
from __future__ import annotations

import struct
from pathlib import Path


def _cstr(b: bytes, o: int) -> tuple[str, int]:
    n = struct.unpack_from("<I", b, o)[0]
    if n <= 0 or n > 512 or o + 4 + n > len(b):
        raise ValueError("string fora do formato")
    return b[o + 4:o + 4 + n].split(b"\0", 1)[0].decode("cp1252"), o + 4 + n


def _formato_atual(b: bytes) -> dict[str, dict]:
    o = 0x80
    out: dict[str, dict] = {}
    ngrupos = struct.unpack_from("<I", b, o)[0]
    if ngrupos > 64:
        raise ValueError("número de grupos implausível")
    o += 4
    for grupo in range(ngrupos):
        n = struct.unpack_from("<I", b, o)[0]
        if n > 100000:
            raise ValueError("número de entradas implausível")
        o += 4
        for _ in range(n):
            nome, o = _cstr(b, o)
            desc, o = _cstr(b, o)
            perm, acid = struct.unpack_from("<dd", b, o)
            o += 16
            out[nome] = {"grupo": grupo, "descricao": desc, "perm": perm, "acid": acid}
    return out


def _formato_antigo(b: bytes) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for o in range(0x100, len(b) - 0x7F, 0x80):
        grupo = struct.unpack_from("<H", b, o)[0]
        if grupo == 0xFF:
            break
        nome = b[o + 2:o + 12].split(b"\0", 1)[0].decode("cp1252")
        desc = b[o + 12:o + 0x34].split(b"\0", 1)[0].decode("cp1252")
        perm, acid = struct.unpack_from("<ff", b, o + 0x34)
        if nome:
            out[nome] = {"grupo": grupo, "descricao": desc, "perm": perm, "acid": acid}
    return out


def ler_tabcar(caminho: str | Path) -> dict[str, dict]:
    """{nome: {'grupo', 'descricao', 'perm', 'acid'}} (tf, m)."""
    b = Path(caminho).read_bytes()
    try:
        return _formato_atual(b)
    except (ValueError, struct.error, UnicodeDecodeError):
        return _formato_antigo(b)
