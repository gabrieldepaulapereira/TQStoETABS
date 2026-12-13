"""Pilar novo no EDIFICIO.DAT em memória (Raio-X · regiões para novos pilares → reprocessar pela rota DAT).

A raiz recebe o pilar (cópia de um pilar-molde existente, como o usuário faria no Modelador, com centro e lados
novos); cada planta em que ele tem seção passa pelo CVigas::InterceptarPilar do Modelador
(`interpil_eagme`, INTERPIL-EAGME-001 / NO-NOVO-DADOS-EAGME-001 / FACES-PILAR-EAGME-001). O resto da rota
(LDF, grelhas, pórtico) não muda: lê o DAT alterado.

Uso:
    with pilares_novos(raiz, [PilarNovo(numero=11, centro_cm=(2100, 27.5), bx_cm=60, by_cm=20, molde=2)]):
        processar_pasta_com_estado(raiz, …, fonte_grelhas='edificio_dat')
"""
from __future__ import annotations

import contextlib
import contextvars
import copy
import json
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path

from shapely.geometry import Polygon

REGRA_ESTADO = "INTERPIL-ESTADO-EAGME-001"
logger = logging.getLogger(__name__)


@dataclass
class PilarNovo:
    numero: int
    centro_cm: tuple
    bx_cm: float
    by_cm: float
    molde: int                    # número (m_ident.numelem) do pilar existente copiado
    planta_topo: str = ""         # planta em que o pilar novo morre ("" = a do molde)
    ident_secoes: list = field(default_factory=list)   # preenchido na injeção
    ident_obj: int = 0


@dataclass
class _Injecao:
    raiz: Path
    pilares: list
    ordem: list
    tol: float
    raiz_pilares: list            # objetos de pilar injetados (dicts do leitor)
    relatorio: dict


_ATIVA: contextvars.ContextVar = contextvars.ContextVar("pilares_novos", default=None)
_DESLIGADO: contextvars.ContextVar = contextvars.ContextVar("pilares_novos_desligado", default=False)
# Processos auxiliares (paralelo._pool) herdam esta variável e montam a mesma injeção na primeira leitura.
ENV = "STRUCTALLS_PILARES_NOVOS"
_CACHE_ENV: dict = {}


def ativa() -> "_Injecao | None":
    """Injeção em vigor: a do bloco `pilares_novos` ou, num processo auxiliar, a da variável de ambiente."""
    if _DESLIGADO.get():
        return None
    inj = _ATIVA.get()
    if inj is not None:
        return inj
    txt = os.environ.get(ENV)
    if not txt:
        return None
    if txt not in _CACHE_ENV:
        d = json.loads(txt)
        _CACHE_ENV.clear()
        _CACHE_ENV[txt] = _criar_injecao(Path(d["raiz"]), [PilarNovo(**s) for s in d["specs"]])
    return _CACHE_ENV[txt]


def _poligono_retangulo(secao: dict, c, bx, by):
    """Retângulo bx (em X) × by (em Y) centrado em c, com o sentido de giro dos vértices e o fechamento da poligonal do
    molde. (O m_ptins do molde pode estar no canto e a seção girada — MHK P7: ptins no canto, ang 270 —, por isso a
    seção não é escalada a partir dele; o pilar novo é gravado com m_ptins no centro e ângulo 0, como o P2 do
    Modelo, conferido com o TQS em V01–V04.)"""
    P = [tuple(q) for q in secao["polig"]]
    fechada = len(P) > 1 and abs(P[0][0] - P[-1][0]) < 1e-9 and abs(P[0][1] - P[-1][1]) < 1e-9
    Q = P[:-1] if fechada else P
    area2 = sum(Q[i][0] * Q[(i + 1) % len(Q)][1] - Q[(i + 1) % len(Q)][0] * Q[i][1] for i in range(len(Q)))
    hx, hy = bx / 2.0, by / 2.0
    R = [(c[0] - hx, c[1] - hy), (c[0] + hx, c[1] - hy), (c[0] + hx, c[1] + hy), (c[0] - hx, c[1] + hy)]   # anti-horário
    if area2 < 0:
        R = R[::-1]
    return R + [R[0]] if fechada else R


def _cortar_no_topo(p: dict, planta_topo: str, ordem: list | None) -> None:
    """O pilar novo morre em `planta_topo` (último pavimento ligado no ponto): seções até a primeira cuja m_plamorre
    não fica abaixo dela, e essa passa a morrer nela."""
    if not planta_topo or not ordem or planta_topo not in ordem:
        return
    pos = {n: i for i, n in enumerate(ordem)}
    it = pos[planta_topo]
    novas = []
    for s in p["secoes"]:
        novas.append(s)
        if pos.get(s["plamorre"], len(ordem)) >= it:
            break
    novas[-1]["plamorre"] = planta_topo
    p["secoes"] = novas


