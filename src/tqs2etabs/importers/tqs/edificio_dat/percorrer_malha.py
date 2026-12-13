"""Contorno de laje do LDF — porte literal do FXEXTME `PercorrerMalha` (0x1400129a0) e rotinas chamadas
(decompilação REA/Ghidra; endereços citados em cada função).

Saída por malha do tipo 14: lista de entradas (nó, tipo, aux) — como a lista `+0x1c8` do FXEXTME
(0x140013780): tipo > 0 viga, tipo < 0 pilar (−1 − pilar), tipo 0 com aux −3 = livre (LIV). A aresta sai do
nó de cada entrada para o nó da entrada seguinte. Conferência: `scripts/edificio_dat/comparar_malha_ldf.py`.
"""
from __future__ import annotations

import math

from shapely.geometry import LineString, Point, Polygon

from .rede_ldf import Rede, _dist, _proj_seg

LIV = -3

EPS = 0.001     # DAT_14067dd30
EPS_PAR = 0.01  # DAT_14067dd40 (retas paralelas, 0x14032d810)
ORIENTACAO_CCW = True  # sentido dos vértices da seção do pilar no FXEXTME (afeta só 0x14014ff40)


def _coords(P: Polygon):
    """Polilinha fechada (último = primeiro) da seção, como o FXEXTME a recebe (0x1401524f0)."""
    c = list(P.exterior.coords)
    if P.exterior.is_ccw != ORIENTACAO_CCW:
        c = c[::-1]
    return c


def _fora_seg(p, s, e):
    """0x14032d610: 1 se p (já sobre a reta s–e) cai fora do segmento; 0 se dentro ou numa ponta (EPS)."""
    if not ((abs(p[0] - s[0]) >= EPS or abs(p[1] - s[1]) >= EPS)
            and (abs(p[0] - e[0]) >= EPS or abs(p[1] - e[1]) >= EPS)):
        return 0
    dx, dy = abs(e[0] - s[0]), abs(e[1] - s[1])
    r = 0
    if dx <= dy:
        if dy < EPS:
            r = 1
        if (e[1] - p[1]) * (p[1] - s[1]) < 0:
            r = 1
    else:
        if dx < EPS:
            r = 1
        if (e[0] - p[0]) * (p[0] - s[0]) < 0:
            r = 1
    return r


def _reta(p, q):
    """0x140335300: A x + B y + C = 0."""
    return q[1] - p[1], p[0] - q[0], q[0] * p[1] - p[0] * q[1]


def _inter_retas_tqs(l1, l2):
    """0x14032d810: None se paralelas (normais iguais/opostas a EPS_PAR)."""
    a1, b1, c1 = l1
    a2, b2, c2 = l2
    n1, n2 = math.hypot(a1, b1), math.hypot(a2, b2)
    if n1 == 0 or n2 == 0:
        return None
    if abs(b1 / n1 - b2 / n2) < EPS_PAR and abs(a1 / n1 - a2 / n2) < EPS_PAR:
        return None
    if abs(b1 / n1 + b2 / n2) < EPS_PAR and abs(a1 / n1 + a2 / n2) < EPS_PAR:
        return None
    det = b2 * a1 - a2 * b1
    if det == 0:
        return None
    return ((c2 * b1 - c1 * b2) / det, (a2 * c1 - c2 * a1) / det)


def _pe(s, e, p):
    """0x14032e020: pé da perpendicular de p sobre a reta s–e (p se degenerado)."""
    a, b, c = _reta(s, e)
    x = _inter_retas_tqs((a, b, c), (-b, a, -(-b) * p[0] - a * p[1]))
    return p if x is None else x


def _perto(p, q, tol):
    return abs(p[0] - q[0]) <= tol and abs(p[1] - q[1]) <= tol


def _longe(p, q, tol):
    """Teste “tol <= d && d != tol” do 0x14014ef30 em x ou y (estritamente maior)."""
    return abs(p[0] - q[0]) > tol or abs(p[1] - q[1]) > tol


def _sobre_aresta(p, s, e, tol):
    """0x140332690 (param_8 = 0): p se o pé sobre s–e está a ≤ tol (caixa) e dentro do segmento."""
    f = _pe(s, e, p)
    if _perto(p, f, tol) and not _fora_seg(f, s, e):
        return p
    return None


def _fora_poligono(C, p, tol):
    """0x14032e6b0 (0x14032e1f0 + tolerância): 1 = fora; 0 = dentro ou a ≤ tol do contorno."""
    n = len(C)
    xs = [q[0] for q in C]; ys = [q[1] for q in C]
    fora = 1
    if min(xs) - EPS <= p[0] <= max(xs) + EPS and min(ys) - EPS <= p[1] <= max(ys) + EPS:
        m = n - 1 if _perto(C[0], C[-1], EPS) and not _longe(C[0], C[-1], EPS) else n
        # 0x14032e1f0: soma de ângulos; vértice/aresta a EPS = sobre (0)
        soma, sobre = 0.0, False
        for i in range(m):
            s = C[i]; e = C[i + 1] if i < n - 1 else C[0]
            if abs(p[0] - s[0]) < EPS and abs(p[1] - s[1]) < EPS:
                sobre = True; break
            f = _pe(s, e, p)
            if math.hypot(p[0] - f[0], p[1] - f[1]) < EPS and not _fora_seg(f, s, e):
                sobre = True; break
            u = (s[0] - p[0], s[1] - p[1]); v = (e[0] - p[0], e[1] - p[1])
            ang = math.atan2(u[0] * v[1] - u[1] * v[0], u[0] * v[0] + u[1] * v[1])
            soma += ang
        if sobre:
            fora = 0
        else:
            fora = 1 if abs(abs(soma) - 2 * math.pi) >= 2 * EPS else 0
    if fora:
        m = n - 1 if not (abs(C[0][0] - C[-1][0]) > tol or abs(C[0][1] - C[-1][1]) > tol) else n
        for i in range(m):
            s = C[i]; e = C[i + 1] if i < n - 1 else C[0]
            if abs(p[0] - s[0]) < tol and abs(p[1] - s[1]) < tol:
                return 0
            if abs(p[0] - e[0]) < tol and abs(p[1] - e[1]) < tol:
                return 0
            f = _pe(s, e, p)
            if abs(p[0] - f[0]) < tol and abs(p[1] - f[1]) < tol and not _fora_seg(f, s, e):
                return 0
    return fora


def _aresta_do_ponto(C, p):
    """0x14014fca0: (aresta, vértice) do ponto sobre o contorno (EPS); (-1, -1) se não está."""
    n = len(C)
    for i in range(n - 1):
        s, e = C[i], C[i + 1]
        f = _pe(s, e, p)
        if _perto(p, f, EPS) and not _fora_seg(f, s, e):
            if abs(p[0] - s[0]) < EPS and abs(p[1] - s[1]) < EPS:
                return i, i
            if abs(p[0] - e[0]) < EPS and abs(p[1] - e[1]) < EPS:
                v = i + 1
                return i, (0 if v == n - 1 else v)
            return i, -1
    return -1, -1


def _vertice_convexo(C, v):
    """0x14014ff40."""
    if v < 0:
        return 1
    n = len(C)
    a = v - 1 if v - 1 >= 0 else n - 2
    c = v + 1 if v + 1 <= n - 1 else 1
    p, q, r = C[a], C[v], C[c]
    x = (q[0] - p[0]) * (r[1] - q[1]) - (q[1] - p[1]) * (r[0] - q[0])
    return 0 if x <= -EPS else 1


def _mesmo_lado(C, p, q):
    """0x14014fb30: (sim?, vértice de p, vértice de q)."""
    n = len(C)
    e1, v1 = _aresta_do_ponto(C, p)
    if e1 < 0:
        return 0, v1, -1
    e2, v2 = _aresta_do_ponto(C, q)
    if e2 < 0:
        return 0, v1, v2
    ok = (e1 == e2 or e1 == v2 or e1 == v2 - 1 or e2 == v1 or e2 == v1 - 1 or abs(v1 - v2) < 2
          or abs(v1 - 1 + n - v2) < 2 or abs(v2 - 1 + n - v1) < 2)
    return int(ok), v1, v2


