"""Lajes do <planta>.LDF da pasta-sombra ("Geometria de lajes" e "Dimensões de lajes"), do EDIFICIO.DAT.

Gravador do TQS: EAGME.DLL FUN_180179290 (GravarGeoLajes) e FUN_180179d60 (dimensões). Registro:
``L<n> ['título'] [GRE] [PLA|NPLA] [GRS] [NDETALHAR] [NDIAFRAG] [NEXPORT] [PATAMAR] [GAMAN g] [LANCE …]
AREA a [INC …] nó [P<n>] [LIV|LII|APO|APF|ENG [PAR f]] … ANG θ``; dimensões ``L<n> h [DFS d] …``.
- AREA = área do polígono da malha da laje no tipo 14 (CLisMal; m_idmalha = índice) — é o contorno pelas
  faces de vigas e pilares (medido: 100 % das lajes comparadas);
- a lista de nós é o mesmo contorno levado aos EIXOS (tabela de nós do CExtMe, não gravada no DAT).
  Conversão MEDIDA, não lida do código: cada barra do polígono cita o objeto de origem (id1 = tipo,
  id4 = identobj: viga 0, seção de pilar 13, fechamento de bordo 7…); trechos consecutivos do mesmo objeto
  têm uma reta portadora (eixo da viga, linha do fechamento); vértices = cruzamento das portadoras de
  trechos consecutivos, seguidos dos nós do eixo estritamente dentro do trecho; recortes de pilar entre
  vigas são ignorados; pilar que forma bordo entra pelo nó do pilar com P<n>;
- marcador da aresta: m_iengaste/m_iengastd do nó da viga do lado da laje (0 nada, -1 APO, -2 LII,
  -3 LIV, -4 APF, >0 ENG [PAR v/10000]); fechamento de bordo → LIV;
- ANG = m_posangpri.ang reduzido a (−90°, 90°].
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

FLAG = {-1: "APO", -2: "LII", -3: "LIV", -4: "APF"}


@dataclass
class LajeSombra:
    numero: int
    titulo: str
    atributos: list[str]
    area: float
    nos: list[tuple[float, float]]
    tokens_no: list[list[str]]
    angulo: float
    dimensao: str
    pendencias: list[str] = field(default_factory=list)
    malha: int = -1


def _area(poly):
    pts = list(poly)
    if len(pts) > 1 and pts[0] == pts[-1]:
        pts = pts[:-1]
    return sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(pts, pts[1:] + pts[:1])) / 2


def _proj(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    L2 = dx * dx + dy * dy
    return ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L2 if L2 else 0.0


def _angulo(a: float) -> float:
    a = math.fmod(a, 360.0)
    if a < 0:
        a += 360.0
    if 90.1 < a <= 270.1:
        a -= 180.0
    elif a > 270.1:
        a -= 360.0
    return a


def _inter(l1, l2):
    (p1, p2), (q1, q2) = l1, l2
    d1 = (p2[0] - p1[0], p2[1] - p1[1])
    d2 = (q2[0] - q1[0], q2[1] - q1[1])
    den = d1[0] * d2[1] - d1[1] * d2[0]
    n1, n2 = math.hypot(*d1), math.hypot(*d2)
    if n1 == 0 or n2 == 0 or abs(den) < 1e-6 * n1 * n2:
        return None
    t = ((q1[0] - p1[0]) * d2[1] - (q1[1] - p1[1]) * d2[0]) / den
    return (p1[0] + t * d1[0], p1[1] + t * d1[1])


def _no_proj(p, a, b):
    t = _proj(p, a, b)
    return (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))


def _reta_eixo(eixo, p):
    """Trecho do eixo (polilinha) mais próximo de p."""
    best, seg = None, (eixo[0], eixo[-1])
    for a, b in zip(eixo, eixo[1:]):
        if a == b:
            continue
        t = max(0.0, min(1.0, _proj(p, a, b)))
        q = (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))
        d = math.dist(p, q)
        if best is None or d < best:
            best, seg = d, (a, b)
    return seg


def _flag(v):
    if v in FLAG:
        return [FLAG[v]]
    if v > 0:
        return ["ENG"] + ([f"PAR {v / 10000:.2f}"] if v != 10000 else [])
    return []


def contorno_eixos(malha: dict, lismal: dict, vigas_eixo: dict, viga_dat: dict, no_pilar: dict,
                   num_pilar: dict, ctraux: dict, pend: list[str]):
    """Lista [(ponto, tokens)] em cm, na ordem do polígono da malha."""
    verts = lismal["vertices"]
    barras = [lismal["barras"][i] for i in malha["barras"]]
    grupos = []
    for b in barras:
        chave = (b["id1"], b["id4"])
        seg = (verts[b["inoi"]], verts[b["inof"]])
        if grupos and grupos[-1][0] == chave:
            grupos[-1][1].append(seg)
        else:
            grupos.append((chave, [seg]))
    if len(grupos) > 1 and grupos[0][0] == grupos[-1][0]:
        grupos[0] = (grupos[0][0], grupos[-1][1] + grupos[0][1])
        grupos.pop()
    # recortes de pilar entre vigas saem; trechos da mesma viga separados por eles voltam a ser um só
    ng = len(grupos)
    grupos = [g for gi, g in enumerate(grupos)
              if not (g[0][0] == 13 and grupos[gi - 1][0][0] == 0 and grupos[(gi + 1) % ng][0][0] == 0)]
    fundidos = []
    for g in grupos:
        if fundidos and fundidos[-1][0] == g[0]:
            fundidos[-1] = (g[0], fundidos[-1][1] + g[1])
        else:
            fundidos.append(g)
    if len(fundidos) > 1 and fundidos[0][0] == fundidos[-1][0]:
        fundidos[0] = (fundidos[0][0], fundidos[-1][1] + fundidos[0][1])
        fundidos.pop()
    grupos = fundidos
    itens = []  # (tipo, reta, ponto_fixo, interiores, tokens_da_aresta, face_ini, face_fim)
    for (tipo, ident), segs in grupos:
        p_ini, p_fim = segs[0][0], segs[-1][1]
        if tipo == 0 and ident in vigas_eixo:
            eixo = vigas_eixo[ident]
            meio = ((p_ini[0] + p_fim[0]) / 2, (p_ini[1] + p_fim[1]) / 2)
            reta = _reta_eixo(eixo, meio)
            a, b = eixo[0], eixo[-1]
            t0, t1 = _proj(p_ini, a, b), _proj(p_fim, a, b)
            eps = 0.5 / (math.dist(a, b) or 1.0)
            inter = sorted(((_proj(q, a, b), q) for q in eixo
                            if min(t0, t1) + eps < _proj(q, a, b) < max(t0, t1) - eps), reverse=t1 < t0)
            dat = viga_dat[ident]
            lado = ((reta[1][0] - reta[0][0]) * (meio[1] - reta[0][1])
                    - (reta[1][1] - reta[0][1]) * (meio[0] - reta[0][0]))
            campo = "iengaste" if lado > 0 else "iengastd"
            k = min(range(len(dat["nos"])), key=lambda i: math.dist((dat["nos"][i]["x"], dat["nos"][i]["y"]), meio))
            itens.append((0, reta, None, [q for _, q in inter], _flag(dat["nos"][k][campo]), p_ini, p_fim))
        elif tipo == 7 and ident in ctraux:
            l = ctraux[ident]
            itens.append((7, (l[0], l[-1]), None, [], ["LIV"], p_ini, p_fim))
        elif tipo == 13 and ident in no_pilar:
            itens.append((13, None, no_pilar[ident], [], [f"P{num_pilar[ident]}"], p_ini, p_fim))
        else:
            pend.append(f"trecho de contorno de tipo {tipo} (identobj {ident}) mantido na face")
            itens.append((tipo, (p_ini, p_fim), None, [], [], p_ini, p_fim))
    out: list[tuple[tuple[float, float], list[str]]] = []

    def add(p, toks):
        if out and math.dist(out[-1][0], p) < 0.2:
            out[-1][1].extend(t for t in toks if t not in out[-1][1])
        else:
            out.append((p, list(toks)))

    for i, it in enumerate(itens):
        ant = itens[i - 1]
        if it[2] is not None:
            canto = it[2]
        elif ant[2] is not None:
            canto = _no_proj(ant[2], *it[1])
        else:
            canto = _inter(ant[1], it[1])
            if canto is None:  # portadoras paralelas: projeta o vértice de face comum
                canto = _no_proj(it[5], *it[1])
        add(canto, it[4])
        for q in it[3]:
            add(q, it[4])
    if len(out) > 1 and math.dist(out[0][0], out[-1][0]) < 0.2:
        out[0][1].extend(t for t in out[-1][1] if t not in out[0][1])
        out.pop()
    return out


def contornos_da_rede(rede, num_pilar: dict) -> dict:
    """SOMBRA-LAJE-CONTORNO-LITERAL-001: {malha: [(ponto cm, tokens)]} dos contornos portados do FXEXTME
    (percorrer_malha.contornos_ldf), gravados como no GravarGeoLajes 0x14001efa0: nó, P<n> no lado de pilar (tipo < 0;
    aqui o pilar mais próximo do meio do lado, o porte não guarda o índice) e o código de vinculação do lado."""
    from shapely.geometry import Point
    pils = {k: P for k, P in (getattr(rede, "pilares", None) or {}).items() if k in num_pilar}
    out = {}
    for im, cont in rede.contornos.items():
        cont = cont[0] if isinstance(cont, tuple) else cont
        n, reg = len(cont), []
        for i, (no, tipo, cod, *_r) in enumerate(cont):
            a, b = rede.xy(no), rede.xy(cont[(i + 1) % n][0])
            toks = []
            if tipo < 0 and pils:
                m = Point((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
                toks.append(f"P{num_pilar[min(pils, key=lambda k: pils[k].distance(m))]}")
            reg.append((tuple(a), toks + _flag(int(cod or 0))))
        if n >= 3:
            out[im] = reg
    return out


def lajes_planta(dat_planta: dict, vigas_sombra, no_pilar: dict, num_pilar: dict) -> list[LajeSombra]:
    lis = dat_planta["objetos"].get(14, [])
    if not lis:
        return []
    lismal = lis[0]
    vigas_eixo = {v.identobj: v.nos for v in vigas_sombra}
    viga_dat = {v["identobj"]: v for v in dat_planta["objetos"].get(0, [])}
    ctraux = {c["identobj"]: c["linha"] for c in dat_planta["objetos"].get(7, [])}
    out = []
    for l in dat_planta["objetos"].get(2, []):
        pend: list[str] = []
        k = l["idmalha"]
        if not 0 <= k < len(lismal["malhas"]):
            continue
        malha = lismal["malhas"][k]
        pts = contorno_eixos(malha, lismal, vigas_eixo, viga_dat, no_pilar, num_pilar, ctraux, pend)
        g = l["geolaj"]
        attrs = []
        if l["grelaj"]["idiscret"]:
            attrs.append("GRE")
        if l["detlaj"] and l["detlaj"]["idiafrg"] == 1:
            attrs.append("NDIAFRAG")
        if l["iexportavel"] == 1:
            attrs.append("NEXPORT")
        if int(g.get("itipo") or 0) == 2 and len(g.get("nerv") or []) == 2:
            # SOMBRA-LAJE-NERV-001: nervurada (itipo 2) como o FXEXTME GravarDimLajes 0x140022190 — LNX/DNX/LSX de
            # nerv[1], LNY/DNY/LSY de nerv[0] (ordem em fgrepla.geo_nervurada_do_dat); conferido com o LDF do TQS
            # (IDIBRA SS1 L22, AURORA 13oPav L1). O h do DAT é 0 nessas lajes.
            n0, n1 = g["nerv"]
            dim = (f"  L{l['ident']['numelem']:<5d} NERV CAPA {g['capa']:.2f} HN {g['hner']:.2f} ENCH {g['ench']:.3f}"
                   f" LNX {n1['bnervinf']:.2f} DNX {n1['dnerv']:.2f} LSX {n1['bnervsup']:.2f}"
                   f" LNY {n0['bnervinf']:.2f} DNY {n0['dnerv']:.2f} LSY {n0['bnervsup']:.2f}")
        else:
            dim = f"  L{l['ident']['numelem']:<5d} {g['h']:.3f}"
        if g["dfs"]:
            dim += f" DFS {g['dfs']:.3f}"
        # SOMBRA-DIMENSOES-ATRIBUTOS-001: GravarDimLajes 0x140022190 (PAX, PROTENDIDA, COBR, nesta ordem)
        if l.get("ipisoaux"):
            dim += f" PAX {l['ipisoaux']}"
        det = l.get("detlaj") or {}
        if det.get("iprotendida"):
            dim += " PROTENDIDA"
        if det.get("cobrimento"):
            dim += f" COBR {det['cobrimento']:.2f}"
        out.append(LajeSombra(l["ident"]["numelem"], l["ident"]["titulo"].replace("'", ""), attrs,
                              abs(_area(malha["polig"])), [p for p, _ in pts], [t for _, t in pts],
                              _angulo(l["posangpri"]["ang"]), dim, pend, k))
    out.sort(key=lambda x: x.numero)
    return out
