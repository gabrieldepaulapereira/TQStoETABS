"""Fase 5 (GERACAO_GRELHAS.md): cargas verticais da grelha gerada a partir do EDIFICIO.DAT/TABCAR.DAT.

Casos gravados (os que o solver usa para a massa, por nome; o vento é calculado à parte):
"Todas permanentes e acidentais dos pavimentos" (soma), "Peso Próprio", "Cargas permanentes",
"Cargas acidentais". Unidades tf, m; valores negativos = para baixo (FUZLL/FCZLL no z local das barras planas).

Regras medidas nos GRE do TQS (Modelo Programa, Garden B):
- peso próprio de laje: γ·h·A da laje repartido uniformemente pelo comprimento de todas as barras de laje dela
  (as duas famílias; q = W/ΣL — no Garden B o valor por barra varia por laje: −0,070…−0,091 em h = 17);
  de viga: γ·bw·h por barra deformável da viga;
- carga de laje (CLajes.m_cargalaj: valor ou nome da TABCAR, × altura se parede): q·A da laje, mesma repartição;
- carga de viga (CVigas.m_cargavig): uniforme nas barras da viga;
- carga linear (CCarLin): sobre o eixo de uma viga (afastamento ≤ bw/2, paralela) → uniforme nas barras da
  viga dentro do trecho (DA/DB); senão → total dividido igualmente entre os cruzamentos com barras de laje (FCZLL);
- carga por área (CCarAre): q·A dividido igualmente entre os nós de laje dentro do polígono (FCZLL na barra);
- carga concentrada (CCarCon): FCZLL no ponto mais próximo de uma barra.
Resíduos conhecidos: ver RELATORIO_FASE4/FASE5.
"""
from __future__ import annotations

import math
from collections import defaultdict
from pathlib import Path

from shapely.geometry import LineString, Point, Polygon
from shapely.strtree import STRtree

CM = 0.01
CASO_PP, CASO_PERM, CASO_ACID, CASO_TODAS = ("Peso Próprio", "Cargas permanentes", "Cargas acidentais",
                                             "Todas permanentes e acidentais dos pavimentos")


def valor_carga(carga: dict | None, campo: str, tabcar: dict, caso: int = 1) -> float:
    """Valor (tf/m², tf/m ou tf) de um CCarga do DAT para 'cperm' ou 'cacid', só dos carregamentos do caso
    ``caso`` (CCarreg.icaso; 1 = "Todas permanentes e acidentais dos pavimentos").

    CARGA-ICASO-001: cada CCarreg pertence a um caso do pavimento. O TQS grava os outros em casos próprios do GRE,
    fora de PP/permanentes/acidentais (URBAN: icaso 8 "BALANCEADO" — cargas de protensão ± no 30oPav, que viravam
    FCZLL para cima; icaso 9 "MEZANINO" — 0,6–0,8 tf/m no Mezanino_17/18oPav, que entravam como acidental)."""
    if not carga or not carga.get("carregs"):
        return 0.0
    v = 0.0
    for c in carga["carregs"]:
        if int(c.get("icaso") or 1) != caso:
            continue
        if c.get("ialfa"):
            t = tabcar.get(c.get("nomcar") or "")
            x = (t or {}).get("perm" if campo == "cperm" else "acid", 0.0) if t else 0.0
            if c.get("iparede"):
                x *= float("%.2f" % (c.get("pd") or 0.0))
        else:
            # CARGA-VALOR-EXPLICITO-001 (FXEXTME 0x140176a30): ialfa 0 → o valor sai em "%.2f", sem o P.D. nem o nome da
            # parede (o P.D. só multiplica carga por nome). DSA 4-Pav-Tipo: BLOCO14, cperm 0,15, pd 3,00 → LDF "0.15"
            x = float("%.2f" % (c.get(campo) or 0.0))
        v += float(x)
    return v


def valor_parede_sem_pd(carga: dict | None, campo: str, tabcar: dict, caso: int = 1) -> tuple[float, float]:
    """PAREDE-ALTURA-PD-001: (q fixo, q por m² de parede) — separa os CCarreg de parede (iparede) com pd = 0, cuja
    altura o TQS calcula por elemento (P.D. do piso de cima − h da viga/laje sob a parede), do restante
    (``valor_carga``, em que esses entram com pd = 0 → 0).
    Valor explícito (ialfa 0): o TQS grava o próprio valor como tf/m, sem altura (``valor_carga``; LAGOA B3
    T1-8-15Pav V20/V22: "DIP 371 372 0.05" e "0.20", cperm 0,05 / cacid 0,2)."""
    if not carga or not carga.get("carregs"):
        return 0.0, 0.0
    q2 = 0.0
    for c in carga["carregs"]:
        if int(c.get("icaso") or 1) != caso or not c.get("iparede") or c.get("pd"):
            continue
        if c.get("ialfa"):
            t = tabcar.get(c.get("nomcar") or "")
            q2 += float((t or {}).get("perm" if campo == "cperm" else "acid", 0.0) if t else 0.0)
    return valor_carga(carga, campo, tabcar, caso), q2


def _h_laje_m(laje: dict | None) -> float:
    """Altura da laje para a parede: h; nervurada (h = 0 no DAT) capa + nervura (LAGOA garagens: 12 + 25)."""
    gl = (laje or {}).get("geolaj") or {}
    return float(gl.get("h") or ((gl.get("capa") or 0.0) + (gl.get("hner") or 0.0))) * CM


class _Barras:
    """Geometria das barras da grelha (xy, z, comprimento) e índice espacial das barras de laje."""

    def __init__(self, g):
        self.g = g
        zs = getattr(g, "z_nos", None) or [0.0] * len(g.nos)
        self.zs = zs
        self.seg = []
        for b in g.barras:
            a, c = g.nos[b["ni"] - 1], g.nos[b["nj"] - 1]
            L = math.sqrt((a[0] - c[0]) ** 2 + (a[1] - c[1]) ** 2 + (zs[b["ni"] - 1] - zs[b["nj"] - 1]) ** 2)
            self.seg.append((a, c, L))
        self.idx_laje = [i for i, b in enumerate(g.barras) if b.get("laje") is not None and b["mat"] == 1]
        self.linhas_laje = [LineString([self.seg[i][0], self.seg[i][1]]) for i in self.idx_laje]
        self.arvore = STRtree(self.linhas_laje) if self.linhas_laje else None
        self._nos_laje = None

    def nos_laje(self):
        """Coordenadas (x, y) dos nós inicial e final de cada barra de laje (ordem de idx_laje), em arrays."""
        if self._nos_laje is None:
            import numpy as np
            g = self.g
            ni = [g.nos[g.barras[i]["ni"] - 1] for i in self.idx_laje]
            nj = [g.nos[g.barras[i]["nj"] - 1] for i in self.idx_laje]
            self._nos_laje = (np.array([p[0] for p in ni], float), np.array([p[1] for p in ni], float),
                              np.array([p[0] for p in nj], float), np.array([p[1] for p in nj], float))
        return self._nos_laje


