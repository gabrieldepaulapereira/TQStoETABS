"""Tabela "Definição de Pisos" do <planta>.LST da pasta-sombra, só com o EDIFICIO.BDE (sem LST/LDF).

O texto gerado é o mínimo que ``processamento_edificio.solver.niveis_grelha.ler_pisos_grelha`` aceita
(cabeçalho "TQS Formas N - Processamento de arquivo LDF", tabela única, unidades m/m) no mesmo leiaute
do LST do TQS.

Dados do BDE, por planta (âncora = campo ``plantas.i.primeiro_piso`` do ``cadastro_bde``; medidos em
URBAN HAUTE, GARDEN B e Modelo Programa): +10 título (10 bytes), +0x28 P.D. (f64), +0x30 cota do primeiro
piso da planta (f64, m). Cotas das repetições = cota inicial + k·P.D.

Títulos dos pisos (regra medida em 30 edifícios locais, comparando BDE e LST; o código do TQS que a
aplica está no ACESSOL.DLL, não decompilado):
- título em branco: classe 1 "Fundacao", 2 "<n>o Subsolo" (n = piso do térreo − piso), 3 "Terreo",
  4 "Mezanino", 5 "Transicao", 6 "1o Andar", 7 "<n>o Andar" (n = piso − piso do térreo; sem térreo,
  piso), 8 "Cobertura", 9 "Atico";
- título preenchido: repetido como está, exceto na classe 7 (tipo), em que o primeiro grupo de dígitos
  é somado do índice da repetição ("21oPav" → "22oPav"; "Tipo 1" → "Tipo 2"; "Tipo A" fica).
Marcadores (não interpretados pelo solver): NAS no piso 0, CON no primeiro e no último piso de cada
planta, TERREO na planta de classe 3.
"""
from __future__ import annotations

import re
import struct
from dataclasses import dataclass
from pathlib import Path

from .cadastro_bde import CadastroBDE, ler_cadastro_bde

TITULOS_CLASSE = {1: "Fundacao", 3: "Terreo", 4: "Mezanino", 5: "Transicao", 6: "1o Andar", 8: "Cobertura",
                  9: "Atico"}


@dataclass(frozen=True)
class PisoSombra:
    numero: int
    titulo: str
    cota_m: float
    pe_direito_m: float
    marcadores: str


def _titulo(classe: int, titulo: str, piso: int, k: int, piso_terreo: int) -> str:
    if titulo:
        if classe == 7 and k:
            return re.sub(r"\d+", lambda m: str(int(m.group()) + k), titulo, count=1)
        return titulo
    if classe == 2:
        return f"{piso_terreo - piso}o Subsolo"
    if classe == 7:
        return f"{piso - piso_terreo}o Andar"
    return TITULOS_CLASSE.get(classe, "")