def _injetar_raiz(raiz_dat: dict, specs: list, ordem: list | None = None) -> list:
    pil = raiz_dat["objetos"].setdefault(1, [])
    todos = [i for lst in raiz_dat.get("ids", {}).values() for i in lst]
    todos += [s["identobj"] for p in pil for s in p["secoes"]]
    prox = max(todos + [0]) + 1000
    out = []
    for sp in specs:
        molde = next((p for p in pil if p["ident"]["numelem"] == sp.molde and not p.get("_novo")), None)
        if molde is None:
            raise ValueError(f"pilar-molde P{sp.molde} não existe na raiz")
        if molde.get("inclinado"):
            raise ValueError("pilar-molde inclinado (0x1802973d0 ramo +0x374 não portado)")
        p = copy.deepcopy(molde)
        p["_novo"] = True
        p["ident"]["numelem"] = sp.numero
        p["ident"]["pos"]["x"], p["ident"]["pos"]["y"] = sp.centro_cm
        p["identobj"] = prox
        sp.ident_obj = prox
        if "ipilparnlf" in p:      # pilar novo é pilar, não pilar-parede (molde pode ser parede: DUBAI)
            p["ipilparnlf"] = 0
        prox += 1
        sp.ident_secoes = []
        _cortar_no_topo(p, sp.planta_topo, ordem)
        for s in p["secoes"]:
            if len(s["polig"]) < 3:
                raise ValueError("seção do molde sem poligonal")
            s["polig"] = _poligono_retangulo(s, sp.centro_cm, sp.bx_cm, sp.by_cm)
            xs = [q[0] for q in s["polig"]]
            ys = [q[1] for q in s["polig"]]
            s["range"]["pontos"] = [(min(xs), min(ys)), (max(xs), max(ys))]
            s["ptins"] = tuple(sp.centro_cm)
            s["geopil"]["b1"], s["geopil"]["h1"] = sp.bx_cm, sp.by_cm
            if "ang" in s["geopil"]:
                s["geopil"]["ang"] = 0.0
            if isinstance(s.get("inspil"), dict):                # inserção pelo centro (P2 do Modelo: 0 / 1)
                s["inspil"]["ipilins"], s["inspil"]["ipilcan"] = 0, 1
            s["identobj"] = prox
            sp.ident_secoes.append(prox)
            prox += 1
            s["lamedit"] = []
            s["lameditgr"] = []
        pil.append(p)
        raiz_dat.setdefault("ids", {}).setdefault(1, []).append(p["identobj"])
        out.append(p)
    return out


def _codigo_estado(p: dict, planta: str, ordem: list) -> int:
    """EAGME 0x1802d0ba0 (+0x550 da seção): m_icodnasce na planta em que nasce, senão 4; 0/3/4 → 5 na planta em
    que a última seção morre (PILAR-MORRE-PLANTA-REPETIDA-001: só em planta de 1 piso, l.128–130)."""
    from .sombra_pilares import morre_na_planta, planta_nascimento
    cod = int(p.get("icodnasce") or 0) if planta_nascimento(p, ordem) == planta else 4
    if morre_na_planta(p, planta, ordem) and cod in (0, 3, 4):
        cod = 5
    return cod


def _intercepta(p: dict, cod: int, v: dict) -> bool:
    """0x1802973d0 l.24–28: InterceptarPilar só segue se o estado não é 1 com piso ≥ 1 (pilarete: 0x180285e40),
    nem 2 com o apoio de 0x180286be0, nem 5 de pilar-fundação (0x180285d50)."""
    from .interpil_eagme import ErroInterPil
    if cod == 1 and int(v.get("ipisoaux") or 0) >= 1 and not p.get("ipilarete"):
        return False
    if cod == 2:
        raise ErroInterPil("pilar novo nascendo em pilar/bloco (0x180286be0 não portado)")
    if cod == 5 and p.get("ifundacao") and p.get("ideffund"):
        raise ErroInterPil("pilar-fundação morrendo na planta (0x180285d50: m_fundac +0x18 não lido)")
    return True