def areas_lajes_fxformas(dat: dict, dados_fg: dict | None, recortes) -> dict[int, float]:
    """AREA-LAJE-FUROS-FXFORMAS-001: {laje: área (m²)} gravada no GFD (+0x16332 do GFDLAJ, DAT_140874578 do FXFORMAS),
    o A de w = q·A/ΣL do FGREPLA 0x140003fb0.

    FXFORMAS 0x14008baf0: cada furo tira |área| da laje que 0x1400b2b50 escolhe — contorno que contém o CG do furo e
    tem área ≥ 1,25 × a dele, a de MENOR área; sem nenhuma para o CG, tenta os vértices. Furos = malhas-filhas (polígono
    de eixo) e furos tipo 4. Base = contorno no modo do PARFOR L50 (dados_fg['reacoes']); 0x14009ac60 ajusta os cantos
    da base em pilar (não portado; resíduo medido ≤ 0,4 % por laje).
    GFD: PBM-EST-AP-TB-R00 Subsolo 3 L1 = 976,230 − 102,638 (15 furos) = 873,593 m²; antes a carga saía +5,8 % (as
    filhas com laje própria ou vazio maior do mesmo nível não eram tiradas). Erro total de área: TB 1,05 → 0,08 %,
    TA 6,45 → 0,13 %, MON NO BEAMS 3,04 → 0,23 %."""
    base = {}
    for l in dat["objetos"].get(2, []):
        d = ((dados_fg or {}).get(l.get("idmalha")) or {}).get("reacoes")
        if d and len(d["pts"]) > 3:
            P = Polygon(d["pts"]).buffer(0)
            if P.area > 0:
                base[l["identobj"]] = P
    out = {lid: P.area for lid, P in base.items()}
    for i, P, _nivel in recortes or ():
        eixo = ((dados_fg or {}).get(i) or {}).get("eixo") or [] if i is not None else []
        F = Polygon([q[:2] for q in eixo]).buffer(0) if len(eixo) >= 4 else \
            Polygon([(x / CM, y / CM) for x, y in P.exterior.coords]).buffer(0)
        if F.area <= 0 or F.geom_type != "Polygon":
            continue
        for pt in [F.centroid, *map(Point, F.exterior.coords[:-1])]:
            cand = [(Q.area, lid) for lid, Q in base.items() if Q.area >= 1.25 * F.area and Q.covers(pt)]
            if cand:
                out[min(cand)[1]] -= F.area
                break
    return {lid: a * CM * CM for lid, a in out.items()}


