"""Rede de nós de eixo do LDF — porte do FXEXTME (`GravarLdf` 0x14000ae80), decompilado com REA/Ghidra.

Ordem das etapas (como no GravarLdf): GerarNosVigas (0x14000d4d0) → CriarNoCtr (0x14000d740/0x14000d950) →
GerarInterPil2 (0x14000ea00 + InterceptarVV 0x14000f100) → CriarNoNPil (0x140010ab0/0x140010f40) →
GerarNosFaces2 (0x1400115a0/0x140011730/0x140011920). Todas inserem nós pela rotina 0x14000df10 (projeção no
trecho, inserção entre dois nós da lista da viga, ou além das pontas).

Entradas (todas do EDIFICIO.DAT da planta, em cm): vigas (nós, objcruz, faces por trecho, largura por trecho),
tipo 14 (malhas com arestas rotuladas), pilares (polígono da seção na planta). O LDF do TQS é só gabarito
(`scripts/edificio_dat/comparar_rede_ldf.py`).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from shapely.geometry import LineString, Point, Polygon

TOL_NO = 0.3  # cm: FXEXTME param_1+0x120 = DESFOR.DAT “Distancia maxima p/igualar nos” (0x140001000 → construtor
#               0x14000a8b0 grava o +0x2cc do objeto VBLEDESFOR em +0x120); valor por edifício: tolerancia_desfor()


FATOR_NPIL = 2.0  # 0x140010f40: local_68 = 2 × (1º campo da geometria do trecho)


def _dist(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _proj_seg(p, a, b):
    """(ponto projetado na reta a→b, t ∈ ℝ ao longo de a→b normalizado)."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    L2 = dx * dx + dy * dy
    if L2 < 1e-18:
        return a, 0.0
    t = ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L2
    return (a[0] + t * dx, a[1] + t * dy), t


def _inter_retas(a, b, c, d):
    x1, y1 = a; x2, y2 = b; x3, y3 = c; x4, y4 = d
    den = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    if abs(den) < 1e-12:
        return None
    t = ((x1 - x3) * (y3 - y4) - (y1 - y3) * (x3 - x4)) / den
    return (x1 + t * (x2 - x1), y1 + t * (y2 - y1))


EPS_PONTO_SEG = 0.001  # FXEXTME DAT_14067dd30 (padrão; 0x140238840 só troca e restaura)
EPS_PARALELAS = 0.01   # FXEXTME DAT_14067dd40 (normais unitárias iguais ou opostas)


def _no_segmento_tqs(px, py, a, b) -> bool:
    """FXEXTME 0x14032d610: ponto em uma das pontas (|dx| e |dy| < 0,001) → sim; senão pelo eixo de maior extensão
    do segmento: extensão < 0,001 (segmento degenerado) → não; fora do intervalo das pontas → não."""
    (x1, y1), (x2, y2) = a, b
    e = EPS_PONTO_SEG
    if (abs(px - x1) < e and abs(py - y1) < e) or (abs(px - x2) < e and abs(py - y2) < e):
        return True
    dx, dy = abs(x2 - x1), abs(y2 - y1)
    if dx <= dy:
        return not (dy < e or (y2 - py) * (py - y1) < 0.0)
    return not (dx < e or (x2 - px) * (px - x1) < 0.0)


def _inter_segs(a, b, c, d):
    """FXEXTME 0x14032db80 (interseção de segmentos do GerarNosFaces2, 0x140011920): retas Ax + By + C = 0 de cada
    segmento (0x140335300: A = y2 − y1, B = x1 − x2, C = x2·y1 − x1·y2); 0x14032d810: sem interseção se uma reta é
    degenerada, se as normais unitárias são iguais ou opostas a menos de 0,01 ou se o determinante é 0; o ponto tem de
    estar nos DOIS segmentos (0x14032d610). LINHA-INTER-SEG-TQS-001: segmento de comprimento ~0 (aresta repetida do
    contorno de pilar, NORTH Garagem 2 P3 x = −434,746 com Δy = 8e-13) não corta nada — antes a reta dele cortava a face
    da VR5 e inseria um nó que o LDF do TQS não tem."""
    (x1, y1), (x2, y2), (x3, y3), (x4, y4) = a, b, c, d
    A1, B1, C1 = y2 - y1, x1 - x2, x2 * y1 - x1 * y2
    A2, B2, C2 = y4 - y3, x3 - x4, x4 * y3 - x3 * y4
    n1, n2 = math.sqrt(A1 * A1 + B1 * B1), math.sqrt(A2 * A2 + B2 * B2)
    if n1 == 0.0 or n2 == 0.0:
        return None
    e = EPS_PARALELAS
    if abs(B1 / n1 - B2 / n2) < e and abs(A1 / n1 - A2 / n2) < e:
        return None
    if abs(B1 / n1 + B2 / n2) < e and abs(A1 / n1 + A2 / n2) < e:
        return None
    den = B2 * A1 - A2 * B1
    if den == 0.0:
        return None
    x = (C2 * B1 - C1 * B2) / den
    y = (A2 * C1 - C2 * A1) / den
    if not _no_segmento_tqs(x, y, a, b) or not _no_segmento_tqs(x, y, c, d):
        return None
    return (x, y)


@dataclass
class Entrada:
    no: int
    trecho: int          # índice do trecho do DAT (+4 da entrada do FXEXTME)
    inserido: bool = False  # +0x14
    marca: int = -1         # +0x18
    apoio: bool = False     # +0x1c “ap” (marcação de apoio 0x14001bca0)
    laje_esq: int = -1      # +0x30 contorno com a aresta (a → b) (0x140038480)
    laje_dir: int = -1      # +0x34 contorno com a aresta (b → a)
    dist_furo: float = 0.0  # +0x38 distância mínima de vértice de furo (TestarFuros 0x1400386e0; 0 = nenhum)


@dataclass
class Viga:
    identobj: int
    pontos: list               # nós do DAT (cm)
    cruz: list                 # objcruz por nó
    faces: list                # por trecho: [face0, face1] (segmentos em cm)
    bw: list                   # largura por trecho (cm)
    lista: list = field(default_factory=list)  # [Entrada]
    inclinada: bool = False    # vtable +0x100 (m_info3d presente)
    ficticia: bool = False     # viga fictícia de rampa (CriarVigaFic/CriarCtrFic): nós PF, sem pilar da planta
    ipisoaux: int = 0          # vtable +0xf0


def tolerancia_desfor(raiz_edificio) -> float:
    """DESFOR.DAT do edifício (ou o do SUPORTE\\FORMAS): linha “Distancia maxima p/igualar nos (cm reais)”."""
    from pathlib import Path
    for arq in (Path(raiz_edificio) / "DESFOR.DAT", Path(r"C:\TQSW\SUPORTE\FORMAS\DESFOR.DAT")):
        try:
            for linha in arq.read_text(encoding="latin-1").splitlines():
                if "igualar nos" in linha:
                    return float(linha.split()[0])
        except (OSError, ValueError, IndexError):
            continue
    return TOL_NO