def _lista_inter(P: Polygon, a, b, tol, param_4: int = 0, eagme: bool = False):
    """FXEXTME 0x14014ead0 (= EAGME 0x1802cf290) — porte literal: 0x14014ef30 (cruzamentos por aresta), pontas a/b
    não-fora (0x14032e6b0), ordenação ao longo de a→b (0x14014f760), podas 0x14014f930 / 0x140150320 /
    0x140150130. Contagem = 0x14014f600.
    param_4 ≠ 0 (EAGME 0x18029a1b0): sem cruzamento no segmento mas com aresta tocada pela reta (flag do
    0x1802ce1a0 com param_6 = 0) → repete o 0x1802ce1a0 com param_6 = 1 (reta inteira, sem o teste do segmento)."""
    C = _coords(P)
    n = len(C)
    pts: list = []

    def add(p):  # 0x14014f650 / 0x14014f6b0
        if not any(abs(p[0] - q[0]) < tol and abs(p[1] - q[1]) < tol for q in pts):
            pts.append((float(p[0]), float(p[1])))

    lab = _reta(a, b)

    def cruzar(reta: bool) -> bool:
        toca = False
        for i in range(n - 1):
            s, e = C[i], C[i + 1]
            if not (abs(s[0] - e[0]) >= EPS or abs(s[1] - e[1]) >= EPS):
                continue
            X = _inter_retas_tqs(lab, _reta(s, e))
            if X is None:
                X = _sobre_aresta(a, s, e, tol) or _sobre_aresta(b, s, e, tol)
                if X is None:
                    continue
            elif _longe(X, s, tol) and _longe(X, e, tol) and _fora_seg(X, s, e):
                continue
            if not reta:
                toca = True
                if _longe(X, a, tol) and _longe(X, b, tol) and _fora_seg(X, a, b):
                    X = _sobre_aresta(a, s, e, tol) or _sobre_aresta(b, s, e, tol)
                    if X is None:
                        continue
            add(X)
        return toca

    if cruzar(False) and not pts and param_4:
        cruzar(True)
    for p in (a, b):
        if not _fora_poligono(C, p, tol):
            add(p)
    if len(pts) == 1:
        if eagme:
            # EAGME 0x1802cf290: com um ponto só, push_back do próprio ponto (0x1800277a0) — corda de comprimento
            # zero, em que o Modelador apara a face (DSA T4 Térreo V20715: face a 0,24 cm da aresta do pilar-parede)
            pts.append(pts[0])
        else:
            pts.clear()   # FXEXTME 0x14014ead0: 0x14003df40 apaga
    if len(pts) // 2 == 0:
        return pts
    d = (b[0] - a[0], b[1] - a[1])

    def chave(p):
        return d[0] * (p[0] - b[0]) + d[1] * (p[1] - b[1])
    pts.sort(key=chave)
    # 0x14014f930
    while True:
        mudou = False
        m = len(pts)
        j = 1
        for i in range(m - 1):
            ok, vi, vj = _mesmo_lado(C, pts[i], pts[j])
            if ok:
                c1 = 1 if i == 0 else _vertice_convexo(C, vi)
                c2 = 1 if j == m - 1 else _vertice_convexo(C, vj)
                if c1 == 0 or c2 == 0:
                    mudou = True
                    if c1 == 0:
                        del pts[i]
                        j -= 1
                    if c2 == 0:
                        del pts[j]
                    break
            j += 1
        if not mudou:
            break
    # 0x140150320 / 0x140150390
    if len(pts) > 1:
        for i, k, modo in ((len(pts) - 1, len(pts) - 2, -1), (0, 1, 0)):
            p, q = pts[i], pts[k]
            M = ((p[0] + q[0]) / 2, (p[1] + q[1]) / 2)
            L = math.hypot(q[0] - p[0], q[1] - p[1])
            if _fora_poligono(C, M, tol) and L >= EPS:
                u = ((q[0] - p[0]) / L, (q[1] - p[1]) / L)
                novo = (p[0] - u[0], p[1] - u[1])
                if modo < 0:
                    pts.append(novo)
                else:
                    pts.insert(0, novo)
    # 0x140150130
    while True:
        removeu = False
        ant = 1
        for i in range(len(pts) - 1):
            M = ((pts[i][0] + pts[i + 1][0]) / 2, (pts[i][1] + pts[i + 1][1]) / 2)
            f = _fora_poligono(C, M, tol)
            if f and ant:
                del pts[i]
                removeu = True
                break
            ant = f
        if not removeu:
            if len(pts) == 1:
                pts.clear()
            return pts


def _dentro(P: Polygon, p, tol):
    """FXEXTME 0x14032e6b0 (0 = dentro ou a ≤ tol do contorno)."""
    return not _fora_poligono(_coords(P), p, tol)


