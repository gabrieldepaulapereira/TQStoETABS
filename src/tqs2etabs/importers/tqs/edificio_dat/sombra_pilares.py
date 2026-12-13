"""Trecho de pilares do <planta>.LDF da pasta-sombra, gerado só do EDIFICIO.DAT (raiz + planta) e do BDE.

Reproduz o gravador do Modelador (EAGME.DLL, FUN_180177320 "GravarGeoPilares" e FUN_180177dd0
"GravarDimPilares") no que ``processamento_edificio.solver.pilares_ldf`` interpreta:

GEOMETRIA: ``P<n> ['título'] <nó> NAS|CON|MOR|FUNDACAO [LAJE] [AP<n>…|RP<n>…] [TRACAO|COMPAT|ESCORA|TIRANTE]
[SVENTO] [NDETALHAR] [CORTINA] [MAT 'x'] [FICTICIO] [NEXPORT] [FURADO] [PPAREDE n]``;
DIMENSOES: ``P<n> R b/h [ANG a] BASE bx,by`` | ``P<n> G x,y; … BASE nx,ny`` | ``P<n> C d BASE bx,by``, seguidos de
HFUN/DFS/HVG|NHVG (só no nascimento), DFT (só no término), APO 'AC|AI|EC|EI' (+ CML/CMT/CGT se EC),
INCLINADO, COBR|EMCONTSOL|EXPOSTO, ART|ELA|REC <dir> [valor] (m_pormol), GAP, ARBT, PUNCAO, CFL, TRV,
SEC 'nome', DSC n, FCK 'x'; e o bloco ``LAMINAS <n> <k>`` com as lâminas DSC.

Dados por planta (CSecPil.m_infopla[planta], com recuo para a seção como no TQS): contorno (m_contpil, se
m_idefcontpil), FCK, CFL, TRV, COBR/contato com solo, ARBT. Regras da lista de pilares da planta, do estado e
das relações AP/RP foram medidas contra os LDF (ver scripts/edificio_dat/comparar_sombra.py); as lâminas
não editadas são calculadas por ``laminas_dsc`` (regra medida, documentada lá). O que o gravador do TQS
escreve e este módulo ainda não reproduz fica em ``pendencias`` (FUNDACAO de bloco/estaca, PLR, DTA, DCG, PRE,
RGA, CND/CNS/CNT, PSU).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

DIRECOES = ("RX", "RY", "RZ", "TX", "TY", "TZ")
TIPOS_APOIO = {1: "ART", 2: "ELA", 3: "REC"}
APO = {1: "AC", 2: "AI", 3: "EC", 4: "EI"}
TIRANTE = {1: "TRACAO", 2: "COMPAT", 3: "ESCORA", 4: "TIRANTE"}


@dataclass
class PilarSombra:
    numero: int
    titulo: str
    no: tuple[float, float]
    estado: str
    flags: list[str]
    dimensao: str
    laminas: list[list[tuple[float, float]]] = field(default_factory=list)
    pendencias: list[str] = field(default_factory=list)
    identobj_secao: int = 0


# ---------------------------------------------------------------- seleção das seções da planta
def secao_na_planta(pilar: dict, planta: str, ordem: list[str]) -> dict | None:
    """Seção ativa: nasce na planta ou abaixo; primeira seção cuja m_plamorre não ficou abaixo da planta.
    Validada contra as listas do SDK (9 plantas, 100 %)."""
    pos = {n: i for i, n in enumerate(ordem)}
    ip = pos.get(planta)
    nasce = pos.get(pilar["planasce"], -1)
    if ip is None or ip < nasce:
        return None
    for s in pilar["secoes"]:
        if pos.get(s["plamorre"], 10 ** 6) >= ip:
            return s
    return None


def planta_nascimento(pilar: dict, ordem: list[str]) -> str:
    """m_planasce vazio = nasce na primeira planta (fundação)."""
    return pilar["planasce"] or ordem[0]


def planta_termino(pilar: dict, ordem: list[str]) -> str:
    """m_plamorre da última seção; vazio = vai até a última planta."""
    return (pilar["secoes"][-1]["plamorre"] if pilar["secoes"] else "") or ordem[-1]


class OrdemPlantas(list):
    """Nomes das plantas de baixo para cima (BDE, 1º piso) com o número de pisos de cada uma (``npisos``), que o
    EAGME lê por "LerNumPiso" (FUN_18035db00 → +0x144 do piso) — ver PILAR-MORRE-PLANTA-REPETIDA-001."""

    def __init__(self, nomes=(), npisos=None):
        super().__init__(nomes)
        self.npisos = dict(npisos or {})


def ordem_plantas(cadastro) -> OrdemPlantas:
    """Ordem das plantas do cadastro do BDE (por 1º piso) com o número de pisos (repetições) de cada uma."""
    pls = sorted(cadastro.plantas, key=lambda p: p.pisos[0])
    return OrdemPlantas([p.nome for p in pls], {p.nome: len(p.pisos) for p in pls})


def morre_na_planta(pilar: dict, planta: str, ordem: list[str]) -> bool:
    """PILAR-MORRE-PLANTA-REPETIDA-001 — EAGME 0x1802d0ba0 l.128–130: a seção só ganha a marca de término (+0x548,
    que faz o estado 0/3/4 virar 5 = MOR/FUNDACAO) se a planta é a de término da última seção E ``iVar2 < 2``, com
    iVar2 = FUN_18035db00(planta) = "LerNumPiso" (número de pisos da planta). Planta repetida (≥ 2 pisos) nunca marca:
    o pilar sai CON no LDF e as molas do FGREFOR somam o lance superior (0x14004f9c0: caractere 'C'). Conferido em
    60 pastas (C:\\TQS, D:\\TQS2): MANSÃO SEARA 11oao52oTeto (42 pisos, topo) e TESTE NAO/SIM/SIM MENOR Tipo (30) =
    CON no LDF do TQS; topo de 1 piso = MOR em todos. ``ordem`` sem ``npisos`` (lista simples) = 1 piso."""
    if planta_termino(pilar, ordem) != planta:
        return False
    return getattr(ordem, "npisos", {}).get(planta, 1) < 2


def estado(pilar: dict, planta: str, ordem: list[str]) -> str:
    """LDF-ESTADO-PILAR-001. EAGME 0x1802d0ba0 (+0x550): m_icodnasce na planta em que nasce, senão 4 (CON); 0, 3 e 4
    viram 5 quando a seção final morre na planta (morre_na_planta: só em planta de 1 piso) — o que nasce sobre viga
    (1) ou bloco/pilar (2) continua NAS. 5 sai FUNDACAO (0x180336140) se m_ifundacao, ou se não é inclinado e nasce e
    morre na mesma planta; senão MOR (VITREO Res_Inf: cortinas fictícias P954–P957 FUNDACAO)."""
    nasce = planta_nascimento(pilar, ordem) == planta
    if morre_na_planta(pilar, planta, ordem) and (not nasce or pilar.get("icodnasce") in (0, 3)):
        return "FUNDACAO" if pilar.get("ifundacao") or (nasce and pilar.get("inclinado") != 1) else "MOR"
    return "NAS" if nasce else "CON"


def numerar_ficticios(pilares: list) -> None:
    """LDF-NUMERO-FICTICIO-001. EAGME 0x18017a930/0x180182cd0 (CPilFicN::DefProxNum): pilar fictício é numerado na
    gravação do LDF, na ordem do DAT, a partir de (maior número do edifício + 1) + 1; o número do DAT (0 nas cortinas)
    não é usado. VITREO: maior 952 → P954…P957."""
    prox = max([0, *(p["ident"]["numelem"] for p in pilares)]) + 1
    for p in pilares:
        if (p.get("detpil") or {}).get("ificticio"):
            prox += 1
            p["num_ficticio"] = prox


def numero_ldf(pilar: dict) -> int:
    """Pilar-fundação (m_ifundacao) é numerado 8000+n no LDF (P8013 'B13'; AP8013 nos pilares que nascem nele)."""
    if "num_ficticio" in pilar:
        return pilar["num_ficticio"]
    return 8000 + pilar["ident"]["numelem"] if pilar.get("ifundacao") else pilar["ident"]["numelem"]


# ---------------------------------------------------------------- geometria
def _rot(p, c, s):
    return (c * p[0] - s * p[1], s * p[0] + c * p[1])


def _poligono(secao: dict) -> list[tuple[float, float]]:
    pts = [tuple(p) for p in secao["polig"]]
    if len(pts) > 1 and pts[0] == pts[-1]:
        pts = pts[:-1]
    return pts


def registro_dimensao(numero: int, secao: dict, no: tuple[float, float]) -> str:
    g = secao["geopil"]
    tipo = g["itpsec"]
    pts = _poligono(secao)
    if tipo == 0:  # retângulo: canto = nó − R(ANG)·BASE (BASE no referencial girado)
        ang = g["ang"]
        c, s = math.cos(math.radians(-ang)), math.sin(math.radians(-ang))
        loc = [_rot((p[0] - no[0], p[1] - no[1]), c, s) for p in pts]
        bx, by = -min(p[0] for p in loc), -min(p[1] for p in loc)
        txt = f"  P{numero:<5d} R {g['b1']:.3f}/{g['h1']:.3f} "
        if ang != 0.0:
            txt += f" ANG {ang:.3f}"
        return txt + f" BASE {bx:.6f},{by:.6f}"
    if tipo == 3:  # circular: centro = ponto médio entre os vértices 0 e 8 do polígono gravado
        p0, p8 = secao["polig"][0], secao["polig"][8]
        cx, cy = (p0[0] + p8[0]) / 2, (p0[1] + p8[1]) / 2
        return f"  P{numero:<5d} C {g['b1']:.3f} BASE {no[0] - cx:.6f},{no[1] - cy:.6f}"
    # SECAO-G-SEM-FECHAMENTO-001: FXEXTME GravarDimPilares 0x1400200e0 grava os N−1 primeiros pontos, sem comparar o
    # último com o primeiro (GARDEN TORRE C P10: fechamento a 3e-5 cm; 006-AP P133: a 0,28 cm)
    return (f"  P{numero:<5d} G" + "".join(f" {p[0]:.6f},{p[1]:.6f};" for p in secao["polig"][:-1])
            + f" BASE {no[0]:.6f},{no[1]:.6f}")


def info_planta(secao: dict, planta: str) -> dict:
    return secao["infopla"].get(planta) or {}


def contorno_efetivo(secao: dict, planta: str) -> dict:
    inf = info_planta(secao, planta)
    return inf["contpil"] if inf.get("idefcontpil") else secao["contpil"]


def dcg_bloco(pilar: dict, secao: dict) -> tuple[float, float]:
    """DCG do bloco sobre estacas (cm) — EAGME FUN_18034e0c0 → FUN_18023b260 (fundac +0x218/+0x220): média das
    posições das estacas (FUN_180133ef0) menos o CG do polígono do bloco posicionado (FUN_1802d33b0 → 0x1802d2e90);
    componente com |d| < 0,01 cm zerada. Só bloco (m_itipofundac 1) com estacas. Com polígono próprio
    (m_ipoligdef ≠ 0) e lista própria, as estacas ficam nas posições gravadas (o laço não as move); no arranjo
    padrão o TQS as regera (FUN_18023af10, não portado) e usamos as posições gravadas da última regeração.
    ABC_289 V17 B15 (18 estacas, uma deslocada 0,602 cm): DCG 0,03 0,03 = LDF do TQS."""
    fd = pilar.get("fundac") or {}
    est = fd.get("estacas") or []
    if not (pilar.get("ideffund") and fd.get("itipofundac") == 1 and est):
        return 0.0, 0.0
    mx = sum(e["ptins"][0] for e in est) / len(est)
    my = sum(e["ptins"][1] for e in est) / len(est)
    P = _poligono(secao)
    a = sum(p[0] * q[1] - q[0] * p[1] for p, q in zip(P, P[1:] + P[:1])) / 2
    if abs(a) < 1e-12:
        return 0.0, 0.0
    cx = sum((p[0] + q[0]) * (p[0] * q[1] - q[0] * p[1]) for p, q in zip(P, P[1:] + P[:1])) / (6 * a)
    cy = sum((p[1] + q[1]) * (p[0] * q[1] - q[0] * p[1]) for p, q in zip(P, P[1:] + P[:1])) / (6 * a)
    dx, dy = mx - cx, my - cy
    return (0.0 if abs(dx) < 0.01 else dx), (0.0 if abs(dy) < 0.01 else dy)


def volume_tubulao(fd: dict) -> float:
    """EAGME 0x180242410 (cm³): fuste + rodapé + tronco de cone da base + alargamento."""
    d, b = fd["tubdia"], fd["tubdiarod"]
    v = ((d * d + d * b + b * b) * fd["tubaltcon"] * math.pi / 12 + d * d * math.pi / 4 * fd["tubalt"]
         + b * b * math.pi / 4 * fd["tubaltrod"])
    return v + (fd["tubbasalarg"] * b * fd["tubaltrod"] if fd.get("itubalarg") else 0.0)


def linha_fundacao(pilar: dict, secao: dict, ang: float, pend: list[str]) -> str:
    """" FUNDACAO tipo idimpildef dimx dimy ivigapofun …" (FUN_180177dd0). Bloco (tipo 1) retangular:
    forma = perímetro·altura, volume = área·altura (cm → m², m³); sapata (0) pelas fórmulas do TQS."""
    fd = pilar["fundac"]
    t = fd["itipofundac"]
    s = (f"FUNDACAO {t} {fd['idimpildef']} {fd['dimxpildef']:.1f} {fd['dimypildef']:.1f} "
         f"{1 - fd['ivigapofun']}")
    if t == 0:
        s += (f" {fd['sapdimx']:.2f} {fd['sapdimy']:.2f} {fd['saptx']:.2f} {fd['sapty']:.2f} {fd['sapexcx']:.2f}"
              f" {fd['sapexcy']:.2f} {fd['saphs']:.2f} {fd['saph0x']:.2f} {fd['saph0y']:.2f}")
        h0 = max(fd["saph0x"], fd["saph0y"])
        forma = (h0 * fd["sapdimy"] + h0 * fd["sapdimx"]) * 2.0
        dh = fd["saphs"] - h0
        ax, ay = (fd["sapdimx"] - fd["saptx"]) * .5, (fd["sapdimy"] - fd["sapty"]) * .5
        vol = (ax * dh * fd["sapty"] + fd["sapdimx"] * h0 * fd["sapdimy"] + fd["saptx"] * dh * fd["sapty"]
               + ay * dh * fd["saptx"] + 2 * ax * ay * dh / 3 + 2 * ay * ax * dh / 3)
    elif t == 1:
        n = fd["numest"]
        dx = 0.0 if n == 1 else fd["blodistx"]
        dy = 0.0 if n in (1, 2) or (n == 3 and fd["iblofor"] == 0) else fd["blodisty"]
        s += (f" {fd['blodimx']:.2f} {fd['blodimy']:.2f} {fd['bloalt']:.2f} {n} {fd['iblofor']} {fd['blodiam']:.2f}"
              f" {fd['bloaltb']:.2f} {dx:.2f} {dy:.2f} {fd['distface']:.2f} {fd['bloaltesc']:.2f}")
        if fd["iblofor"] and secao["geopil"]["itpsec"] != 0:  # bloco com forma própria = polígono da seção
            pts = _poligono(secao)
            per = sum(math.dist(a, b) for a, b in zip(pts, pts[1:] + pts[:1]))
            area = abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(pts, pts[1:] + pts[:1]))) / 2
            forma, vol = per * fd["bloalt"], area * fd["bloalt"]
        else:
            forma = 2 * (fd["blodimx"] + fd["blodimy"]) * fd["bloalt"]
            vol = fd["blodimx"] * fd["blodimy"] * fd["bloalt"]
        # EAGME GravarDimPilares (FUN_180177dd0): " DCG %.2f %.2f" só se |dx| ou |dy| > 0,01
        dx, dy = dcg_bloco(pilar, secao)
        if abs(dx) > 0.01 or abs(dy) > 0.01:
            s += f" DCG {dx:.2f} {dy:.2f}"
    elif t == 2 and "tubaltcon" in fd:  # tubulão: forma 0, volume fuste + base (0x180242220/0x180242410)
        s += (f" {fd['tubdia']:.2f} {fd['tubalt']:.2f} {fd['tubdiarod']:.2f} {fd['tubaltrod']:.2f}"
              f" {fd['tubaltcon']:.2f}")
        forma, vol = 0.0, volume_tubulao(fd)
    else:
        pend.append(f"FUNDACAO tipo {t} não reproduzido")
        return ""
    return s + f" {ang:.3f} {forma / 1e4:.3f} {vol / 1e6:.3f}"


def opcoes_dimensao(pilar: dict, secao: dict, planta: str, est: str, primeira: bool, pend: list[str],
                    apoio: dict | None = None) -> str:
    """``apoio``: pilar-fundação sobre o qual este nasce (m_icodnasce = 2), de onde herdam HFUN e DFS."""
    d = pilar["detpil"]
    out = []
    if primeira:
        hfun, dfs = d["hfun"], d["dfspil"]
        # LDF-DFS-HERDADO-001 (180177dd0): HFUN/DFS só vêm do apoio se ele é pilar-fundação (m_ifundacao); pilar comum
        # com dados de fundação guardados (ABC_289 V17 P5, DFS 40 na base) não passa nada a quem nasce sobre ele
        if apoio is not None and apoio.get("ifundacao") and apoio.get("fundac"):
            fa = apoio["fundac"]
            if hfun == 0.0:
                hfun = fa["saphs"] if fa["itipofundac"] == 0 else (
                    fa["bloalt"] - fa["bloaltb"] if fa["itipofundac"] == 1 else 0.0)
            if dfs == 0.0 and apoio["detpil"]["dfspil"]:
                dfs = apoio["detpil"]["dfspil"]
        if hfun:
            out.append(f"HFUN {hfun:.3f}")
        if dfs:
            out.append(f"DFS {dfs:.3f}")
        if d["ihvg"] in (1, 2):
            out.append("HVG" if d["ihvg"] == 1 else "NHVG")
    if est in ("MOR", "FUNDACAO") and d["dfstopo"]:
        out.append(f"DFT {d['dfstopo']:.3f}")
    cp = contorno_efetivo(secao, planta)
    if cp["iapogre"] in APO:
        out.append(f"APO '{APO[cp['iapogre']]}'")
    if cp["iapogre"] == 3:
        m = cp["coefmola"]
        if any(m[:3]):
            out.append(f"CML {m[0]:.3f} {m[1]:.3f} {m[2]:.3f}")
        if any(m[3:5]):
            out.append(f"CMT {m[3]:.3f} {m[4]:.3f}")
        gp = cp.get("gaps") or [0.0] * 6
        if any(gp):
            out.append("CGT " + ",".join(f"{v:.3f}" for v in gp))
    if pilar.get("inclinado") == 1:
        out.append("INCLINADO")
    inf = info_planta(secao, planta)
    cobr = secao.get("cobrpil") or inf.get("cobrpil", 0.0)
    contato = inf.get("icontsolo", 0)
    if cobr == 0.0 or contato:
        if contato == 1:
            out.append("EMCONTSOL")
        elif contato == 2:
            out.append("EXPOSTO")
    else:
        out.append(f"COBR {cobr:.2f}")
    pm = pilar.get("pormol")
    if pm:
        for i, t in enumerate(pm["iapopor"]):
            if t in TIPOS_APOIO:
                out.append(f"{TIPOS_APOIO[t]} {DIRECOES[i]}" + (f" {pm['pormola'][i]:.3f}" if t in (2, 3) else ""))
    if inf.get("iarticbt"):
        out.append(f"ARBT {inf['iarticbt']}")
    if cp.get("ipuncaoobrig"):
        out.append("PUNCAO")
    if pilar.get("ideffund") and pilar.get("fundac"):
        lf = linha_fundacao(pilar, secao, secao["geopil"]["ang"], pend)
        if lf:
            out.append(lf)
    tx, ty = inf.get("itravadox", 0), inf.get("itravadoy", 0)
    kx = 0.0 if tx == 1 else inf.get("cflamx", 0.0)
    ky = 0.0 if ty == 1 else inf.get("cflamy", 0.0)
    if kx or ky:
        out.append(f"CFL {kx:.2f} {ky:.2f}")
    if tx or ty:
        out.append(f"TRV {tx} {ty}")
    if secao["geopil"]["itpsec"] == 5 and secao["geopil"]["secaonp"]:
        out.append(f"SEC '{secao['geopil']['secaonp']}'")
    if cp.get("idiscretmodel"):
        out.append(f"DSC {cp['idiscretmodel']}")
    fck = inf.get("fckpil", "")
    if fck:
        out.append(f"FCK '{fck}'")
    return (" " + " ".join(out)) if out else ""


# ---------------------------------------------------------------- relações AP/RP
AREA_AP_CM2 = 1e-6


def _shape(secao):
    from shapely.geometry import Polygon
    return Polygon(_poligono(secao)).buffer(0)


def relacoes(pilares_planta: list[tuple[dict, dict, str]], planta: str) -> dict[int, list[str]]:
    """AP n: pilar que nasce nesta planta sobre o pilar n cuja seção termina nela (fim do pilar ou troca de
    seção, m_plamorre = planta); RP n: o recíproco. Critério medido: interseção de área positiva.

    LDF-AP-UNICO-001: o TQS grava no máximo um AP por pilar e só para o pilar que nasce sobre pilar (m_icodnasce = 2;
    nascido na fundação, 1, sobre o bloco não recebe AP/RP — NORTH TOWER Fundacao P101/P102/P121); só o apoio
    escolhido recebe o RP. Um pilar de baixo pode ter vários RP.
    LDF-AP-PRIMEIRO-DAT-001: com mais de um pilar sob o que nasce, o apoio é o PRIMEIRO na ordem do DAT, não o de maior
    área (24 205 de 24 206 registros de pilar iguais aos LDF do TQS; NORTH Garagem 2 P4 → AP10, GARDEN TORRE C P103 →
    AP107 com 16 % da área do P106, MARQUISE 301–303, VITREO ×5)."""
    nas = [(p, s) for p, s, e in pilares_planta if e == "NAS" and p.get("icodnasce") == 2]
    mor = [(p, s) for p, s, e in pilares_planta if e in ("MOR", "FUNDACAO") or s["plamorre"] == planta]
    # LDF-AP-APOIO-CONTINUO-001: sem apoio que termine aqui, vale o que continua (MANSÃO 05_G2 P501 inclinado AP101, P101
    # CON; 12 de 12 casos nos LDF do TQS, e nenhum nascimento sobre pilar sem AP)
    con = [(p, s) for p, s, e in pilares_planta if e == "CON" and s["plamorre"] != planta]
    out: dict[int, list[str]] = {}
    apoios: dict[int, dict] = {}
    for pn, sn in nas:
        a = _shape(sn)
        melhor = next((pm for grupo in (mor, con) for pm, sm in grupo
                       if pm is not pn and a.intersection(_shape(sm)).area > AREA_AP_CM2), None)
        if melhor is not None:
            out.setdefault(pn["identobj"], []).append(f"AP{numero_ldf(melhor)}")
            out.setdefault(melhor["identobj"], []).append(f"RP{numero_ldf(pn)}")
            apoios[pn["identobj"]] = melhor
    return out, apoios


# ---------------------------------------------------------------- nó do pilar
def nos_de_viga_por_secao(dat_planta: dict | None) -> dict[int, list[tuple[float, float]]]:
    """Nós de viga que citam a seção de pilar em m_objcruz (m_ilista = 13), na ordem das vigas da planta."""
    out: dict[int, list[tuple[float, float]]] = {}
    for v in (dat_planta or {}).get("objetos", {}).get(0, []):
        for n in v["nos"]:
            for oc in n["objcruz"]:
                if oc["ilista"] == 13:
                    out.setdefault(oc["identobj"], []).append((n["x"], n["y"]))
    return out


def no_do_pilar(secao: dict, nos_viga: dict) -> tuple[float, float]:
    """Nó LDF do pilar (medido em 3 edifícios, 2.494 pilares×planta): primeiro nó de viga que cruza a seção;
    sem viga, centroide da seção. Não altera contorno/A/I (o BASE é calculado a partir do nó escolhido);
    resíduo conhecido: ~4 % dos pilares sem viga ficam num nó de outra entidade (fase 4)."""
    lst = nos_viga.get(secao["identobj"])
    if lst:
        return lst[0]
    P = _poligono(secao)
    a = sum(p[0] * q[1] - q[0] * p[1] for p, q in zip(P, P[1:] + P[:1])) / 2
    if abs(a) < 1e-12:
        return tuple(secao["ptins"])
    cx = sum((p[0] + q[0]) * (p[0] * q[1] - q[0] * p[1]) for p, q in zip(P, P[1:] + P[:1])) / (6 * a)
    cy = sum((p[1] + q[1]) * (p[0] * q[1] - q[0] * p[1]) for p, q in zip(P, P[1:] + P[:1])) / (6 * a)
    return (cx, cy)


# ---------------------------------------------------------------- planta
def pilares_planta(raiz: dict, dat_planta: dict | None, planta: str, ordem: list[str],
                   laminas_dsc=None, no_forcado: dict | None = None, repetida: bool = False) -> list[PilarSombra]:
    """``raiz``/``dat_planta``: saídas de ``ler_dat``; ``ordem``: plantas na ordem do BDE (piso crescente);
    ``repetida``: a planta tem mais de um piso no BDE (sem PSU)."""
    sel = []
    for p in raiz["objetos"].get(1, []):
        s = secao_na_planta(p, planta, ordem)
        if s is not None:
            sel.append((p, s, estado(p, planta, ordem)))
    rel, apoios = relacoes(sel, planta)
    furos = {f["identobjsecpil"] for f in (dat_planta or {}).get("objetos", {}).get(43, [])}
    nos_viga = nos_de_viga_por_secao(dat_planta)
    secao_de = {p["identobj"]: s for p, s, _ in sel}
    pos = {n: i for i, n in enumerate(ordem)}
    seguinte = ordem[pos[planta] + 1] if planta in pos and pos[planta] + 1 < len(ordem) else None
    out = []
    for p, s, est in sel:
        d = p["detpil"]
        pend: list[str] = []
        flags = []
        if est == "NAS" and p["icodnasce"] == 3:
            flags.append("LAJE")
        flags += rel.get(p["identobj"], [])
        if p["itirante"] in TIRANTE:
            flags.append(TIRANTE[p["itirante"]])
        if p["isupvento"] == 1:
            flags.append("SVENTO")
        if d["idetalhavel"] == 1 or p["itirante"] in (3, 4) or any(x["geopil"]["maternp"] for x in p["secoes"]):
            flags.append("NDETALHAR")
        if d["icortina"]:
            flags.append("CORTINA")
        if s["geopil"]["maternp"]:
            flags.append(f"MAT '{s['geopil']['maternp']}'")
        if p["ipilarete"]:
            pend.append("PLR (pilarete) não reproduzido")
        if d["ificticio"]:
            flags.append("FICTICIO")
        if p["iexportavel"] == 1:
            flags.append("NEXPORT")
        if s["identobj"] in furos:
            flags.append("FURADO")
        if p["ipilparnlf"]:
            flags.append(f"PPAREDE {p['ipilparnlf']}")
        no = (no_forcado or {}).get(s["identobj"])
        if no is None and not nos_viga.get(s["identobj"]) and p["identobj"] in apoios:
            # LDF-NO-APOIO-001: pilar que nasce sobre outro sem viga própria fica no nó de viga da seção do apoio,
            # quando cai na sua seção (URBAN Rooftop P102/P103/P137: viga 13 cita a seção 1411 do P15 em
            # (−1080,5; −1130,0) = nó 14 do LDF do TQS; o centroide dava BASE 85 em vez de 107,995)
            from shapely.geometry import Point
            sec_apoio = secao_de[apoios[p["identobj"]]["identobj"]]["identobj"]
            cand = [q for q in [(no_forcado or {}).get(sec_apoio)] if q] + (nos_viga.get(sec_apoio) or [])
            forma = _shape(s)
            no = next((q for q in cand if forma.covers(Point(q))), None)
        if no is None:
            no = no_do_pilar(s, nos_viga)
        primeira = planta_nascimento(p, ordem) == planta
        apoio = apoios.get(p["identobj"]) if p["icodnasce"] == 2 else None
        dim = registro_dimensao(numero_ldf(p), s, no) + opcoes_dimensao(p, s, planta, est, primeira, pend, apoio)
        if est in ("NAS", "CON") and seguinte and not repetida:
            # LDF-PSU-001: pilar que continua com OUTRA seção na planta seguinte (troca de seção, inclinado ou não)
            # grava a seção superior (PSU n x,y; …) = polígono dessa seção, com o ponto de fechamento (URBAN
            # Rooftop P102: seção do 50oPavimento; 006-AP Lazer1 P3, não inclinado). Mesmo polígono (mesma seção ou
            # outra seção idêntica — 272 casos em 34 edifícios): sem PSU. Planta repetida (mais de um piso no BDE):
            # nunca há PSU (GTHOME "40 PAVIMENTO" 5 pisos, 006-AP "Pav45 ao 56" 12 pisos; plantas de 1 piso, sim).
            sup = secao_na_planta(p, seguinte, ordem)
            mesmo = sup is not None and len(sup["polig"]) == len(s["polig"]) and all(
                abs(a[0] - b[0]) <= 1e-4 and abs(a[1] - b[1]) <= 1e-4 for a, b in zip(sup["polig"], s["polig"]))
            if sup is not None and not mesmo:
                dim += f"\n  PSU {numero_ldf(p)} " + " ".join(f"{x:.6f},{y:.6f};" for x, y in sup["polig"])
        lams = [list(map(tuple, l)) for l in (s.get("lamedit") or [])]
        if not lams and contorno_efetivo(s, planta).get("idiscretmodel") and laminas_dsc is not None:
            lams = laminas_dsc(s, contorno_efetivo(s, planta))
        out.append(PilarSombra(numero_ldf(p), p["ident"]["titulo"].replace("'", ""), no, est, flags, dim,
                               lams, pend, s["identobj"]))
    out.sort(key=lambda x: x.numero)
    return out


def texto_ldf(pilares: list[PilarSombra], *, cabecalho: str = "") -> str:
    """LDF mínimo (GEOMETRIA com nós e pilares; DIMENSOES com seções e LAMINAS)."""
    nos = []
    linhas = [cabecalho or "$ LDF de pilares gerado de EDIFICIO.DAT (pasta-sombra)", "", "GEOMETRIA",
              "DEFINE ESCALA 50.00"]
    for i, p in enumerate(pilares, 1):
        nos.append(i)
        linhas.append(f"   {i:6d}   {p.no[0]:16.6f}, {p.no[1]:14.6f}")
    for i, p in zip(nos, pilares):
        tit = f"'{p.titulo}' " if p.titulo else ""
        linhas.append(f"  P{p.numero:<5d} {tit}{i:<5d} {p.estado}" + "".join(" " + f for f in p.flags))
    linhas += ["FIM", "", "DIMENSOES"]
    for p in pilares:
        linhas.append(p.dimensao)
        if p.laminas:
            linhas.append(f"     LAMINAS {p.numero} {len(p.laminas)}")
            for lam in p.laminas:
                linhas.append("         " + " ".join(f"{x:.6f},{y:.6f};" for x, y in lam))
    linhas += ["FIM", ""]
    return "\n".join(linhas)
