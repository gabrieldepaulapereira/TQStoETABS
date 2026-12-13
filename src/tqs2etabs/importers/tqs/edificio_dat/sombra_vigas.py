"""Vigas do <planta>.LDF da pasta-sombra ("Geometria de vigas" EIXO e "Dimensões de vigas"), do EDIFICIO.DAT.

Gravador do TQS: EAGME.DLL FUN_1801680e0 (GravarGeoVigas: "V%-5d", título, " EIXO", nós " %5d" + marcador),
FUN_180167570 (marcador do nó: P<n> pilar, AV<n> apoiada na viga n, RV<n> recebe a viga n, RP<n> recebe
pilar que nasce, N nó intermediário, B extremidade livre) e FUN_1801666c0 (GravarDimVigas: "S%d b/h" por
trecho, EXC, DFS, …, VOL). A tabela de nós do LDF (CExtMe) é calculada pelo Modelador — as regras abaixo
foram MEDIDAS contra os LDF (scripts/edificio_dat/comparar_sombra.py), não lidas do código:

- nós do EIXO = nós da viga no DAT (CNoVig.m_xy); uma extremidade que cruza outra viga ou um pilar é
  levada ao cruzamento do eixo desta viga com o eixo da outra viga (a cruzada, ou outra viga que cruze o
  mesmo pilar) — o TQS liga os eixos das vigas no nó do pilar ou da viga de apoio;
- marcador pelo m_objcruz do nó: pilar (m_ilista 13) → P<n>; viga (0) → RV<n> se m_ivinc = 1 (a outra
  apoia nesta), senão AV<n>; sem cruzamento → N (interno) ou B (extremo).
Resíduos conhecidos estão no relatório (nós de face "N" que o TQS acrescenta em parte das vigas, etc.).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field


@dataclass
class VigaSombra:
    numero: int
    titulo: str
    nos: list[tuple[float, float]]
    marcadores: list[str]
    secoes: list[tuple[float, float]]
    opcoes_trecho: list[str]
    pendencias: list[str] = field(default_factory=list)
    identobj: int = 0
    # SOMBRA-DIMENSOES-ATRIBUTOS-001: tokens da viga nas dimensões, antes e depois de VOL (GravarDimVigas)
    atributos: list[str] = field(default_factory=list)
    atributos_fim: list[str] = field(default_factory=list)
    liberacoes: list[str] = field(default_factory=list)  # por nó do DAT (ARE/ARD…)

    def aplicar_eixo(self, entradas: list) -> None:
        """SOMBRA-VIGA-EIXO-LITERAL-001: troca nós, marcas e trechos pelos da rede do FXEXTME (eixos_da_rede). Entradas
        (ponto cm, marca, trecho do DAT, inserida?); as seções e opções são as do trecho de cada entrada."""
        n = len(self.secoes)
        if len(entradas) < 2 or not n:
            return
        tr = [min(max(int(t), 0), n - 1) for _, _, t, _ in entradas]
        secoes, opcoes = [self.secoes[k] for k in tr[:-1]], [self.opcoes_trecho[k] for k in tr[:-1]]
        usados, marcas = set(), []
        for i, (_, m, t, ins) in enumerate(entradas):
            extra = ""
            if i < len(entradas) - 1 and t not in usados and 0 <= t < len(self.liberacoes):
                extra = self.liberacoes[t]
                usados.add(t)
            marcas.append(m + extra)
        self.nos, self.marcadores = [tuple(p) for p, *_ in entradas], marcas
        self.secoes, self.opcoes_trecho = secoes, opcoes


def eixos_da_rede(rede, num_pilar: dict, num_viga: dict) -> dict:
    """SOMBRA-VIGA-EIXO-LITERAL-001: {identobj: [(ponto cm, marca, trecho do DAT, inserida)]} da lista de cada viga no LDF
    (FXEXTME portado: rede_ldf depois de percorrer_malha.contornos_ldf + GravarNoViga 0x140031a90)."""
    from .rede_ldf import marcas_vigas_ldf
    out = {}
    for w, toks in marcas_vigas_ldf(rede).items():
        lst = []
        for e, ts in zip(rede.vigas[w].lista, toks):
            for t in ts:
                m = {"PE": "P", "AVE": "AV"}.get(t["marca"], t["marca"])
                ref = t["ref"]
                if m in ("P", "RP"):
                    m = f"{m}{num_pilar[ref]}" if ref in num_pilar else "N"
                elif m in ("AV", "RV", "CV"):
                    m = f"{m}{num_viga[ref]}" if ref in num_viga else "N"
                lst.append((tuple(rede.xy(e.no)), m, e.trecho, e.inserido))
        if len(lst) >= 2:
            out[w] = lst
    return out


def _num(v: float) -> str:
    """0x1401a1ae0: "%.10f" sem os zeros do fim, com no mínimo 2 casas."""
    s = f"{v:.10f}"
    while s[-1] == "0" and len(s) - s.index(".") > 3:
        s = s[:-1]
    return s


def _atributos_viga(v: dict) -> tuple[list[str], list[str]]:
    """SOMBRA-DIMENSOES-ATRIBUTOS-001: FXEXTME GravarDimVigas 0x140033230 (tokens da viga, na ordem do gravador):
    vincvig.npp NPP, ivigafaixa FAI, inervig.ibcolab = 0 NBC, itorcao TOR [divtor], divflex FLE, bcolabmax BCM,
    bcolabfix BCF, itransic, cobrimento, itravapil, PAX, NDETALHAR/COMPAT, CORTINA;
    depois de VOL: TIRANTE/ESCORA, PROTENDIDA, NEXPORT, VVPROT."""
    vi, ine, det = v.get("vincvig") or {}, v.get("inervig") or {}, v.get("detvig") or {}
    a, d = [], []
    if vi.get("npp"):
        a.append("NPP")
    if vi.get("ivigafaixa"):
        a.append("FAI")
    if ine and not ine.get("ibcolab"):
        a.append("NBC")
    if ine.get("itorcao"):
        a.append("TOR" + (f" {_num(ine['divtor'])}" if ine.get("divtor") else ""))
    if ine.get("divflex"):
        a.append(f"FLE {_num(ine['divflex'])}")
    if ine.get("bcolabmax"):
        a.append(f"BCM {ine['bcolabmax']:.1f}")
    if ine.get("bcolabfix"):
        a.append(f"BCF {ine['bcolabfix']:.1f}")
    a += {1: ["TRANSIC"], 2: ["TRNAO"]}.get(vi.get("itransic"), [])
    if det.get("cobrimento"):
        a.append(f"COBR {det['cobrimento']:.2f}")
    if det.get("itravapil"):  # no DAT 1 = não trava (medido: NTRAVA do LDF em todos os edifícios)
        a.append("NTRAVA")
    if v.get("ipisoaux"):
        a.append(f"PAX {v['ipisoaux']}")
    secao_np = any((n.get("geovig") or {}).get(c) for n in v["nos"] for c in ("secaonp", "maternp")) or any(
        (v.get("geovig") or {}).get(c) for c in ("secaonp", "maternp"))
    if det.get("idetvigas") == 1 or secao_np or vi.get("itirante") in (1, 2):
        a.append("NDETALHAR")
    elif det.get("idetvigas") == 2:
        a.append("COMPAT")
    if det.get("icortina"):
        a.append("CORTINA")
    d += {1: ["TIRANTE"], 2: ["ESCORA"]}.get(vi.get("itirante"), [])
    if det.get("iprotendida"):
        d.append("PROTENDIDA")
    if v.get("iexportavel"):  # no DAT 1 = não exportável (como nas lajes)
        d.append("NEXPORT")
    if det.get("intervpro"):
        d.append("VVPROT")
    return a, d


def _inercia_trecho(ine: dict | None) -> str:
    """INE/INF do trecho (inervig do nó; sem ele não há token). O bcolabmax por furo/vazio (+0x38 da entrada, porte em
    rede_ldf.limites_colaborante_furos) não é gravado: o solver usa do INE só o divisor de flexão."""
    if ine is None:
        return ""
    o = ""
    if ine["bcolabmax"] or ine["divtor"] or ine["divflex"] or not ine["ibcolab"] or ine["itorcao"]:
        o += (f" INE {ine['bcolabmax']:.1f} {_num(ine['divtor'])} {_num(ine['divflex'])}"
              f" {2 - ine['ibcolab']} {2 - ine['itorcao']}")
    if ine["bcolabfix"] and ine["ibcolab"]:
        o += f" INF {ine['bcolabfix']:.1f}"
    return o


def _interseccao(p1, p2, q1, q2):
    """Interseção das retas p1p2 e q1q2 (None se paralelas)."""
    d1 = (p2[0] - p1[0], p2[1] - p1[1])
    d2 = (q2[0] - q1[0], q2[1] - q1[1])
    den = d1[0] * d2[1] - d1[1] * d2[0]
    n1, n2 = math.hypot(*d1), math.hypot(*d2)
    if n1 == 0 or n2 == 0 or abs(den) < 1e-9 * n1 * n2:
        return None
    t = ((q1[0] - p1[0]) * d2[1] - (q1[1] - p1[1]) * d2[0]) / den
    return (p1[0] + t * d1[0], p1[1] + t * d1[1])


def _trecho_mais_proximo(viga: dict, p):
    pts = [(n["x"], n["y"]) for n in viga["nos"]]
    best, seg = None, None
    for a, b in zip(pts, pts[1:]):
        dx, dy = b[0] - a[0], b[1] - a[1]
        L2 = dx * dx + dy * dy
        if L2 == 0:
            continue
        t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L2))
        d = math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy)
        if best is None or d < best:
            best, seg = d, (a, b)
    return seg


def _reta_no(nos, k):
    """Reta do eixo junto ao nó k (trecho seguinte, ou anterior no último nó)."""
    if len(nos) < 2:
        return None
    return (nos[k], nos[k + 1]) if k + 1 < len(nos) else (nos[k - 1], nos[k])


def _projetar(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    L2 = dx * dx + dy * dy
    if L2 == 0:
        return p
    t = ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L2
    return (a[0] + t * dx, a[1] + t * dy)


def juncoes_pilares(vigas: list[dict]) -> dict[int, tuple[float, float]]:
    """Ponto de ligação dos eixos em cada seção de pilar: cruzamento do eixo de uma viga que passa pelo
    pilar com o de uma que termina nele; senão de duas que terminam; senão de duas que passam."""
    por_secao: dict[int, list[tuple[dict, int, bool]]] = {}
    for v in vigas:
        n = len(v["nos"])
        for k, no in enumerate(v["nos"]):
            for oc in no["objcruz"]:
                if oc["ilista"] == 13:
                    por_secao.setdefault(oc["identobj"], []).append((v, k, k in (0, n - 1)))
    out = {}
    for s, lst in por_secao.items():
        retas = []
        for v, k, ext in lst:
            r = _reta_no([(q["x"], q["y"]) for q in v["nos"]], k)
            if r:
                retas.append((ext, r, v["identobj"]))
        pares = ([(a, b) for a in retas if not a[0] for b in retas if b[0]]
                 + [(a, b) for i, a in enumerate(retas) if a[0] for b in retas[i + 1:] if b[0]]
                 + [(a, b) for i, a in enumerate(retas) if not a[0] for b in retas[i + 1:] if not b[0]])
        for a, b in pares:
            if a[2] == b[2]:
                continue
            j = _interseccao(*a[1], *b[1])
            if j is not None:
                out[s] = j
                break
    return out


def juncao_no(vigas_na_secao: dict, secao: int, viga: dict, p, reta):
    """Cruzamento do eixo desta viga com o da viga mais próxima (≤ 150 cm) que cruza a mesma seção de pilar
    (medido: pilares-parede com vários nós de viga ficam com um ponto por encontro, não um por pilar)."""
    melhor = None
    for w, q, r in vigas_na_secao.get(secao, []):
        if w is viga:
            continue
        d = math.dist(p, q)
        if d <= 150.0 and (melhor is None or d < melhor[0]):
            j = _interseccao(*reta, *r)
            if j is not None and math.dist(j, p) <= 100.0 and math.dist(j, q) <= 100.0:
                melhor = (d, j)
    return melhor[1] if melhor else None


def vigas_planta(dat_planta: dict, numero_pilar_por_secao: dict[int, int],
                 secoes_nascendo_em_viga: set[int] = frozenset()) -> list[VigaSombra]:
    """``secoes_nascendo_em_viga``: seções de pilares que nascem nesta planta sobre viga (m_icodnasce = 1);
    o nó da viga recebe RP<n> em vez de P<n>."""
    vigas = dat_planta["objetos"].get(0, [])
    por_id = {v["identobj"]: v for v in vigas}
    vigas_na_secao: dict[int, list] = {}
    for w in vigas:
        pts = [(q["x"], q["y"]) for q in w["nos"]]
        for k, q in enumerate(w["nos"]):
            for oc in q["objcruz"]:
                if oc["ilista"] == 13 and len(pts) > 1:
                    vigas_na_secao.setdefault(oc["identobj"], []).append((w, pts[k], _reta_no(pts, k)))
    out = []
    for v in vigas:
        orig = [(n["x"], n["y"]) for n in v["nos"]]
        nos = list(orig)
        marc = []
        last = len(nos) - 1
        for k, n in enumerate(v["nos"]):
            pil = [oc for oc in n["objcruz"] if oc["ilista"] == 13]
            vig = [oc for oc in n["objcruz"] if oc["ilista"] == 0 and oc["identobj"] in por_id]
            if pil and pil[0]["identobj"] in numero_pilar_por_secao:
                pref = "RP" if pil[0]["identobj"] in secoes_nascendo_em_viga else "P"
                marc.append(f"{pref}{numero_pilar_por_secao[pil[0]['identobj']]}")
            elif vig:
                outra = por_id[vig[0]["identobj"]]["ident"]["numelem"]
                marc.append(("RV" if n["ivinc"] == 1 else "AV") + str(outra))
            else:
                marc.append("B" if k in (0, last) else "N")
            r = _reta_no(orig, k)
            if r is None:
                continue
            j = next((jj for oc in pil for jj in [juncao_no(vigas_na_secao, oc["identobj"], v, orig[k], r)]
                      if jj is not None), None)
            if j is not None:
                nos[k] = j
            elif k in (0, last) and vig:
                seg = _trecho_mais_proximo(por_id[vig[0]["identobj"]], orig[k])
                jj = _interseccao(*r, *seg) if seg else None
                if jj is not None and math.dist(jj, orig[k]) < 200.0:
                    nos[k] = jj
        lib = []
        # liberações do trecho após o nó k (FUN_180165e10): m_artici → ARE/AZE/AXE/FXE, m_articf → ARD/AZD/AXD/FXD
        for k in range(len(nos) - 1):
            n = v["nos"][k]
            extra = ""
            for lado, sufixo in (("artici", "E"), ("articf", "D")):
                a = n[lado]
                for campo, coef, nome in (("iartic", "coef", "AR"), ("iarticrz", "coefrz", "AZ"),
                                          ("iarticrx", "coefrx", "AX"), ("iarticfx", None, "FX")):
                    if a[campo]:
                        extra += f" {nome}{sufixo}"
                        if coef and a[coef]:
                            extra += f" ENG {a[coef]:.2f}"
            marc[k] += extra
            lib.append(extra)
        g = v["geovig"]
        secoes, opc = [], []
        for k in range(len(nos) - 1):
            gk = v["nos"][k]["geovig"] or g
            secoes.append((gk["b"], gk["h"]))
            o = ""
            if gk["exc"]:
                o += f" EXC {gk['exc']:.2f}"
            if gk["dfs"]:
                o += f" DFS {gk['dfs']:.2f}"
            o += _inercia_trecho(v["nos"][k].get("inervig"))
            if (v["nos"][k].get("inervig") or {}).get("icapplastor"):
                o += " CPT"
            opc.append(o)
        antes, depois = _atributos_viga(v)
        out.append(VigaSombra(v["ident"]["numelem"], v["ident"]["titulo"].replace("'", ""), nos, marc, secoes, opc,
                              identobj=v["identobj"],
                              atributos=antes, atributos_fim=depois, liberacoes=lib))
    out.sort(key=lambda x: x.numero)
    return out


