"""Pacote edificio_dat (incorporado do StrucTalls, importacao_tqs/edificio_dat, 2026-12-13; so os modulos que a
geracao de plantas usa, mais cadastro_bde). Import absoluto importacao_tqs.cadastro_bde trocado por relativo; o
resto esta como no original. Ponto de entrada no conversor: importers/tqs/dat_source.py.

Leitura independente (Python puro) do modelo do Modelador Estrutural TQS gravado em EDIFICIO.DAT.

Base da geração própria de grelhas (GERACAO_GRELHAS.md): o caminho padrão continua sendo o das
grelhas geradas pelo TQS; estes módulos não alteram nenhum leitor existente.

- ``leitor``: ``ler_dat`` (planta ou raiz), formato CObjIoD confirmado no EAGME.DLL;
- ``tabcar``: ``ler_tabcar`` (cargas nomeadas, TABCAR.DAT);
- ``enquadramento``: separação genérica de blocos sem esquema (exploração/diagnóstico).
"""

from .leitor import ErroFormato, Fluxo, TIPOS, conexao_laje, ler_dat
from .tabcar import ler_tabcar

__all__ = ["ErroFormato", "Fluxo", "TIPOS", "conexao_laje", "ler_dat", "ler_tabcar"]