class Percurso:
    def __init__(self, rede: Rede, malha: list, pilares: dict, codigos: list, idx_malha: int = 0):
        self.r = rede
        self.e = malha            # arestas (dicts de rede_ldf.rede_da_planta) no sentido do contorno
        self.n = len(malha)
        self.P = pilares          # identobj → Polygon (cm)
        self.cod = codigos        # código por aresta (0x1400ba940): malhas que compartilham a barra
        self.saida: list = []     # [(nó, tipo, aux)]
        self.inicio = 0
        self.erro = None
        if not getattr(rede, "pilares", None):
            rede.pilares = pilares

    # -- acessores
    def prox(self, k, d=1):
        """0x140016470: anda (0x1400ef4c0) enquanto o tipo da aresta (0x1400ef110) for negativo — as arestas de topo
        de viga (−1/−2) nunca são visitadas (GTHOME 46 PAV, V12 dentro do P16)."""
        for _ in range(self.n):
            k = (k + 1) % self.n if d else (k - 1) % self.n
            if self.e[k]["tipo"] >= 0:
                break
        return k

    def viga(self, k):
        return self.r.vigas.get(self.e[k]["id"])

    def emitir(self, no, tipo, aux, rotulo=""):
        """0x140013780: entrada nova, ou substitui a última se o nó for o mesmo."""
        if self.saida and self.saida[-1][0] == no:
            self.saida[-1] = (no, tipo, aux, rotulo)
        else:
            self.saida.append((no, tipo, aux, rotulo))

    def emitir_aresta(self, k, tipo, no, rotulo=""):
        """0x140013700: aux = código da aresta k."""
        self.emitir(no, tipo, self.cod[k], rotulo)

    # -- 0x1400130e0 NoNormViga
    def no_norm_viga(self, k, ponta):
        a = self.e[k]
        v = self.viga(k)
        if v is None:
            return None, None
        P = a["p0"] if ponta == 0 else a["p1"]
        t = a["trecho"]
        if t < 0:
            t = -1 - t
            ponta = 1 - ponta
        i0, i1 = self.r.faixa(v, t)
        if i0 == -1 or i1 == -1:
            return None, None
        melhor, no, idx = 1e99, None, None
        for j in range(i0, i1 + 1):
            s, f = (j, j + 1) if ponta == 0 else (j + 1, j)
            d1 = _dist(P, self.r.xy(v.lista[s].no))
            d2 = 3.0 * _dist(P, self.r.xy(v.lista[f].no))
            if d1 < melhor:
                melhor, no, idx = d1, v.lista[s].no, s
            if d2 < melhor:
                melhor, no, idx = d2, v.lista[f].no, f
        return no, idx

    # -- 0x1400147e0: nó comum andando pelas listas
    def ligacao(self, ka, va, ia, dira, kb, vb, ib, dirb):
        if self.e[ka]["trecho"] < 0:
            dira = 1 - dira
        if self.e[kb]["trecho"] < 0:
            dirb = 1 - dirb
        sa = 1 if dira else -1
        sb = 1 if dirb else -1
        i = ia
        while 0 <= i < len(va.lista):
            j = ib
            while 0 <= j < len(vb.lista):
                if va.lista[i].no == vb.lista[j].no:
                    return i, j
                j += sb
            i += sa
        return None

    # -- 0x140014fb0 EntrarTrechoViga
    def entrar_trecho(self, k, v, de, ate, sem_ultimo):
        if not sem_ultimo:
            de, ate = ate, de
        passo = -1 if ate < de else 1
        i = de - passo
        while i != ate:
            i += passo
            if sem_ultimo and i == ate:
                continue
            self.emitir_aresta(k, v.identobj, v.lista[i].no, "EntrarTrechoViga")

    # -- 0x1400138f0 CriarLigacaoVV
    def criar_ligacao_vv(self, k, va, na, ia, j, vb, nb, ib):
        r = self.ligacao(k, va, ia, 1, j, vb, ib, 0)
        if r is not None:
            self.entrar_trecho(k, va, ia, r[0], True)
            self.entrar_trecho(j, vb, ib, r[1], False)
            return True
        for v in self.r.vigas.values():
            for x, y in zip(v.lista, v.lista[1:]):
                if {x.no, y.no} == {na, nb}:
                    self.emitir(na, v.identobj, 0, "LigacaoVV1")
                    return False
        M = ((self.r.xy(na)[0] + self.r.xy(nb)[0]) / 2, (self.r.xy(na)[1] + self.r.xy(nb)[1]) / 2)
        for pid, P in self.P.items():
            if _dentro(P, M, self.r.tol):
                self.emitir(na, -1, 0, "LigacaoVV2")
                self._pilar_saida[len(self.saida) - 1] = pid
                return False
        self.emitir(na, 0, LIV, "LigacaoVV3")
        return False

    # -- 0x14001bec0 EUmApoio
    def e_um_apoio(self, v, idx):
        """Porte completo em rede_ldf.e_um_apoio (inclui o 1º objcruz de viga → 0x1400f3740)."""
        from .rede_ldf import e_um_apoio
        return e_um_apoio(self.r, v, idx)

    # -- 0x140016ec0: segmento a→b “enxergado” dentro do pilar
    def visivel(self, P, a, b):
        tm = self.r.tol_mod  # DESFOR.DAT (+0x2cc) em tudo nesta rotina
        cs = _lista_inter(P, a, b, tm)
        vis = 0
        if len(cs) == 2:
            # os dois pontos da lista têm de ser as próprias pontas a e b
            if any(_dist(a, c) <= tm for c in cs) and any(_dist(b, c) <= tm for c in cs):
                vis = 1
        if len(cs) < 2:
            vis = 1
        if vis:
            m = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
            if not _dentro(P, m, tm):
                vis = 0
        return vis

    # -- 0x140014a80 VigaEnxergaViga
    def viga_enxerga_viga(self, k, na, nb):
        e = self.prox(k)
        if self.e[e]["tipo"] != 13:
            return False
        P = self.P.get(self.e[e]["id"])
        if P is None or na == nb:
            return False
        A, B = self.r.xy(na), self.r.xy(nb)
        if not (_dentro(P, A, self.r.tol) and _dentro(P, B, self.r.tol)):
            return False
        return len(_lista_inter(P, A, B, self.r.tol_mod)) == 2

    # -- 0x140015610 CaminhoAux (contornos auxiliares de A até B)
    def caminho_aux(self, na, nb, k1, pid):
        def ctr_em(no):
            p = self.r.xy(no)
            for c in self.ctraux:
                if _dist(c[0], p) < self.r.tol:
                    return c, 0
                if _dist(c[-1], p) < self.r.tol:
                    return c, 1
            return None, None
        c, lado = ctr_em(na)
        if c is None:
            return False
        if ctr_em(nb)[0] is None:
            return False
        nos = [self.r.no(c[0] if lado == 0 else c[-1])]
        atual = self.r.no(c[-1] if lado == 0 else c[0])
        visto = set()
        while atual != nb:
            if atual in visto:
                return False
            visto.add(atual)
            c2, l2 = ctr_em(atual)
            if c2 is None:
                return False
            nos.append(atual)
            atual = self.r.no(c2[-1] if l2 == 0 else c2[0])
        for no in nos:
            self.emitir_aresta(k1, -1, no, "CaminhoAux")
            self._pilar_saida[len(self.saida) - 1] = pid
        return True

    # -- 0x140015180 TrechoPilar
    def trecho_pilar(self, k_de, na, k_ate, nb):
        a = self.e[k_de]
        if _dist(self.r.xy(na), a["p0"]) > 50.0:
            self.emitir_aresta(k_de, -1, self.r.no(a["p0"]), "TrechoPilar1")
            self._pilar_saida[len(self.saida) - 1] = a["id"]
        cur = k_de
        guarda = 0
        while True:
            guarda += 1
            if guarda > self.n + 2:
                return
            if cur == k_ate:
                b = self.e[k_ate]
                if _dist(self.r.xy(nb), b["p1"]) > 50.0:
                    self.emitir_aresta(k_ate, -1, self.r.no(b["p1"]), "TrechoPilar3")
                    self._pilar_saida[len(self.saida) - 1] = b["id"]
                return
            c = self.e[cur]
            if c["tipo"] != 13:
                return
            no = self.r.no(c["p1"])
            pid = c["id"]
            cur = self.prox(cur)
            self.emitir_aresta(cur, -1, no, "TrechoPilar2")
            self._pilar_saida[len(self.saida) - 1] = pid

    # -- 0x140016500 FinalDoPilar
    def final_do_pilar(self, k, pid, no_a):
        P = self.P.get(pid)
        if P is None:
            return 0, k
        A = self.r.xy(no_a)
        ultimo = -1
        cur = k
        fim = False
        while True:
            if fim:
                return 0, k
            e = self.prox(cur)
            if e == self.inicio:
                fim = True
            a = self.e[e]
            mesmo = a["tipo"] == 13 and a["id"] == pid
            if mesmo:
                B = a["p0"]; nB = None
            elif a["tipo"] == 0:
                nB, _ = self.no_norm_viga(e, 0)
                if nB is None:
                    return 0, k
                B = self.r.xy(nB)
            elif a["tipo"] == 7:
                B = a["p0"]; nB = None
            else:
                return 0, k
            vis = self.visivel(P, A, B)
            if vis:
                ck, ce = self.cod[k], self.cod[e]
                q0, q1 = a["p0"], a["p1"]
                r0, r1 = self.e[k]["p0"], self.e[k]["p1"]
                cr = (q1[0] - q0[0]) * (r1[1] - r0[1]) - (q1[1] - q0[1]) * (r1[0] - r0[0])
                if ck != ce and abs(cr) > 0.01:
                    vis = 0
            vis2 = 0
            if not mesmo and not vis:
                vis2 = self.visivel(P, A, a["p0"])
            if not mesmo and vis:
                if a["tipo"] == 0:
                    self.emitir_aresta(e, a["id"], nB, "FinalDoPilar1")
                else:
                    self.emitir(self.r.no(B), 0, LIV, "FinalDoPilar2")
                return 1, e
            cur = e
            if not vis and e != ultimo:
                cur = self.prox(e, 0)
                if cur == k:
                    cur = self.prox(cur)
                c = self.e[cur]
                Pt = c["p1"] if vis2 else c["p0"]
                self.emitir_aresta(cur, -1, self.r.no(Pt), "FinalDoPilar3")
                self._pilar_saida[len(self.saida) - 1] = pid
                A = Pt
                ultimo = e
            if not mesmo:
                return 1, cur

    # ------------------------------------------------------------------ casos
    def classificar(self, k):
        """0x140012d60."""
        t = self.e[k]["tipo"]
        j = self.prox(k)
        tj = self.e[j]["tipo"]
        if t == 0:
            if tj == 0:
                return 0, j
            if tj == 7:
                return 2, j
            if tj == 13:
                while self.e[j]["tipo"] == 13 and j != k:
                    j = self.prox(j)
                return (1 if self.e[j]["tipo"] == 0 else 2), j
            return 3, j
        if tj == 0:
            return 4, j
        return 3, j

    def caso0(self, k, j):
        """0x140012f50 ContVigaViga."""
        na, ia = self.no_norm_viga(k, 1)
        nb, ib = self.no_norm_viga(j, 0)
        if na is None or nb is None:
            return None
        feito = False
        if na != nb:
            feito = self.criar_ligacao_vv(k, self.viga(k), na, ia, j, self.viga(j), nb, ib)
        if not feito:
            self.emitir_aresta(j, self.e[j]["id"], nb, "ContVigaViga")
        return j

    def caso1(self, k, j):
        """0x140014020 ContVigPil."""
        va, vb = self.viga(k), self.viga(j)
        na, ia = self.no_norm_viga(k, 1)
        if na is None:
            return None
        nb, ib = self.no_norm_viga(j, 0)
        if nb is None:
            return None
        r = self.ligacao(k, va, ia, 1, j, vb, ib, 0)
        if r is not None and va is not vb:
            e1 = self.prox(k)
            if self.e[e1]["tipo"] == 13:
                pe = self.e[e1]["id"]
                pa = self.e_um_apoio(va, r[0])
                if pe != pa:
                    t = self.e[j]["trecho"]
                    t = -1 - t if t < 0 else t
                    bw = vb.bw[t] if t < len(vb.bw) else 0.0
                    if _dist(self.r.xy(na), self.r.xy(nb)) > bw:
                        r = None
        if r is not None:
            self.entrar_trecho(k, va, ia, r[0], True)
            self.entrar_trecho(j, vb, ib, r[1], False)
            return j
        if not self.viga_enxerga_viga(k, na, nb):
            e1 = self.prox(k)
            pid1 = self.e[e1]["id"]
            if not self.caminho_aux(na, nb, e1, pid1):
                self.emitir_aresta(e1, -1, na, "ContVigPil3")
                self._pilar_saida[len(self.saida) - 1] = pid1
                ok, k2 = self.final_do_pilar(k, pid1, na)
                if ok:
                    return k2
                kj = self.prox(j, 0)
                self.trecho_pilar(e1, na, kj, nb)
            self.emitir_aresta(j, self.e[j]["id"], nb, "ContVigPil4")
        else:
            e1 = self.prox(k)
            pid1 = self.e[e1]["id"]
            # 0x140017160: código da aresta mais longa entre e1 e j
            melhor, cod = -1e99, 0
            x = e1
            while True:
                L = _dist(self.e[x]["p0"], self.e[x]["p1"])
                if L > melhor:
                    melhor, cod = L, self.cod[x]
                if x == j:
                    break
                x = self.prox(x)
                if x == j:
                    break
            self.emitir(na, -1, cod, "ContVigPil1")
            self._pilar_saida[len(self.saida) - 1] = pid1
            self.emitir_aresta(j, self.e[j]["id"], nb, "ContVigPil2")
        return j

    def caso2(self, k):
        """0x140015af0 VigaPilarAux."""
        na, _ = self.no_norm_viga(k, 1)
        if na is None:
            return None
        k0 = k
        k = self.prox(k)
        if self.e[k]["tipo"] == 13:
            pid = self.e[k]["id"]
            self.emitir_aresta(k, -1, na, "VigaPilarAux1")
            self._pilar_saida[len(self.saida) - 1] = pid
            ok, k2 = self.final_do_pilar(k, pid, na)
            if ok:
                return k2
            return self.prox(k0)
        self.emitir(na, 0, LIV, "VigaPilarAux2")
        return k

    def caso3(self, k):
        """0x140015ca0 ContPilarAux."""
        k = self.prox(k)
        a = self.e[k]
        n0 = self.r.no(a["p0"])
        if a["tipo"] == 13:
            self.emitir_aresta(k, -1, n0, "ContPilarAux1")
            self._pilar_saida[len(self.saida) - 1] = a["id"]
            ok, k2 = self.final_do_pilar(k, a["id"], n0)
            if ok:
                return k2
        elif a["tipo"] == 7:
            self.emitir(n0, 0, LIV, "ContPilarAux2")
        return k

    def caso4(self, k, j):
        """0x140015f00 AuxPilarViga."""
        nb, _ = self.no_norm_viga(j, 0)
        if nb is None:
            return None
        self.emitir_aresta(j, self.e[j]["id"], nb, "AuxPilarViga")
        return j

    # ------------------------------------------------------------------ percurso
    def percorrer(self, ctraux=()):
        """0x1400129a0 PercorrerMalha + 0x140017340 VerPilInv."""
        self.ctraux = list(ctraux)
        self._pilar_saida = {}
        self.inicio = next((k for k, a in enumerate(self.e) if a["tipo"] == 0), 0)
        k = self.inicio
        for _ in range(4 * self.n + 4):
            caso, j = self.classificar(k)
            if caso == 0:
                k2 = self.caso0(k, j)
            elif caso == 1:
                k2 = self.caso1(k, j)
            elif caso == 2:
                k2 = self.caso2(k)
            elif caso == 3:
                k2 = self.caso3(k)
            else:
                k2 = self.caso4(k, j)
            if k2 is None:
                self.erro = f"caso {caso} na aresta {k}"
                break
            k = k2
            if k == self.inicio:
                break
        self.ver_pil_inv()
        return self.saida

    def ver_pil_inv(self):
        """0x140017340 VerPilInv: entrada de pilar cujo nó seguinte não está na seção do pilar → LIV."""
        n = len(self.saida)
        for i in range(n):
            no, tipo, aux, rot = self.saida[i]
            if tipo >= 0:
                continue
            pid = self._pilar_saida.get(i)
            P = self.P.get(pid)
            nxt = self.r.xy(self.saida[(i + 1) % n][0])
            if P is None or not _dentro(P, nxt, self.r.tol):
                self.saida[i] = (no, 0, LIV, rot + "+VerPilInv")