class Rede:
    def __init__(self, tol=TOL_NO):
        self.tol = tol      # +0x120 (nó igual, ponto dentro do pilar)
        self.tol_mod = tol  # +0x2cc do DESFOR (listas de interseção); o mesmo valor
        self.nos: list[tuple[float, float]] = []
        self.vigas: dict[int, Viga] = {}
        self.nascem: dict = {}      # {seção: icodnasce} dos pilares que nascem na planta
        self.pilares: dict = {}     # {seção: Polygon cm} (lista 13 da planta)
        self.dat_vigas: dict = {}   # {identobj: viga crua do DAT}
        self.contornos: dict = {}   # {malha: [(nó, tipo, aux, rótulo)]} após NormalizarLajes (percorrer_malha)

    # -- nós (0x14000b2d0 / 0x14000b410 / 0x14000b350)
    def no(self, p) -> int:
        for i, q in enumerate(self.nos):
            if abs(q[0] - p[0]) < self.tol and abs(q[1] - p[1]) < self.tol:
                return i
        self.nos.append((float(p[0]), float(p[1])))
        return len(self.nos) - 1

    def xy(self, i):
        return self.nos[i]

    # -- 0x14000e710: faixa de entradas do trecho k
    def faixa(self, v: Viga, k: int, estender=True):
        n = len(v.lista)
        i0 = i1 = -1
        for j in range(max(k, 0), n - 1):
            if v.lista[j].trecho == k:
                if i0 == -1:
                    i0 = j
                i1 = j
        if estender and i1 >= 0 and i1 < n - 2:
            j = i1
            while j + 1 < n - 1 and v.lista[j + 2].inserido and v.lista[j + 2].marca >= 0:
                j += 1
                i1 = j
        return i0, i1

    # -- 0x14000e440: insere entrada
    def _inserir(self, v: Viga, pos: int, ref: int, no: int, marca: int):
        e = Entrada(no, v.lista[ref].trecho, True, marca)
        if pos < 0:
            v.lista.append(e)
        else:
            v.lista.insert(pos, e)

    # -- 0x14000df10: nó X na viga (trecho k, ou −1 = viga toda)
    def inserir_no(self, v: Viga, k: int, X, marca=-1) -> int | None:
        if k < 0:
            i0, i1 = 0, len(v.lista) - 2
        else:
            i0, i1 = self.faixa(v, k)
        if i0 == -1 or i1 == -1:
            return None
        N = self.no(X)
        for j in range(i0, i1 + 1):
            a, b = v.lista[j].no, v.lista[j + 1].no
            if a == N or b == N:
                return N
            pa, pb = self.xy(a), self.xy(b)
            _, t = _proj_seg(X, pa, pb)
            if 0.0 <= t <= 1.0:
                self._inserir(v, j + 1, j, N, marca)
                return N
        # além das pontas: a mais próxima
        a, b = v.lista[0].no, v.lista[-1].no
        if N in (a, b):
            return N
        if _dist(X, self.xy(b)) <= _dist(X, self.xy(a)):
            self._inserir(v, -1, len(v.lista) - 2, N, marca)
        else:
            self._inserir(v, 0, 0, N, marca)
        return N

    # ------------------------------------------------------------------ etapas
    def gerar_nos_vigas(self):
        """0x14000d4d0 CExtMe::GerarNosVigas: um nó por ponto do DAT, entrada com o índice do ponto."""
        for v in self.vigas.values():
            v.lista = [Entrada(self.no(p), i) for i, p in enumerate(v.pontos)]

    def criar_no_ctr(self, malhas):
        """0x14000d740/0x14000d950 CriarNoCtr: ponta de contorno auxiliar (aresta tipo 7) vizinha de aresta de
        viga cuja ponta de face não coincide com ela → nó no cruzamento do eixo do trecho com a reta do
        contorno auxiliar, se cair dentro do trecho."""
        for arestas in malhas:
            n = len(arestas)
            for k, a in enumerate(arestas):
                if a["tipo"] != 7:
                    continue
                for ponta, P, Q in ((0, a["p0"], a["p1"]), (1, a["p1"], a["p0"])):
                    viz = arestas[(k - 1) % n] if ponta == 0 else arestas[(k + 1) % n]
                    if viz["tipo"] != 0 or viz["id"] not in self.vigas:
                        continue
                    v = self.vigas[viz["id"]]
                    idx, rev = viz["trecho"], False
                    if idx < 0:
                        idx, rev = -1 - idx, True
                    if idx >= len(v.pontos) - 1:
                        continue
                    lado = 1 if rev else 0
                    extremo = 1 - ponta
                    if rev:
                        extremo = 1 - extremo
                    face = v.faces[idx][lado] if idx < len(v.faces) else None
                    if face and _dist(face[extremo], P) < self.tol:
                        continue
                    A, B = v.pontos[idx], v.pontos[idx + 1]
                    X = _inter_retas(A, B, P, Q)
                    if X is None:
                        continue
                    _, t = _proj_seg(X, A, B)
                    if 0.0 <= t <= 1.0:
                        self.inserir_no(v, idx, X)

    def no_meio_inclinadas(self):
        """0x140011c70: viga inclinada (vtable +0x100) com < 3 pontos no DAT → nó no ponto médio dos nós 0 e 1
        (0x14000df10 com trecho 0 e marca −1; as cotas médias de PegarNoYMinMax 0x1400113b0 não entram na planta)."""
        for v in self.vigas.values():
            if v.inclinada and len(v.pontos) < 3 and len(v.pontos) >= 2:
                a, b = v.pontos[0], v.pontos[1]
                self.inserir_no(v, 0, ((a[0] + b[0]) * 0.5, (a[1] + b[1]) * 0.5), -1)

    def inter_pil2(self, pilares, ctraux_pontas=()):
        """0x14000ea00 GerarInterPil2 + 0x14000f100 InterceptarVV (ver contorno_laje.rede_vigas_tqs)."""
        def ligadas(w, outro):
            return any(c.get("ilista") == 0 and c.get("identobj") == outro
                       for no in self.vigas[w].cruz for c in (no or []))

        def nos_xy(w):
            return [self.xy(e.no) for e in self.vigas[w].lista]

        for pid, P in pilares.items():
            # 0x14000ea00 l.82: só vigas NÃO inclinadas (vtable +0x100 = 0) entram na lista do pilar
            # (INTERPIL2-SEM-INCLINADAS-001: NORTH Garagem 2 VR6 ganhava o P116 inserido em 623,2 que o TQS não tem)
            B = [w for w, v in self.vigas.items() if len(v.lista) >= 2 and not v.inclinada and any(
                c.get("ilista") == 13 and c.get("identobj") == pid for no in v.cruz for c in (no or []))]
            if len(B) != 2:
                continue
            for a, b in ((B[0], B[1]), (B[1], B[0])):
                if ligadas(b, a):
                    continue
                feito = False
                for ponta in (0, 1):
                    r = _interceptar(nos_xy(a), nos_xy(b), ponta, P)
                    if r is None:
                        continue
                    X = r[0]
                    va = self.vigas[a]
                    fim = va.lista[0].no if ponta == 0 else va.lista[-1].no
                    if any(_dist(self.xy(fim), q) < self.tol for q in ctraux_pontas):
                        continue  # 0x140015940: ponta de contorno auxiliar
                    N = self.no(X)
                    if N != fim:
                        # 0x14000e440 com param_6 = pilar: a entrada inserida guarda o pilar (+0x18, EUmApoio-3)
                        if ponta == 0:
                            va.lista.insert(0, Entrada(N, va.lista[0].trecho, True, pid))
                        else:
                            va.lista.append(Entrada(N, va.lista[-1].trecho, True, pid))
                    feito = True
                if feito:
                    continue
                for ponta in (0, 1):
                    r = _interceptar(nos_xy(b), nos_xy(a), ponta, P)
                    if r is None:
                        continue
                    X, j, modo = r
                    va = self.vigas[a]
                    N = self.no(X)
                    if modo == 0 and N not in (va.lista[j].no, va.lista[j + 1].no):
                        self._inserir(va, j + 1, j, N, pid)
                    elif modo == -1 and N != va.lista[-1].no:
                        va.lista.append(Entrada(N, va.lista[-1].trecho, True, pid))
                    elif modo == 1 and N != va.lista[0].no:
                        va.lista.insert(0, Entrada(N, va.lista[0].trecho, True, pid))
                    break

    def criar_no_npil(self, malhas):
        """0x140010ab0/0x140010f40 CriarNoNPil: aresta de viga vizinha de aresta de pilar com ângulo > 0,1° →
        nó na projeção do vértice comum no eixo do trecho, se a ≥ 2·b das duas pontas; se a aresta de pilar não
        passa pelo ponto (> 0,001), usa o cruzamento do eixo com ela quando a < 2·b."""
        for arestas in malhas:
            n = len(arestas)
            for k, a in enumerate(arestas):
                if a["tipo"] != 0 or a["id"] not in self.vigas:
                    continue
                for lado in (0, 1):
                    viz = arestas[(k - 1) % n] if lado == 0 else arestas[(k + 1) % n]
                    if viz["tipo"] != 13:
                        continue
                    if lado == 0:
                        ang = _angulo(viz["p0"], viz["p1"], a["p0"], a["p1"])
                        V = a["p0"]
                    else:
                        ang = _angulo(a["p0"], a["p1"], viz["p0"], viz["p1"])
                        V = a["p1"]
                    if ang <= 0.1:
                        continue
                    v = self.vigas[a["id"]]
                    idx = a["trecho"] if a["trecho"] >= 0 else -1 - a["trecho"]
                    if idx >= len(v.pontos) - 1:
                        continue
                    A, B = v.pontos[idx], v.pontos[idx + 1]
                    b2 = FATOR_NPIL * v.bw[idx]
                    X, _ = _proj_seg(V, A, B)
                    if _dist(A, X) < b2 or _dist(B, X) < b2:
                        continue
                    if LineString([viz["p0"], viz["p1"]]).distance(Point(X)) > 0.001:
                        Y = _inter_retas(A, B, viz["p0"], viz["p1"])
                        if Y is not None and _dist(X, Y) < b2:
                            X = Y
                    self.inserir_no(v, idx, X)

    def gerar_nos_faces2(self, pilares):
        """0x1400115a0 / 0x140011730 / 0x140011920 GerarNosFaces2: para cada pilar a que a viga não está ligada
        (objcruz 13), cada face de cada trecho que corta uma aresta do contorno do pilar → nó na projeção do
        cruzamento no eixo do trecho."""
        nascem = getattr(self, "nascem", {}) or {}
        for v in self.vigas.values():
            # 0x1400115a0 testa +0x4f0 == 0 (pelo serializador 0x140258380 seria m_vincvig.m_iveriffaces), mas o LDF do
            # TQS contradiz: MARQUISE 16_PAVTIPO V2 tem m_iveriffaces = 1 e recebe os nós de face (−587,5/−542,5/1833).
            # Filtro NÃO aplicado até fechar o que é o +0x4f0 no objeto da lista 0 do FXEXTME (27/11)
            if v.ficticia:
                continue
            for pid, P in pilares.items():
                if any(c.get("ilista") == 13 and c.get("identobj") == pid for no in v.cruz for c in (no or [])):
                    continue
                if pid in nascem and (NASCE_FORA_FACES2 == "todos" or nascem[pid] in NASCE_FORA_FACES2):
                    continue
                cs = list(P.exterior.coords)
                for k in range(len(v.pontos) - 1):
                    for face in (v.faces[k] if k < len(v.faces) else []):
                        if not face:
                            continue
                        for c0, c1 in zip(cs, cs[1:]):
                            Xf = _inter_segs(face[0], face[1], c0, c1)
                            if Xf is None:
                                continue
                            X, _ = _proj_seg(Xf, v.pontos[k], v.pontos[k + 1])
                            self.inserir_no(v, -1, X)