def cargas_planta(g, p, dat: dict, tabcar: dict, pilares=(), pd_acima: float = 0.0) -> dict[str, dict]:
    """{nome do caso: {'barras': [(nº barra 1-based, tipo, valores)], 'nos': [(nº nó, fz)]}}."""
    B = _Barras(g)
    casos = {CASO_PP: defaultdict(list), CASO_PERM: defaultdict(list), CASO_ACID: defaultdict(list)}
    nodais = {CASO_PP: defaultdict(float), CASO_PERM: defaultdict(float), CASO_ACID: defaultdict(float)}
    pend = getattr(g, "pendencias", [])
    lajes = {l["identobj"]: l for l in dat["objetos"].get(2, [])}
    vigas = {v["identobj"]: v for v in dat["objetos"].get(0, [])}
    areas = getattr(g, "areas_lajes", {})
    areas_fx = getattr(g, "areas_fxformas", None) or {}
    gama = p.gama

    # cargas adicionais por área (CCarAdi): somam à laje que contém o ponto
    adic = defaultdict(lambda: [0.0, 0.0])
    if dat["objetos"].get(19):
        m14 = (dat["objetos"].get(14) or [None])[0]
        polis = []
        for l in lajes.values():
            im = l.get("idmalha")
            if m14 and im is not None and 0 <= im < len(m14["malhas"]):
                polis.append((l["identobj"], Polygon([(x * CM, y * CM) for x, y in m14["malhas"][im]["polig"]]).buffer(0)))
        for o in dat["objetos"][19]:
            pt = Point(o["pt"][0] * CM, o["pt"][1] * CM)
            dono = min(((P.area, lid) for lid, P in polis if P.contains(pt)), default=None)
            if dono is None:
                pend.append(f"carga adicional {o.get('identobj')} fora de laje")
                continue
            adic[dono[1]][0] += valor_carga(o.get("carga"), "cperm", tabcar)
            adic[dono[1]][1] += valor_carga(o.get("carga"), "cacid", tabcar)

    # ---- lajes: total por laje repartido pelo comprimento das barras dela
    comp = defaultdict(float)
    por_laje = defaultdict(list)
    for i, b in enumerate(g.barras):
        if b.get("laje") is not None and b["mat"] == 1 and B.seg[i][2] > 0:
            comp[b["laje"]] += B.seg[i][2]
            por_laje[b["laje"]].append(i)
    pp_nerv, w_nerv = _pp_fgrener(g, B, por_laje)
    for i, q in pp_nerv.items():
        casos[CASO_PP][i].append(("FUZLL", [-q, 0.0]))
    for lid, ids in por_laje.items():
        laje = lajes.get(lid)
        nervurada = any(i in pp_nerv for i in ids)
        # AREA-LAJE-FUROS-FXFORMAS-001 só no FGREPLA; a área das nervuradas (FGRENER) segue a anterior
        A = areas_fx.get(lid, areas.get(lid))
        if laje is None or not A or comp[lid] <= 0:
            continue
        h = laje["geolaj"]["h"] * CM
        if nervurada:
            h = 0.0  # NERVURADA-PP-BARRA-001: PP por barra do FGRENER
        for caso, q_area in ((CASO_PP, gama * h),
                             (CASO_PERM, valor_carga(laje.get("cargalaj"), "cperm", tabcar) + adic[lid][0]),
                             (CASO_ACID, valor_carga(laje.get("cargalaj"), "cacid", tabcar) + adic[lid][1])):
            if q_area and nervurada:
                # NERVURADA-CARGA-BARRA-001 (FGRENER 0x140013c80 l.813–839): faixa CARDIS·larg·NAJCAL (½ no interior do
                # capitel), nervura CARDPM = CARDIP·s/2 — o mesmo peso por barra do PP
                soma = sum(w_nerv.get(i, 0.0) * B.seg[i][2] for i in ids)
                k = q_area * A / soma if soma > 0 else 0.0
                for i in ids:
                    if w_nerv.get(i):
                        casos[caso][i].append(("FUZLL", [-k * w_nerv[i], 0.0]))
            elif q_area:
                q = q_area * A / comp[lid]
                for i in ids:
                    casos[caso][i].append(("FUZLL", [-q, 0.0]))

    # ---- lajes não discretizadas (idiscret 0): reações nos apoios do contorno como o FXFORMAS (FOR####.CDV) e o
    # FGREFOR (carga parcial na viga do lado, força nodal no CG do pilar) — reacoes_lajes. Sem o contorno do
    # FXFORMAS (caminho sem fgrepla), fica a regra antiga: laje apoiada num pilar → q·A no CG do pilar
    # (interior do núcleo do Garden B, 33238: nó do CG do núcleo, PP −4,371 = 0,5·8,742)
    m14 = (dat["objetos"].get(14) or [None])[0]
    feitas = _reacoes_nao_discretizadas(g, B, p, lajes, adic, tabcar, pilares, casos, nodais, pend) \
        if getattr(g, "dados_fg", None) else set()
    for lid, laje in lajes.items():
        if laje["grelaj"].get("idiscret") or int(laje.get("ipisoaux") or 0) or lid in feitas:
            continue
        im = laje.get("idmalha")
        if not m14 or im is None or not 0 <= im < len(m14["malhas"]):
            continue
        P = Polygon([(x * CM, y * CM) for x, y in m14["malhas"][im]["polig"]]).buffer(0)
        if P.area <= 0:
            continue
        melhor = None
        for pil in pilares:
            comum = P.exterior.intersection(pil.poligono.buffer(2e-3)).length
            if melhor is None or comum > melhor[0]:
                melhor = (comum, pil)
        if melhor is None or melhor[0] < 0.5 * P.exterior.length:
            pend.append(f"carga da laje não discretizada {lid} sem pilar de apoio")
            continue
        no = _no_em(g, melhor[1].centro)
        if no is None:
            pend.append(f"carga da laje não discretizada {lid}: CG do pilar sem nó")
            continue
        h = laje["geolaj"]["h"] * CM
        for caso, qa in ((CASO_PP, gama * h),
                         (CASO_PERM, valor_carga(laje.get("cargalaj"), "cperm", tabcar) + adic[lid][0]),
                         (CASO_ACID, valor_carga(laje.get("cargalaj"), "cacid", tabcar) + adic[lid][1])):
            if qa:
                nodais[caso][no] -= qa * P.area

    # ---- lances de escada: carga vertical por área horizontal (PP = γ·(h/cos θ + espelho/2); permanentes e
    # acidentais = as do patamar), repartida pelo comprimento das barras do lance e decomposta nos eixos locais
    # (TQS: FUXLL+FUZLL nas longitudinais, FUYLL+FUZLL nas transversais; Garden B Garagem 1)
    info = getattr(g, "lances_info", [])
    if info:
        pat = next((l for l in lajes.values() if l.get("ipatamar")), None)
        q_pat = (valor_carga(pat.get("cargalaj"), "cperm", tabcar), valor_carga(pat.get("cargalaj"), "cacid", tabcar)) \
            if pat else (0.0, 0.0)
        comp_l = defaultdict(float)
        for i, b in enumerate(g.barras):
            if b.get("lance") is not None:
                comp_l[b["lance"]] += B.seg[i][2]
        for i, b in enumerate(g.barras):
            k = b.get("lance")
            if k is None or not comp_l[k]:
                continue
            li = info[k]
            pp = gama * (li["h"] / li["cos"] + li["espelho"] / 2)
            for caso, qa in ((CASO_PP, pp), (CASO_PERM, q_pat[0]), (CASO_ACID, q_pat[1])):
                if qa:
                    ql = qa * li["area_h"] / comp_l[k]
                    for tipo, v in _componentes_locais(g, B, i, ql):
                        casos[caso][i].append((tipo, [v, 0.0]))

    # ---- vigas: peso próprio e carga própria (uniformes)
    for i, b in enumerate(g.barras):
        if b.get("viga") is None or b["mat"] != 1:
            continue
        v = vigas.get(b["viga"])
        if v is None:
            continue
        sec = g.secoes[b["sec"] - 1][1]  # ("V", iy, iz, bw, h, bf, hf, dt)
        bw, h = sec[3], sec[4]
        # VIGA-NPP-001: CVinVig.npp = 1 ("não considerar peso próprio") → sem PP na grelha. URBAN Topo_Reservatorio
        # (paredes do reservatório 19×379/19×259) e Subsolo1: barras com PP 0 no GRE do TQS, todas de vigas npp = 1
        if not int((v.get("vincvig") or {}).get("npp") or 0):
            casos[CASO_PP][i].append(("FUZLL", [-gama * bw * h, 0.0]))
        for caso, campo in ((CASO_PERM, "cperm"), (CASO_ACID, "cacid")):
            q = valor_carga(v.get("cargavig"), campo, tabcar)
            if q:
                casos[caso][i].append(("FUZLL", [-q, 0.0]))

    # ---- cargas lineares
    barras_viga = defaultdict(list)
    for i, b in enumerate(g.barras):
        if b.get("viga") is not None and b["mat"] == 1:
            barras_viga[b["viga"]].append(i)
    from shapely.ops import unary_union
    regiao_laje = unary_union([Polygon([(x * CM, y * CM) for x, y in m14["malhas"][l["idmalha"]]["polig"]]).buffer(0)
                               for l in lajes.values() if m14 and l["grelaj"].get("idiscret")
                               and l.get("idmalha") is not None and 0 <= l["idmalha"] < len(m14["malhas"])])
    for o in dat["objetos"].get(16, []):
        p1, p2 = (o["pt1"][0] * CM, o["pt1"][1] * CM), (o["pt2"][0] * CM, o["pt2"][1] * CM)
        ln = LineString([p1, p2])
        if ln.length <= 0:
            continue
        # trecho sobre pilar → força nodal no CG do pilar (Garden B, Técnico: 9,83 tf = soma q·L sobre pilares)
        sobre = []
        for pil in pilares:
            Ls = ln.intersection(pil.poligono).length
            if Ls > 1e-4:
                sobre.append((pil, Ls))
        resto = ln.difference(unary_union([pil.poligono for pil, _ in sobre])) if sobre else ln
        pecas = [x for x in getattr(resto, "geoms", [resto]) if x.geom_type == "LineString" and x.length > 1e-4]
        for caso, campo in ((CASO_PERM, "cperm"), (CASO_ACID, "cacid")):
            # PAREDE-ALTURA-PD-001: parede com pd = 0 → altura = P.D. do piso de cima − h do elemento que a recebe
            # (LDF do TQS, "'CE19_250' * 2.32": viga V1 92 cm sob P.D. 3,24; laje 20 cm → 3,04). Conferido em
            # LAGOA B3: 4699/4699 pedaços DIP casados (3478 laje, 1221 viga); antes a carga saía 0 (−140 t/piso).
            q, q2 = valor_parede_sem_pd(o.get("carga"), campo, tabcar) if pd_acima else \
                (valor_carga(o.get("carga"), campo, tabcar), 0.0)
            if not q and not q2:
                continue
            for pil, Ls in sobre:
                no = _no_em(g, pil.centro)
                if no is None:
                    pend.append(f"carga linear sobre pilar {pil.titulo} sem nó no CG")
                    continue
                nodais[caso][no] -= (q + q2 * pd_acima) * Ls
            for pc in pecas:
                if not _linear_em_viga(g, B, barras_viga, pc, q, casos[caso], q_parede=q2, pd_acima=pd_acima):
                    ql = q
                    if q2:
                        ql += q2 * max(pd_acima - _h_laje_m(_laje_em(lajes, m14, B, g, pc)), 0.0)
                    if ql:
                        _linear_em_laje(B, pc, ql, casos[caso], pend, regiao_laje)

    # ---- cargas por área (objeto 17): CARGA-AREA-DONO-FXEXTME-001 (FXEXTME 0x1400bd530 / 0x14002b240 / 0x1400290b0)
    # — dono único pelo centroide (viga ou laje), polígono inteiro; sem dono = erro 0x43 do TQS.
    rede = getattr(g, "rede_ldf_cargas", None)
    are_nd = []  # (laje dona, polígono em cm, [(caso, q)]) na ordem do DAT — REACOES-CARGA-AREA-LAJE-ND-001
    for o in dat["objetos"].get(17, []):
        pol = o.get("polig")
        if not isinstance(pol, list) or len(pol) < 3:
            continue
        qs = [(caso, valor_carga(o.get("carga"), campo, tabcar)) for caso, campo in ((CASO_PERM, "cperm"), (CASO_ACID, "cacid"))]
        if not any(q for _, q in qs):
            continue
        if rede is None:
            pend.append("carga por área sem a rede LDF da planta (CARGA-AREA-DONO-FXEXTME-001)")
            continue
        from .cargas_area_fxextme import dono_carga_area, trecho_na_viga
        dono = dono_carga_area(rede, dat, pol, int(o.get("ipisoaux") or 0))
        if dono is None:
            pend.append("carga por área sem laje nem viga dona (erro 0x43 do TQS)")
            continue
        P = Polygon([(x * CM, y * CM) for x, y in pol]).buffer(0)
        if dono[0] == "laje":
            laje = lajes.get(dono[1])
            if not (laje and laje["grelaj"].get("idiscret")):
                if laje is not None:
                    are_nd.append((dono[1], [(float(x), float(y)) for x, y in pol], qs))
                continue
            for caso, q in qs:
                if q:
                    _area_em_laje(g, B, P, q * P.area, casos[caso], pend)
            continue
        cad, L = trecho_na_viga(rede, dono[1], pol)
        if not cad:
            pend.append(f"carga por área na viga {dono[1]}: trecho projetado nulo")
            continue
        for caso, q in qs:
            if not q:
                continue
            ql = q * P.area / (L * CM)  # V<n> DIP i j q·|A|/L (0x1400290b0)
            for a, b in zip(cad, cad[1:]):
                if math.hypot(b[0] - a[0], b[1] - a[1]) > 1e-6:
                    _linear_na_viga(g, B, barras_viga.get(dono[1], []),
                                    LineString([(a[0] * CM, a[1] * CM), (b[0] * CM, b[1] * CM)]), ql, casos[caso])
    if are_nd:
        if getattr(g, "dados_fg", None):
            _cargas_area_nao_discretizadas(g, B, lajes, pilares, casos, nodais, pend, are_nd, barras_viga)
        else:
            pend.append("carga por área em laje não discretizada sem o contorno do FXFORMAS (dados_fg)")

    # ---- cargas concentradas
    for o in dat["objetos"].get(15, []):
        pt = o.get("pt")
        if not pt:
            continue
        q_pt = Point(pt[0] * CM, pt[1] * CM)
        for caso, campo in ((CASO_PERM, "cperm"), (CASO_ACID, "cacid")):
            fz = valor_carga(o.get("fz"), campo, tabcar)
            if fz:
                _concentrada(B, q_pt, fz, casos[caso], pend)

    out = {}
    for nome, d in casos.items():
        out[nome] = {"barras": [(i + 1, t, v) for i in sorted(d) for t, v in d[i]],
                     "nos": sorted(nodais[nome].items())}
    todas = defaultdict(list)
    todas_nos = defaultdict(float)
    for nome in (CASO_PP, CASO_PERM, CASO_ACID):
        for nb, t, v in out[nome]["barras"]:
            todas[(nb, t, tuple(v[1:]))].append(v[0])
        for no, fz in out[nome]["nos"]:
            todas_nos[no] += fz
    out[CASO_TODAS] = {"barras": [(nb, t, [sum(vs), *rest]) for (nb, t, rest), vs in sorted(todas.items())],
                       "nos": sorted(todas_nos.items())}
    return out