# ---------------------------------------------------------------------- pós-processamento (GravarLdf)
def preencher_trechos(rede: Rede, cont: list) -> list:
    """0x140015fa0: entrada de viga (tipo = identobj) cujo nó seguinte não é vizinho na lista da viga →
    insere os nós intermediários da viga (mesmo tipo/aux)."""
    out = list(cont)
    k = 0
    while k < len(out):
        no, tipo, aux, rot = out[k]
        if tipo > 0:
            v = rede.vigas.get(tipo)
            nxt = out[(k + 1) % len(out)][0]
            if v is not None:
                pos = {e.no: i for i, e in enumerate(v.lista)}
                ia, ib = pos.get(no, -1), pos.get(nxt, -1)
                if ia >= 0 and ib >= 0 and ia != ib and abs(ia - ib) != 1:
                    passo = 1 if ib > ia else -1
                    novos = [(v.lista[i].no, tipo, aux, "Preencher") for i in range(ia + passo, ib, passo)]
                    out[k + 1:k + 1] = novos
                    k += len(novos)
        k += 1
    return out


def _secao_pilar(v, i):
    """0x140019ec0 SecaoPilar: (pilar do nó i da viga ou −1, nº de objcruz extras)."""
    e = v.lista[i]
    if not e.inserido:
        cruz = v.cruz[e.trecho] if 0 <= e.trecho < len(v.cruz) else []
        if not cruz:
            return -1, 0
        if cruz[0].get("ilista") == 13:
            return cruz[0].get("identobj"), len(cruz) - 1
        return -1, 0
    return (e.marca if e.marca is not None else -1), 0


def _campos_diferem(dat_viga, ia: int, ib: int) -> bool:
    """0x140019850 ElimVigas: compara os campos CRUS dos nós ia e ib do DAT — presença de geovig (+0x38) e, se os
    dois têm, a geovig (0x140134b60); presença de inervig (+0x2f8) e, se os dois têm, o inervig; m_artici (+0x6b0)
    e m_articf (+0x720) (operator !=). True = o nó fica."""
    if dat_viga is None:
        return False
    nos = dat_viga.get("nos") or []
    if not (0 <= ia < len(nos) and 0 <= ib < len(nos)):
        return False
    a, b = nos[ia], nos[ib]
    ga, gb = a.get("geovig"), b.get("geovig")
    dif = (ga is None) != (gb is None)
    if not dif and ga is not None:
        dif = ga != gb
    ea, eb = a.get("inervig"), b.get("inervig")
    dif = dif or ((ea is None) != (eb is None))
    if not dif and ea is not None:
        dif = ea != eb
    return dif or a.get("artici") != b.get("artici") or a.get("articf") != b.get("articf")