def _angulo(a0, a1, b0, b1):
    """Ângulo (graus) entre as direções a0→a1 e b0→b1 (FXEXTME 0x14032eae0)."""
    u = (a1[0] - a0[0], a1[1] - a0[1]); w = (b1[0] - b0[0], b1[1] - b0[1])
    nu, nw = math.hypot(*u), math.hypot(*w)
    if nu < 1e-12 or nw < 1e-12:
        return 0.0
    c = max(-1.0, min(1.0, (u[0] * w[0] + u[1] * w[1]) / (nu * nw)))
    return math.degrees(math.acos(c))


def _interceptar(nos_a, nos_b, ponta, P):
    from .contorno_laje import _interceptar_vv
    if len(nos_a) < 2 or len(nos_b) < 2:
        return None
    return _interceptar_vv(nos_a, nos_b, ponta, P)


# ---------------------------------------------------------------------- montagem a partir do DAT
# icodnasce dos pilares que nascem na planta e ficam fora do GerarNosFaces2. **Regra inferida** (não localizada no
# binário — provável contorno vazio na planta em 0x1401524f0/0x140151cd0): Técnico, PP25 (nasce sobre a parede
# 16711) não gera nó na viga 28972 no LDF; (2,), (2, 3) e “todos” dão o mesmo resultado no Garden B/Modelo; mantido
# (2, 3) = mesmo critério do FGREPLA 0x14001b590 para pilares que nascem (GFD 407a ∈ {2, 3}).
NASCE_FORA_FACES2: tuple = (2, 3)


def pilares_planta_cm(raiz_dat: dict, planta: str, ordem: list[str], nascem: dict | None = None,
                      engastes: dict | None = None) -> dict:
    """Todos os pilares com seção na planta (identobj → Polygon em cm) — o FXEXTME usa todos (inclusive
    tirantes e os que nascem); `grelha.pilares_grelha` filtra os que são apoio da grelha.
    `nascem` (opcional) recebe {identobj: icodnasce} dos pilares que nascem nesta planta.
    `engastes` (opcional) recebe {identobj: m_iengast da planta por aresta} — FXEXTME 0x14011f2f0/0x14011f3d0:
    lista da m_infopla2 da planta; se o tamanho difere do nº de pontos da poligonal, vale tudo 0."""
    from .sombra_pilares import secao_na_planta, estado
    out = {}
    for p in raiz_dat["objetos"].get(1, []):
        s = secao_na_planta(p, planta, ordem)
        if s is None:
            continue
        if nascem is not None and estado(p, planta, ordem) == "NAS":
            nascem[s["identobj"]] = p.get("icodnasce")
        if engastes is not None:
            lst = list((s.get("infopla") or {}).get(planta, {}).get("iengast") or [])
            engastes[s["identobj"]] = lst if len(lst) == len(s["polig"]) else [0] * len(s["polig"])
        pts = [tuple(q) for q in s["polig"]]
        if len(pts) > 1 and pts[0] == pts[-1]:
            pts = pts[:-1]
        if len(pts) < 3:
            continue
        P = Polygon(pts).buffer(0)
        if P.area > 0:
            out[s["identobj"]] = P
    return out


def rede_da_planta(dat: dict, pilares_cm: dict, nascem: dict | None = None, tol: float = TOL_NO) -> Rede:
    """Rede de nós do LDF da planta (todos os níveis: o FXEXTME 0x140012850 percorre todas as malhas do tipo 14,
    inclusive as de piso auxiliar e escada). tol = tolerancia_desfor(raiz do edifício)."""
    r = Rede(tol)
    r.nascem = nascem or {}
    r.pilares = pilares_cm
    r.dat_vigas = {o["identobj"]: o for o in dat["objetos"].get(0, [])}
    for o in dat["objetos"].get(0, []):
        if o["vincvig"].get("idesativado") or len(o["nos"]) < 2:
            continue
        pts = [(n["x"], n["y"]) for n in o["nos"]]
        faces, bw = [], []
        for i, n in enumerate(o["nos"][:-1]):
            cur = n.get("geovig") or o["geovig"]  # geovig do nó só para o seu trecho (como sombra_vigas/LDF)
            f = n.get("faces") or []
            faces.append([tuple(f[0]) if len(f) > 0 and f[0] else None, tuple(f[1]) if len(f) > 1 and f[1] else None])
            bw.append(cur["b"])
        r.vigas[o["identobj"]] = Viga(o["identobj"], pts, [n["objcruz"] for n in o["nos"]], faces, bw,
                                      inclinada=bool(o.get("inclinado")),
                                      ficticia=bool(o.get("ficticia")), ipisoaux=int(o.get("ipisoaux") or 0))
    m14 = (dat["objetos"].get(14) or [None])[0]
    malhas = []
    if m14:
        for mal in m14["malhas"]:
            P = mal["polig"]
            ar = []
            for i, bi in enumerate(mal["barras"]):
                b = m14["barras"][bi]
                tipo = {0: 0, 13: 13, 7: 7}.get(b.get("id1"), b.get("id1"))
                # tipo 14: id2 = índice da viga, id3 = trecho (−1 − trecho quando a aresta corre ao contrário)
                # p0/p1 como o FXEXTME (0x1400eef80): vértices inoi/inof da própria barra (orientação da barra,
                # que pode ser oposta ao sentido do contorno)
                V = m14.get("vertices") or []
                if 0 <= b.get("inoi", -1) < len(V) and 0 <= b.get("inof", -1) < len(V):
                    p0, p1 = tuple(V[b["inoi"]]), tuple(V[b["inof"]])
                else:
                    p0, p1 = tuple(P[i]), tuple(P[(i + 1) % len(P)])
                ar.append({"tipo": tipo, "id": b.get("id4"), "trecho": b.get("id3", 0), "barra": bi,
                           "id2": b.get("id2"), "p0": p0, "p1": p1})
            malhas.append(ar)
    ctraux = [tuple(p) for o in dat["objetos"].get(7, []) for p in (o["linha"][0], o["linha"][-1])]
    r.gerar_nos_vigas()
    r.criar_no_ctr(malhas)
    r.no_meio_inclinadas()
    r.inter_pil2(pilares_cm, ctraux)
    r.criar_no_npil(malhas)
    r.gerar_nos_faces2(pilares_cm)
    r.malhas = malhas
    return r


# ====================================================================== regras do FXEXTME portadas em 11/11
# (porte literal do decompilado; ver artifacts/edificio-dat/levantamento_tqs/porte_fxextme.md)

def cod_nasce(rede: Rede, pid, ipisoaux: int = 0) -> int:
    """0x14011f800 / CodNasceCarga 0x14011f6c0 (aproximação documentada): m_icodnasce do pilar se ele nasce nesta
    planta (rede.nascem), senão 0 (pilar contínuo = apoio). Com ``rede.pilaretes`` (pilaretes_planta) aplica a regra
    de pilarete do 0x14011f800 (cod_nasce_pilarete); ``ipisoaux`` = piso auxiliar da viga que pergunta (vtable +0xf0).
    Não portados: campo +0x368 do pilar e 0x14011fe40 (c == 2 → 0) — ver cod_nasce_carga."""
    try:
        c = int((rede.nascem or {}).get(pid, 0) or 0)
    except (TypeError, ValueError):
        c = 0
    pl = (getattr(rede, "pilaretes", None) or {}).get(pid)
    if pl is not None:
        return cod_nasce_pilarete(c, pl, ipisoaux)
    return c


