"""Pilar novo nas vigas da planta — porte do Modelador (EAGME.DLL), CAcInter::InterceptarX (0x180294a40).

Ordem do TQS por viga (0x180294a40):
  1. FUN_180298510 "CVigas::Interceptar": nós refeitos de m_xyorig (0x180296170), viga×viga (0x180299e40) e, para
     cada seção de pilar da planta, CVigas::InterceptarPilar (0x1802973d0) → InterPil (0x180296e90) por trecho;
     depois os dados dos nós antigos passam aos novos (0x180297a80).
  2. FUN_18029ab10: faces refeitas (0x180299fa0: eixo deslocado exc ∓ b/2 / exc, de nó a nó) e aparadas nos pilares
     de cada nó com objcruz 13 (0x18029a610 → 0x18029a1b0).
  3. FUN_1802ad6a0 (viga×viga) e FUN_18029b220 (pontas pendentes: 0x18029aff0 no meio, 0x18029abe0 nas pontas,
     0x18029a730 FechaVigaViga).

Este módulo aplica o passo 1 só para os pilares novos (os nós do DAT já são o resultado do Interceptar com os
pilares existentes) e refaz as faces (passo 2 + 0x18029aff0) das vigas atingidas. Pontas de trecho sem pilar
(viga×viga, 0x1802ad6a0/0x18029a730, não portados) e as linhas m_itrfaces.intvig das pontas de viga
(0x18029abe0: só +0x610, não lidas pela rota) ficam como estão no DAT.

Regras: INTERPIL-EAGME-001 (nó/objcruz), NO-NOVO-DADOS-EAGME-001 (0x180297a80), FACES-PILAR-EAGME-001 (faces).
Unidades: cm (como o DAT).
"""
from __future__ import annotations

import copy
import math

from shapely.geometry import Polygon

from .percorrer_malha import _fora_poligono, _fora_seg, _inter_retas_tqs, _lista_inter, _reta

REGRA = "INTERPIL-EAGME-001"
REGRA_DADOS = "NO-NOVO-DADOS-EAGME-001"
REGRA_FACES = "FACES-PILAR-EAGME-001"
EPS = 0.001  # DAT_180622ed0 (0x1804099f0 / 0x18040d120)


class ErroInterPil(RuntimeError):
    """Caminho do Modelador ainda não lido (o pilar novo não pode ser posto aí pela regra literal)."""


# ---------------------------------------------------------------- geometria (EAGME)
def _desloca(a, b, d):
    """0x1802c9250 com 2 pontos: a reta a–b deslocada d para a direita do sentido a→b (DAT: face 0 = exc − b/2 fica
    à esquerda; V77 do Modelo, eixo +x em y = 27,5 → face 0 em y = 40)."""
    L = math.hypot(b[0] - a[0], b[1] - a[1])
    if L < EPS:
        return [tuple(a), tuple(b)]
    nx, ny = (b[1] - a[1]) / L * d, -(b[0] - a[0]) / L * d
    return [(a[0] + nx, a[1] + ny), (b[0] + nx, b[1] + ny)]