def eliminar_nos(rede: Rede, contornos: dict, dat_vigas: dict):
    """0x140019240 (NormalizarLajes): marca os nós que ficam e tira os demais das vigas e dos contornos."""
    manter: dict[int, int] = {}
    dono: dict[int, tuple] = {}
    M = lambda n: manter.get(n, 0)  # noqa: E731
    xy = rede.xy
    # 0x1400193a0 NosAlinhados
    for w, v in rede.vigas.items():
        L = v.lista
        if not L:
            continue
        manter[L[0].no] = 1
        manter[L[-1].no] = 1
        for i in range(1, len(L) - 1):
            c = L[i].no
            if M(c):
                continue
            a, b = xy(L[i - 1].no), xy(c)
            d = xy(L[i + 1].no)
            cr = (b[0] - a[0]) * (d[1] - b[1]) - (b[1] - a[1]) * (d[0] - b[0])
            if abs(cr) <= 0.01:
                if c not in dono and not getattr(v, "inclinada", False):
                    dono[c] = (w, i)
                else:
                    manter[c] = 1
            else:
                manter[c] = 1
    # 0x140019850 ElimVigas: propriedades diferentes entre os trechos vizinhos
    for w, v in rede.vigas.items():
        L = v.lista
        npts = len(v.pontos)
        for i in range(1, len(L) - 1):
            if L[i - 1].no == L[i].no or M(L[i].no):
                continue
            ta, tb = L[i - 1].trecho, L[i].trecho
            if ta == npts - 1 or tb == npts - 1:
                continue
            if _campos_diferem(dat_vigas.get(w), ta, tb):
                manter[L[i].no] = 1
    # 0x140019b90: nó de pilar isolado na viga
    for w, v in rede.vigas.items():
        L = v.lista
        if len(L) <= 2:
            continue
        for i in range(len(L) - 1):
            s, _ = _secao_pilar(v, i)
            if s == -1:
                continue
            sa = _secao_pilar(v, i - 1)[0] if i > 0 else -1
            if s != sa and s != _secao_pilar(v, i + 1)[0]:
                manter[L[i].no] = 1
    # 0x140019d20 ElimAlavan
    for w, v in rede.vigas.items():
        L = v.lista
        if len(L) <= 2:
            continue
        for i in range(len(L) - 1):
            t = L[i].trecho
            if 0 <= t < len(v.cruz) and v.cruz[t] and v.cruz[t][0].get("ialavanca"):
                manter[L[i].no] = 1
    # 0x14001a030: contornos de laje (quebra de direção ou troca de tipo)
    for im, cont in contornos.items():
        n = len(cont)
        for k in range(n):
            no = cont[k][0]
            if M(no):
                continue
            a, b, d = xy(cont[k - 1][0]), xy(no), xy(cont[(k + 1) % n][0])
            cr = (b[0] - a[0]) * (d[1] - b[1]) - (b[1] - a[1]) * (d[0] - b[0])
            if abs(cr) >= 0.01 or cont[k][1] != cont[k - 1][1]:
                manter[no] = 1
    # 0x14001a360 / 0x14001a530: nós da viga no mesmo pilar — se nenhum ficou, o 1º de [i0, i1) com marca de apoio
    # (+0x1c, 1ª passada de 0x14001bca0); sem marca, o do meio
    for w, v in rede.vigas.items():
        L = v.lista
        if len(L) <= 2:
            continue
        ini, atual, soma = -1, -1, 0

        def fechar(i0, i1, s):
            if i0 >= 0 and i1 >= 0 and s < 1 and i0 != i1:
                m = next((j for j in range(i0, i1) if getattr(L[j], "apoio", False)), (i0 - 1 + i1) // 2)
                manter[L[m].no] = 1
        for i in range(len(L)):
            s, extra = _secao_pilar(v, i)
            if s == -1:
                continue
            if s != atual:
                fechar(ini, i - 1, soma)
                atual, ini, soma = s, i, 0
            soma += M(L[i].no) + extra
        fechar(ini, len(L) - 1, soma)
    # 0x14001a880 ElimNosDeApoio: vigas com > 2 entradas; entrada com SecaoPilar de pilar que nasce sobre a viga
    # (0x14011f800 == 1) e marca de apoio (+0x1c, 1ª passada de 0x14001bca0) → o nó fica
    from .rede_ldf import cod_nasce
    pils = getattr(rede, "pilares", None) or {}
    for w, v in rede.vigas.items():
        L = v.lista
        if len(L) <= 2:
            continue
        for i in range(len(L)):
            s, _ = _secao_pilar(v, i)
            if s is None or s == -1 or s not in pils:
                continue
            if cod_nasce(rede, s) == 1 and getattr(L[i], "apoio", False):
                manter[L[i].no] = 1
    # 0x14001aa50: remoção (vigas inclinadas — vtable +0x100 — não perdem entradas)
    for v in rede.vigas.values():
        if getattr(v, "inclinada", False):
            continue
        v.lista = [e for i, e in enumerate(v.lista) if i in (0, len(v.lista) - 1) or M(e.no)]
    for im in list(contornos):
        cont = contornos[im]
        k = 0
        while k < len(cont):
            no, tipo = cont[k][0], cont[k][1]
            if not M(no):
                ant = cont[k - 1]
                if tipo != 0 and ant[1] != 0:
                    del cont[k]
                    continue
            k += 1
    return manter


def tirar_idas_e_voltas(cont: list) -> list:
    """0x140018980: A, B, A → A."""
    mudou = True
    while mudou and len(cont) >= 3:
        mudou = False
        n = len(cont)
        for k in range(n):
            if cont[k][0] == cont[(k + 2) % n][0]:
                del cont[k]
                k2 = k if k < len(cont) else 0
                del cont[k2]
                mudou = True
                break
    return cont


def rodar_contorno(rede: Rede, cont: list) -> list:
    """0x140018bd0: o contorno passa a começar no nó de menor x + y (`<` estrito: o primeiro em empate);
    std::rotate (0x1400184b0)."""
    if not cont:
        return cont
    melhor, k = 1e99, 0
    for i, c in enumerate(cont):
        x, y = rede.xy(c[0])
        if x + y < melhor:
            melhor, k = x + y, i
    return cont[k:] + cont[:k] if k else cont


def _ang_0_180(a: float) -> float:
    """0x14001a830: 0x14032f080 (para (0, 360], 360 → 0 a DAT_14067dd38) e depois −180 enquanto > 180."""
    while a <= 0.0 and a != 0.0:
        a += 360.0
    while a > 360.0:
        a -= 360.0
    if abs(a - 360.0) < 1e-9:  # DAT_14067dd38 (não lido; ordem de grandeza do EPS angular)
        a = 0.0
    while a > 180.0:
        a -= 180.0
    return a


def _ang_aresta(p, q) -> float:
    """0x14032eec0: ângulo (rad, [0, 2π]) da aresta p→q."""
    dx, dy = q[0] - p[0], q[1] - p[1]
    if abs(dx) + abs(dy) < EPS:
        return 0.0
    if abs(dx) <= EPS:
        t = -math.pi / 2 if q[1] <= p[1] else math.pi / 2
    else:
        t = math.atan(dy / dx)
    e = 1e-9
    if -e <= t:
        if t <= e:
            if q[0] < p[0]:
                t += math.pi
        elif q[1] < p[1]:
            t += math.pi
    elif p[1] < q[1]:
        t += math.pi
    if t < 0.0:
        t += 2 * math.pi
    elif t > 2 * math.pi:
        t -= 2 * math.pi
    return t


LIMITE_NERV_TRANSV = None  # DAT_14068f890 do FXEXTME: em .bss (inicializado em tempo de execução; valor não lido)


def nervura_transversal(geolaj: dict, limite=None) -> int:
    """0x14012eb80 (sobre a geolaj: itipo @0, nerv[0].dnerv @0x70, nerv[0].bnervinf @0x78, nervtcada @0x160 —
    layout conferido em GravarDimLajes 0x140022190): 1 só para itipo 4/6 com bnervinf ≠ 0 e dnerv·nervtcada +
    bnervinf < DAT_14068f890. Sem o limite (None) o teste final vale como verdadeiro (há nervura transversal)."""
    if geolaj.get("itipo") not in (4, 6):
        return 0
    nv = (geolaj.get("nerv") or [{}])[0]
    b = float(nv.get("bnervinf") or 0.0)
    if b == 0.0:
        return 0
    lim = LIMITE_NERV_TRANSV if limite is None else limite
    if lim is None:
        return 1
    x = float(nv.get("dnerv") or 0.0) * int(geolaj.get("nervtcada") or 0) + b
    return 0 if lim <= x else 1


def bordo_livre_vigotas(rede: Rede, dat: dict, contornos: dict):
    """NormalizarLajes 0x140018800 → 0x14001a640: laje com idmalha ≥ 0 e geolaj.itipo == 3, ou itipo 4/6 sem
    nervura transversal (0x14012eb80 == 0): aresta do contorno com código (+8) 0 e ângulo a ≤ 5° ou ≥ 175° do
    ângulo da laje (+0x420 = posangpri.ang, graus; os dois reduzidos a [0, 180]) recebe código −3 (LIV). O tipo
    (+4) da entrada não muda."""
    for l in dat["objetos"].get(2, []):
        k = l.get("idmalha")
        if k is None or k < 0 or k not in contornos:
            continue
        g = l.get("geolaj") or {}
        it = g.get("itipo")
        if not (it == 3 or (it in (4, 6) and nervura_transversal(g) == 0)):
            continue
        ang_l = _ang_0_180(float((l.get("posangpri") or {}).get("ang") or 0.0))
        cont = contornos[k]
        n = len(cont)
        for i in range(n):
            if cont[i][2] != 0:
                continue
            a = _ang_0_180(math.degrees(_ang_aresta(rede.xy(cont[i][0]), rede.xy(cont[(i + 1) % n][0]))))
            d = abs(ang_l - a)
            if d <= 5.0 or d >= 175.0:
                c = cont[i]
                cont[i] = (c[0], c[1], LIV) + tuple(c[3:])


def _rotulos_por_aresta(poli: list, raw: list, rot_ar: list) -> list:
    """Rótulo de cada aresta poli[i]→poli[i+1]: o da aresta do LDF (segmento raw[j]→raw[j+1], um vértice por
    aresta, saído de contorno_laje.poligono) paralela a ela e mais próxima do seu ponto médio."""
    segs = [(raw[j], raw[j + 1]) for j in range(min(len(raw) - 1, len(rot_ar)))]
    out = []
    for i in range(len(poli) - 1):
        a, b = poli[i], poli[i + 1]
        m = Point((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        dx, dy = b[0] - a[0], b[1] - a[1]
        L = math.hypot(dx, dy) or 1.0
        melhor = None
        for j, (s, e) in enumerate(segs):
            ex_, ey_ = e[0] - s[0], e[1] - s[1]
            Le = math.hypot(ex_, ey_)
            par = abs(dx * ey_ - dy * ex_) / (L * Le) if Le > 1e-9 else 1.0
            dist = LineString([s, e]).distance(m) if Le > 1e-9 else m.distance(Point(s))
            k = (dist + (0.0 if par < 1e-3 else 1e6), j)
            if melhor is None or k < melhor[0]:
                melhor = (k, j)
        out.append(rot_ar[melhor[1]] if melhor is not None else {"id1": 7, "id4": None, "id2": -1, "id3": -1})
    return out


def contornos_gfd_planta(raiz_dat: dict, planta: str, ordem: list, dat: dict, raiz_edificio) -> dict:
    """Polígono de face do GFD (modo 2, o que o FGREPLA hachura) por malha do tipo 14, gerado sem LDF/GFD:
    FXEXTME portado (rede_ldf + contornos_ldf) → FXFORMAS portado (contorno_laje.arestas_do_ldf + poligono).
    Devolve {índice da malha: (pontos em cm fechados, rótulo por aresta)}; rótulo como a barra do tipo 14:
    id1 0 viga / 13 pilar / 7 livre, id4 = identobj (viga, seção do pilar ou None).
    Validação: scripts/edificio_dat/comparar_poligono_gfd.py (Garden B 151/153, Modelo 7/7)."""
    from .contorno_laje import arestas_do_ldf, poligono, vigas_cm_da_rede
    from .rede_ldf import pilares_planta_cm, rede_da_planta, tolerancia_desfor
    nascem, eng = {}, {}
    pcm = pilares_planta_cm(raiz_dat, planta, ordem, nascem, eng)
    rede = rede_da_planta(dat, pcm, nascem, tolerancia_desfor(raiz_edificio))
    vcm = vigas_cm_da_rede(rede)
    out = {}
    for im, (cont, _err) in contornos_ldf(dat, rede, pcm, eng).items():
        ar = arestas_do_ldf([(rede.xy(n), t, a) for n, t, a, _ in cont], vcm)
        if len(ar) < 3:
            continue
        pts = poligono(ar, 2)
        rot = []
        for e in ar:
            if e["cod"] == 1:
                rot.append({"id1": 0, "id4": e["viga"], "id2": -1, "id3": -1})
            elif e["cod"] == -1:
                mid = Point((e["S"][0] + e["E"][0]) / 2, (e["S"][1] + e["E"][1]) / 2)
                pid = min(pcm, key=lambda k: pcm[k].distance(mid)) if pcm else None
                rot.append({"id1": 13, "id4": pid, "id2": -1, "id3": -1})
            else:
                rot.append({"id1": 7, "id4": None, "id2": -1, "id3": -1})
        out[im] = (pts, rot)
    return out


def _codigos_gfd(cont: list, c: list, rede: Rede, dat_vigas: dict) -> list:
    """Código de vinculação por vértice como no registro de segmento do GFD (lido pelo FGREPLA 0x140022dc0): a
    aresta de pilar que começa num nó de viga vizinha no contorno recebe o engaste da viga NESSE nó (m_iengaste/d do
    mesmo lado da aresta de viga vizinha), não o do pilar. Garden B, Garagem 1 L6: nó 212 (início da viga 26,
    dentro da P18) e nó 32 (fim da viga 26, dentro da P14) com rótulo de pilar no LDF e 'E' (ENG PAR 0,85) no GFD
    → a barra y = −12,6 corta a aresta da P14 e não plastifica; nó 123 (só pilar) fica 'N'."""
    n = len(cont)
    out = list(c)
    for i, (no, t, a, _r) in enumerate(cont):
        if t >= 0 or a:
            continue
        # (nó compartilhado, aresta de viga vizinha, outro nó dessa aresta): o vértice i com a aresta anterior, ou
        # o vértice i+1 com a aresta seguinte (Garagem 1 L6: aresta de pilar 212→30, nó 30 = início da viga 26)
        # (o 3º campo é o deslocamento do nó cujo código vale: com a aresta de viga SEGUINTE, o do nó depois do
        # compartilhado — Garagem 1 viga 16756 [8500, 8500, 8500, 0] → aresta 9 do L6 com 0,85; Master viga 16371
        # [8500, 0, 0, 0] → aresta 17 do L1 com 0; conferido com o coeficiente +0x15318 do GFD em todas as plantas)
        cands = [(no, (i - 1) % n, cont[(i - 1) % n][0], 0),
                 (cont[(i + 1) % n][0], (i + 1) % n, cont[(i + 2) % n][0], 1)]
        for no_v, j, no_o, desl in cands:
            vid, cod_j = cont[j][1], cont[j][2]
            if vid <= 0 or not cod_j or vid not in rede.vigas or vid not in dat_vigas:
                continue
            nos = dat_vigas[vid].get("nos") or []
            lista = rede.vigas[vid].lista
            k_i = next((e.trecho for e in lista if e.no == no_v), None)
            k_j = next((e.trecho for e in lista if e.no == no_o), None)
            if k_i is None or k_j is None or not (0 <= k_i < len(nos)) or not (0 <= k_j < len(nos)):
                continue
            # o código da aresta de viga vizinha vem do nó inicial do trecho (o menor índice, nos dois sentidos de
            # percurso — Master L1: viga 16369 percorrida ao contrário, vértice = nó 0, aresta = trecho 0)
            k_tr = min(k_i, k_j)
            lado = next((s for s in ("iengaste", "iengastd") if int(nos[k_tr].get(s) or 0) == cod_j), None)
            if lado is None or not (0 <= k_i + desl < len(nos)):
                continue
            cod = int(nos[k_i + desl].get(lado) or 0)
            if cod == -1 and HERDA_ARTICULACAO is False:
                # articulação da viga vizinha não passa à aresta do pilar: o GFD grava tipo 0 nessas arestas (VITREO
                # 44, URBAN 38, DUBAI 22, MARQUISE 11; cmp_vinc_gfd.py) — a articulação própria do pilar fica
                continue
            if cod:
                out[i] = (c[i][0], t, cod)
                break
    return out


def unificar_engaste_direcao(c: list, cont: list, ang_laje: float | None, continuas: set,
                             eventos: list | None = None, tipos: list | None = None) -> list:
    """FXFORMAS 0x140053b00 (chamada em 0x140053010), por laje, sobre as arestas do contorno (cm):
    1. comprimento e ângulo (graus, 0–360) de cada aresta i → i+1;
    2. grupos por direção: arestas a ±30° do ângulo da laje (0x14009a230: o próprio, ou o da aresta 1→2 se < 0), depois
       de +180° e de +90°; cada direção vira um grupo, partido onde a reta da aresta fica a > 5 cm do fim da aresta
       anterior do grupo (0x1401b0010);
    3. aresta sem grupo: entra no grupo de uma aresta paralela (±30°) cujo início ou fim fica a ≤ 5 cm da sua reta,
       senão grupo novo;
    4. por grupo: Σ comprimento das arestas 'E' (engastadas) e 'N' (apoiadas); com as duas presentes, a maioria vence
       ('E' só se Σ N < Σ E) e as demais passam a ela — maioria 'N': "Retirado engastamento da laje" (código 0);
       maioria 'E': coeficiente = o maior das 'E' do grupo (0x14009d0b0).
    Tipo da aresta (char do segmento do GFD): livre 'L'; código > 0 'E' (parcial ou 10000); código 0 'E' se houver
    laje do outro lado da mesma aresta (continuidade), senão 'N'; articulada (−1) 'N'."""
    import math as _m
    n = len(c)
    if n < 2:
        return c
    pts = [tuple(x[0]) for x in c]

    def ang(a, b):
        t = _m.degrees(_m.atan2(b[1] - a[1], b[0] - a[0])) % 360.0
        return 0.0 if abs(t - 360.0) < 0.01 else t

    comp = [_m.hypot(pts[(i + 1) % n][0] - pts[i][0], pts[(i + 1) % n][1] - pts[i][1]) for i in range(n)]
    angs = [ang(pts[i], pts[(i + 1) % n]) for i in range(n)]

    def dist(i, q):
        (x1, y1), (x2, y2) = pts[i], pts[(i + 1) % n]
        A, B, C = y2 - y1, x1 - x2, x2 * y1 - x1 * y2
        L = _m.hypot(A, B)
        return abs(A * q[0] + B * q[1] + C) / L if L >= 1e-9 else 0.0

    a0 = ang_laje if ang_laje is not None and ang_laje >= 0 else (angs[0] if n >= 2 else 0.0)
    gid = [0] * n
    cont_id = 0

    def perto(a, ref):
        d = abs(a - ref % 360.0)
        return d < 30.0 or d > 330.0
    for ref in (a0, a0 + 180.0, a0 + 90.0):
        marcou = False
        for i in range(n):
            if gid[i] == 0 and perto(angs[i], ref):
                if not marcou:
                    cont_id += 1
                gid[i] = cont_id
                marcou = True
        if not marcou:
            continue
        g0 = cont_id
        ant = None
        cur = g0
        for i in range(n):
            if gid[i] != g0:
                continue
            if ant is not None:
                if dist(i, ant) <= 5.0:
                    cur = cont_id
                else:
                    cont_id += 1
                    cur = cont_id
            gid[i] = cur
            ant = pts[(i + 1) % n]
    for i in range(n):
        if gid[i]:
            continue
        achou = None
        for j in range(n):
            if gid[j] and perto(angs[i], angs[j]):
                if dist(i, pts[j]) <= 5.0 or dist(i, pts[(j + 1) % n]) <= 5.0:
                    achou = j
                    break
        if achou is not None:
            gid[i] = gid[achou]
        else:
            cont_id += 1
            gid[i] = cont_id

    def tipo(i):
        t, cod = c[i][1], c[i][2]
        if t == 0 or cod == LIV:
            return "L"
        if cod and cod > 0:
            return "E"
        if cod == 0 and (cont[(i + 1) % n][0], cont[i][0]) in continuas:
            return "E"
        return "N"
    out = list(c)
    tp = [tipo(i) for i in range(n)]
    tipos_fim = list(tp)  # char final do lado no GFD ('L', 'E', 'N'), lido pelo FXFORMAS nas reações de laje
    for g in range(1, cont_id + 1):
        idx = [i for i in range(n) if gid[i] == g]
        sE = sum(comp[i] for i in idx if tp[i] == "E")
        sN = sum(comp[i] for i in idx if tp[i] == "N")
        if not sE or not sN:
            continue
        maj = "E" if sN < sE else "N"
        # coeficiente do GFD (+0x15318): parcial = código/10000; engaste total (10000) e continuidade gravam 0
        cmax = max((c[i][2] for i in idx if tp[i] == "E" and 0 < c[i][2] < 10000), default=0)
        for i in idx:
            if tp[i] in ("E", "N") and tp[i] != maj:
                if c[i][2] == -1:
                    continue  # articulada: o char já é 'N' e o tipo 4 fica (GFD 'N' 0,0 4)
                if tipos is not None:
                    tipos_fim[i] = maj
                if maj == "N":
                    if eventos is not None:
                        eventos.append(i + 1)
                    if 0 < c[i][2] < 10000:
                        out[i] = (c[i][0], c[i][1], 0)  # coeficiente parcial retirado (GFD 0)
                elif cmax:
                    out[i] = (c[i][0], c[i][1], cmax)
    if tipos is not None:
        tipos[:] = tipos_fim
    return out


def tirar_espigoes(pts: list) -> list:
    """FXFORMAS 0x14009b8b0 (fechamento das listas 0/1/2): lista fechada (último = primeiro a 0,01 cm), tira
    pontos consecutivos repetidos (0,01 cm) e depois o ponto do meio de cada trinca em que o percurso volta sobre
    si (ângulo entre p0→p1 e p1→p2 ≥ 180° − 5°), recuando um passo; pontos colineares ficam. Topo Res L1: nó 63
    (−351; −593,02) entre (0; −593,02) e (0; −574,02), arestas da P6, sai da lista 1 do GFD."""
    import math as _m
    p = [tuple(q) for q in pts]
    if len(p) < 3:
        return p
    if abs(p[0][0] - p[-1][0]) > 0.01 or abs(p[0][1] - p[-1][1]) > 0.01:
        p.append(p[0])
    i = 0
    while i + 1 < len(p):
        if abs(p[i][0] - p[i + 1][0]) <= 0.01 and abs(p[i][1] - p[i + 1][1]) <= 0.01 and i + 1 < len(p) - 1:
            del p[i + 1]
            continue
        i += 1
    i = 0
    while i + 2 < len(p):
        a, b, c = p[i], p[i + 1], p[i + 2]
        u = (b[0] - a[0], b[1] - a[1]); v = (c[0] - b[0], c[1] - b[1])
        nu, nv = _m.hypot(*u), _m.hypot(*v)
        ang = 0.0
        if nu > 0 and nv > 0:
            cosv = max(-1.0, min(1.0, (u[0] * v[0] + u[1] * v[1]) / (nu * nv)))
            ang = _m.degrees(_m.acos(cosv))
        if ang >= 175.0:
            del p[i + 1]
            i = max(i - 1, 0)
            continue
        i += 1
    return p


EXC_ELEMENTOS = True  # elementos do GREINF com a excentricidade do trecho (linha média da viga)
UNIFICAR_ENGASTE = True  # FXFORMAS 0x140053b00 (unificar_engaste_direcao)
HERDA_ARTICULACAO = False  # _codigos_gfd: código −1 da viga vizinha não vai à aresta de pilar (MEDIDO no GFD)


def dados_fgrepla_planta(raiz_dat: dict, planta: str, ordem: list, dat: dict, raiz_edificio,
                         engaste_padrao: int = 0, listas_literais: bool = False) -> dict:
    """Entradas do FGREPLA portado (fgrepla.processar_laje) por malha do tipo 14, só do DAT (cm):
    {im: {"face", "eixo", "ext": polígonos dos modos 2/1/3 (= listas 0/1/2 do GFD), "rot": rótulo por aresta
    (como a barra do tipo 14), "elementos": GREINF, "bordos": vinculação, "livres": bordas 'L'}}."""
    from .contorno_laje import arestas_do_ldf, poligono, vigas_cm_da_rede
    from .rede_ldf import pilares_planta_cm, rede_da_planta, tolerancia_desfor
    from . import fgrepla
    nascem, eng = {}, {}
    pcm = pilares_planta_cm(raiz_dat, planta, ordem, nascem, eng)
    rede = rede_da_planta(dat, pcm, nascem, tolerancia_desfor(raiz_edificio))
    vcm = vigas_cm_da_rede(rede)
    out = {}
    dat_vigas = {o["identobj"]: o for o in dat["objetos"].get(0, [])}
    from .rede_ldf import _exc_trechos
    exc_cm = {w: _exc_trechos(o) for w, o in dat_vigas.items()}  # GREINF: barra de viga na linha média (FGREFOR)    # capitéis da planta (GFDLCP: todos, para toda laje) e laje de cada malha (nervurada: GFDLAJS+0x1250…)
    capiteis = fgrepla.capiteis_do_dat(dat["objetos"].get(5, []))
    laje_da_malha = {o.get("idmalha"): o for o in dat["objetos"].get(2, [])}
    todos = contornos_ldf(dat, rede, pcm, eng)
    # arestas orientadas de todos os contornos: laje do outro lado da mesma aresta = continuidade (char 'E')
    continuas = set()
    for _im, (cont_, _e) in todos.items():
        for i in range(len(cont_)):
            if cont_[i][1] != 0:
                continuas.add((cont_[i][0], cont_[(i + 1) % len(cont_)][0]))
    laje_ang = {o.get("idmalha"): float(((o.get("posangpri") or {}).get("ang")) or 0.0)
                for o in dat["objetos"].get(2, [])}
    # trechos das vigas no LDF (cadeia de nós da rede, com os nós N dos contornos): FXFORMAS 0x140102990
    cadeias_ldf = {}
    for w, v in rede.vigas.items():
        nos = [tuple(rede.xy(e.no)) for e in getattr(v, "lista", [])]
        nos = [p for i, p in enumerate(nos) if i == 0 or math.dist(p, nos[i - 1]) > 1e-6]
        cadeias_ldf[w] = [(nos[i], nos[i + 1], 0.0) for i in range(len(nos) - 1)]
    for im, (cont, _err) in todos.items():
        c = [(rede.xy(n), t, a) for n, t, a, _ in cont]
        c = _codigos_gfd(cont, c, rede, dat_vigas)
        tipos = []
        if UNIFICAR_ENGASTE:
            c = unificar_engaste_direcao(c, cont, laje_ang.get(im), continuas, tipos=tipos)
        ar = arestas_do_ldf(c, vcm)
        if len(ar) < 3:
            continue
        face, eixo, ext = poligono(ar, 2), poligono(ar, 1), poligono(ar, 3)
        # listas do GFD (0x14009b8b0): sem espigões; a face sem ajuste fica para os bordos (um ponto por aresta)
        face_bordos = face
        if listas_literais:
            # FXFORMAS 0x14009bd00 + 0x1400970d0 + 0x14009b8b0 portados literalmente (contorno_laje)
            from .contorno_laje import listas_gfd_fxformas
            face, eixo, ext = (listas_gfd_fxformas(rede, cont, pcm, m) for m in (0, 1, 2))
        else:
            face, eixo, ext = tirar_espigoes(face), tirar_espigoes(eixo), tirar_espigoes(ext)
        rot_ar = []
        for e in ar:
            if e["cod"] == 1:
                rot_ar.append({"id1": 0, "id4": e["viga"], "id2": -1, "id3": -1})
            elif e["cod"] == -1:
                mid = Point((e["S"][0] + e["E"][0]) / 2, (e["S"][1] + e["E"][1]) / 2)
                rot_ar.append({"id1": 13, "id4": min(pcm, key=lambda k: pcm[k].distance(mid)) if pcm else None,
                               "id2": -1, "id3": -1})
            else:
                rot_ar.append({"id1": 7, "id4": None, "id2": -1, "id3": -1})
        # rótulo POR ARESTA DO EIXO usado na grelha (o GFD guarda o código em cada aresta da lista 1): o eixo final
        # (listas do FXFORMAS / sem espigões) não tem um vértice por aresta do LDF, então rot[i] tem de vir da aresta
        # do LDF de onde saiu a aresta i (ROQ1 TIPO 2: aresta ao longo da viga em x = 115,857 rotulada com o pilar
        # 158341, a 5 m → 4 RIGID de 5 m)
        rot = _rotulos_por_aresta(eixo, poligono(ar, 1), rot_ar)
        out[im] = {"face": face, "eixo": eixo, "ext": ext, "rot": rot,
                   "contorno": [(tuple(x[0]), x[1]) for x in c],  # (nó em cm, identobj da viga | <0 pilar | 0)
                   "elementos": fgrepla.elementos_laje(c, vcm, exc_cm if EXC_ELEMENTOS else None),
                   # aresta com código −3 (LIV; inclusive viga/pilar convertidos pelo 0x14001a640) = bordo livre
                   "bordos": fgrepla.bordos_vinculacao([(x[0], 0 if x[2] == LIV else x[1], x[2]) for x in c], ar,
                                                       face_bordos[:-1], engaste_padrao),
                   # bordos com (coeficiente, tipo) como o GFD os guarda (+0x15318 / +0x17cb6) para o gravador
                   # 0x140016980 → 0x140023280: sem o padrão do LAJEPLAN (esse entra pelo f16 do próprio gravador)
                   "bordos_cv": fgrepla.bordos_coef_tipo([(x[0], 0 if x[2] == LIV else x[1], x[2]) for x in c],
                                                         ar, face_bordos[:-1]),
                   "livres": [(c[i][0], c[(i + 1) % len(c)][0]) for i in range(len(c)) if c[i][2] == LIV],
                   "capiteis": capiteis}
        # FGRENER-ENTRADAS-DAT-001: polígonos do NRL (0x14008c600): modos 1 e 2 de 0x1400a9180 e listas 0/1 do GFD
        out[im]["nrl"] = {"contorno": poligono(ar, 1), "contorno2": poligono(ar, 2), "poli26": face, "poli29": eixo}
        out[im]["reacoes"] = _entrada_reacoes(c, ar, tipos, cont, continuas, pcm, cadeias_ldf)
        laje = laje_da_malha.get(im)
        geo = (laje or {}).get("geolaj") or {}
        ang_laje = float(((laje or {}).get("posangpri") or {}).get("ang") or 0.0)
        out[im]["ang_laje"] = ang_laje  # GFDLAJS+0x1248 (f27, fechamento de bordo, nervura)
        # nervurada (geolaj.itipo 2): geometria para fgrepla.secoes_familia_nervurada (cm); h = capa + hner
        out[im]["nervurada"] = fgrepla.geo_nervurada_do_dat(geo, ang_laje) if fgrepla.eh_nervurada(geo) else None
    return out


def _entrada_reacoes(c: list, ar: list, tipos: list, cont: list, continuas: set, pcm: dict,
                     vcm: dict | None = None) -> dict:
    """Contorno das reações de laje do FXFORMAS (reacoes_lajes): polígono no modo 2 do PARFOR (faces internas,
    0x1400a9180 = contorno_laje.poligono(ar, 2), um vértice por lado do LDF) e, por lado, o char do GFD ('L', 'E',
    'N' depois da unificação por direção), o coeficiente do engaste (código/10000 se parcial; 0 → PARFOR L55), o
    apoio (0x14009cdb0: viga do lado ou pilar da aresta; livre sem apoio) e, nos lados de viga, o trecho da viga
    que recebe a reação (0x140102990: o que contém o meio do lado; senão o nó inicial ou o final), em cm."""
    from .contorno_laje import poligono
    from .reacoes_lajes import Lado
    n = len(c)
    if len(tipos) != n:
        tipos = []
        for i in range(n):
            t, cod = c[i][1], c[i][2]
            if t == 0 or cod == LIV:
                tipos.append("L")
            elif (cod and cod > 0) or (cod == 0 and (cont[(i + 1) % n][0], cont[i][0]) in continuas):
                tipos.append("E")
            else:
                tipos.append("N")
    lados, crus = [], []
    for i, e in enumerate(ar):
        apoio = None
        if c[i][1] > 0:
            apoio = ("viga", c[i][1])
        elif c[i][1] < 0 and pcm:
            mid = Point((e["S"][0] + e["E"][0]) / 2, (e["S"][1] + e["E"][1]) / 2)
            apoio = ("pilar", min(pcm, key=lambda k: pcm[k].distance(mid)))
        cod = c[i][2]
        coef = cod / 10000.0 if cod and 0 < cod < 10000 else 0.0
        crus.append(apoio)
        lados.append(Lado(tipos[i], coef, apoio if tipos[i] != "L" else None))
    eixo = [tuple(x[0]) for x in c]
    trechos = []
    for i in range(n):
        tr = None
        if c[i][1] > 0 and vcm:
            p0, p1 = eixo[i], eixo[(i + 1) % n]
            m = ((p0[0] + p1[0]) / 2, (p0[1] + p1[1]) / 2)
            for q in (m, p0, p1):
                for a, b, _w in vcm.get(c[i][1], []):
                    L = math.dist(a, b)
                    if L <= 0:
                        continue
                    t = ((q[0] - a[0]) * (b[0] - a[0]) + (q[1] - a[1]) * (b[1] - a[1])) / L
                    dd = abs((q[0] - a[0]) * (b[1] - a[1]) - (q[1] - a[1]) * (b[0] - a[0])) / L
                    if dd <= 1.0 and -1.0 <= t <= L + 1.0:
                        tr = (tuple(a), tuple(b))
                        break
                if tr:
                    break
        trechos.append(tr)
    return {"pts": poligono(ar, 2), "lados": lados, "apoios_crus": crus, "eixo": eixo + eixo[:1],
            "trechos": trechos}


def cruzamento_ctrno_laje(rede: Rede, cont: list) -> list:
    """FXEXTME 0x1400178a0 CruzamentoCtrnoLaje: com mais de 3 nós, se o 1º lado (n0→n1) e o último (n[-2]→n[-1])
    se cruzam (0x14032db80, dentro dos dois segmentos) num ponto a ≥ tol de n0 e de n1, sai o último nó."""
    if len(cont) <= 3:
        return cont
    xy = rede.xy
    a, b, c, d = xy(cont[0][0]), xy(cont[1][0]), xy(cont[-2][0]), xy(cont[-1][0])
    X = _inter_retas_tqs(_reta(a, b), _reta(c, d))
    if X is None or _fora_seg(X, a, b) or _fora_seg(X, c, d):
        return cont
    if math.dist(X, a) < rede.tol_mod or math.dist(X, b) < rede.tol_mod:
        return cont
    return cont[:-1]


def codigos_engaste(arestas: list, dat_vigas: dict, eng_pil: dict) -> list:
    """FXEXTME 0x1400ba4c0 GerarEngaste (“m_engmalha”, lido por 0x1400ba940): código por aresta da malha.
    Viga: m_iengaste (id3 ≥ 0) ou m_iengastd (id3 < 0, trecho −1−id3) do nó do trecho; pilar: m_iengast da
    seção na planta na aresta id3 (0 fora de 0..npts−2); contorno auxiliar: 0."""
    cod = []
    for a in arestas:
        t = a["trecho"]
        c = 0
        if a["tipo"] == 0:
            v = dat_vigas.get(a["id"])
            i = -1 - t if t < 0 else t
            if v is not None and 0 <= i < len(v["nos"]):
                c = int(v["nos"][i].get("iengastd" if t < 0 else "iengaste") or 0)
        elif a["tipo"] == 13:
            lst = eng_pil.get(a["id"]) or []
            if 0 <= t <= len(lst) - 2:
                c = int(lst[t] or 0)
        cod.append(c)
    return cod


def contornos_ldf(dat: dict, rede: Rede, pilares_cm: dict, eng_pil: dict | None = None) -> dict:
    """{índice da malha: [(nó, tipo, aux, rótulo)]} para as malhas do nível principal.
    eng_pil: {identobj da seção: m_iengast} (rede_ldf.pilares_planta_cm(..., engastes=))."""
    m14 = (dat["objetos"].get(14) or [None])[0]
    if not m14:
        return {}
    dat_vigas = {o["identobj"]: o for o in dat["objetos"].get(0, [])}
    ctraux = [list(map(tuple, o["linha"])) for o in dat["objetos"].get(7, [])]
    out = {}
    for im, mal in enumerate(m14["malhas"]):
        # 0x140012850: todas as malhas (ipisoaux < 0 = escada só ganha a marca +0x20, usada na gravação).
        # Pendente: 0x140038cd0/0x14003a450 refazem a malha da escada que liga pisos com objetos do outro piso.
        arestas = rede.malhas[im]
        cod = codigos_engaste(arestas, dat_vigas, eng_pil or {})
        p = Percurso(rede, arestas, pilares_cm, cod, im)
        cont = p.percorrer(ctraux)
        # por laje: 0x140015fa0 (preenche nós de viga), 0x140017790 (tira a repetição do fim),
        # 0x1400178a0 CruzamentoCtrnoLaje; 0x140017d00 TrechoZigZagLaje é inócua (exige dot < −0,01 e |dot| ≤ 0,01)
        cont = preencher_trechos(rede, cont)
        if len(cont) > 2 and cont[0][0] == cont[-1][0]:
            cont = cont[:-1]
        cont = cruzamento_ctrno_laje(rede, cont)
        out[im] = [cont, p.erro]
    # GravarLdf: 1ª marcação de apoio 0x14001bca0 (alimenta ElimNosDeApoio)
    from .rede_ldf import marcar_apoios
    marcar_apoios(rede)
    # NormalizarLajes 0x140018800: por contorno, idas e voltas (0x140018980) e rotação (0x140018bd0); eliminação
    # de nós (0x140019240); bordo livre paralelo às vigotas (0x14001a640)
    for im in out:
        out[im][0] = rodar_contorno(rede, tirar_idas_e_voltas(out[im][0]))
    conts = {im: v[0] for im, v in out.items()}
    eliminar_nos(rede, conts, dat_vigas)
    bordo_livre_vigotas(rede, dat, conts)
    # 2ª marcação (listas reduzidas; é a que vale para a gravação)
    marcar_apoios(rede)
    rede.contornos = conts
    return {im: tuple(v) for im, v in out.items()}