def cod_nasce_pilarete(cod_secao: int, pilarete: dict | None, ipisoaux: int) -> int:
    """FXEXTME 0x14011f800 ("sobreposição +0x628/+0x62c"): P = pilar da seção (0x14011e8c0). Se P existe e
    P+0x628 (m_ipilarete, impresso como PLR em GravarGeoPilares 0x14001e7f0) ≠ 0: se a planta de P+0x1e8 (planasce,
    especulação) é a planta atual e P+0x62c (m_ipisoauxpilarete) == piso auxiliar da viga → 5 (apoio); senão
    P+0x310 (4º inteiro do PLR; tomado como m_icodnasce do pilar — especulação). Sem pilarete: o código da seção
    (+0x550). ``pilarete`` = {'nasce_aqui': bool, 'ipisoaux': int, 'cod310': int} (pilaretes_planta)."""
    if not pilarete:
        return cod_secao
    if pilarete.get("nasce_aqui") and int(pilarete.get("ipisoaux") or 0) == int(ipisoaux or 0):
        return 5
    return int(pilarete.get("cod310") or 0)


def cod_nasce_carga(cod_f800: int, tipo368: int = 0, sec544: int = 0, sec54c: int = 0,
                    fe40: bool = False) -> int:
    """FXEXTME 0x14011f6c0 CodNasceCarga: P+0x368 (enum impresso em GravarGeoPilares: 1 TRACAO, 2 COMPAT, 3 ESCORA,
    4 TIRANTE) ∈ {0, 3} → 0x14011f800 (``cod_f800``); == 2 → 1; outro: seção +0x544 ≠ 0 → 0; senão +0x54c ≠ 0 → 1,
    senão 0x14011f800. Resultado 2 e 0x14011fe40(…, 2) == 0 → 0 (``fe40`` = valor do 0x14011fe40: seção com pilar
    abaixo cujo +0x3f8 = 0, ou +0x418 ≠ 0). Os campos +0x544/+0x54c da seção não são lidos pelo leitor: o chamador
    os fornece."""
    if tipo368 in (0, 3):
        c = cod_f800
    elif tipo368 == 2:
        c = 1
    elif sec544 == 0:
        c = 1 if sec54c != 0 else cod_f800
    else:
        c = 0
    if c == 2 and not fe40:
        c = 0
    return c


def pilaretes_planta(raiz_dat: dict, planta: str, ordem: list[str]) -> dict:
    """{identobj da seção na planta: {'nasce_aqui', 'ipisoaux', 'cod310'}} dos pilares com m_ipilarete ≠ 0 (entrada
    de ``rede.pilaretes`` para cod_nasce)."""
    from .sombra_pilares import secao_na_planta
    out = {}
    for p in raiz_dat["objetos"].get(1, []):
        if not p.get("ipilarete"):
            continue
        s = secao_na_planta(p, planta, ordem)
        if s is None:
            continue
        out[s["identobj"]] = {"nasce_aqui": (p.get("planasce") or "").strip().upper() == planta.strip().upper(),
                              "ipisoaux": int(p.get("ipisoauxpilarete") or 0),
                              "cod310": int(p.get("icodnasce") or 0)}
    return out


def _igual_no(p, q, tol) -> bool:
    """0x1400f4ed0: |dx| < tol e |dy| < tol."""
    return abs(p[0] - q[0]) < tol and abs(p[1] - q[1]) < tol


def indice_no_dat(rede: Rede, w, p) -> int:
    """0x1400f3860: índice do nó do DAT da viga w igual a p (0x1400f4f40, tol = DESFOR +0x2cc); −1 se nenhum."""
    v = rede.vigas.get(w)
    if v is None:
        return -1
    for i, q in enumerate(v.pontos):
        if _igual_no(q, p, rede.tol_mod):
            return i
    return -1


def _ivinc(rede: Rede, w, k) -> int:
    """0x1401562b0: m_ivinc do nó k (DAT) da viga w."""
    o = rede.dat_vigas.get(w)
    try:
        return int(o["nos"][k].get("ivinc") or 0)
    except (TypeError, KeyError, IndexError):
        return 0


def pilar_apoio(rede: Rede, w, k):
    """0x1400f3740: percorre os objcruz do nó k da viga w; cada pilar (lista 13) existente na planta vira o
    resultado; devolve (True, pilar) no primeiro com CodNasceCarga ∈ {0, 4, 5}, senão (False, último pilar visto)."""
    v = rede.vigas.get(w)
    achado = None
    if v is None or not (0 <= k < len(v.cruz)):
        return False, None
    for c in v.cruz[k] or []:
        if c.get("ilista") != 13:
            continue
        pid = c.get("identobj")
        if pid not in rede.pilares:
            continue
        achado = pid
        if cod_nasce(rede, pid, v.ipisoaux) in (0, 4, 5):
            return True, pid
    return False, achado


def e_um_apoio(rede: Rede, v: Viga, idx: int):
    """0x14001bec0 EUmApoio: entrada original → 1º objcruz do nó do DAT: pilar (lista 13) → esse pilar (sem olhar
    codnasce); viga (lista 0) → nó da outra viga nas mesmas coordenadas e 0x1400f3740 nele; entrada inserida →
    pilar +0x18. None se não há."""
    e = v.lista[idx]
    if not e.inserido:
        cruz = v.cruz[e.trecho] if 0 <= e.trecho < len(v.cruz) else []
        if not cruz:
            return None
        c = cruz[0]
        if c.get("ilista") == 13:
            pid = c.get("identobj")
            return pid if pid in rede.pilares else None
        if c.get("ilista") == 0:
            w2 = c.get("identobj")
            if w2 not in rede.vigas or not (0 <= e.trecho < len(v.pontos)):
                return None
            j = indice_no_dat(rede, w2, v.pontos[e.trecho])
            if j == -1:
                return None
            return pilar_apoio(rede, w2, j)[1]
        return None
    if e.marca is None or e.marca == -1 or e.marca not in rede.pilares:
        return None
    return e.marca


def _dist_reta(s, e, p) -> float:
    """0x14032ec90: distância de p à reta s–e (0 se degenerada)."""
    a, b = e[1] - s[1], s[0] - e[0]
    c = e[0] * s[1] - s[0] * e[1]
    n = math.hypot(a, b)
    if abs(n) < 0.001:
        return 0.0
    return abs(a * p[0] + b * p[1] + c) / n


def _mesma_aresta(cs, P, tol) -> int:
    """0x14001d2e0: com 3 pontos na lista de interseção, 1 se algum par consecutivo está sobre a mesma aresta do
    polígono (distância à reta ≤ DESFOR e dentro do segmento, ou a < DESFOR de um vértice em x e y)."""
    from .percorrer_malha import _coords, _fora_seg
    if len(cs) != 3:
        return 0
    C = _coords(P)

    def perto(p, q):
        return abs(p[0] - q[0]) < tol and abs(p[1] - q[1]) < tol
    for m in (0, 1):
        p, q = cs[m], cs[m + 1]
        for t in range(len(C) - 1):
            s, e = C[t], C[t + 1]
            if _dist_reta(s, e, p) > tol:
                continue
            if _fora_seg(p, s, e) and not (perto(p, s) or perto(p, e)):
                continue
            if _dist_reta(s, e, q) <= tol:
                if not _fora_seg(q, s, e) or perto(q, s) or perto(q, e):
                    return 1
    return 0


def _faixa_corda(cs, P):
    """0x14001cbc0: par de pontos da lista que cerca P (teste de produto escalar com 0,01)."""
    n = len(cs)
    last = cs[n - 1]
    i = 0
    while i < n:
        q = cs[i]
        if (P[0] - q[0]) * (last[0] - P[0]) + (P[1] - q[1]) * (last[1] - P[1]) < -0.01:
            break
        i += 1
    lo = max(i - 1, 0)
    q = cs[lo]
    i = n
    while True:
        i -= 1
        if i <= lo:
            break
        s = cs[i]
        if not ((P[0] - q[0]) * (s[0] - P[0]) + (P[1] - q[1]) * (s[1] - P[1]) >= 0.01):
            break
    return lo, min(i + 1, n - 1)


def _meio_corda(rede: Rede, P, a, b):
    """0x14001c6d0: meio de a–b; se a ≠ b, meio da corda do pilar sobre a reta a→b prolongada de (largura + altura
    da caixa) para os dois lados (lista de interseção com tol DESFOR cheia)."""
    from .percorrer_malha import _lista_inter
    M = ((a[0] + b[0]) * 0.5, (a[1] + b[1]) * 0.5)
    d = _dist(a, b)
    if d < 0.001:  # 0x14032ee10 (DAT_14067dd30)
        return M
    u = ((b[0] - a[0]) / d, (b[1] - a[1]) / d)
    x0, y0, x1, y1 = P.bounds
    ext = abs(x1 - x0) + abs(y1 - y0)
    a2 = (a[0] - u[0] * ext, a[1] - u[1] * ext)
    b2 = (b[0] + u[0] * ext, b[1] + u[1] * ext)
    cs = _lista_inter(P, a2, b2, rede.tol_mod)
    if not cs:
        return M
    la, ha = _faixa_corda(cs, a)
    lb, hb = _faixa_corda(cs, b)
    lo, hi = min(la, lb), max(ha, hb)
    return ((cs[lo][0] + cs[hi][0]) * 0.5, (cs[lo][1] + cs[hi][1]) * 0.5)