def _componentes_locais(g, B, i, q):
    """Carga vertical −q (por m de barra) nos eixos locais da barra: x ao longo, y = eixo de orientação (o mesmo
    do texto do GRE), z = x × y. Retorna [(tipo, valor)] só com componentes não desprezíveis."""
    b = g.barras[i]
    a, c = g.nos[b["ni"] - 1], g.nos[b["nj"] - 1]
    za, zc = B.zs[b["ni"] - 1], B.zs[b["nj"] - 1]
    x = (c[0] - a[0], c[1] - a[1], zc - za)
    n = math.sqrt(sum(t * t for t in x))
    x = tuple(t / n for t in x)
    if b.get("eixo"):
        y = b["eixo"]
    elif math.hypot(x[0], x[1]) < 1e-9:
        y = (-1.0, 0.0, 0.0)
    else:
        hn = math.hypot(x[0], x[1])
        y = (-x[1] / hn, x[0] / hn, 0.0)
    # y ortogonalizado em relação a x
    d = sum(p * r for p, r in zip(x, y))
    y = tuple(p - d * r for p, r in zip(y, x))
    ny = math.sqrt(sum(t * t for t in y))
    y = tuple(t / ny for t in y)
    z = (x[1] * y[2] - x[2] * y[1], x[2] * y[0] - x[0] * y[2], x[0] * y[1] - x[1] * y[0])
    out = []
    for tipo, e in (("FUXLL", x), ("FUYLL", y), ("FUZLL", z)):
        v = -q * e[2]
        if abs(v) > 1e-6:
            out.append((tipo, v))
    return out