def _pe(a, b, p):
    """0x18040ad30: pé da perpendicular de p sobre a reta a–b (p se degenerada)."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    L2 = dx * dx + dy * dy
    if L2 == 0.0:
        return tuple(p)
    t = ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L2
    return (a[0] + t * dx, a[1] + t * dy)


def _dist(p, q):
    return math.hypot(q[0] - p[0], q[1] - p[1])


def _na_corda(c1, c2, p, tol):
    """0x180353220: 0 se p coincide (caixa < DESFOR, 0x1803531a0) com uma ponta da corda ou cai dentro dela."""
    if abs(c1[0] - p[0]) < tol and abs(c1[1] - p[1]) < tol:
        return 0
    if abs(c2[0] - p[0]) < tol and abs(c2[1] - p[1]) < tol:
        return 0
    return _fora_seg(p, c1, c2)


def _caixa(pts):
    xs = [q[0] for q in pts]
    ys = [q[1] for q in pts]
    return min(xs), min(ys), max(xs), max(ys)


def _caixas_cruzam(A, B, t):
    """0x1802d2ba0 (0 = cruzam)."""
    return A[0] <= t + B[2] and A[1] <= t + B[3] and B[0] - t <= A[2] and B[1] - t <= A[3]


def _cordas(P: Polygon, a, b, tol, param_4=0):
    """0x1802cf290 (= FXEXTME 0x14014ead0): pares (entrada, saída) ao longo de a→b."""
    pts = _lista_inter(P, a, b, tol, param_4, eagme=True)
    return [(pts[2 * k], pts[2 * k + 1]) for k in range(len(pts) // 2)]


# ---------------------------------------------------------------- dados da viga
def geovig_trecho(v: dict, i: int) -> dict:
    """0x1802b66f0: geovig próprio do nó (+0x38) ou o da viga."""
    return v["nos"][i].get("geovig") or v["geovig"]


def largura(g: dict) -> float:
    """0x1802abd10 → 0x1802ab5e0 (b) + 0x1802ab7d0 (só altura). Seção nomeada (m_secaonp: catálogo
    "DimNaoSolid", 0x1801ac7b0) não lida."""
    if (g.get("secaonp") or "").strip():
        raise ErroInterPil(f"viga com seção nomeada '{g['secaonp']}' (0x1801ac7b0 não lida)")
    return float(g["b"])


def _itr_vazio() -> list:
    return [{"itrface": 0, "intvig": [{"linha": [], "indef": 0}, {"linha": [], "indef": 0}]} for _ in range(2)]


def _artic_zero(a: dict | None) -> dict | None:
    """0x1802951c0: zera a articulação."""
    if a is None:
        return None
    return {k: (0.0 if isinstance(x, float) else 0) for k, x in a.items()}


# ---------------------------------------------------------------- InterPil
ESTADOS: dict = {}     # identobj da seção → (m_ifundacao, código de estado +0x550) na planta (posto por quem chama)
AVISOS: list = []      # mensagens do Modelador (eag_msgs) ao interceptar


def _interfere(no: dict, cruz: dict) -> int:
    """0x180296cc0 InterfereComPilar: 0 = pode gravar o objcruz no nó; 1 = não grava (nó fica com o pilar que já
    tinha, ou passa ao pilar novo — o objcruz de pilar do nó é trocado). Estados: +0x378 = m_ifundacao do pilar,
    0x180285bb0 = código da seção na planta (1 = nasce em viga)."""
    if any(c["ilista"] == cruz["ilista"] and c["identobj"] == cruz["identobj"] for c in no["objcruz"]):
        return 0
    if not no["objcruz"] or no["objcruz"][0]["ilista"] != 13:
        return 0
    atual = no["objcruz"][0]
    if cruz["identobj"] not in ESTADOS or atual["identobj"] not in ESTADOS:
        raise ErroInterPil("nó já apoiado em outro pilar sem estado conhecido (0x180296cc0)")
    f9, e2 = ESTADOS[cruz["identobj"]]          # pilar novo
    f8, e4 = ESTADOS[atual["identobj"]]         # pilar do nó
    f9, f8 = int(bool(f9)), int(bool(f8))
    erro = False
    if f9 == 0:
        if f8 != 0:
            return 1
        if e2 != 1 and e4 != 1:
            erro = True
        else:
            f8 = int(e4 != 1); f9 = int(e2 != 1)
            if f9 == 0:
                if f8 != 0:
                    return 1
                erro = True
    if not erro and f8 == 0:
        if f9 == 0:
            return 1
        for k in ("ilista", "identobj", "indint", "ialavanca"):   # o nó passa ao pilar novo
            atual[k] = cruz[k]
        atual["_nova"] = True
        return 1
    AVISOS.append(f"pilar novo (seção {cruz['identobj']}) interfere com o pilar da seção {atual['identobj']} no nó "
                  f"({no['x']:.1f}; {no['y']:.1f}): o nó continua no pilar existente")
    return 1


def _gravar(no: dict, cruz: dict) -> None:
    """0x1802b37b0: acrescenta o objcruz se o par (ilista, identobj) ainda não está no nó."""
    if not any(c["ilista"] == cruz["ilista"] and c["identobj"] == cruz["identobj"] for c in no["objcruz"]):
        no["objcruz"].append(dict(cruz))


def _alavanca(v: dict, P: Polygon, tol) -> int:
    """0x180353300 (estado do pilar ≠ 1/2/5 garantido por quem chama): ponta de m_xyorig de viga de alavanca
    (m_ialavancaini/fin) dentro do pilar → 1 (IntersecMeioPilar)."""
    vinc, xy = v["vincvig"], v.get("xyorig") or []
    C = list(P.exterior.coords)
    if vinc.get("ialavancaini") and xy and not _fora_poligono(C, xy[0], tol):
        return 1
    if vinc.get("ialavancafin") and xy and not _fora_poligono(C, xy[-1], tol):
        return 1
    return 0


def _interpil(v: dict, i: int, P: Polygon, ident: int, tol: float, novos: list) -> int:
    """0x180296e90 InterPil: trecho i da viga × contorno do pilar. Devolve o próximo trecho."""
    nos = v["nos"]
    no_a, no_b = nos[i], nos[i + 1]                        # puVar5 / puVar6 (local_148)
    a, b = (no_a["x"], no_a["y"]), (no_b["x"], no_b["y"])
    rng = (v.get("range") or {}).get("pontos") or []
    cx_v = _caixa(rng) if len(rng) >= 2 else _caixa([(n["x"], n["y"]) for n in nos])
    if not _caixas_cruzam(cx_v, P.bounds, tol):
        return i + 1
    seg = [a, b]
    cordas = _cordas(P, a, b, tol)
    face = 0
    if not cordas:
        if int(v["vincvig"].get("iveriffaces", 1)) == 0:  # [0x9e] = 1 − m_iveriffaces
            bw = largura(geovig_trecho(v, i))
            seg = _desloca(a, b, -0.5 * bw)               # 0x1802d3370
            cordas = _cordas(P, seg[0], seg[1], tol)
            if not cordas:
                seg = _desloca(seg[0], seg[1], bw)
                cordas = _cordas(P, seg[0], seg[1], tol)
            face = 1
        if not cordas:
            return i + 1
    ial = _alavanca(v, P, tol)
    if face:
        ial = 0
    elif ial:
        # 0x180296830 IntersecMeioPilar: reta do trecho prolongada ±1e7, uma corda só
        L = _dist(a, b)
        if L >= EPS:
            u = ((b[0] - a[0]) / L, (b[1] - a[1]) / L)
            seg = [(a[0] - u[0] * 1e7, a[1] - u[1] * 1e7), (b[0] + u[0] * 1e7, b[1] + u[1] * 1e7)]
            cordas = _cordas(P, seg[0], seg[1], tol)
            if len(cordas) != 1:
                raise ErroInterPil("IntersecMeioPilar-2")
    s0, s1 = seg[0], seg[-1]                               # 0x1802d2cb0
    cruz = {"ilista": 13, "identobj": ident, "indint": 0, "ialavanca": ial, "_nova": True}  # 0x1802b03a0
    C = list(P.exterior.coords)
    k = i
    for c1, c2 in cordas:
        ini = _na_corda(c1, c2, s0, tol)
        fim = _na_corda(c1, c2, s1, tol)
        if ini == 0 and fim == 0:
            M = ((a[0] + b[0]) * 0.5, (a[1] + b[1]) * 0.5)
            if _fora_poligono(C, M, tol) == 0:            # 0x1803532b0: trecho dentro do pilar → sem faces
                for t in no_a.setdefault("itrfaces", _itr_vazio()):
                    t["itrface"] = -1
            if _interfere(no_a, cruz) == 0:
                _gravar(no_a, cruz)
            if _interfere(no_b, cruz) == 0:
                _gravar(no_b, cruz)
        elif ini == 0:
            if _interfere(no_a, cruz) == 0:
                _gravar(no_a, cruz)
        elif fim == 0:
            if _interfere(no_b, cruz) == 0:
                _gravar(no_b, cruz)
        else:
            q = ((c1[0] + c2[0]) * 0.5, (c1[1] + c2[1]) * 0.5)  # 0x1802c3690
            if face:
                q = _pe(a, b, q)                                 # 0x1802c36c0
            novo = {"x": q[0], "y": q[1], "ioriginal": -1, "ivinc": 0, "objcruz": [dict(cruz)],
                    "itrfaces": _itr_vazio(), "_novo": True}
            k += 1
            nos.insert(k, novo)                                  # 0x1802b8cd0
            novos.append(novo)
            no_a = novo                                          # puVar5 passa a ser o nó novo
    return k + 1


def interceptar_pilar(v: dict, P: Polygon, ident: int, tol: float) -> list:
    """0x1802973d0 CVigas::InterceptarPilar (pilar com seção na planta, estado ∉ {1 acima da fundação, 2, 5} e
    sem o ramo +0x374 — garantidos por quem chama): InterPil em cada trecho. Devolve os nós novos."""
    if len(P.exterior.coords) - 1 <= 2:
        return []
    novos: list = []
    if len(v["nos"]) - 1 > 0:
        i = 0
        while True:
            i = _interpil(v, i, P, ident, tol, novos)
            if not i < len(v["nos"]) - 1:
                break
    return novos


def copiar_dados_nos(v: dict, antes: list) -> None:
    """0x180297a80 (porte do assembly 0x180297ec0–0x180298483): o nó novo (sem objcruz igual a um nó antigo nem
    posição coincidente) recebe os dados de trecho do nó antigo map[i+1]−1 (o trecho que ele divide): geovig,
    inervig, articulações, engastes, identforca…; ivinc e o pilar de apoio não. Depois zera m_artici do nó novo e
    m_articf do nó anterior (0x1802951c0). objcruz repetido em nós posteriores: indint + 1 (0x1802b0600)."""
    nos = v["nos"]
    # 0x180297a80 l.1–? (assembly 0x180297ad6–0x180297bb3): cada repetição de (ilista, identobj) num nó anterior
    # soma 1 ao indint. Os objcruz que já estavam no DAT já trazem a conta; só os novos (_nova) são contados.
    for j in range(1, len(nos)):
        for i in range(j):
            for c in nos[j]["objcruz"]:
                if not c.get("_nova"):
                    continue
                for d in nos[i]["objcruz"]:
                    if c["ilista"] == d["ilista"] and c["identobj"] == d["identobj"]:
                        c["indint"] += 1
    mapa = []
    for n in nos:
        m = -1
        if not n.get("_novo"):
            m = next(k for k, o in enumerate(antes) if o is n)
        mapa.append(m)
    if mapa[0] == -1:
        mapa[0] = 0
    if mapa[-1] == -1:
        mapa[-1] = len(antes) - 1
    ultimo = len(nos) - 1
    for i, n in enumerate(nos):
        if not n.get("_novo"):
            continue
        if i == ultimo or mapa[i + 1] == -1 or mapa[i + 1] - 1 == -1:
            n["identforca"] = antes[0].get("identforca", 0)
            continue
        velho = antes[mapa[i + 1] - 1]
        for chave in ("geovig", "inervig", "artici", "articf", "iengaste", "iengastd", "laje_esq", "laje_dir",
                      "identforca"):
            if chave in velho:
                n[chave] = copy.deepcopy(velho[chave])
        for chave, x in velho.items():
            if chave not in n and chave not in ("x", "y", "ioriginal", "ivinc", "objcruz", "ident", "faces",
                                                 "itrfaces", "_novo"):
                n[chave] = copy.deepcopy(x)
    # 0x180297750: identforca ≠ 0 repetido na viga recebe número novo (0x18036a870, próximo livre — não lido;
    # o número não é usado pela rota)
    vistos: set = set()
    maior = max([0] + [int(n.get("identforca") or 0) for n in nos])
    for n in nos:
        f = int(n.get("identforca") or 0)
        if f:
            if f in vistos:
                maior += 1
                n["identforca"] = maior
            vistos.add(int(n["identforca"]))
    for i, n in enumerate(nos):
        if n.get("_novo"):
            n["artici"] = _artic_zero(n.get("artici"))
            if i > 0:
                nos[i - 1]["articf"] = _artic_zero(nos[i - 1].get("articf"))


# ---------------------------------------------------------------- faces
def _faces_iniciais(v: dict, t: int) -> list:
    """0x180299fa0: linhas 0/1/2 do trecho t = eixo nó t → t+1 deslocado exc − b/2 / exc + b/2 / exc."""
    nos = v["nos"]
    a, b = (nos[t]["x"], nos[t]["y"]), (nos[t + 1]["x"], nos[t + 1]["y"])
    g = geovig_trecho(v, t)
    bw, exc = largura(g), float(g.get("exc") or 0.0)
    return [_desloca(a, b, exc - bw * 0.5), _desloca(a, b, exc + bw * 0.5), _desloca(a, b, exc)]


def _aparar(v: dict, F: list, E: list, k: int, ponta: int, f: int, P: Polygon, tol: float) -> None:
    """0x18029a1b0 (param_6 = face f ∈ {0, 1}). ponta 0: início do trecho k; 1: fim do trecho k−1. F[t][f] = linha
    da face; E[t][f][ponta] = estado (1 sem corda, 2 aparada)."""
    t = k if ponta == 0 else k - 1
    lin = F[t][f]
    ref_no = (v["nos"][k]["x"], v["nos"][k]["y"])
    outro = lin[1 - ponta]
    viz = None
    if ponta == 0:
        if k >= 1:
            viz = F[k - 1][f][1]
    elif k < len(v["nos"]) - 1:
        viz = F[k][f][0]
    cordas = _cordas(P, lin[0], lin[1], tol, 1)
    ref = _pe(lin[0], lin[1], ref_no)
    melhor, cand = 1e99, None
    for c1, c2 in cordas:
        d = min(_dist(ref, c1), _dist(ref, c2))
        if d < melhor:
            cand = c1 if ponta == 1 else c2
            if (viz is None
                    or (cand[0] - outro[0]) * (viz[0] - cand[0]) + (cand[1] - outro[1]) * (viz[1] - cand[1]) >= -tol
                    or _dist(cand, viz) <= tol * 30.0):
                melhor = d
    if melhor != 1e99:
        lin[ponta] = cand                                       # 0x1802d2f40
        E[t][f][ponta] = 2
    else:
        E[t][f][ponta] = 1


def _fechar_meio(F: list, V: list, k: int, f: int) -> None:
    """0x18029aff0: face f com ponta pendente no nó interno k — prolonga o trecho válido anterior e o seguinte até a
    interseção das retas (paralelas: linha de fechamento +0x638, não usada pela rota)."""
    j = k - 1
    while j >= 0 and V[j][f] == -1:
        j -= 1
    if j < 0:
        return
    A = F[j][f]
    for t in range(k, len(F)):
        if V[t][f] == -1:
            continue
        B = F[t][f]
        if abs(A[1][0] - B[0][0]) < EPS and abs(A[1][1] - B[0][1]) < EPS:
            return
        X = _inter_retas_tqs(_reta(A[0], A[1]), _reta(B[0], B[1]))
        if X is not None:
            A[1] = X
            B[0] = X
        return




def _ang_graus(p, q) -> float:
    """0x18040b450 (rad, [0, 2π)) → graus normalizados 0x18040af00 (tolerâncias DAT_180622ed0/ed8 = 0,001)."""
    dx = abs(q[0] - p[0])
    if abs(q[1] - p[1]) + dx < EPS:
        a = 0.0
    else:
        if dx <= EPS:
            a = -math.pi / 2 if q[1] <= p[1] else math.pi / 2
        else:
            a = math.atan((q[1] - p[1]) / (q[0] - p[0]))
        if a >= -EPS:
            if a <= EPS:
                ok = p[0] <= q[0]
            else:
                ok = p[1] <= q[1]
        else:
            ok = q[1] <= p[1]
        if not ok:
            a += math.pi
        if a < 0.0:
            a += 2 * math.pi
        elif a > 2 * math.pi:
            a -= 2 * math.pi
    g = a * 180.0 / math.pi
    while g < 0.0:
        g += 360.0
    while g > 360.0:
        g -= 360.0
    if abs(g - 360.0) < EPS:
        g = 0.0
    return g


def _ang_retas(A, B) -> float:
    """0x18040eca0: ângulo (rad) entre as direções de A e B (π se uma é degenerada)."""
    la, lb = _dist(A[0], A[1]), _dist(B[0], B[1])
    if la < EPS or lb < EPS:
        return math.pi
    c = ((A[1][0] - A[0][0]) * (B[1][0] - B[0][0]) + (A[1][1] - A[0][1]) * (B[1][1] - B[0][1])) / (la * lb)
    return math.acos(max(-1.0, min(1.0, c)))


class _FacesViga:
    """Faces de uma viga durante o InterceptarX: F[t][f] (linhas 0/1/2), E[t][f][ponta] (+0x790), V[t][f] (+0x608)."""

    def __init__(self, v: dict, refazer: bool):
        self.v = v
        nos = v["nos"]
        n = len(nos)
        self.refazer = refazer
        self.V = [[(nos[t].get("itrfaces") or [{}, {}])[f].get("itrface", 0) for f in (0, 1)] for t in range(n - 1)]
        if refazer:
            self.F = [_faces_iniciais(v, t) for t in range(n - 1)]
            self.E = [[[0, 0], [0, 0]] for _ in range(n - 1)]
        else:
            self.F, self.E = [], []
            for t in range(n - 1):
                fs = nos[t].get("faces") or [[], [], []]
                self.F.append([[tuple(p) for p in (fs[f] if len(fs[f]) >= 2 else [(0.0, 0.0), (0.0, 0.0)])]
                               for f in range(3)])
                itr = nos[t].get("itrfaces") or _itr_vazio()
                self.E.append([[itr[f]["intvig"][p].get("indef", 0) for p in (0, 1)] for f in (0, 1)])


def _no_na_posicao(v: dict, p, tol) -> int:
    """0x180354460: índice do nó da viga em p (caixa < DESFOR, 0x1803531e0), −1 se não há."""
    for j, n in enumerate(v["nos"]):
        if abs(n["x"] - p[0]) < tol and abs(n["y"] - p[1]) < tol:
            return j
    return -1


def _registros(fv: _FacesViga, t: int, ponta: int, out: list) -> None:
    """0x1802ad370 (+0x1802ad280): as duas faces do trecho t que chega ao nó, com o ângulo de chegada (graus);
    ponta 1 = trecho que termina no nó, 0 = que começa nele."""
    nos = fv.v["nos"]
    if not (0 <= t < len(nos) - 1):
        return
    if fv.V[t][0] == -1 or fv.V[t][1] == -1:
        return
    a = _ang_graus((nos[t]["x"], nos[t]["y"]), (nos[t + 1]["x"], nos[t + 1]["y"]))
    b4 = ponta != 1
    if b4:
        a = a + 180.0
        while a > 360.0:
            a -= 360.0
        if abs(a - 360.0) < EPS:
            a = 0.0
    out.append({"fv": fv, "t": t, "face": int(b4), "ang": a, "ponta": ponta})
    out.append({"fv": fv, "t": t, "face": int(not b4), "ang": a + 0.01, "ponta": ponta})


def _cortar_par(r1: dict, r2: dict) -> None:
    """0x1802acd20 (um par): faces vizinhas no giro em volta do nó cortadas na interseção das retas."""
    A = r1["fv"].F[r1["t"]][r1["face"]]
    B = r2["fv"].F[r2["t"]][r2["face"]]
    E1 = r1["fv"].E[r1["t"]][r1["face"]]
    E2 = r2["fv"].E[r2["t"]][r2["face"]]
    ang = _ang_retas(A, B)
    X = _inter_retas_tqs(_reta(A[0], A[1]), _reta(B[0], B[1]))
    falha = X is None
    if abs(A[0][0] - A[1][0]) + abs(A[0][1] - A[1][1]) < 0.01 or abs(B[0][0] - B[1][0]) + abs(B[0][1] - B[1][1]) < 0.01:
        falha = True
    if abs(ang) * 180.0 / math.pi < 2.0 or falha:
        # 0x1802aca20: só a linha de fechamento +0x610 (não lida pela rota) e o estado 2
        if E1[r1["ponta"]] == 2:
            return
        p, q = A[r1["ponta"]], B[r2["ponta"]]
        if abs(p[0] - q[0]) < EPS and abs(p[1] - q[1]) < EPS:
            return
        E1[r1["ponta"]] = 2
        return
    if E1[r1["ponta"]] == 2 and _fora_seg(X, A[0], A[1]):
        return
    if E2[r2["ponta"]] == 2 and _fora_seg(X, B[0], B[1]):
        return
    for r, L, Es in ((r1, A, E1), (r2, B, E2)):
        _mover_ponta(r, L, Es, X)


def _mover_ponta(r: dict, L: list, Es: list, X) -> None:
    """0x1802ac850 + 0x1802ac990."""
    p = r["ponta"]
    st = Es[p]
    if st != -1:
        if st in (0, 1):
            L[p] = X
        else:
            if _dist(X, L[1 - p]) <= _dist(L[0], L[1]):
                L[p] = X
                Es[p] = 0
    if abs(L[0][0] - L[1][0]) < 0.001 and abs(L[0][1] - L[1][1]) < 0.001:
        r["fv"].V[r["t"]][r["face"]] = -1


def _no_vigas(fv: _FacesViga, k: int, por_id: dict, tol: float) -> None:
    """0x1802ad540: nó k — trechos de todas as vigas que se cruzam nele, em ordem de ângulo (0x1802ae130 com o
    comparador 0x1802ac830 a.ang < b.ang; inserção estável até 32 itens), cortados aos pares (1,2), (3,4)…, (n−1,0)."""
    no = fv.v["nos"][k]
    nv = sum(1 for c in no["objcruz"] if c["ilista"] == 0)
    npil = sum(1 for c in no["objcruz"] if c["ilista"] == 13)
    if no["objcruz"] and nv == 0 and npil != 0:
        return
    regs: list = []
    _registros(fv, k - 1, 1, regs)
    _registros(fv, k, 0, regs)
    for c in no["objcruz"]:
        if c["ilista"] != 0:
            continue
        w = por_id.get(c["identobj"])
        if w is None:
            continue
        j = _no_na_posicao(w.v, (no["x"], no["y"]), tol)
        if j != -1:
            _registros(w, j - 1, 1, regs)
            _registros(w, j, 0, regs)
    regs.sort(key=lambda r: r["ang"])
    n = len(regs)
    if n > 1:
        for m in range((n - 2) // 2 + 1):
            i2 = 2 * m + 2
            _cortar_par(regs[2 * m + 1], regs[0 if i2 == n else i2])


def refazer_faces_planta(vigas: list, refazer: set, pilares: dict, tol: float, dat_antes: dict | None = None,
                         tocados: set | None = None) -> None:
    """FACES-PILAR-EAGME-001 + FACES-VIGA-VIGA-EAGME-001. Ordem do 0x180294a40 para as vigas `refazer` (ids):
    0x18029ab10 (faces iniciais + corte nos pilares), 0x1802ad6a0 (cruzamentos de vigas; as vigas não refeitas
    entram com as faces do DAT) e 0x18029b220 (0x18029aff0). Depois, nas vigas refeitas: se `tocados` (ids dos nós
    atingidos pelo pilar novo) é dado, as pontas em nós não tocados voltam ao DAT (`dat_antes`: id(nó) → faces/itrfaces
    do trecho antigo). As linhas m_itrfaces.intvig (+0x610: 0x1802aca20, 0x18029abe0, 0x18029a730) não são refeitas."""
    por_id = {}
    for v in vigas:
        if v["vincvig"].get("idesativado") or len(v["nos"]) < 2:
            continue
        por_id[v["identobj"]] = _FacesViga(v, id(v) in refazer)
    alvo = [fv for fv in por_id.values() if fv.refazer]
    for fv in alvo:                                             # 0x18029ab10
        nos = fv.v["nos"]
        n = len(nos)
        for k, no in enumerate(nos):
            for c in no["objcruz"]:
                if c["ilista"] == 13 and c["identobj"] in pilares:
                    P = pilares[c["identobj"]]
                    for ponta in (0, 1):                        # 0x18029a610
                        if (ponta == 0 and k == n - 1) or (ponta == 1 and k == 0):
                            continue
                        for f in (0, 1):
                            _aparar(fv.v, fv.F, fv.E, k, ponta, f, P, tol)
    feitos: list = []                                           # 0x1802ad6a0 (lista de posições compartilhada)
    for fv in alvo:
        for k, no in enumerate(fv.v["nos"]):
            p = (no["x"], no["y"])
            if any(abs(p[0] - q[0]) < tol and abs(p[1] - q[1]) < tol for q in feitos):
                continue
            if not fv.v.get("inclinado"):
                feitos.append(p)
            _no_vigas(fv, k, por_id, tol)
    for fv in alvo:                                             # 0x18029b220
        n = len(fv.v["nos"])
        for t in range(n - 1):
            for f in (0, 1):
                if fv.V[t][f] == -1:
                    continue
                for ponta in (0, 1):
                    if fv.E[t][f][ponta] == 1:
                        k = t + ponta
                        if 0 < k < n - 1:
                            _fechar_meio(fv.F, fv.V, k, f)
                        fv.E[t][f][ponta] = 0
    for fv in alvo:
        _gravar_faces(fv, dat_antes, tocados)


def _gravar_faces(fv: _FacesViga, dat_antes: dict | None, tocados: set | None) -> None:
    nos = fv.v["nos"]
    for t in range(len(nos) - 1):
        no = nos[t]
        velho = (dat_antes or {}).get(id(no))
        itr = copy.deepcopy(no.get("itrfaces")) or _itr_vazio()
        F = fv.F[t]
        for f in (0, 1):
            itr[f]["itrface"] = fv.V[t][f]
            for ponta in (0, 1):
                k = t + ponta
                if tocados is not None and id(nos[k]) not in tocados and velho is not None:
                    vf, vitr = velho
                    if vf and len(vf[f]) >= 2 and _mesma_reta(F[f], vf[f]):
                        F[f][ponta] = tuple(vf[f][ponta])
                        itr[f]["intvig"][ponta] = copy.deepcopy(vitr[f]["intvig"][ponta])
                    continue
                itr[f]["intvig"][ponta] = {"linha": list(itr[f]["intvig"][ponta].get("linha") or []),
                                           "indef": fv.E[t][f][ponta]}
        no["faces"] = [[tuple(p) for p in F[0]], [tuple(p) for p in F[1]], [tuple(p) for p in F[2]]]
        no["itrfaces"] = itr
    nos[-1]["faces"] = [[], [], []]


def refazer_faces(v: dict, pilares: dict, tol: float, dat_antes: dict | None = None,
                  tocados: set | None = None, vigas: list | None = None) -> None:
    """Uma viga (as outras da planta, `vigas`, entram com as faces do DAT nos cruzamentos)."""
    refazer_faces_planta(vigas if vigas is not None else [v], {id(v)}, pilares, tol, dat_antes, tocados)


def _mesma_reta(A, B, tol=0.01):
    """B sobre a reta de A (ponta do DAT reaproveitável)."""
    for p in B[:2]:
        q = _pe(A[0], A[1], p)
        if _dist(p, q) > tol:
            return False
    return True


# ---------------------------------------------------------------- planta
def aplicar_pilares_novos(dat: dict, novos: list, pilares_planta: dict, tol: float,
                          vigas_planta: list | None = None) -> dict:
    """Aplica os pilares novos [(identobj da seção, Polygon cm)] às vigas de `dat` (alterado no lugar).
    `pilares_planta`: identobj → Polygon de todos os pilares da planta (existentes + novos), para as faces;
    `vigas_planta`: todas as vigas da planta (cruzamentos), se `dat` tem só uma parte. Devolve {viga: nº de nós novos}."""
    out = {}
    refazer, dat_antes, tocados_ids = set(), {}, set()
    vigas = dat["objetos"].get(0, [])
    for v in vigas:
        if v["vincvig"].get("idesativado") or len(v["nos"]) < 2:
            continue
        antes = list(v["nos"])
        faces_antes = {id(no): (copy.deepcopy(no.get("faces")), copy.deepcopy(no.get("itrfaces")))
                       for no in antes}
        cruz_antes = {id(no): len(no["objcruz"]) for no in antes}
        criados = []
        for ident, P in novos:
            criados += interceptar_pilar(v, P, ident, tol)
        tocados = [no for no in antes if len(no["objcruz"]) != cruz_antes[id(no)]
                   or any(c.get("_nova") for c in no["objcruz"])]
        if not criados and not tocados:
            continue
        copiar_dados_nos(v, antes)
        # trecho antigo dividido: as pontas não tocadas vêm da face antiga do trecho que contém o nó
        trecho_velho = None
        for no in v["nos"]:
            if not no.get("_novo"):
                trecho_velho = faces_antes[id(no)]
            dat_antes[id(no)] = trecho_velho
        tocados_ids |= {id(no) for no in v["nos"] if no.get("_novo")} | {id(no) for no in tocados}
        refazer.add(id(v))
        out[v["identobj"]] = len(criados)
    if refazer:
        refazer_faces_planta(vigas_planta if vigas_planta is not None else vigas, refazer, pilares_planta, tol,
                             dat_antes, tocados_ids)
    for v in vigas:
        if id(v) in refazer:
            for no in v["nos"]:
                no.pop("_novo", None)
                for c in no["objcruz"]:
                    c.pop("_nova", None)
    return out