def _marcar_grupo(rede: Rede, v: Viga, P, ini: int, fim: int):
    """0x14001c410."""
    L = v.lista
    if ini == fim or ini == 0:
        L[ini].apoio = True
        return
    if fim == len(L) - 1:
        L[fim].apoio = True
        return
    M = _meio_corda(rede, P, rede.xy(L[ini].no), rede.xy(L[fim].no))
    melhor, idx = 1e99, -1
    for t in range(ini, fim + 1):
        d = _dist(rede.xy(L[t].no), M)
        if d < melhor:
            melhor, idx = d, t
    if idx != -1:
        L[idx].apoio = True


def _marcar_run(rede: Rede, v: Viga, pid, i0: int, i1: int):
    """0x14001c120: divide o run [i0, i1] de entradas no mesmo pilar onde o segmento (nó do início do sub-run →
    nó k+1) corta o polígono em ≥ 3 pontos (lista 0x14014ead0 com tol DESFOR/5), salvo a exceção dos 3 pontos na
    mesma aresta (0x14001d2e0); cada sub-run recebe uma marca (0x14001c410)."""
    from .percorrer_malha import _lista_inter
    P = rede.pilares[pid]
    tol5 = rede.tol_mod / 5.0
    ini = k = i0
    while ini <= i1:
        if k == i1:
            _marcar_grupo(rede, v, P, ini, k)
            ini = k + 1
            continue
        a, b = rede.xy(v.lista[ini].no), rede.xy(v.lista[k + 1].no)
        cs = _lista_inter(P, a, b, tol5) if _dist(a, b) > 0 else []
        if len(cs) < 3:
            k += 1
            continue
        if not _mesma_aresta(cs, P, rede.tol_mod):
            _marcar_grupo(rede, v, P, ini, k)
            ini = k + 1
            k = ini  # (no TQS: segmento degenerado nó[ini]→nó[ini] e avanço; equivalente)
            continue
        k += 1


def marcar_apoios_viga(rede: Rede, v: Viga):
    """0x14001bd00 + 0x14001ce60/0x14001d060 para uma viga."""
    L = v.lista
    for e in L:
        e.apoio = False
    n = len(L)
    i = 0
    while i < n:
        pid = e_um_apoio(rede, v, i)
        j = i
        if pid is not None:
            while j < n - 1 and e_um_apoio(rede, v, j + 1) == pid:
                j += 1
            _marcar_run(rede, v, pid, i, j)
        i = j + 1
    # 0x14001ce60: pilar que nasce sobre a viga (0x14011f800 == 1) com mais de uma marca → fica a mais próxima do
    # centroide da seção (0x14001d060, `<` estrito)
    conta: dict = {}
    for i in range(n):
        pid = e_um_apoio(rede, v, i)
        if pid is not None and cod_nasce(rede, pid) == 1:
            conta[pid] = conta.get(pid, 0) + int(L[i].apoio)
    for pid, c in conta.items():
        if c <= 1:
            continue
        cen = rede.pilares[pid].centroid
        melhor, fica, idxs = 1e99, -1, []
        for i in range(n):
            if e_um_apoio(rede, v, i) == pid:
                d = _dist((cen.x, cen.y), rede.xy(L[i].no))
                if d < melhor:
                    melhor, fica = d, i
                idxs.append(i)
        if fica != -1:
            for i in idxs:
                if i != fica:
                    L[i].apoio = False


def marcar_apoios(rede: Rede):
    """0x14001bca0: marca de apoio (+0x1c) de todas as entradas de todas as vigas (GravarLdf roda duas vezes:
    antes de NormalizarLajes — alimenta ElimNosDeApoio — e depois, nas listas reduzidas)."""
    for v in rede.vigas.values():
        if v.lista:
            marcar_apoios_viga(rede, v)


# ---------------------------------------------------------------------- 0x14001d9b0 GerarNosDeAmarracao
def no_do_pilar_ldf(rede: Rede, poligono_cm):
    """Nó do pilar no LDF: primeiro nó da tabela global (ordem de criação, inclusive inseridos e eliminados) não
    fora do polígono (0x14032e6b0, tol +0x120 = DESFOR); senão o centroide de área (0x14032f120). Devolve (x, y)
    em cm; não altera a rede."""
    from .percorrer_malha import _coords, _fora_poligono
    C = _coords(poligono_cm)
    for p in rede.nos:
        if not _fora_poligono(C, p, rede.tol):
            return p
    c = poligono_cm.centroid
    return (c.x, c.y)


def nos_dos_pilares_ldf(rede: Rede, pilares: dict | None = None) -> dict:
    """0x14001d9b0 para todas as seções na ordem da lista 13: {seção: índice do nó}. Como no TQS, o nó criado no
    centroide de uma seção entra na tabela (0x14000b280) e vale para as seções seguintes."""
    out = {}
    for pid, P in (pilares if pilares is not None else rede.pilares).items():
        x = no_do_pilar_ldf(rede, P)
        out[pid] = rede.no(x)
    return out


# ---------------------------------------------------------------------- 0x1400f32e0 / GravarNoViga 0x140031a90
def classe_no(rede: Rede, w, k) -> int:
    """0x1400f32e0: classe do nó k (DAT) da viga w. 5 sem objcruz; 4 apoio; 3/1/2 por inclinação/m_ivinc da
    outra viga; m_ivinc deste nó; 0 / 5. O teste do campo +0x81c do nó da outra viga (seção de pilar) não é
    portado: o campo não é lido do DAT (vale −1)."""
    v = rede.vigas[w]
    cruz = v.cruz[k] if 0 <= k < len(v.cruz) else []
    if not cruz:
        return 5
    ok, a8 = pilar_apoio(rede, w, k)
    if ok:
        return 4
    p = v.pontos[k]
    v98 = None
    for c in cruz:
        w2 = c.get("identobj")
        if c.get("ilista") == 0 and w2 in rede.vigas:
            j = indice_no_dat(rede, w2, p)
            if j != -1 and _ivinc(rede, w2, j) == 1:
                v98 = w2
                break
    conta = 0
    for c in cruz:
        w2 = c.get("identobj")
        if c.get("ilista") != 0 or w2 not in rede.vigas:
            continue
        j = indice_no_dat(rede, w2, p)
        if j == -1:
            continue
        conta += 1
        ok2, p40 = pilar_apoio(rede, w2, j)
        if ok2 and (a8 is None or a8 == p40):
            return 4
        if v98 is None or w2 == v98:
            if v.inclinada:
                return 3
            if rede.vigas[w2].inclinada:
                return 1
            iv = _ivinc(rede, w2, j)
            if iv == 1:
                return 3
            if iv == 2:
                return 2
            ivs = _ivinc(rede, w, k)
            if ivs != 0:
                return ivs
    return 5 if conta == 0 else 0


_T20 = {"N": "N", "B": "N", "P": "P", "PE": "P", "RP": "RP", "AV": "AV", "AVE": "AV", "RV": "RV", "CV": "CV"}