def _reacoes_nao_discretizadas(g, B, p, lajes, adic, tabcar, pilares, casos, nodais, pend) -> set:
    """REACOES-LAJE-NAO-DISCRETIZADA-001: lajes idiscret 0 do pavimento → reações do FXFORMAS por lado
    (reacoes_lajes.reacoes_laje; contorno de g.dados_fg[malha]['reacoes']); carga total do caso = área do polígono
    (modo do PARFOR L50) × carga por área (PP γ·h; permanente/acidental da laje + adicionais). Viga: q (tf/m) =
    fração·W/comprimento do lado, como FUZLL parcial nas barras da viga sob o lado (FGREFOR 0x14000d590); pilar:
    fração·W no nó do CG (0x140016c80). Conferido com o FOR####.CDV do TQS: MARQUISE V09 Atico (lajes 71610/75506,
    reservatório) −0,2 % em todos os lados; Tipo laje 80372 exata no processo geral.
    Pilar com CG dentro da laje força o processo geral (0x140138710); como apoio interno só entra o que não é apoio
    de lado da própria laje (MARQUISE V09 Tipo, laje 80372: núcleo P15 com CG no poço → processo geral sem pontos
    no pilar, = CDV)."""
    from shapely.geometry import Point as _P
    from .reacoes_lajes import ler_parfor, reacoes_laje, _area
    raiz = getattr(g, "raiz_edificio", None)
    crit = ler_parfor(raiz) if raiz is not None else None
    if crit is None:
        return set()
    feitas = set()
    barras_viga = defaultdict(list)
    for i, b in enumerate(g.barras):
        if b.get("viga") is not None and b["mat"] == 1:
            barras_viga[b["viga"]].append(i)
    pil_id = {pil.identobj: pil for pil in pilares}
    for lid, laje in lajes.items():
        if laje["grelaj"].get("idiscret") or int(laje.get("ipisoaux") or 0):
            continue
        d = (g.dados_fg.get(laje.get("idmalha")) or {}).get("reacoes")
        if not d:
            continue
        pts, lados = d["pts"], d["lados"]
        Pol = Polygon(pts).buffer(0)
        apoios_lado = {l.apoio[1] for l in lados if l.apoio and l.apoio[0] == "pilar"}
        dentro = [pil for pil in pilares
                  if Pol.buffer(0.001).contains(_P(pil.centro[0] / CM, pil.centro[1] / CM))]
        internos = [(pil.identobj, (pil.centro[0] / CM, pil.centro[1] / CM)) for pil in dentro
                    if pil.identobj not in apoios_lado]
        try:
            r = reacoes_laje(pts, lados, crit, internos, d.get("apoios_crus"), forcar_geral=bool(dentro))
        except ValueError as exc:
            pend.append(f"reações da laje não discretizada {lid}: {exc}")
            continue
        A = abs(_area(pts)) * CM * CM
        h = laje["geolaj"]["h"] * CM
        for caso, qa in ((CASO_PP, p.gama * h),
                         (CASO_PERM, valor_carga(laje.get("cargalaj"), "cperm", tabcar) + adic[lid][0]),
                         (CASO_ACID, valor_carga(laje.get("cargalaj"), "cacid", tabcar) + adic[lid][1])):
            if not qa:
                continue
            W = qa * A
            _aplicar_reacoes(g, B, d, lados, pts, r, W, caso, lid, pilares, pil_id, barras_viga, casos, nodais,
                             pend)
        feitas.add(lid)
    return feitas


def _aplicar_reacoes(g, B, d, lados, pts, r, W, caso, lid, pilares, pil_id, barras_viga, casos, nodais, pend):
    """Aplica as frações ``r`` (Reacoes) da carga ``W`` (tf) do caso: viga → FUZLL parcial no trecho (FGREFOR
    0x14000d590; 0x1401089f0/0x140109990 → 0x1400a2b80/0x1400a4180), pilar → força nodal no CG (0x140016c80)."""
    for k, lk in enumerate(lados):
        f = r.fracoes[k]
        if not f or lk.apoio is None:
            continue
        a, b = pts[k], pts[k + 1]
        if lk.apoio[0] == "pilar":
            pil = pil_id.get(lk.apoio[1])
            no = _no_em(g, pil.centro) if pil is not None else None
            if no is None:
                pend.append(f"reação da laje {lid} no pilar {lk.apoio[1]} sem nó no CG")
                continue
            nodais[caso][no] -= f * W
            continue
        # q por metro do lado no polígono de cálculo (faces); aplicado de nó a nó do contorno do LDF (eixos),
        # e a parte desse trecho dentro de um pilar vai TAMBÉM ao CG do pilar (FXFORMAS 0x1401089f0/
        # 0x14010abb0: registro extra −pilar com q·comprimento dentro do pilar; o FGREFOR não a tira da viga.
        # MARQUISE V09 Atico: viga x = 2,825 com −11,04 tf/m de 4,015 a 12,085 inclusive sobre o pilar de
        # 1 m em y = 7,38, cujo CG leva −11,04; nó (2,775; 1,638) −4,438)
        Lm = math.dist(a, b) * CM
        if Lm <= 0:
            continue
        q = f * W / Lm
        # 0x1401089f0 → 0x1400a2b80/0x1400a4180: q soma-se à carga distribuída do TRECHO da viga (nó a nó
        # do trecho que contém o lado), não só à projeção do lado (Atico, viga 75272: trecho de 4,765 a
        # 6,975 com o lado da laje de 5,62 a 6,975); sem trecho achado, os nós do contorno
        tr = (d.get("trechos") or [None] * len(lados))[k]
        ea, eb = tr if tr else (d["eixo"][k], d["eixo"][k + 1])
        ln = LineString([(ea[0] * CM, ea[1] * CM), (eb[0] * CM, eb[1] * CM)])
        for pil in pilares:
            Ls = ln.intersection(pil.poligono).length
            if Ls > 1e-4:
                no = _no_em(g, pil.centro)
                if no is not None:
                    nodais[caso][no] -= q * Ls
        # ponta do trecho em nó de pilar: as barras da viga seguem dentro do pilar até o apoio e são do
        # mesmo trecho (Atico, V106 'EIXO 10P15 8RV102': trecho do LDF de 5,62 a 6,975, GRE do TQS com a
        # carga desde 4,765)
        ln = _prolongar_em_pilares(ln, pilares)
        if not _linear_na_viga(g, B, barras_viga.get(lk.apoio[1], []), ln, q, casos[caso]):
            pend.append(f"reação da laje {lid} sem barras da viga {lk.apoio[1]} sob o lado {k + 1}")
    for pid, fp in r.pilares_internos.items():
        pil = pil_id.get(pid)
        no = _no_em(g, pil.centro) if pil is not None else None
        if no is not None:
            nodais[caso][no] -= fp * W