def pisos_bde(raiz: Path, cadastro: CadastroBDE | None = None) -> dict[str, list[PisoSombra]]:
    """Pisos de cada planta (chave = nome da pasta), na ordem do BDE."""
    cadastro = cadastro or ler_cadastro_bde(Path(raiz) / "EDIFICIO.BDE")
    raw = (Path(raiz) / "EDIFICIO.BDE").read_bytes()
    terreo = next((p.primeiro_piso for p in cadastro.plantas if p.classe == 3), 0)
    out: dict[str, list[PisoSombra]] = {}
    # Cota de cada piso pela sequência global (plantas podem se alternar de piso em piso, ex. MANSÃO
    # G/M1A/M2): cota(n) = cota(n−1) + P.D. da planta do piso n, a partir da cota do piso mais baixo.
    dados = {}
    for i, planta in enumerate(cadastro.plantas):
        a = cadastro.campos[f"plantas.{i}.primeiro_piso"].offset
        pd, cota0 = struct.unpack_from("<dd", raw, a + 0x28)
        if not pd:
            # BDE-PE-DIREITO-FLOAT32-001 (mesmo critério de cadastro_bde): gravação sem os doubles — P.D. e cota
            # só nos float32 legados de +0x04 e +0x14 (IDIBRA GARDEN PRAIA: +0x28/+0x30 zerados em todas as
            # plantas; float32 = cotas do LST do TQS: SS3 0,68, TERREO 11,10, TIPO 01 17,22). Onde há os doubles
            # (GARDEN B), os float32 trazem os mesmos valores.
            pd32, = struct.unpack_from("<f", raw, a + 0x04)
            cota32, = struct.unpack_from("<f", raw, a + 0x14)
            pd, cota0 = float(pd32), float(cota32)
        pisos = planta.pisos or tuple(range(planta.primeiro_piso, planta.primeiro_piso + planta.repeticoes))
        dados[i] = (a, pd, cota0, pisos)
    pd_piso = {n: (0.0 if planta.classe == 1 and n == 0 else dados[i][1])
               for i, planta in enumerate(cadastro.plantas) for n in dados[i][3]}
    cota_piso: dict[int, float] = {}
    if pd_piso:
        menor = min(pd_piso)
        dono = next(i for i in dados if menor in dados[i][3])
        cota_piso[menor] = dados[dono][2] + dados[dono][3].index(menor) * dados[dono][1]
        anterior = menor
        for n in sorted(pd_piso)[1:]:
            cota_piso[n] = cota_piso[anterior] + pd_piso[n]
            anterior = n
    for i, planta in enumerate(cadastro.plantas):
        a, pd, cota0, pisos = dados[i]
        titulo = raw[a + 10:a + 20].split(b"\0", 1)[0].decode("cp1252").rstrip()
        lst = []
        for k, piso in enumerate(pisos):
            marc = []
            if planta.classe == 1 and piso == 0:
                marc.append("NAS")
            elif k in (0, len(pisos) - 1):
                marc.append("CON")
            if planta.classe == 3:
                marc.append("TERREO")
            lst.append(PisoSombra(piso, _titulo(planta.classe, titulo, piso, k, terreo), cota_piso.get(piso, cota0 + k * pd),
                                  0.0 if planta.classe == 1 and piso == 0 else pd, "  ".join(marc)))
        out[planta.nome] = lst
    return out


def _f2(v: float) -> str:
    """F8.2 do TQS: metade para longe do zero (LST-ARREDONDAMENTO-001; NORTH Garagem 2: P.D. 2,625 → 2.63, não 2.62)."""
    from decimal import ROUND_HALF_UP, Decimal
    return str(Decimal(float(v)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def texto_lst(planta: str, pisos: list[PisoSombra], *, projeto: int = 0) -> str:
    """Texto do LST da sombra (cp1252 ao gravar): só cabeçalho e Definição de Pisos."""
    linhas = ["-" * 78,
              "TQS Formas 26   - Processamento de arquivo LDF (gerado de EDIFICIO.DAT/BDE)",
              f"Planta ....... {planta}",
              f"               Projeto {projeto:4d}",
              "",
              "Definição de Pisos",
              "------------------",
              "",
              "Piso    Título           Cota        P.D.      Seção",
              "                          m           m       "]
    for p in pisos:
        linhas.append(f"{p.numero:2d}     {p.titulo:<15s} {_f2(p.cota_m):>8s}    {_f2(p.pe_direito_m):>8s}      1    "
                      f"{p.marcadores}".rstrip())
    linhas += ["", ""]
    return "\n".join(linhas)


def gravar_lst(raiz: Path, sombra: Path, cadastro: CadastroBDE | None = None) -> list[Path]:
    """Grava <sombra>/<planta>/<planta>.LST para todas as plantas do BDE."""
    cadastro = cadastro or ler_cadastro_bde(Path(raiz) / "EDIFICIO.BDE")
    feitos = []
    for planta in cadastro.plantas:
        pisos = pisos_bde(raiz, cadastro)[planta.nome]
        destino = Path(sombra) / planta.nome / f"{planta.nome}.LST"
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_text(texto_lst(planta.nome, pisos, projeto=planta.projeto), encoding="cp1252")
        feitos.append(destino)
    return feitos