def ao_ler(caminho, tipos, dat: dict) -> None:
    """Gancho do `leitor.ler_dat` (só age dentro de `pilares_novos`)."""
    inj = ativa()
    if inj is None or isinstance(caminho, (bytes, bytearray)):
        return
    c = Path(caminho)
    if c.name.upper() != "EDIFICIO.DAT":
        return
    try:
        pai = c.parent.resolve()
    except OSError:
        return
    if pai == inj.raiz:
        if tipos is None or 1 in tipos:
            ja = {p.get("identobj") for p in dat["objetos"].get(1, [])}
            for p in inj.raiz_pilares:
                if p["identobj"] not in ja:
                    dat["objetos"].setdefault(1, []).append(copy.deepcopy(p))
                    dat.setdefault("ids", {}).setdefault(1, []).append(p["identobj"])
        return
    if pai.parent != inj.raiz or 0 not in dat["objetos"]:
        return
    _aplicar_planta(inj, pai.name, dat)


def _aplicar_planta(inj: _Injecao, nome: str, dat: dict) -> None:
    from .interpil_eagme import aplicar_pilares_novos
    from .sombra_pilares import secao_na_planta
    novos = []
    for p in inj.raiz_pilares:
        s = secao_na_planta(p, nome, inj.ordem)
        if s is None:
            continue
        cod = _codigo_estado(p, nome, inj.ordem)
        novos.append((p, cod, s["identobj"], Polygon([tuple(q) for q in s["polig"]])))
    if not novos:
        return
    from .leitor import ler_dat
    tok = _DESLIGADO.set(True)
    try:
        raiz_dat = ler_dat(inj.raiz / "EDIFICIO.DAT", tipos={1})
    finally:
        _DESLIGADO.reset(tok)
    todos = {}
    from . import interpil_eagme as IP
    IP.ESTADOS.clear()
    for p in raiz_dat["objetos"].get(1, []) + inj.raiz_pilares:
        s = secao_na_planta(p, nome, inj.ordem)
        if s is not None:
            IP.ESTADOS[s["identobj"]] = (p.get("ifundacao") or 0, _codigo_estado(p, nome, inj.ordem))
        if s is not None and len(s["polig"]) >= 3:
            todos[s["identobj"]] = Polygon([tuple(q) for q in s["polig"]])
    vigas = dat["objetos"].get(0, [])
    feitos = {}
    for p, cod, ident, P in novos:
        sub = {"objetos": {0: [v for v in vigas if _intercepta(p, cod, v)]}}
        IP.AVISOS.clear()
        r = aplicar_pilares_novos(sub, [(ident, P)], todos, inj.tol, vigas_planta=vigas)
        feitos[p["ident"]["numelem"]] = r
        if IP.AVISOS:
            feitos.setdefault("avisos", []).extend(IP.AVISOS)
            logger.warning("Pilar novo, %s: %s", nome, "; ".join(IP.AVISOS))
    inj.relatorio[nome] = feitos


def _criar_injecao(raiz: Path, specs: list) -> _Injecao:
    from .cadastro_bde import ler_cadastro_bde
    from .leitor import ler_dat
    from .rede_ldf import tolerancia_desfor
    raiz = Path(raiz).resolve()
    cad = ler_cadastro_bde(raiz / "EDIFICIO.BDE")
    from .sombra_pilares import ordem_plantas
    ordem = ordem_plantas(cad)  # PILAR-MORRE-PLANTA-REPETIDA-001: leva o nº de pisos de cada planta
    tok0 = _DESLIGADO.set(True)
    try:
        raiz_dat = ler_dat(raiz / "EDIFICIO.DAT", tipos={1})
    finally:
        _DESLIGADO.reset(tok0)
    return _Injecao(raiz, list(specs), ordem, tolerancia_desfor(raiz), _injetar_raiz(raiz_dat, list(specs), ordem), {})


@contextlib.contextmanager
def pilares_novos(raiz, specs: list):
    """Durante o bloco, toda leitura do EDIFICIO.DAT de `raiz` (raiz e plantas) já vem com os pilares novos — também
    nos processos auxiliares (variável ENV, que recria o pool em paralelo._pool)."""
    raiz = Path(raiz).resolve()
    specs = list(specs)
    base = [dict(numero=s.numero, centro_cm=list(s.centro_cm), bx_cm=s.bx_cm, by_cm=s.by_cm, molde=s.molde,
                 planta_topo=s.planta_topo) for s in specs]
    inj = _criar_injecao(raiz, specs)
    anterior = os.environ.get(ENV)
    os.environ[ENV] = json.dumps({"raiz": str(raiz), "specs": base})
    tok = _ATIVA.set(inj)
    try:
        yield inj
    finally:
        _ATIVA.reset(tok)
        if anterior is None:
            os.environ.pop(ENV, None)
        else:
            os.environ[ENV] = anterior