def _cargas_area_nao_discretizadas(g, B, lajes, pilares, casos, nodais, pend, are_nd, barras_viga):
    """REACOES-CARGA-AREA-LAJE-ND-001 — carga por área (objeto 17) cuja dona é laje NÃO discretizada, como o FXFORMAS:
    0x140110de0 l.331–410: pontos de reacoes_lajes.pontos_carga_area (hachura 0x1401b2420 + 0x140118420, passo PARFOR
    L137); ponto aceito se está no contorno de nós da laje dona (0x1401039f0 + 0x1401b1a90) ou, senão, na laje de
    menor área que o contém (0x1400b2b50: o registro passa a ser dessa laje); N = pontos aceitos; cada um vira carga
    concentrada de valor q·|A|/N (0x1400171b0, |A| = 0x1401b12b0 em m²); N = 0 → nada ("Nenhuma carga lancada").
    0x140118870: por laje, registros consecutivos de mesmo valor formam um grupo; frações do grupo em
    reacoes_lajes.reacoes_pontos; reação = fração × soma do grupo (0x140109990), aplicada como as das lajes.
    Não lido: o filtro de laje do 0x1400b2b50 (bit 7 de DAT_14087d21f, 0x14009d2a0) — entram todas as lajes da planta;
    ponto que cai em laje discretizada fica como pendência (o caminho dele no FGREFOR não foi lido)."""
    from shapely.geometry import Point as _P
    from .reacoes_lajes import ler_parfor, pontos_carga_area, ponto_no_contorno, reacoes_pontos, _area
    raiz = getattr(g, "raiz_edificio", None)
    crit = ler_parfor(raiz) if raiz is not None else None
    if crit is None:
        pend.append("carga por área em laje não discretizada sem PARFOR")
        return
    contornos = {}
    for lid, laje in lajes.items():
        d = (g.dados_fg.get(laje.get("idmalha")) or {}).get("reacoes")
        if d and len(d.get("eixo") or []) >= 4:
            contornos[lid] = (d["eixo"], abs(_area(d["eixo"])))
    registros = defaultdict(list)  # laje → [(caso, valor, ponto)] na ordem de gravação
    for dono, pol, qs in are_nd:
        A_m2 = abs(_area(pol if pol[0] == pol[-1] else pol + pol[:1])) / 10000.0
        aceitos = []
        for pt in pontos_carga_area(pol, crit.passo_area):
            alvo = dono if dono in contornos and ponto_no_contorno(pt, contornos[dono][0]) else None
            if alvo is None:
                cands = [(a, lid) for lid, (c, a) in contornos.items() if ponto_no_contorno(pt, c)]
                alvo = min(cands)[1] if cands else None
            if alvo is not None:
                aceitos.append((alvo, pt))
        if not aceitos:
            pend.append(f"carga por área na laje não discretizada {dono}: nenhum ponto na laje (Nenhuma carga lancada)")
            continue
        for caso, q in qs:
            if not q:
                continue
            v = q * A_m2 / len(aceitos)
            for alvo, pt in aceitos:
                if lajes[alvo]["grelaj"].get("idiscret"):
                    pend.append(f"carga por área da laje {dono}: ponto na laje discretizada {alvo} (não portado)")
                    continue
                registros[alvo].append((caso, v, pt))
    pil_id = {pil.identobj: pil for pil in pilares}
    for lid, regs in registros.items():
        laje = lajes[lid]
        d = (g.dados_fg.get(laje.get("idmalha")) or {}).get("reacoes")
        if not d:
            pend.append(f"carga por área na laje não discretizada {lid}: sem contorno do FXFORMAS")
            continue
        pts, lados = d["pts"], d["lados"]
        Pol = Polygon(pts).buffer(0)
        apoios_lado = {l.apoio[1] for l in lados if l.apoio and l.apoio[0] == "pilar"}
        internos = [(pil.identobj, (pil.centro[0] / CM, pil.centro[1] / CM)) for pil in pilares
                    if Pol.buffer(0.001).contains(_P(pil.centro[0] / CM, pil.centro[1] / CM))
                    and pil.identobj not in apoios_lado]
        for caso in sorted({c for c, _v, _p in regs}):
            seq = [(v, pt) for c, v, pt in regs if c == caso]
            i = 0
            while i < len(seq):
                j = i
                while j < len(seq) and seq[j][0] == seq[i][0]:
                    j += 1
                grupo = [pt for _v, pt in seq[i:j]]
                try:
                    r = reacoes_pontos(pts, lados, crit, grupo, internos)
                except ValueError as exc:
                    pend.append(f"carga por área na laje não discretizada {lid}: {exc}")
                    i = j
                    continue
                W = seq[i][0] * (j - i)
                _aplicar_reacoes(g, B, d, lados, pts, r, W, caso, lid, pilares, pil_id, barras_viga, casos, nodais,
                                 pend)
                i = j