def marcas_vigas_ldf(rede: Rede, estado: dict | None = None) -> dict:
    """GravarNoViga 0x140031a90 (viga não fictícia): marcas de cada entrada da lista da viga (usar depois de
    percorrer_malha.contornos_ldf, que faz a eliminação e a 2ª marcação de apoio).
    Devolve {identobj: [[token, ...] por entrada]}, token = {"no": índice do nó (LDF = no+1), "marca": 'N' | 'B' |
    'P' | 'PE' | 'RP' | 'AV' | 'AVE' | 'RV' | 'CV', "ref": seção do pilar / identobj da outra viga / None,
    "alav": bool (sufixo ALAV)}. A numeração P/V do LDF (0x140023530 / 0x140036110) fica com o chamador.
    Não portado: fila de pontas de inclinada (0x140036030) e filtro de trecho da planta (0x1400fb410).
    ``estado`` (opcional) recebe {identobj: [[texto +0x20, objeto +0x28] por entrada]}: o texto que o GravarNoViga
    grava na entrada (strings do .rdata do FXEXTME: 'N' — também nas pontas, exceto no ramo de viga ausente, que grava
    'B' —, 'P' para P e PE, 'RP', 'AV' para AV e AVE, 'RV', 'CV'; '' se nada foi gravado) e o pilar gravado em +0x28
    (zerado no início de cada entrada; posto no ramo de pilar do 1º objcruz das classes 0/5, no objcruz de pilar das
    classes 1/2/4 e no pilar-apoio da viga cruzada da classe 4; nunca nas entradas inseridas). Usado por
    trecho_dimensao (0x140034a00)."""
    out = {}
    for w, v in rede.vigas.items():
        L = v.lista
        o = rede.dat_vigas.get(w) or {}
        vinc = o.get("vincvig") or {}
        ult = len(L) - 1
        alav_viga = bool(vinc.get("ialavancaini") or vinc.get("ialavancafin"))
        res = []
        est_v = []
        for idx, e in enumerate(L):
            base = "B" if idx in (0, ult) else "N"
            E = (idx == 0 and vinc.get("iengastini")) or (idx == ult and vinc.get("iengastfin"))
            tok = []
            st = ["", None]
            est_v.append(st)

            def put(m, ref=None, alav=False, t20=None):
                tok.append({"no": e.no, "marca": m, "ref": ref, "alav": bool(alav)})
                st[0] = t20 or _T20[m]
            if e.inserido:
                pid = e.marca if e.marca not in (None, -1) and e.marca in rede.pilares else None
                if not e.apoio or pid is None:
                    put(base)
                else:
                    c = cod_nasce(rede, pid, v.ipisoaux)
                    if c in (0, 4, 5):
                        put("PE" if E else "P", pid)
                    elif c == 1:
                        put("RP", pid)
                    else:  # 2, 3: N/B (+ nº do pilar se 3)
                        put(base, pid if c == 3 else None)
                res.append(tok)
                continue
            k = e.trecho
            if not (0 <= k < len(v.pontos)):
                res.append(tok)
                continue
            cls = classe_no(rede, w, k)
            cruz = v.cruz[k] or []
            if cls in (0, 5):
                if not cruz:
                    put(base)
                elif cruz[0].get("ilista") == 13:
                    pid = cruz[0].get("identobj")
                    st[1] = pid
                    if pid in rede.pilares and cod_nasce(rede, pid, v.ipisoaux) == 1:
                        put("RP", pid)
                    else:
                        put(base)
                else:
                    put(base)
                res.append(tok)
                continue
            escrito = False
            for c in cruz:
                alav = bool(c.get("ialavanca"))
                ref = c.get("identobj")
                if c.get("ilista") == 13:
                    if cls == 3:
                        continue
                    escrito = True
                    st[1] = ref
                    if not e.apoio or ref not in rede.pilares:
                        if len(cruz) == 1 or cls == 4:
                            put(base)
                        continue
                    put(("PE" if E else "P") if cls == 4 else "RP", ref, alav)
                    if cls == 4:
                        break
                    continue
                if ref not in rede.vigas:  # outra viga ausente da planta (vtable +0x168): N/B no ramo RV/CV
                    if cls in (1, 2):
                        put(base, t20=base)
                    continue
                e8 = indice_no_dat(rede, ref, v.pontos[k])
                if cls == 4:
                    if escrito:
                        continue
                    escrito = True
                    if e8 != -1:
                        ok, pid = pilar_apoio(rede, ref, e8)
                        if ok:
                            st[1] = pid
                            if e.apoio and pid in rede.pilares:
                                put("PE" if E else "P", pid, alav)
                                break
                            put(base)
                        continue
                    # e8 == −1: o TQS cai no ramo genérico (LAB_1400327f4)
                if cls == 3:
                    if e8 != -1 and (_ivinc(rede, ref, e8) == 1 or v.inclinada):
                        put("AVE" if E else "AV", ref)
                    continue
                if alav_viga and e8 != -1 and classe_no(rede, ref, e8) == 4:
                    continue
                put("RV" if cls == 1 else "CV", ref)
            res.append(tok)
        out[w] = res
        if estado is not None:
            estado[w] = est_v
    return out


# ---------------------------------------------------------------------- vão (NumVao) e TestarFuros
def _faces_validas(rede: Rede, w, k) -> bool:
    """Nó com faces válidas (+0x608/+0x60c ≠ −1 no TQS; aqui: faces 0 e 1 do nó presentes no DAT)."""
    o = rede.dat_vigas.get(w)
    try:
        f = o["nos"][k].get("faces") or []
        return len(f) > 1 and bool(f[0]) and bool(f[1])
    except (TypeError, KeyError, IndexError):
        return False


def num_vao(rede: Rede, w, k: int) -> int:
    """0x1400f38e0 NumVao: nº do vão do trecho k — conta, nos nós 1..k (k = n−1 → n−2) cujo nó anterior tem
    faces, os nós com pilar CodNasceCarga ∈ {0, 4, 5} ou com viga cuja ponta tem m_ivinc = 1 (este nó com
    m_ivinc ∉ {1, 2})."""
    v = rede.vigas[w]
    n = len(v.pontos)
    k2 = k - 1 if k == n - 1 else k
    conta = 1
    for j in range(1, k2 + 1):
        if not _faces_validas(rede, w, j - 1):
            continue
        for c in v.cruz[j] or []:
            ref = c.get("identobj")
            if c.get("ilista") == 13:
                if ref in rede.pilares and cod_nasce(rede, ref) in (0, 4, 5):
                    conta += 1
                    break
            elif c.get("ilista") == 0 and ref in rede.vigas:
                if _ivinc(rede, w, j) not in (1, 2):
                    e = indice_no_dat(rede, ref, v.pontos[j])
                    if e != -1 and _ivinc(rede, ref, e) == 1:
                        conta += 1
                        break
    return conta


def extremos_vao(rede: Rede, w, nv: int):
    """0x1400f3be0: (primeiro, último) nó do DAT com NumVao == nv (último = n−1 → n−2)."""
    n = len(rede.vigas[w].pontos)
    a = b = -1
    for j in range(n):
        if num_vao(rede, w, j) == nv:
            if a == -1:
                a = j
            b = j
        elif a != -1:
            break
    if b == n - 1:
        b -= 1
    return a, b


def _laje_da_malha(dat: dict, k) -> int:
    """0x1400cc920: índice da laje com m_idmalha == k (−1)."""
    for i, l in enumerate(dat["objetos"].get(2, [])):
        if l.get("idmalha") == k:
            return i
    return -1


def malha_do_furo(dat: dict, furo: dict) -> int:
    """Malha do furo (+0x4c no TQS, não serializado no nosso leitor): a menor malha do tipo 14 com laje que contém
    o ponto representativo do furo (aproximação documentada); −1 se nenhuma."""
    from shapely.geometry import Polygon as _Pg
    m14 = (dat["objetos"].get(14) or [None])[0]
    pts = [tuple(p) for p in furo.get("polig") or []]
    if not m14 or len(pts) < 3:
        return -1
    F = _Pg(pts).buffer(0)
    if F.is_empty:
        return -1
    q = F.representative_point()
    com_laje = {l.get("idmalha") for l in dat["objetos"].get(2, [])}
    melhor, k = None, -1
    for i, mal in enumerate(m14["malhas"]):
        if i not in com_laje or len(mal.get("polig") or []) < 3:
            continue
        M = _Pg(mal["polig"]).buffer(0)
        if M.contains(q) and (melhor is None or M.area < melhor):
            melhor, k = M.area, i
    return k


def testar_furos(rede: Rede, dat: dict, contornos: dict | None = None):
    """0x1400382f0 TestarFuros: 0x140038340/0x140038480 (laje à esquerda/direita de cada entrada pelos contornos
    de laje) e 0x1400385e0/0x1400386e0/0x140038aa0 (distância mínima de vértice de furo da malha ao segmento da
    entrada, pé dentro do segmento e d ≤ 0,2·L do vão)."""
    from .percorrer_malha import _fora_seg, _pe
    contornos = rede.contornos if contornos is None else contornos
    for v in rede.vigas.values():
        for e in v.lista:
            e.laje_esq = e.laje_dir = -1
            e.dist_furo = 0.0
    furos = dat["objetos"].get(4, [])
    if not furos:
        return
    for k, cont in contornos.items():
        cont = cont[0] if isinstance(cont, tuple) else cont
        n = len(cont)
        for i in range(n):
            if cont[i][1] <= 0:
                continue
            a, b = cont[i][0], cont[(i + 1) % n][0]
            for v in rede.vigas.values():
                L = v.lista
                for j in range(len(L) - 1):
                    if L[j].no == a and L[j + 1].no == b:
                        L[j].laje_esq = k
                    elif L[j].no == b and L[j + 1].no == a:
                        L[j].laje_dir = k
    fmalha = [(malha_do_furo(dat, f), f) for f in furos]
    for w, v in rede.vigas.items():
        L = v.lista
        for j in range(len(L) - 1):
            for k in (L[j].laje_esq, L[j].laje_dir):
                if k < 0:
                    continue
                A, B = rede.xy(L[j].no), rede.xy(L[j + 1].no)
                a, b = extremos_vao(rede, w, num_vao(rede, w, L[j].trecho))
                if a < 0 or b + 1 >= len(v.pontos):
                    continue
                Lv = _dist(v.pontos[a], v.pontos[b + 1])
                for km, f in fmalha:
                    if km != k:
                        continue
                    for V in f.get("polig") or []:
                        F = _pe(A, B, V)
                        if _fora_seg(F, A, B):
                            continue
                        d = _dist(F, V)
                        if d <= Lv * 0.2 and (L[j].dist_furo == 0.0 or d < L[j].dist_furo):
                            L[j].dist_furo = d


