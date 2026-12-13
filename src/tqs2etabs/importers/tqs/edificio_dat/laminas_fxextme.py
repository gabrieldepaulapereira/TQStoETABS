"""Lâminas de pilar DSC geradas pelo FXEXTME quando o DAT não as traz — LAMINAS-DSC-FXEXTME-001.

Porte do CDiscPil (FXEXTME 0x140264c30; igual ao EAGME 0x1802645c0), chamado por 0x1401220a0 quando m_lamedit está vazio,
com os critérios do ESPACIAL/CRITPOR.DAT: compr mín de faixa (+0x40), compr máx (+0x48), compr máx em larguras (+0x50) e
nº mín de faixas por lâmina (+0x58); tolerância = DESFOR (+0x2cc). Passos: decompor o polígono em lâminas (pernas)
(0x140245b60); com duas ou mais, separar a mais longa pelas suas duas faces (0x140264fe0) e repetir com os pedaços; cada
pedaço de uma só lâmina é dividido em faixas ao longo do eixo principal (0x1402654a0). Unidades: cm.
Conferência: ABC_289 V29 (49_53teto, seções sem m_lamedit) contra o LDF do TQS — tests/test_laminas_fxextme.py.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

TOL = 0.001   # DAT_14067dd30
PAR = 0.01    # DAT_14067dd40


@dataclass(frozen=True)
class CriteriosFaixa:
    minimo: float = 30.0
    maximo: float = 100.0
    larguras: float = 3.0
    n_minimo: int = 2
    tol: float = 0.1


def _dist(a, b):
    return math.hypot(b[0] - a[0], b[1] - a[1])


def _iguais(a, b):
    return _dist(a, b) < TOL


def _inter_retas(a, b, c, d):
    """0x14032da60/0x14032d810: None se paralelas (componentes unitárias a < 0,01)."""
    a1, b1 = b[1] - a[1], a[0] - b[0]
    c1 = -(a1 * a[0] + b1 * a[1])
    a2, b2 = d[1] - c[1], c[0] - d[0]
    c2 = -(a2 * c[0] + b2 * c[1])
    n1, n2 = math.hypot(a1, b1), math.hypot(a2, b2)
    if n1 == 0 or n2 == 0:
        return None
    u, v = (a1 / n1, b1 / n1), (a2 / n2, b2 / n2)
    if abs(u[0] - v[0]) < PAR and abs(u[1] - v[1]) < PAR or abs(u[0] + v[0]) < PAR and abs(u[1] + v[1]) < PAR:
        return None
    det = a1 * b2 - a2 * b1
    if det == 0:
        return None
    return (b1 * c2 - b2 * c1) / det, (a2 * c1 - a1 * c2) / det


def _fora(p, a, b):
    """0x14032d610: fora do segmento a–b (coordenada dominante); ponta a < 0,001 = dentro."""
    if abs(p[0] - a[0]) < TOL and abs(p[1] - a[1]) < TOL or abs(p[0] - b[0]) < TOL and abs(p[1] - b[1]) < TOL:
        return False
    k = 1 if abs(b[0] - a[0]) <= abs(b[1] - a[1]) else 0
    return abs(b[k] - a[k]) < TOL or (b[k] - p[k]) * (p[k] - a[k]) < 0.0


def _pe(a, b, p):
    """0x14032e020: pé da perpendicular na reta a–b (reta degenerada: o próprio ponto)."""
    d = (b[0] - a[0], b[1] - a[1])
    L2 = d[0] * d[0] + d[1] * d[1]
    if L2 == 0:
        return p
    t = ((p[0] - a[0]) * d[0] + (p[1] - a[1]) * d[1]) / L2
    return a[0] + t * d[0], a[1] + t * d[1]


def _angulo(a, b, c, d):
    la, lb = _dist(a, b), _dist(c, d)
    if la < TOL or lb < TOL:
        return math.pi
    x = ((b[0] - a[0]) * (d[0] - c[0]) + (b[1] - a[1]) * (d[1] - c[1])) / (la * lb)
    return math.acos(max(-1.0, min(1.0, x)))


def _cruz(a, b, c, d):
    return (b[0] - a[0]) * (d[1] - c[1]) - (b[1] - a[1]) * (d[0] - c[0])


def _dentro(pts, p, tol=TOL):
    """0x140334880/0x14032e6b0: dentro ou sobre o contorno."""
    n = len(pts)
    dentro = False
    for i in range(n):
        a, b = pts[i], pts[(i + 1) % n]
        f = _pe(a, b, p)
        if abs(p[0] - a[0]) < tol and abs(p[1] - a[1]) < tol or _dist(p, f) < tol and not _fora(f, a, b):
            return True
        if (a[1] > p[1]) != (b[1] > p[1]) and p[0] < (b[0] - a[0]) * (p[1] - a[1]) / (b[1] - a[1]) + a[0]:
            dentro = not dentro
    return dentro


def _area(pts):
    return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(pts, pts[1:] + pts[:1]))) / 2


def _aberto(pts):
    pts = [tuple(map(float, p)) for p in pts]
    return pts[:-1] if len(pts) > 1 and _iguais(pts[0], pts[-1]) else pts


# ------------------------------------------------------------------ pernas (0x140245b60)
def _ordenar_na_reta(a, b, pontos):
    d = (b[0] - a[0], b[1] - a[1])
    pes = [_pe(a, b, p) for p in pontos]
    return sorted(pes, key=lambda p: (p[0] - a[0]) * d[0] + (p[1] - a[1]) * d[1])


def _espessura(P, i, j):
    """0x140246730: espessura entre as arestas paralelas i e j (None = não formam lâmina)."""
    n = len(P)

    def quase_reto(k):  # 0x140246fe0
        k = n - 1 if k < 0 else 0 if k >= n else k
        a, b, c = P[k], P[(k + 1) % n], P[(k + 2) % n]
        return 0.001 < abs(math.degrees(_angulo(a, b, b, c))) < 15.0

    if quase_reto(i - 1) or quase_reto(i):
        return None
    a1, b1, a2, b2 = P[i], P[(i + 1) % n], P[j], P[(j + 1) % n]
    if _inter_retas(a1, b1, a2, b2) is not None:
        return None
    meio = lambda p, q: ((p[0] + q[0]) / 2, (p[1] + q[1]) / 2)  # noqa: E731

    def livre(p, q):  # 0x140247410: nenhuma outra aresta cruza p–q
        for k in range(n):
            if k in (i, j):
                continue
            s, f = P[k], P[(k + 1) % n]
            if any(abs(u[0] - w[0]) < 0.01 and abs(u[1] - w[1]) < 0.01 for u in (p, q) for w in (s, f)):
                continue
            x = _inter_retas(p, q, s, f)
            if x is not None and not _fora(x, p, q) and not _fora(x, s, f):
                return False
        return True

    m1, m2 = meio(a1, b1), meio(a2, b2)
    if not all(livre(p, q) for p, q in ((m1, m2), (a1, a2), (a1, b2), (b1, a2), (b1, b2))):
        return None
    if not _dentro(P, meio(m1, m2)):
        return None
    e = None
    for p, s, f in ((a1, a2, b2), (b1, a2, b2), (a2, a1, b1), (b2, a1, b1)):  # 0x140247210
        q = _pe(s, f, p)
        ok = False
        for v in (s, f):
            if abs(q[0] - v[0]) < 2.0 and abs(q[1] - v[1]) < 2.0:
                q, ok = v, True
                break
        if ok or not _fora(q, s, f):
            e = _dist(p, q)
    if e is None:
        return None
    o = _ordenar_na_reta(a1, b1, (a1, b1, a2, b2))
    return None if _dist(o[1], o[2]) < _dist(o[0], o[3]) * 0.4 else e


def pernas(poligono) -> list:
    """Lâminas do polígono: [(ponto inicial do eixo, ponto final, espessura)]."""
    P = [tuple(map(float, p)) for p in poligono]
    if len(P) < 2 or abs(P[0][0] - P[-1][0]) > 0.01 or abs(P[0][1] - P[-1][1]) > 0.01:
        P = list(P)
    else:  # 0x140246380: tira o fechamento e os vértices colineares (produto vetorial < 0,01)
        P = P[:-1]
        k = 0
        while k < len(P) - 2:
            n = len(P)
            a, b, c = P[k], P[(k + 1) % n], P[(k + 2) % n]
            if abs(_cruz(a, b, b, c)) < 0.01:
                del P[(k + 1) % n]
                k = 0
            else:
                k += 1
    n = len(P)
    if n <= 3:
        return []
    out = []
    for i in range(n - 2):
        for j in range(i + 2, n):
            e = _espessura(P, i, j)
            if e is None or e < 8.0:
                continue
            a1, b1, a2, b2 = P[i], P[(i + 1) % n], P[j], P[(j + 1) % n]
            p = ((a1[0] + b2[0]) / 2, (a1[1] + b2[1]) / 2)  # 0x140247e00
            q = ((b1[0] + a2[0]) / 2, (b1[1] + a2[1]) / 2)
            if _dist(p, a1) >= e or _dist(q, b1) >= e:
                o = _ordenar_na_reta(p, q, (a1, b1, a2, b2))
                p, q = o[1], o[2]
            out.append((p, q, e))
    while True:  # 0x1402479a0: o mesmo retângulo visto nas duas direções — sai o mais curto
        tirar = None
        for i in range(len(out) - 1):
            pi, qi, ei = out[i]
            for j in range(i + 1, len(out)):
                pj, qj, ej = out[j]
                li, lj = _dist(pi, qi), _dist(pj, qj)
                if (abs((pi[0] + qi[0]) - (pj[0] + qj[0])) / 2 <= 0.5 and abs((pi[1] + qi[1]) - (pj[1] + qj[1])) / 2
                        <= 0.5 and abs(ei - lj) <= 0.5 and abs(ej - li) <= 0.5):
                    tirar = i if li < lj else j
                    break
            if tirar is not None:
                break
        if tirar is None:
            return out
        del out[tirar]


# ------------------------------------------------------------------ corte por reta (0x1402ce0d0)
def _limpar(pts, tol):
    """0x1400ecb50/0x1400ecc00/0x1400eca50: repetidos, depois vértices alinhados (|produto| < tol)."""
    out = []
    for p in pts:
        if not (out and _iguais(out[-1], p)):
            out.append(p)
    if len(out) > 2 and _dist(out[0], out[-1]) < tol:
        out = out[:-1]
    mudou = True
    while mudou and len(out) > 2:
        mudou = False
        n = len(out)
        for k in range(n):
            a, b, c = out[k], out[(k + 1) % n], out[(k + 2) % n]
            if abs(_cruz(a, b, b, c)) < tol:
                del out[(k + 1) % n]
                mudou = True
                break
    return out


def _cortar_um(P, a, b, tol):
    """0x1402ce430: [parte 1, parte 2] ou None."""
    xs, ys = [p[0] for p in P], [p[1] for p in P]
    lx, ly = sorted((a[0], b[0])), sorted((a[1], b[1]))
    if min(xs) > lx[1] + tol or min(ys) > ly[1] + tol or max(xs) < lx[0] - tol or max(ys) < ly[0] - tol:
        return None
    n = len(P)
    cr = []
    for i in range(n):
        s, f = P[i], P[(i + 1) % n]
        x = _inter_retas(a, b, s, f)
        if x is None or _fora(x, s, f) or any(abs(x[0] - c[0][0]) < 0.01 and abs(x[1] - c[0][1]) < 0.01 for c in cr):
            continue
        cr.append((x, i, (b[0] - a[0]) * (x[0] - a[0]) + (b[1] - a[1]) * (x[1] - a[1])))
    cr.sort(key=lambda c: c[2])
    ind = lambda pts, x: next((k for k, p in enumerate(pts) if _iguais(p, x)), -1)  # noqa: E731
    for c1, c2 in zip(cr, cr[1:]):
        k1, k2 = ind(P, c1[0]), ind(P, c2[0])
        if k1 >= 0 and k2 >= 0 and ((k1 + 1) % n == k2 or (k2 + 1) % n == k1):
            continue
        if not _dentro(P, ((c1[0][0] + c2[0][0]) / 2, (c1[0][1] + c2[0][1]) / 2), tol):
            continue
        Q = list(P)
        e1, e2 = c1[1], c2[1]
        i1 = ind(Q, c1[0])
        if i1 < 0:
            Q.insert(e1 + 1, c1[0])
            i1 = e1 + 1
            if e1 < e2:
                e2 += 1
        i2 = ind(Q, c2[0])
        if i2 < 0:
            Q.insert(e2 + 1, c2[0])
            i2 = e2 + 1
            if e2 + 1 <= i1:
                i1 += 1
        m = len(Q)
        partes = []
        for u, v in ((i1, i2), (i2, i1)):
            seq, k = [], u
            while k != v:
                seq.append(Q[k])
                k = (k + 1) % m
            seq = _limpar(seq + [Q[v]], tol)
            if len(seq) >= 3:
                partes.append(seq)
        return partes
    return None


def cortar(P, a, b, tol) -> list:
    """LAMINAS-CORTE-UMA-PASSADA-001 (FXEXTME 0x1402ce0d0): o laço de corte para quando 0x1402ce300 acha a lista
    de pedaços igual à anterior, mas compara com a cópia recém-feita (0x140122bb0 = atribuição do vetor;
    0x1400ec170/0x1400ec220 = igualdade de polígono) — sai sempre depois da 1ª passada. Logo cada pedaço é cortado
    no máximo uma vez por reta (o 1º par de cruzamentos de 0x1402ce430). MANSÃO SEARA P7 (U de pernas 30→19→30 cm):
    = m_lamedit gravado pelo Modelador (10 lâminas, perna esquerda + mesa numa lâmina em L); 2 216 seções com
    m_lamedit em 50 edifícios: +9 iguais, nenhuma perdida. A regra antiga (repetir até 200 passadas) está em
    artifacts/regras_aposentadas/laminas_corte_repetido_2026-12-09/."""
    r = _cortar_um(list(P), a, b, tol)
    return [list(P)] if r is None else r


def _paralela(a, b, d):
    """0x140332910: reta a–b deslocada de d (0x140332810)."""
    L = _dist(a, b)
    if L < TOL:
        return a, b
    n = ((b[1] - a[1]) / L * d, (a[0] - b[0]) / L * d)
    return (a[0] + n[0], a[1] + n[1]), (b[0] + n[0], b[1] + n[1])


# ------------------------------------------------------------------ faixas (0x1402654a0)
def _eixo_principal(P):
    A = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(P, P[1:] + P[:1])) / 2
    if abs(A) < TOL:
        return 0.0
    cx = sum((a[0] + b[0]) * (a[0] * b[1] - b[0] * a[1]) for a, b in zip(P, P[1:] + P[:1])) / (6 * A)
    cy = sum((a[1] + b[1]) * (a[0] * b[1] - b[0] * a[1]) for a, b in zip(P, P[1:] + P[:1])) / (6 * A)
    ix = iy = ixy = 0.0
    for a, b in zip(P, P[1:] + P[:1]):
        x0, y0, x1, y1 = a[0] - cx, a[1] - cy, b[0] - cx, b[1] - cy
        c = x0 * y1 - x1 * y0
        ix += (y0 * y0 + y0 * y1 + y1 * y1) * c / 12
        iy += (x0 * x0 + x0 * x1 + x1 * x1) * c / 12
        ixy += (x0 * y1 + 2 * x0 * y0 + 2 * x1 * y1 + x1 * y0) * c / 24
    s = 1 if A > 0 else -1
    ix, iy, ixy = abs(ix), abs(iy), ixy * s
    r = math.sqrt((ix - iy) ** 2 + 4 * ixy * ixy)
    imax, imin = (ix + iy + r) / 2, (ix + iy - r) / 2
    if abs(imax - imin) / imax < 1e-5 or abs(ixy) < 1e-5:  # 0x14027fb40
        return math.pi / 2 if ix > iy else 0.0
    # 0x14027fb40: atan((Ix − Imin)/Ixy) com o sinal do Ixy do FXEXTME (contorno percorrido; 0x14027f930)
    return math.atan((ix - imin) / ixy)


def _numero_faixas(c: CriteriosFaixa, L, esp):
    """0x140265c80: (passo, nº de faixas)."""
    if L == 0.0:
        return 0.0, 0
    p = L / (c.n_minimo or 2)
    if p < c.minimo:
        p = c.minimo
    if c.larguras * esp < p:
        p = c.larguras * esp
    if p > c.maximo:
        p = c.maximo
    n = int(L / p - 0.01) + 1
    return L / n, n


def _faixas(P, c: CriteriosFaixa) -> list:
    ang = _eixo_principal(P)
    cs, sn = math.cos(ang), math.sin(ang)
    loc = [(x * cs + y * sn, -x * sn + y * cs) for x, y in P]
    x0, x1 = min(p[0] for p in loc), max(p[0] for p in loc)
    y0, y1 = min(p[1] for p in loc), max(p[1] for p in loc)
    passo, n = _numero_faixas(c, x1 - x0, y1 - y0)
    if n < 2:
        return [P]
    lista = [P]
    for k in range(1, n):
        x = x0 + k * passo
        a, b = ((x * cs - y * sn, x * sn + y * cs) for y in (y0, y0 + 100.0))
        lista = [q for p in lista for q in cortar(p, a, b, c.tol) if _area(q) >= 5.0]
    return lista


def laminas_secao(poligono, criterios: CriteriosFaixa = CriteriosFaixa()) -> list:
    """Lâminas (polígonos fechados, cm) da seção."""
    fila, out = [_aberto(poligono)], []
    while fila and len(out) < 500:
        P = fila.pop(0)
        bb = (max(p[0] for p in P) - min(p[0] for p in P)) * (max(p[1] for p in P) - min(p[1] for p in P))
        if bb == 0.0 or _area(P) / bb < 0.01:  # 0x140265e70
            continue
        L = pernas(P + P[:1])
        if len(L) < 2:
            out += _faixas(P, criterios)
            continue
        p, q, e = max(L, key=lambda t: _dist(t[0], t[1]))  # 0x140264fe0 (a 1ª das mais longas)
        novos = []
        if _dist(p, q) >= TOL:
            r1, r2 = _paralela(p, q, e / 2), _paralela(p, q, -e / 2)
            for parte in cortar(P, *r1, criterios.tol):
                novos += cortar(parte, *r2, criterios.tol)
        fila += novos
        if len(novos) == 1:
            out += _faixas(fila.pop(0), criterios)
    return [f + f[:1] for f in out]


def ler_criterios(raiz, tol: float = 0.1) -> CriteriosFaixa:
    """Critérios do ESPACIAL/CRITPOR.DAT (linhas "Compr min de faixa"…); ausente: padrão do TQS."""
    from pathlib import Path
    f = Path(raiz) / "ESPACIAL" / "CRITPOR.DAT"
    d: dict = {}
    if f.is_file():
        for ln in f.read_text("cp1252", errors="replace").splitlines():
            t = ln.split(None, 1)
            if len(t) == 2:
                for k, rot in (("minimo", "Compr min de faixa"), ("maximo", "Compr max de faixa"),
                               ("larguras", "Compr max em larguras de faixa"), ("n_minimo", "Número mín de faixas/lâmina")):
                    if t[1].startswith(rot):
                        d[k] = int(float(t[0])) if k == "n_minimo" else float(t[0])
    return CriteriosFaixa(tol=tol, **d)


def gerador_laminas(raiz):
    """Função (secao, contpil) → lâminas, para sombra_pilares.pilares_planta."""
    from .rede_ldf import tolerancia_desfor
    criterios = ler_criterios(raiz, tolerancia_desfor(raiz))
    return lambda secao, _contpil: laminas_secao(secao["polig"], criterios)