def _prolongar_em_pilares(ln, pilares):
    """Cada ponta do segmento que está num pilar é levada, ao longo do eixo, até o meio da corda do pilar (ponto de
    apoio da viga; Atico: de 5,62 a 4,765 = meio de 5,62…3,91)."""
    (ax, ay), (bx, by) = ln.coords[0], ln.coords[-1]
    L = math.hypot(bx - ax, by - ay)
    if L <= 0:
        return ln
    ux, uy = (bx - ax) / L, (by - ay) / L
    pts = [(ax, ay), (bx, by)]
    for i, (px, py), s in ((0, (ax, ay), -1.0), (1, (bx, by), 1.0)):
        for pil in pilares:
            if not pil.poligono.buffer(1e-3).contains(Point(px, py)):
                continue
            raio = LineString([(px, py), (px + s * ux * 100.0, py + s * uy * 100.0)])
            dentro = raio.intersection(pil.poligono.buffer(1e-3))
            pecas = [x for x in getattr(dentro, "geoms", [dentro]) if x.geom_type == "LineString"]
            perto = [x for x in pecas if Point(px, py).distance(x) < 2e-3]
            if perto:
                c0, c1 = perto[0].coords[0], perto[0].coords[-1]
                far = max((c0, c1), key=lambda c: math.hypot(c[0] - px, c[1] - py))
                # entrada da corda: a outra face do pilar na reta, atrás da ponta (a ponta pode estar dentro dele)
                tras = LineString([(px - s * ux * 100.0, py - s * uy * 100.0), (px, py)])
                ent = tras.intersection(pil.poligono.buffer(1e-3))
                ent_p = [x for x in getattr(ent, "geoms", [ent]) if x.geom_type == "LineString"
                         and Point(px, py).distance(x) < 2e-3]
                ini = (px, py)
                if ent_p:
                    e0, e1 = ent_p[0].coords[0], ent_p[0].coords[-1]
                    ini = max((e0, e1), key=lambda c: math.hypot(c[0] - px, c[1] - py))
                meio = ((ini[0] + far[0]) / 2, (ini[1] + far[1]) / 2)
                # só prolonga (o meio da corda além da ponta, no sentido de saída)
                if (meio[0] - px) * s * ux + (meio[1] - py) * s * uy > 0:
                    pts[i] = meio
            break
    return LineString(pts)


def _linear_na_viga(g, B, ids, ln, q, destino) -> bool:
    """Carga linear q (tf/m) do segmento ``ln`` nas barras da viga ``ids`` paralelas a ele (0,02 rad) e a até uma
    largura da viga: FUZLL com DA/DB da projeção do segmento em cada barra (o resto do segmento, fora das barras,
    se perde como no TQS, que só tira/põe carga nos trechos da viga)."""
    if not ids:
        return False
    d = ln.coords[1][0] - ln.coords[0][0], ln.coords[1][1] - ln.coords[0][1]
    Ld = math.hypot(*d)
    u = (d[0] / Ld, d[1] / Ld)
    cob = []
    for i in ids:
        a, c, L = B.seg[i]
        e = (c[0] - a[0], c[1] - a[1])
        Le = math.hypot(*e)
        if Le <= 0 or abs((e[0] * u[1] - e[1] * u[0]) / Le) > 0.02:
            continue
        sec = g.secoes[g.barras[i]["sec"] - 1][1]
        if LineString([a, c]).distance(ln) > sec[3] + 1e-3:
            continue
        t0 = ((ln.coords[0][0] - a[0]) * e[0] + (ln.coords[0][1] - a[1]) * e[1]) / Le
        t1 = ((ln.coords[1][0] - a[0]) * e[0] + (ln.coords[1][1] - a[1]) * e[1]) / Le
        lo, hi = max(0.0, min(t0, t1)), min(Le, max(t0, t1))
        if Le - round(lo, 3) - round(Le - hi, 3) > 5e-4 and hi - lo > 1e-4:
            cob.append((i, lo, Le - hi))
    if not cob:
        return False
    for i, da, db in cob:
        if da < 1e-4 and db < 1e-4:
            destino[i].append(("FUZLL", [-q, 0.0]))
        else:
            destino[i].append(("FUZLL", [-q, 0.0, round(da, 4), round(db, 4), 0.0, 0.0]))
    return True


def _no_em(g, q, z=0.0, tol=2e-3):
    zs = getattr(g, "z_nos", None) or [0.0] * len(g.nos)
    for k, (x, y) in enumerate(g.nos):
        if abs(x - q[0]) <= tol and abs(y - q[1]) <= tol and abs(zs[k] - z) <= tol:
            return k + 1
    return None


def _pp_fgrener(g, B, por_laje) -> dict:
    """NERVURADA-PP-BARRA-001: {índice da barra: q (tf/m)} das barras de laje nervurada, casadas pelo ponto médio com
    os segmentos gravados pelo FGRENER (g.pp_fgrener: a, b, q, laje) — as barras podem ter sido quebradas depois
    (FGREEXT/FGREMIX), o PP por metro é o do segmento que as contém."""
    segs = getattr(g, "pp_fgrener", None) or []
    if not segs:
        return {}, {}
    por = defaultdict(list)
    for a, b, q, lid, _r, w in segs:
        por[lid].append((LineString([a, b]), q, w))
    out, peso = {}, {}
    for lid, ids in por_laje.items():
        cand = por.get(lid)
        if not cand:
            continue
        arv = STRtree([c_[0] for c_ in cand])
        for i in ids:
            a, c, L = B.seg[i]
            pm = Point((a[0] + c[0]) / 2, (a[1] + c[1]) / 2)
            j = arv.nearest(pm)
            s, q, w = cand[j]
            if s.distance(pm) < 1e-3:
                out[i] = q
                peso[i] = w
    return out, peso


def _laje_em(lajes: dict, m14, B, g, ln):
    """Laje sob o pedaço de parede: a que contém o ponto médio (polígono tipo 14); senão a da barra de laje mais
    próxima."""
    pm = ln.interpolate(0.5, normalized=True)
    if m14:
        for l in lajes.values():
            im = l.get("idmalha")
            if im is not None and 0 <= im < len(m14["malhas"]) and int(l.get("ipisoaux") or 0) == 0:
                P = Polygon([(x * CM, y * CM) for x, y in m14["malhas"][im]["polig"]])
                if P.is_valid and P.contains(pm):
                    return l
    if B.arvore is not None:
        j = B.arvore.nearest(pm)
        return lajes.get(g.barras[B.idx_laje[j]].get("laje"))
    return None