def _passo_n(estado_v, j) -> int:
    """FXEXTME 0x140034c50 (entrada j com texto 'N'): j == 0 → 0; j ≥ len − 1 → 0; senão procura para a frente, entre
    as entradas seguidas com o mesmo objeto +0x28 da entrada j, uma com texto 'P' → −1; senão para trás (a partir de
    j − 1, mesmo objeto) uma 'P' → +1; nenhuma → 0."""
    n = len(estado_v)
    if j == 0 or not j < n - 1:
        return 0
    obj = estado_v[j][1]
    k = j
    while True:
        k += 1
        if k >= n or estado_v[k][1] != obj:
            break
        if estado_v[k][0] == "P":
            return -1
    k = j
    while True:
        k -= 1
        if k < 0 or estado_v[k][1] != obj:
            return 0
        if estado_v[k][0] == "P":
            return 1


def trecho_dimensao(rede: Rede, w, j: int, estado_v) -> int:
    """FXEXTME 0x140034a00 (GravarDimVigas 0x140033230 l.157): trecho do DAT cuja geometria/INE/INF vale para a
    entrada j da lista da viga. t = novig da entrada (n−1 → n−2, n = nós do DAT). Só muda se o texto +0x20 da
    entrada é 'N' ou 'P' e o objeto +0x28 não é nulo (``estado_v`` = estado[w] de marcas_vigas_ldf):
    - 'N': passo = 0x140034c50 (_passo_n); 0 → t;
    - 'P': t ≥ n − 2 → t; j ≥ len − 1 → t; a entrada j+1 tem de ter texto 'N' (senão t); passo = +1;
    anda k = j + passo, j + 2·passo, … enquanto as entradas têm o mesmo objeto +0x28; na 1ª diferente devolve o novig
    dela se passo < 1, ou o novig da ÚLTIMA igual se passo ≥ 1 (sem o ajuste n−1 → n−2); saiu da lista → t.
    Novig de entrada inserida = Entrada.trecho (o +4 do TQS)."""
    v = rede.vigas[w]
    L = v.lista
    n = len(v.pontos)
    t = L[j].trecho
    if t == n - 1:
        t -= 1
    txt, obj = estado_v[j]
    if txt not in ("N", "P") or obj is None:
        return t
    if txt == "N":
        passo = _passo_n(estado_v, j)
        if passo == 0:
            return t
    else:
        if t >= n - 2 or j >= len(L) - 1 or estado_v[j + 1][0] != "N":
            return t
        passo = 1
    k = j
    while True:
        i = k + passo
        if i < 0 or i > len(L) - 1:
            return t
        if estado_v[i][1] != obj:
            return L[i].trecho if passo < 1 else L[k].trecho
        k = i


def trecho_da_planta(v_n_pontos: int, k: int, pertence) -> bool:
    """FXEXTME 0x1400fb410 (entrada original) / 0x1400fb490 (inserida: só ``pertence(k)``): o trecho k (k < n − 1) ou
    o k − 1 (k > 0) pertence à planta — 0x1400fb490 = FUN_1400995a0(modelo, planta, RGA do geovig do trecho
    (0x140135280)). ``pertence(k)`` fornece esse teste (o RGA/região do geovig não é interpretado aqui; nos
    edifícios sem região, sempre True)."""
    if k < v_n_pontos - 1 and pertence(k):
        return True
    return k > 0 and bool(pertence(k - 1))


def limites_colaborante_furos(rede: Rede, dat: dict, contornos: dict | None = None, *,
                              ajuste_np: bool = False) -> dict:
    """TestarFuros + GravarDimVigas 0x140033230 (1º campo do INE): {identobj: {trecho do DAT: largura em m}} com o
    limite d' da largura colaborante imposto pelos furos: d' = 2·d com laje dos dois lados (0x1400cc920 ≥ 0), d +
    b_w/2 com um lado só; só com mesa ativa (ibcolab do inervig do nó; nó sem inervig = 1). O INE do TQS é
    min(limite não nulo do inervig, d'): o chamador aplica min(seu limite, d'). Trecho = trecho da entrada (n−1 →
    n−2). ``ajuste_np=True``: trecho = trecho_dimensao (0x140034a00, marcas N/P com objeto de apoio; usa o estado
    de marcas_vigas_ldf) — o literal do GravarDimVigas. Várias entradas no mesmo trecho → mínimo."""
    testar_furos(rede, dat, contornos)
    estado: dict = {}
    if ajuste_np:
        marcas_vigas_ldf(rede, estado)
    out: dict = {}
    for w, v in rede.vigas.items():
        o = rede.dat_vigas.get(w) or {}
        nos = o.get("nos") or []
        n = len(v.pontos)
        L = v.lista
        for j in range(len(L) - 1):
            d = L[j].dist_furo
            if d == 0.0:
                continue
            if ajuste_np and w in estado:
                t = trecho_dimensao(rede, w, j, estado[w])
            else:
                t = L[j].trecho
                if t == n - 1:
                    t -= 1
            if not (0 <= t < len(nos)):
                continue
            iner = nos[t].get("inervig")
            ib = int(iner.get("ibcolab") or 0) if iner else 1
            if ib == 0:
                continue
            if _laje_da_malha(dat, L[j].laje_esq) < 0 or _laje_da_malha(dat, L[j].laje_dir) < 0:
                dl = d + (v.bw[t] if t < len(v.bw) else 0.0) * 0.5
            else:
                dl = 2.0 * d
            m = dl / 100.0
            cur = out.setdefault(w, {}).get(t)
            out[w][t] = m if cur is None else min(cur, m)
    return out


def _trecho_da_entrada(rede: Rede, w, v, j: int) -> int:
    """Trecho do DAT a que pertence a entrada j → j+1 da lista da viga: o do ponto médio da entrada
    (trecho_do_ponto, 0x1400f6240). O campo ``trecho`` da entrada fica defasado quando a eliminação de nós
    (0x140019240) troca um nó do DAT por outro (Modelo Programa, tipo, viga 82: entradas (20, 18) e (18, 16) com
    trecho 0 e 0 — o trecho 1 ficava sem laje e perdia a mesa); só serve de reserva."""
    L = v.lista
    a, b = rede.xy(L[j].no), rede.xy(L[j + 1].no)
    t = trecho_do_ponto(rede, w, ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2))
    if t < 0:
        t = L[j].trecho
        if t == len(v.pontos) - 1:
            t -= 1
    return t


def lajes_por_trecho(rede: Rede, contornos: dict | None = None) -> dict:
    """Laje à esquerda/direita de cada trecho do DAT ({identobj: {trecho: [malha_esq, malha_dir]}}, −1 = sem laje),
    pela regra do 0x140038340/0x140038480 (aresta de viga a → b do contorno de laje k: entrada (a, b) → esquerda = k;
    (b, a) → direita = k). É o dado que o FGREFOR lê por trecho (0x140079a20 ILEVIG / 0x140079ce0 ILDVIG) para a
    mesa colaborante. Calculado sempre (o TestarFuros do FXEXTME só roda com furos, mas a tabela do DFR existe em
    toda planta). Trecho = trecho da entrada (n−1 → n−2); várias entradas no trecho → a 1ª com laje em cada lado."""
    contornos = rede.contornos if contornos is None else contornos
    lado: dict = {}
    for k, cont in contornos.items():
        cont = cont[0] if isinstance(cont, tuple) else cont
        n = len(cont)
        for i in range(n):
            if cont[i][1] <= 0:
                continue
            lado[(cont[i][0], cont[(i + 1) % n][0])] = k
    out: dict = {}
    for w, v in rede.vigas.items():
        L = v.lista
        for j in range(len(L) - 1):
            t = _trecho_da_entrada(rede, w, v, j)
            if t < 0:
                continue
            par = out.setdefault(w, {}).setdefault(t, [-1, -1])
            ke = lado.get((L[j].no, L[j + 1].no), -1)
            kd = lado.get((L[j + 1].no, L[j].no), -1)
            if par[0] < 0 and ke >= 0:
                par[0] = ke
            if par[1] < 0 and kd >= 0:
                par[1] = kd
    return out


def lajes_por_entrada(rede: Rede, contornos: dict | None = None) -> dict:
    """Como o FGREFOR guarda: ILEVIG/ILDVIG (0x140079a20/0x140079ce0) são indexados pelo NÓ da viga na lista do
    FGREFOR (registro início[v] + k − 1, 0x4e bytes) — uma laje esquerda/direita por ENTRADA do LDF, não por trecho
    do DAT. Devolve {identobj: {trecho do DAT: [(ponto_a, ponto_b, malha_esq, malha_dir), ...]}} (cm), na ordem."""
    contornos = rede.contornos if contornos is None else contornos
    lado: dict = {}
    for k, cont in contornos.items():
        cont = cont[0] if isinstance(cont, tuple) else cont
        n = len(cont)
        for i in range(n):
            if cont[i][1] <= 0:
                continue
            lado[(cont[i][0], cont[(i + 1) % n][0])] = k
    out: dict = {}
    for w, v in rede.vigas.items():
        L = v.lista
        for j in range(len(L) - 1):
            t = _trecho_da_entrada(rede, w, v, j)
            if t < 0:
                continue
            ke = lado.get((L[j].no, L[j + 1].no), -1)
            kd = lado.get((L[j + 1].no, L[j].no), -1)
            out.setdefault(w, {}).setdefault(t, []).append((rede.xy(L[j].no), rede.xy(L[j + 1].no), ke, kd))
    return out