def _linear_em_viga(g, B, barras_viga, ln, q, destino, minimo=0.5, q_parede=0.0, pd_acima=0.0) -> bool:
    """Carga linear sobre o eixo de uma viga (paralela, afastamento ≤ bw/2): FUZLL nas barras sob o trecho.
    ``q_parede`` (tf/m² de parede com pd = 0): soma q_parede·(pd_acima − h da seção da barra), PAREDE-ALTURA-PD-001."""
    d = ln.coords[1][0] - ln.coords[0][0], ln.coords[1][1] - ln.coords[0][1]
    Ld = math.hypot(*d)
    u = (d[0] / Ld, d[1] / Ld)
    melhor = None
    for vid, ids in barras_viga.items():
        cob = []
        for i in ids:
            a, c, L = B.seg[i]
            e = (c[0] - a[0], c[1] - a[1])
            Le = math.hypot(*e)
            if Le <= 0 or abs((e[0] * u[1] - e[1] * u[0]) / Le) > 0.02:
                continue
            sec = g.secoes[g.barras[i]["sec"] - 1][1]
            if LineString([a, c]).distance(ln) > sec[3] / 2 + 1e-3:
                continue
            # projeção da linha de carga na barra
            t0 = ((ln.coords[0][0] - a[0]) * e[0] + (ln.coords[0][1] - a[1]) * e[1]) / Le
            t1 = ((ln.coords[1][0] - a[0]) * e[0] + (ln.coords[1][1] - a[1]) * e[1]) / Le
            lo, hi = max(0.0, min(t0, t1)), min(Le, max(t0, t1))
            # CARGA-LINEAR-PEDACO-NULO-001: DA/DB vão ao GRE com 3 casas (mm); pedaço que some nessa resolução
            # gravaria DA+DB = L (URBAN Mezanino, barra 17727: linha até y 3,6752 sobre barra que nasce em 3,675 →
            # DB .145 = L; o solver recusa e o TQS não carrega a barra)
            if Le - round(lo, 3) - round(Le - hi, 3) > 5e-4 and hi - lo > 1e-4:
                cob.append((i, lo, Le - hi, Le))
        tot = sum(Le - da - db for _, da, db, Le in cob)
        if cob and tot > minimo * Ld and (melhor is None or tot > melhor[0]):
            melhor = (tot, cob)
    if melhor is None:
        return False
    for i, da, db, Le in melhor[1]:
        qi = q
        if q_parede:
            qi += q_parede * max(pd_acima - g.secoes[g.barras[i]["sec"] - 1][1][4], 0.0)
        if not qi:
            continue
        if da < 1e-4 and db < 1e-4:
            destino[i].append(("FUZLL", [-qi, 0.0]))
        else:
            destino[i].append(("FUZLL", [-qi, 0.0, round(da, 4), round(db, 4), 0.0, 0.0]))
    return True


def _linear_em_laje(B, ln, q, destino, pend, regiao=None, passo=0.5):
    """Carga linear sobre laje como o TQS: n = ⌈L/0,5⌉ intervalos, n+1 pontos de q·L/(n+1), cada um na barra de
    laje mais próxima (valores por ponto do Modelo Programa: −0,127/−0,116/−0,115/−0,118 nas linhas de
    3,81/1,93/3,06/2,35 m; linha de 33 tf/m do Garden B Técnico: 7 pontos de −14,087). O total q·L é conservado
    (Técnico: concentradas 398,249 × 398,254 do TQS). ``regiao`` não é usada (mantida na assinatura)."""
    if B.arvore is None:
        pend.append("carga linear sem barras de laje")
        return
    n = max(1, math.ceil(ln.length / passo - 1e-9))
    f = q * ln.length / (n + 1)
    for k in range(n + 1):
        pt = ln.interpolate(ln.length * k / n)
        j = B.arvore.nearest(pt)
        s = B.linhas_laje[j]
        destino[B.idx_laje[j]].append(("FCZLL", [-f, 0.0, round(s.project(pt), 4), 0.0, 0.0, 0.0]))


def _area_em_laje(g, B, P, total, destino, pend):
    """Total dividido igualmente entre os nós de barras de laje dentro do polígono (FCZLL na barra, no nó).
    DESEMPENHO-AREA-LAJE-001: o teste ponto-no-polígono é vetorizado (shapely.contains_xy = P.contains(Point),
    interior estrito) sobre os nós de todas as barras de laje; a ordem de escolha (barra k crescente, nó inicial
    antes do final, 1ª ocorrência do nó) é a mesma do laço anterior → GRE igual bit a bit (LAZER MARQUISE V09:
    31,6 s → < 1 s)."""
    import numpy as np
    import shapely
    xi, yi, xj, yj = B.nos_laje()
    alvo = {}
    if len(xi):
        shapely.prepare(P)
        di = shapely.contains_xy(P, xi, yi)
        dj = shapely.contains_xy(P, xj, yj)
        for k in np.flatnonzero(di | dj).tolist():
            i = B.idx_laje[k]
            b = g.barras[i]
            if di[k] and b["ni"] not in alvo:
                alvo[b["ni"]] = (i, 0.0)
            if dj[k] and b["nj"] not in alvo:
                alvo[b["nj"]] = (i, B.seg[i][2])
    if not alvo:
        # polígono pequeno sem nó de laje dentro: concentrada na barra mais próxima do centroide (total conservado)
        _concentrada(B, P.centroid, total, destino, pend)
        return
    f = total / len(alvo)
    for i, x in alvo.values():
        destino[i].append(("FCZLL", [-f, 0.0, round(x, 4), 0.0, 0.0, 0.0]))


def _concentrada(B, pt, fz, destino, pend):
    if B.arvore is None:
        pend.append("carga concentrada sem barras de laje")
        return
    k = B.arvore.nearest(pt)
    s = B.linhas_laje[k]
    destino[B.idx_laje[k]].append(("FCZLL", [-fz, 0.0, round(s.project(pt), 4), 0.0, 0.0, 0.0]))


def texto_casos(casos: dict, nomes=(CASO_TODAS, CASO_PP, CASO_PERM, CASO_ACID)) -> list[str]:
    """Linhas GERAIS/CASO/CARREG no leiaute do FOR####M.GRE."""
    out = [f"GERAIS     {len(nomes):7d}    0     TF        M                   *"]
    for k, nome in enumerate(nomes, 1):
        out.append(f"CASO       {k:7d}               .0000")
        out.append(f"    1   {nome}")
        ns = casos.get(nome, {}).get("nos", [])
        if ns:
            out.append(f"FORCAS     {len(ns):7d}")
            for no, fz in ns:
                out.append(f"{no:5d}" + _num(0.0, 15) + _num(0.0, 10) + _num(fz, 10))
        bs = casos.get(nome, {}).get("barras", [])
        if bs:
            # CARREG declara o número de barras carregadas, não de registros (leitor do solver e GRE do TQS)
            out.append(f"CARREG     {len({nb for nb, _, _ in bs}):7d}")
            for nb, t, v in bs:
                # leiaute e arredondamento do TQS: 3 casas, 1º campo em 15 colunas, demais em 10
                out.append(f"{nb:5d}     {t}" + _num(v[0], 15) + "".join(_num(x, 10) for x in v[1:4])
                           + ("    0    0" if len(v) > 4 else ""))
    return out


def _num(x: float, w: int) -> str:
    s = f"{x:.3f}"
    if s in ("-0.000", "0.000"):
        s = ".000"
    elif s.startswith("-0."):
        s = "-" + s[2:]
    elif s.startswith("0."):
        s = s[1:]
    return s.rjust(w)