# ---------------------------------------------------------------------- BURACO 0x14003d430
def _exc_trechos(o: dict) -> list:
    """Excentricidade efetiva (geovig +0x10) por trecho (0x1400f8f80)."""
    g0 = o.get("geovig") or {}
    out = []
    for n in (o.get("nos") or [])[:-1]:
        # geovig do nó vale só para o seu trecho; sem ele, o da viga (LDF ROQ1 1oPAV V71: S3 EXC 7.49, S4 sem EXC)
        cur = n.get("geovig") or g0
        out.append(float(cur.get("exc") or 0.0))
    return out


def trecho_do_ponto(rede: Rede, w, P) -> int:
    """0x1400f6240: trecho da viga mais próximo de P cujo pé cai dentro do trecho (ou a 0,01 de uma ponta; no 1º/
    último trecho, a b/2 + 0,01 da ponta externa); −1 se nenhum."""
    from .percorrer_malha import _fora_seg, _pe
    v = rede.vigas[w]
    nt = len(v.pontos) - 1
    melhor, res = 1e99, -1
    for k in range(nt):
        A, B = v.pontos[k], v.pontos[k + 1]
        F = _pe(A, B, P)
        cand = (not _fora_seg(F, A, B)) or _dist(A, F) <= 0.01 or _dist(B, F) <= 0.01
        if not cand and (k == 0 or k == nt - 1):
            tb = (v.bw[k] if k < len(v.bw) else 0.0) * 0.5 + 0.01
            cand = _dist(F, A) <= tb if k == 0 else _dist(F, B) <= tb
        if cand:
            Lk, d = _dist(A, B), _dist(P, F)
            if Lk >= 0.01 and d < melhor - 0.01:
                melhor, res = d, k
    return res


def buracos_ldf(rede: Rede, dat: dict, contornos: dict | None = None) -> list:
    """GravarGeolajes 0x14001efa0 → 0x14003d430: “Buracos ficticios - laje dentro de laje”. Para cada malha do tipo
    14 com malha-pai (0x1400f0cc0 “LerPai”) que tem laje (0x1400cc920) e |área| ≥ 10 (cm²): sem excentricidade em
    nenhuma viga do contorno (0x14003d4c0) → {"malha", "nos": índices de nó (fechado)}; senão (0x14003d6b0) →
    {"malha", "pontos": coordenadas}: nó para entrada não-viga; entrada de viga → trecho do meio da aresta
    (0x1400f6240) e, com faces válidas, as 2 pontas da polilinha +0x5b8 (“BurEix” = faces[2] do nó) orientadas no
    sentido do contorno; senão o nó. Ponto já presente não entra (0x14003dc50, tol 0,001 — tolerância de
    0x14011c420 não lida); fecha repetindo o 1º."""
    m14 = (dat["objetos"].get(14) or [None])[0]
    if not m14:
        return []
    contornos = rede.contornos if contornos is None else contornos
    com_laje = {l.get("idmalha") for l in dat["objetos"].get(2, [])}
    out = []
    for k, mal in enumerate(m14["malhas"]):
        pai = mal.get("imalhapai", -1)
        if pai is None or pai < 0 or pai not in com_laje:
            continue
        P = mal.get("polig") or []
        A = 0.5 * sum(P[i][0] * P[(i + 1) % len(P)][1] - P[(i + 1) % len(P)][0] * P[i][1] for i in range(len(P)))
        if abs(A) < 10.0:
            continue
        cont = contornos.get(k)
        cont = cont[0] if isinstance(cont, tuple) else cont
        if not cont:
            continue
        exc = any(t > 0 and t in rede.dat_vigas and any(x != 0.0 for x in _exc_trechos(rede.dat_vigas[t]))
                  for _, t, *_r in cont)
        if not exc:
            out.append({"malha": k, "nos": [c[0] for c in cont] + [cont[0][0]]})
            continue
        pts: list = []

        def add(p):
            if not any(abs(p[0] - q[0]) < 0.001 and abs(p[1] - q[1]) < 0.001 for q in pts):
                pts.append((float(p[0]), float(p[1])))
        n = len(cont)
        for i in range(n):
            no, t = cont[i][0], cont[i][1]
            p = rede.xy(no)
            if t <= 0 or t not in rede.vigas:
                add(p)
                continue
            q = rede.xy(cont[(i + 1) % n][0])
            k2 = trecho_do_ponto(rede, t, ((p[0] + q[0]) * 0.5, (p[1] + q[1]) * 0.5))
            if k2 < 0 or not _faces_validas(rede, t, k2):
                add(p)
                continue
            lin = (rede.dat_vigas[t]["nos"][k2].get("faces") or [[], [], []])[2]
            if not lin:
                add(p)
                continue
            p1, p2 = tuple(lin[0]), tuple(lin[-1])
            if (q[0] - p[0]) * (p2[0] - p1[0]) + (q[1] - p[1]) * (p2[1] - p1[1]) < 0.0:
                p1, p2 = p2, p1
            add(p1)
            add(p2)
        if pts:
            pts.append(pts[0])
        out.append({"malha": k, "pontos": pts})
    return out


# ---------------------------------------------------------------------- 0x14000caa0 MarcarVigas
def marcar_vigas_3d(dat: dict, tol: float = TOL_NO) -> set:
    """0x14000caa0 CExtMe::MarcarVigas: identobj das vigas “3D” (só usadas para cotas no TQS): (a) par de vigas com
    caixas sobrepostas (tol DESFOR) com um trecho de 2 pontas coincidentes, ou 1 coincidente e ipisoaux diferente;
    (b) inclinadas, fictícias ou de piso auxiliar; (c) se houve alguma: viga com objcruz para uma marcada e vigas
    das malhas de lajes inclinadas. Caixa = envoltória dos nós (o TQS usa o m_range)."""
    vs = [o for o in dat["objetos"].get(0, []) if len(o.get("nos") or []) >= 2]
    pts = {o["identobj"]: [(n["x"], n["y"]) for n in o["nos"]] for o in vs}
    marc: set = set()
    lista: list = []

    def caixa(w):
        xs = [p[0] for p in pts[w]]; ys = [p[1] for p in pts[w]]
        return min(xs), min(ys), max(xs), max(ys)

    def sobre(a, b):
        return not (a[2] + tol < b[0] or b[2] + tol < a[0] or a[3] + tol < b[1] or b[3] + tol < a[1])
    for i in range(len(vs) - 1):
        wi = vs[i]["identobj"]
        if wi in marc:
            continue
        achou = False
        for j in range(i + 1, len(vs)):
            wj = vs[j]["identobj"]
            if wj in marc or not sobre(caixa(wi), caixa(wj)):
                continue
            Pi, Pj = pts[wi], pts[wj]
            for f in range(len(Pi) - 1):
                for d in range(len(Pj) - 1):
                    c = sum(_igual_no(x, y, tol) for x, y in ((Pi[f], Pj[d]), (Pi[f + 1], Pj[d + 1]),
                                                              (Pi[f], Pj[d + 1]), (Pi[f + 1], Pj[d])))
                    if c == 1 and int(vs[i].get("ipisoaux") or 0) != int(vs[j].get("ipisoaux") or 0):
                        c = 2
                    if c == 2:
                        achou = True
                        marc.update((wi, wj))
                        lista += [wi, wj]
                        break
                if achou:
                    break
            if achou:
                break
    for o in vs:
        if o["identobj"] not in marc and (o.get("inclinado") or int(o.get("ipisoaux") or 0) != 0):
            marc.add(o["identobj"])
            lista.append(o["identobj"])
    if lista:
        for o in vs:
            if o["identobj"] in marc:
                continue
            if any(c.get("ilista") == 0 and c.get("identobj") in lista for n in o["nos"] for c in n["objcruz"]):
                marc.add(o["identobj"])
        m14 = (dat["objetos"].get(14) or [None])[0]
        if m14:
            for l in dat["objetos"].get(2, []):
                k = l.get("idmalha")
                if not l.get("ilajeinc") or k is None or not (0 <= k < len(m14["malhas"])):
                    continue
                for bi in m14["malhas"][k]["barras"]:
                    b = m14["barras"][bi]
                    if b.get("id1") == 0 and b.get("id4") in pts:
                        marc.add(b["id4"])
    return marc
