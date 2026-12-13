"""Reações das lajes NÃO discretizadas nos apoios do contorno — porte literal do FXFORMAS (Formas do TQS).

O FXFORMAS calcula, para cada laje, a parcela da carga que vai a cada lado do contorno (viga ou pilar) e grava
no arquivo de trabalho FOR####.CDV (0x1401401f0, cabeçalho 12345; registro: viga | −pilar, trecho, lado, valor,
±laje, lado da laje, caso). O FGREFOR lê o CDV (0x14005da50/0x14005dce0): nas vigas tira da carga do trecho as
reações das lajes discretizadas (0x14000d590: carga − valor), de modo que na grelha ficam só as das lajes NÃO
discretizadas; nos pilares soma as das não discretizadas e grava força nodal no CG (0x140016c80, GRE_CARENF).
Aqui calculamos as mesmas reações direto do contorno (sem ler o CDV, que é saída do TQS e só serve de gabarito).

Laço por laje (0x140105130): contorno (0x140103d50: nós do LDF, polígono no modo do PARFOR L50 — 2 = faces
internas, 0x1400a9180); laje com 4 lados em ângulo reto e sem lado parcialmente apoiado (0x14010bc10), sem pilar
interno (0x140138710/0x14013f4a0) → processo retangular 'R' (0x14010b6c0 + 0x14011e040 "CINFL" + 0x14010b850);
senão processo geral 'G' (0x140106250 "MONCL" + 0x140107de0 + 0x1401326a0 + 0x1401089f0):
- MONCL: reta de cada lado; peso do lado engastado 'E' = 1 + c·(√3 − 1) (c = coeficiente do lado; 0 → PARFOR
  L55); nos cantos côncavos, raio da charneira pela soma dos unitários ponderados;
- amostragem: varredura horizontal da caixa do polígono com nx, ny = ⌊vão/L47 + 1⌋ limitado a [L48, L49]
  divisões; pontos com passo dx, alternando ±dy/3 e defasagem acumulada dx/3 por par de interseções;
- cada ponto vai ao lado apoiado de menor distância à reta ÷ peso (0x140107310; empate < 0,01 resolvido pela
  projeção no lado) ou a um pilar interno (distância ao CG ÷ 1,366025, 0x140138ac0); cada ponto vale 100;
- homogeneização (PARFOR L53 = 1, 0x1401326a0): lados consecutivos colineares (≤ 0,02 rad) do mesmo tipo
  'N'/'E' repartem a contagem pelo comprimento;
- reação: contagem/total × carga total da laje (área do polígono × carga por área do caso); viga em tf/m
  (÷ comprimento do lado), pilar em tf.
Unidades internas do FXFORMAS: cm; aqui o polígono vem em cm e as reações saem em tf e tf/m.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from pathlib import Path

SQ3M1 = 0.7320508075688801  # √3 − 1 (0x140106250)
PILAR_DIV = 1.366025  # 0x140138ac0
INF = 1e20
TOL = 0.001  # DAT_1404ab600
LADO_NULO_CM = 0.01  # DAT_1404dcdb8 (0x140103d50)


@dataclass
class CriteriosParfor:
    """PARFOR.DAT do edifício (bloco lido em 0x1400fae40): L47 módulo de discretização (cm), L48/L49 mínimo/máximo
    de pontos por eixo, L50 contorno (0 nós, 1 eixos, 2 faces internas), L53 homogeneiza carga por lado, L55 fator
    de engastamento parcial (padrão do coeficiente do lado 'E' quando ele é 0); L54 cargas em lajes (0 telhado,
    1 critério ponderado; 0x1400fc1d0 linha 0x36 → DAT_140c28624, padrão 0 em 0x1400fb4b0) e L137 discretização de
    carga/área em cm (0x1400fc1d0 linha 0x89 → DAT_140c28640, padrão 50 em 0x140046c60)."""
    modulo: float = 10.0
    nmin: int = 10
    nmax: int = 150
    modo: int = 2
    homogeneiza: int = 1
    fator_engaste: float = 1.0
    ponderado: int = 0
    passo_area: float = 50.0


def ler_parfor(raiz: Path) -> CriteriosParfor:
    c = CriteriosParfor()
    f = Path(raiz) / "PARFOR.DAT"
    if not f.is_file():
        return c
    try:
        linhas = f.read_text("cp1252", errors="replace").splitlines()

        def v(n):
            return linhas[n - 1].split()[0]
        c.modulo = float(v(47)); c.nmin = int(float(v(48))); c.nmax = int(float(v(49)))
        c.modo = int(float(v(50))); c.homogeneiza = int(float(v(53))); c.fator_engaste = float(v(55))
    except (IndexError, ValueError):
        return CriteriosParfor()
    try:
        c.ponderado = int(float(v(54)))
        c.passo_area = float(v(137))
    except (IndexError, ValueError):
        pass
    return c


@dataclass
class Lado:
    """Lado k do contorno (do vértice k ao k+1): tipo 'L' livre, 'E' engastado, 'N' apoiado; coeficiente do
    engaste (0 → PARFOR L55); apoio ('viga', identobj) | ('pilar', identobj) | None."""
    tipo: str
    coef: float = 0.0
    apoio: tuple | None = None


@dataclass
class Reacoes:
    metodo: str  # 'R' ou 'G'
    fracoes: list  # fração da carga total por lado (0 nos livres)
    pilares_internos: dict = field(default_factory=dict)  # {id do pilar: fração}
    pontos_sem_lado: int = 0


# ---------------------------------------------------------------- geometria do FXFORMAS
def _dist(a, b):  # 0x1401af840
    return math.hypot(b[0] - a[0], b[1] - a[1])


def _reta(p1, p2):  # 0x1401afa40: a, b, c com a·x + b·y + c = 0
    return p2[1] - p1[1], p1[0] - p2[0], p2[0] * p1[1] - p1[0] * p2[1]


def _cruz(p1, p2, p3, p4):  # 0x1401b0350
    return (p2[0] - p1[0]) * (p4[1] - p3[1]) - (p2[1] - p1[1]) * (p4[0] - p3[0])


def _angulo(p1, p2, p3, p4):
    """0x1401b01f0: ângulo (rad, 0..π) entre p1→p2 e p3→p4."""
    u = (p2[0] - p1[0], p2[1] - p1[1]); w = (p4[0] - p3[0], p4[1] - p3[1])
    nu, nw = math.hypot(*u), math.hypot(*w)
    if nu == 0 or nw == 0:
        return 0.0
    return math.acos(max(-1.0, min(1.0, (u[0] * w[0] + u[1] * w[1]) / (nu * nw))))


def _inter_retas(r1, r2):
    """0x1401afa90: interseção de duas retas (a, b, c); None se paralelas (normais iguais/opostas a 0,001)."""
    a1, b1, c1 = r1; a2, b2, c2 = r2
    n1, n2 = math.hypot(a1, b1), math.hypot(a2, b2)
    if n1 == 0 or n2 == 0:
        return None
    s1, s2, t1, t2 = b1 / n1, b2 / n2, a1 / n1, a2 / n2
    if not ((abs(s1 - s2) >= 0.001 or abs(t1 - t2) >= 0.001) and (abs(s1 + s2) >= 0.001 or abs(t1 + t2) >= 0.001)):
        return None
    den = b2 * a1 - a2 * b1
    if den == 0:
        return None
    return (c2 * b1 - c1 * b2) / den, (a2 * c1 - c2 * a1) / den


def _no_segmento(p, a, b) -> bool:
    """0x1401b0780 (resultado 0 = dentro): ponto numa ponta (0,001) ou dentro da faixa em x (em y se vertical)."""
    if (abs(p[0] - a[0]) < TOL and abs(p[1] - a[1]) < TOL) or (abs(p[0] - b[0]) < TOL and abs(p[1] - b[1]) < TOL):
        return True
    if abs(b[0] - a[0]) <= TOL:
        if (b[1] - p[1]) * (p[1] - a[1]) >= 0:
            return not (abs(b[1] - a[1]) < TOL)
        return False
    return (b[0] - p[0]) * (p[0] - a[0]) >= 0


def _pe_perpendicular(a, b, p):
    """0x1401afcb0: pé da perpendicular de p à reta a–b (p se degenerado)."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    L2 = dx * dx + dy * dy
    if L2 == 0:
        return p
    t = ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L2
    return a[0] + t * dx, a[1] + t * dy


def _area(pts):
    n = len(pts) - 1
    return 0.5 * sum(pts[i][0] * pts[i + 1][1] - pts[i + 1][0] * pts[i][1] for i in range(n))


# ---------------------------------------------------------------- processo retangular 'R'
def _lados_retangulo(pts, lados, apoios_crus):
    """0x14010bc10: lado do retângulo (1..4) de cada aresta, ou None se a laje não é retangular (ângulo ≠ 0/90°,
    mais de 4 lados, ou lado com trecho livre e trecho apoiado)."""
    n = len(lados)
    lado_ret = [0] * n
    apoiado = [0.0] * 6
    s = 1
    for k in range(n):
        sk = 1 if s == 5 else s
        lado_ret[k] = sk
        if apoios_crus[k]:
            apoiado[sk] += _dist(pts[k], pts[k + 1])
        p3 = pts[k + 2] if k + 2 <= n else pts[1]
        ang = _angulo(pts[k], pts[k + 1], pts[k + 1], p3)
        if abs(ang) > 0.001 and abs(ang - math.pi / 2) > 0.001:
            return None
        if abs(ang - math.pi / 2) <= 0.001:
            s += 1
            if s > 5:
                return None
    for k in range(n):
        if not apoios_crus[k] and apoiado[lado_ret[k]] != 0.0:
            return None
    return lado_ret


def _cinfl(pts, lados, lado_ret):
    """0x14010b6c0 + 0x14011e040: coeficiente por lado do retângulo (fração da carga) e comprimento apoiado."""
    lx = ly = 0.0
    apoiado = [0.0] * 5
    for k, lk in enumerate(lados):
        L = _dist(pts[k], pts[k + 1])
        s = lado_ret[k]
        if s in (1, 3):
            lx += L
        else:
            ly += L
        if lk.tipo != "L" and lk.apoio is not None:
            apoiado[s] += L
    lx *= 0.5; ly *= 0.5
    if lx <= ly:
        dmax, dmin, longo, curto = ly, lx, 2, 1
    else:
        dmax, dmin, longo, curto = lx, ly, 1, 2
    C = [0.0] * 5
    livres = [s for s in (1, 2, 3, 4) if apoiado[s] == 0.0]
    nl = len(livres)
    if nl == 0:
        C[longo] = C[longo + 2] = 0.5 - dmin / (dmax * 4.0)
        C[curto] = C[curto + 2] = dmin / (dmax * 4.0)
    elif nl == 1:
        f = livres[0]
        a1, a2 = (2, 4) if f in (1, 3) else (1, 3)
        op = f + 2 if f < 3 else f - 2
        if f in (longo, longo + 2):
            if dmax <= dmin * 2.0:
                C[op] = dmax / (dmin * 4.0)
                C[a1] = C[a2] = 0.5 - dmax / (dmin * 8.0)
            else:
                C[op] = 1.0 - dmin / dmax
                C[a1] = C[a2] = dmin / (dmax * 2.0)
        else:
            C[op] = dmin / (dmax * 4.0)
            C[a1] = C[a2] = 0.5 - dmin / (dmax * 8.0)
    elif nl == 2:
        f = next(s for s in (1, 2, 3) if apoiado[s] == 0.0)
        op = 1 if f + 2 == 5 else f + 2
        if apoiado[op] == 0.0:
            if f == 2:
                C[1] = C[3] = 0.5
            else:
                C[2] = C[4] = 0.5
        else:
            if f == 1:
                i1, i2 = (3, 4) if apoiado[2] == 0.0 else (2, 3)
            elif f == 2:
                i1, i2 = 4, 1
            else:
                i1, i2 = 1, 2
            if i1 in (curto, curto + 2):
                i1, i2 = i2, i1
            C[i1] = 1.0 - dmin / (dmax * 2.0)
            C[i2] = dmin / (dmax * 2.0)
    elif nl == 3:
        s = next(s for s in (1, 2, 3, 4) if apoiado[s] != 0.0)
        C[s] = 1.0
    else:
        return None
    return C, apoiado


# ---------------------------------------------------------------- processo geral 'G'
def _moncl(pts, lados, fator_padrao):
    """0x140106250: retas, pesos e raios das charneiras nos cantos côncavos (A, B) por vértice (1-based)."""
    N = len(pts)  # pontos (fechado): vértices 1..N, lados 1..N−1
    n = N - 1
    P = [None] + list(pts)  # 1-based
    reta, peso = [None] * (n + 1), [0.0] * (n + 1)
    for k in range(1, n + 1):
        a, b, c = _reta(P[k], P[k + 1])
        reta[k] = (a, b, c)
        w = math.hypot(a, b)
        if lados[k - 1].tipo == "E":
            cf = lados[k - 1].coef or fator_padrao
            w *= cf * SQ3M1 + 1.0
        peso[k] = w
    concavo = False
    for k in range(1, n + 1):
        k2 = k + 2 if k + 2 <= N else 2
        if _cruz(P[k], P[k + 1], P[k + 1], P[k2]) <= -0.1:
            concavo = True
            break
    A = [None] * (N + 1)
    B = [None] * (N + 1)
    for k in range(1, n + 1):
        kp = k + 1  # vértice do canto (entre o lado k e o k+1)
        k2 = kp + 1 if kp + 1 <= N else 2
        v0, v1, v2 = P[k], P[kp], P[k2]
        t_in = lados[k - 1].tipo
        t_out = lados[(kp - 1) % n].tipo if kp != N else lados[0].tipo
        reflexo = _cruz(v0, v1, v1, v2) < 0.05
        if not reflexo and not (concavo and t_in != "L" and t_out != "L"):
            continue
        L1, L2 = _dist(v0, v1), _dist(v1, v2)
        if L1 == 0 or L2 == 0:
            raise ValueError("MONCL: lado de comprimento nulo")
        u1 = [(v1[0] - v0[0]) / L1, (v1[1] - v0[1]) / L1]
        u2 = [(v2[0] - v1[0]) / L2, (v2[1] - v1[1]) / L2]
        cf = lados[k - 1].coef or fator_padrao
        fe = cf * SQ3M1 + 1.0
        if t_in == "E":
            if not reflexo:
                u2 = [u2[0] * fe, u2[1] * fe]
            else:
                u1 = [u1[0] * fe, u1[1] * fe]
        if t_out == "E":
            if not reflexo:
                u1 = [u1[0] * fe, u1[1] * fe]
            else:
                u2 = [u2[0] * fe, u2[1] * fe]
        A[kp] = (v1[0] - u1[0] - u2[0], v1[1] - u1[1] - u2[1])
        if _cruz((0.0, 0.0), tuple(u1), (0.0, 0.0), tuple(u2)) >= 0.05:
            if not reflexo:
                B[kp] = (v1[0] - u1[0] + u2[0], v1[1] - u1[1] + u2[1])
            else:
                B[kp] = (v1[0] + u1[0] - u2[0], v1[1] + u1[1] - u2[1])
        else:
            n1 = ((v1[1] - v0[1]) / L1, (v0[0] - v1[0]) / L1)
            n2 = ((v2[1] - v1[1]) / L2, (v1[0] - v2[0]) / L2)
            B[kp] = (v1[0] - n1[0] - n2[0], v1[1] - n1[1] - n2[1])
    # canto 1 = canto N (0x140106250, fim)
    A[1], B[1] = A[N], B[N]
    return P, reta, peso, A, B


def _atribuir(p, P, lados, reta, peso, A, B, pilares):
    """0x140107310 + 0x140138ac0: lado (1-based) ou −(índice do pilar interno, 1-based) do ponto; 0 se nenhum."""
    N = len(P) - 1
    melhor, res = INF, 0
    for k in range(1, N):
        if lados[k - 1].tipo == "L" or lados[k - 1].apoio is None:
            continue
        vk, vk1 = P[k], P[k + 1]
        if A[k] is not None:
            b = B[k]
            if (b[0] - vk[0]) * (p[1] - b[1]) - (b[1] - vk[1]) * (p[0] - b[0]) >= 0.0:
                continue
        if A[k + 1] is not None:
            b = B[k + 1]
            if (b[0] - vk1[0]) * (p[1] - b[1]) - (b[1] - vk1[1]) * (p[0] - b[0]) < 0.0:
                continue
        w = peso[k]
        if w == 0.0:
            continue
        a, bb, c = reta[k]
        d = abs(a * p[0] + bb * p[1] + c) / w
        if abs(d - melhor) < 0.01:
            j = res
            pe = _pe_perpendicular(P[j], P[j + 1], p) if j > 0 else None
            if j > 0 and _no_segmento(pe, P[j], P[j + 1]):
                continue
            pe2 = _pe_perpendicular(vk, vk1, p)
            if not _no_segmento(pe2, vk, vk1):
                dj = min(_dist(p, P[j]), _dist(p, P[j + 1])) if j > 0 else INF
                if dj <= _dist(p, vk) and dj <= _dist(p, vk1):
                    continue
            res = k
        elif d < melhor:
            melhor, res = d, k
    for i, (_pid, q) in enumerate(pilares, start=1):
        d = _dist(p, q) / PILAR_DIV
        if d < melhor:
            melhor, res = d, -i
    return res


def _divisoes(vmax, vmin, crit):
    """0x140107d30."""
    vao = abs(vmax - vmin)
    n = int(vao / crit.modulo + 1.0)
    if n < crit.nmin:
        n = crit.nmin
    elif n > crit.nmax:
        n = crit.nmax
    return vao / n, n


def _amostrar(P, lados, reta, peso, A, B, pilares, crit):
    """0x140107de0: contagens (100 por ponto) por lado e por pilar interno."""
    N = len(P) - 1
    xs = [P[i][0] for i in range(1, N + 1)]
    ys = [P[i][1] for i in range(1, N + 1)]
    xmin, xmax, ymin, ymax = min(xs), max(xs), min(ys), max(ys)
    dx, _nx = _divisoes(xmax, xmin, crit)
    dy, ny = _divisoes(ymax, ymin, crit)
    cont = [0] * (N + 1)
    cont_p = [0] * (len(pilares) + 1)
    total = 0
    falhas = 0
    lim_dx = dx - 0.001
    passo_x, passo_y = dx / 3.0, dy / 3.0
    defas = 0.0
    yv = dy * 0.5 + ymin
    for j in range(ny):
        reta_h = (0.0, -1.0, yv)  # 0x1401b08a0 com ângulo 0
        alt = 2 if (j % 6) > 2 else 1
        xs_int = []
        for k in range(1, N):
            r = _reta(P[k], P[k + 1])
            x = _inter_retas(reta_h, r)
            if x is not None and _no_segmento(x, P[k], P[k + 1]):
                if len(xs_int) >= 128:
                    raise ValueError("Forma muito complicada")
                xs_int.append(x)
        m = len(xs_int)
        if m % 2:
            m -= 1
        # o TQS descarta a última interseção (em ordem de lado) quando a contagem é ímpar e só então ordena por x
        xs_int = sorted(xs_int[:m], key=lambda t: t[0]) if m else []
        for i in range(0, m, 2):
            xa, ya = xs_int[i]
            xb = xs_int[i + 1][0]
            if xa > xb:
                xa, xb = xb, xa
            x = xa + defas
            defas += passo_x
            if defas > lim_dx:
                defas = 0.0
            y = ya
            while True:
                r = _atribuir((x, y), P, lados, reta, peso, A, B, pilares)
                if r == 0:
                    falhas += 1
                else:
                    total += 100
                    if r > 0:
                        cont[r] += 100
                    else:
                        cont_p[-r] += 100
                x += dx
                if alt == 2:
                    alt = 0
                    y = ya + passo_y
                else:
                    y = ya - passo_y
                alt += 1
                if not (x < xb + 0.001):
                    break
        yv += dy
    return cont, cont_p, total, falhas


def _homogeneizar(P, lados, cont):
    """0x1401326a0 (PARFOR L53 = 1): sequências de lados consecutivos colineares (≤ 0,02 rad) do mesmo tipo 'N'/'E'
    repartem a contagem total pelo comprimento (se > 4)."""
    N = len(P) - 1
    n = N - 1
    marcado = [False] * (N + 1)

    def seg(k):
        return P[k], P[k + 1]

    def colinear(k1, k2):
        a1, b1 = seg(k1); a2, b2 = seg(k2)
        return abs(_angulo(a1, b1, a2, b2)) <= 0.02

    for k in range(1, n + 1):
        if marcado[k] or lados[k - 1].tipo not in ("N", "E"):
            continue
        t = lados[k - 1].tipo
        ini = k
        while True:
            ant = ini - 1 if ini > 1 else n
            if ant == k or marcado[ant] or lados[ant - 1].tipo != t or not colinear(ant, ini):
                break
            ini = ant
        grupo = [ini]
        j = ini
        while True:
            nx = j + 1 if j < n else 1
            if nx == ini or lados[nx - 1].tipo != t or not colinear(j, nx):
                break
            grupo.append(nx)
            j = nx
        for g in grupo:
            marcado[g] = True
        if len(grupo) < 2:
            continue
        soma = sum(cont[g] for g in grupo)
        comp = sum(_dist(*seg(g)) for g in grupo)
        if soma > 4 and comp > 0:
            for g in grupo:
                cont[g] = int(soma * _dist(*seg(g)) / comp + 0.5)


def reacoes_laje(pts_cm: list, lados: list[Lado], crit: CriteriosParfor, pilares_internos=(),
                 apoios_crus=None, forcar_geral: bool = False) -> Reacoes:
    """Frações da carga total da laje por lado (e por pilar interno), como o FXFORMAS.
    ``pts_cm``: polígono FECHADO (um vértice por lado, o último = o primeiro), em cm; ``lados[k]`` vai do vértice k
    ao k+1; ``pilares_internos``: [(id, (x, y) em cm)]; ``apoios_crus``: apoio de cada lado mesmo se livre
    (0x14009cdb0, usado no teste do retângulo; padrão = apoio do lado)."""
    pts = [tuple(p) for p in pts_cm]
    if _dist(pts[0], pts[-1]) >= 0.1:
        pts.append(pts[0])
    n = len(pts) - 1
    if len(lados) != n:
        raise ValueError("lados × vértices do contorno")
    if all(l.tipo == "L" for l in lados):
        raise ValueError("laje sem lado apoiado")
    crus = apoios_crus if apoios_crus is not None else [l.apoio for l in lados]
    # LADO-NULO-REACAO-001: vértices coincidentes do polígono de faces (menos de 0,01 cm, o limite do FXFORMAS em
    # 0x140103d50; MANSÃO 12_G L801, lado da V802 entre duas vigas largas) não formam lado de cálculo: com
    # comprimento de arredondamento (1e-12 cm) o lado levava 20 % dos pontos e q = carga/1e-14 m.
    curtos = [k for k in range(n) if _dist(pts[k], pts[k + 1]) < LADO_NULO_CM]
    if curtos and n - len(curtos) >= 3:
        fica = [k for k in range(n) if k not in curtos]
        r = reacoes_laje([pts[k] for k in fica] + [pts[fica[0]]], [lados[k] for k in fica], crit, pilares_internos,
                         [crus[k] for k in fica], forcar_geral)
        fr = [0.0] * n
        for k, f in zip(fica, r.fracoes):
            fr[k] = f
        return replace(r, fracoes=fr)
    if not pilares_internos and not forcar_geral:
        lr = _lados_retangulo(pts, lados, crus)
        if lr is not None:
            r = _cinfl(pts, lados, lr)
            if r is not None:
                C, apoiado = r
                fr = [0.0] * n
                for k, lk in enumerate(lados):
                    if lk.tipo == "L" or lk.apoio is None:
                        continue
                    s = lr[k]
                    if apoiado[s] > 0:
                        fr[k] = C[s] * _dist(pts[k], pts[k + 1]) / apoiado[s]
                return Reacoes("R", fr)
    P, reta, peso, A, B = _moncl(pts, lados, crit.fator_engaste)
    cont, cont_p, total, falhas = _amostrar(P, lados, reta, peso, A, B, list(pilares_internos), crit)
    if crit.homogeneiza:
        _homogeneizar(P, lados, cont)
    if total <= 0:
        raise ValueError("nenhum ponto atribuído a apoio")
    fr = [cont[k + 1] / total if lados[k].tipo != "L" else 0.0 for k in range(n)]
    pint = {pid: cont_p[i] / total for i, (pid, _q) in enumerate(pilares_internos, start=1) if cont_p[i]}
    return Reacoes("G", fr, pint, falhas)


# ================================================================ carga por área (ARE) em laje NÃO discretizada
# REACOES-CARGA-AREA-LAJE-ND-001 — FXFORMAS: 0x140110de0 l.331–410 (leitura do "L<n> ARE <polígono> VAL q" no passo das
# lajes) → hachura 0x1401b2420 (ângulo 0) → 0x140118420 (pontos do segmento; ponto na laje 0x1401b1a90 / 0x1400b2b50)
# → cargas concentradas tipo 4 de valor q·|A|/N (0x1400171b0) → 0x140118870 (depois do laço das lajes; DAT_140c2863c
# = 0 sempre → grupos de registros consecutivos de mesmo valor) → por ponto 0x140107310 (L54 = 0) ou 0x14011a980
# (L54 = 1) → no fim do grupo 0x1401326a0 + 0x140109990 (fração × soma do grupo).
BASE_PONDERADO = 1000000  # DAT_1404a4ce8 (.data do FXFORMAS.EXE)


def pontos_hachura(poly: list, passo: float, origem: tuple) -> list:
    """0x1401b2420 com ângulo 0 (DAT_1403eb258): retas horizontais de passo ``passo`` a partir da origem
    (0x1401b5880); por reta, interseções com as arestas ordenadas em x, sem duplicata em vértice, sem vértice de
    extremo e sem pares sobre aresta horizontal; devolve os segmentos [(p, q)] (pares 1–2, 3–4, …)."""
    P = [None] + [tuple(map(float, p)) for p in poly]  # 1-based, como o TQS (param_1, param_2 = nº de pontos)
    npt = len(P) - 1
    if npt < 1:
        return []
    xs = [P[i][0] for i in range(1, npt + 1)]; ys = [P[i][1] for i in range(1, npt + 1)]
    xmin, xmax, ymin, ymax = min(xs), max(xs), min(ys), max(ys)
    if xmin == xmax or ymin == ymax:
        return []
    # reta inicial: pé da origem na direção perpendicular, rebatido para dentro da caixa (l.152–176)
    dc8 = abs(origem[1] - ymin)
    de0 = dc8 - int(dc8 / passo + TOL) * passo
    if (origem[1] - ymin) < 0.0:
        de0 = passo - de0
    y = ymin + de0
    nl = int(abs(ymax - y) / passo + 1.0)
    segs = []
    for _ in range(max(nl, 0)):
        reta_h = (0.0, -1.0, y)  # 0x1401b08a0 com ângulo 0
        pts = [None]
        for k in range(1, npt):
            x = _inter_retas(reta_h, _reta(P[k], P[k + 1]))
            if x is not None and _no_segmento(x, P[k], P[k + 1]) and len(pts) - 1 < 0x200:
                pts.append(x)
        cnt = len(pts) - 1
        if cnt:
            for i in range(1, cnt):  # ordenação (troca também nos iguais), chave = x (|b| = 1 ≥ 0,01)
                for j in range(i + 1, cnt + 1):
                    if pts[j][0] <= pts[i][0]:
                        pts[i], pts[j] = pts[j], pts[i]

            def vertice(q):
                for m in range(1, npt + 1):
                    if abs(P[m][0] - q[0]) < TOL and abs(P[m][1] - q[1]) < TOL:
                        return m
                return 0
            # duplicatas num vértice do polígono: sai uma (l.258–337)
            i = 1
            while i <= cnt - 1:
                a, b = pts[i], pts[i + 1]
                if not (TOL < abs(a[0] - b[0]) or TOL < abs(a[1] - b[1])) and vertice(a):
                    del pts[i]
                    cnt -= 1
                i += 1
            # vértice: extremo local sai; com aresta vizinha horizontal decide o sinal da área (l.343–521)
            area2 = 0.0
            for m in range(1, npt + 1):
                nx = m + 1 if m + 1 <= npt else 2
                area2 += (P[nx][1] + P[m][1]) * (P[nx][0] - P[m][0])
            area2 *= 0.5
            mudou = True
            while mudou and cnt > 0:
                mudou = False
                for i in range(1, cnt + 1):
                    m = vertice(pts[i])
                    if not m:
                        continue
                    ant = m - 1 if m - 1 != 0 else npt - 1
                    prox = m + 1 if m + 1 <= npt else 2
                    pts[i] = P[m]
                    e70 = _cruz(P[ant], P[m], (0.0, 0.0), (1.0, 0.0))
                    e78 = _cruz(P[m], P[prox], (0.0, 0.0), (1.0, 0.0))
                    if abs(e70) < TOL or abs(e78) < TOL:
                        tira = _cruz(P[ant], P[m], P[m], P[prox]) * area2 < 0.0
                    else:
                        tira = e70 * e78 < 0.0
                    if tira:
                        del pts[i]
                        cnt -= 1
                        mudou = True
                        break
            # pares consecutivos sobre uma aresta do polígono saem os dois (l.523–754)
            mudou = True
            while mudou and cnt - 1 > 0:
                mudou = False
                for i in range(1, cnt):
                    a, b = pts[i], pts[i + 1]
                    for m in range(1, npt):
                        s, f = P[m], P[m + 1]
                        if ((abs(a[0] - s[0]) < TOL and abs(a[1] - s[1]) < TOL and abs(b[0] - f[0]) < TOL
                             and abs(b[1] - f[1]) < TOL) or (abs(a[0] - f[0]) < TOL and abs(a[1] - f[1]) < TOL
                                                            and abs(b[0] - s[0]) < TOL and abs(b[1] - s[1]) < TOL)):
                            del pts[i:i + 2]
                            cnt -= 2
                            mudou = True
                            break
                    if mudou:
                        break
                if mudou and cnt - 3 < 1:
                    break
            for i in range(1, cnt, 2):
                segs.append((pts[i], pts[i + 1]))
        y += passo
    return segs


def pontos_segmento(a, b, passo: float) -> list:
    """0x140118420: n = int(L/passo + 1) (mínimo 3) pontos igualmente espaçados de a até b."""
    n = int(_dist(a, b) / passo + 1.0)
    if n < 4:
        n = 3
    dx, dy = (b[0] - a[0]) / (n - 1), (b[1] - a[1]) / (n - 1)
    return [(a[0] + dx * i, a[1] + dy * i) for i in range(n)]


def pontos_carga_area(poly: list, passo: float) -> list:
    """0x140110de0 l.343–356: caixa do polígono; nº de retas int(((ymáx − ymín) − 2)/passo) (< 4 → 3), espaçamento
    ((ymáx − ymín) − 2)/(n + 1), origem (xmín, ymín + 1); cada segmento da hachura → pontos_segmento."""
    xs = [p[0] for p in poly]; ys = [p[1] for p in poly]
    xmin, ymin, ymax = min(xs), min(ys), max(ys)
    n = int(((ymax - ymin) - 2.0) / passo)
    if n < 4:
        n = 3
    esp = ((ymax - ymin) - 2.0) / (n + 1)
    if esp <= 0:
        return []
    out = []
    for a, b in pontos_hachura(poly, esp, (xmin, ymin + 1.0)):
        out += pontos_segmento(a, b, passo)
    return out


def ponto_no_contorno(p, contorno: list) -> bool:
    """0x1401b1a90 (resultado 0): dentro da caixa (± 0,001) e no vértice, sobre a aresta (pé a < 0,001) ou com soma
    dos ângulos ≈ 2π (DAT_1404ab608 = 0,001). ``contorno`` fechado."""
    xs = [q[0] for q in contorno]; ys = [q[1] for q in contorno]
    if not (min(xs) - TOL <= p[0] <= max(xs) + TOL and min(ys) - TOL <= p[1] <= max(ys) + TOL):
        return False
    soma = 0.0
    for a, b in zip(contorno, contorno[1:]):
        if abs(b[0] - a[0]) + abs(b[1] - a[1]) < TOL:
            continue
        if abs(p[0] - a[0]) < TOL and abs(p[1] - a[1]) < TOL:
            return True
        pe = _pe_perpendicular(a, b, p)
        if _dist(p, pe) < TOL and _no_segmento(pe, a, b):
            return True
        d = math.pi - _angulo(a, p, p, b)
        if _cruz(a, p, p, b) > 0.0:
            d = -d
        soma += d
    return abs(abs(soma) - 2.0 * math.pi) < 0.001


def _ponderado(p, P, lados, reta, peso, A, B, rel, pilares, sem_charneira: bool):
    """0x14011a980 (uma tentativa): contagens por lado e por pilar interno (0x1401391c0) do ponto."""
    N = len(P) - 1
    cont, cont_p, total = {}, {}, 0

    def ang_ok(m):  # ângulo no vértice m ≤ 5° (0x1401b01f0)
        ant = m - 1 if m - 1 != 0 else N - 1
        prox = m + 1 if m + 1 <= N else 2
        return abs(math.degrees(_angulo(P[ant], P[m], P[m], P[prox]))) <= 5.0

    for k in range(1, N):
        if lados[k - 1].tipo == "L" or lados[k - 1].apoio is None:  # DAT_140c1aa78[k] = 0
            continue
        if A[k] is not None and not sem_charneira:
            b, v = B[k], P[k]
            if (b[0] - v[0]) * (p[1] - b[1]) - (b[1] - v[1]) * (p[0] - b[0]) >= 0.0 and not ang_ok(k):
                continue
        if A[k + 1] is not None and not sem_charneira:
            b, v = B[k + 1], P[k + 1]
            if (b[0] - v[0]) * (p[1] - b[1]) - (b[1] - v[1]) * (p[0] - b[0]) < 0.0 and not ang_ok(k + 1):
                continue
        w = peso[k]
        if w == 0.0:
            continue
        fe = w / math.hypot(reta[k][0], reta[k][1])
        meio = ((P[k][0] + P[k + 1][0]) * 0.5, (P[k][1] + P[k + 1][1]) * 0.5)
        d = _dist(p, meio) / fe
        c = BASE_PONDERADO
        if d > 1.0:
            c = int((1.0 / d) * BASE_PONDERADO * rel[k])
        cont[k] = cont.get(k, 0) + c
        total += c
    if pilares:
        f = 10.0 / len(pilares)  # 0x140139150
        for i, (_pid, q) in enumerate(pilares, start=1):
            d = _dist(p, q)
            c = BASE_PONDERADO
            if d > 1.0:
                c = int((1.0 / d) * BASE_PONDERADO * f)
            cont_p[i] = cont_p.get(i, 0) + c
            total += c
    return cont, cont_p, total


def reacoes_pontos(pts_cm: list, lados: list[Lado], crit: CriteriosParfor, pontos: list,
                   pilares_internos=()) -> Reacoes:
    """Frações (por lado e por pilar interno) de um grupo de cargas concentradas de mesmo valor na laje não
    discretizada (0x140118870): MONCL sempre (sem o processo 'R'); por ponto 0x140107310 (+100, L54 = 0) ou
    0x14011a980 (L54 = 1; 2ª tentativa sem as charneiras se o total do ponto for 0); fim: homogeneização."""
    pts = [tuple(p) for p in pts_cm]
    if _dist(pts[0], pts[-1]) >= 0.1:
        pts.append(pts[0])
    n = len(pts) - 1
    if len(lados) != n:
        raise ValueError("lados × vértices do contorno")
    curtos = [k for k in range(n) if _dist(pts[k], pts[k + 1]) < LADO_NULO_CM]  # 0x140103d50 (LADO-NULO-REACAO-001)
    if curtos and n - len(curtos) >= 3:
        fica = [k for k in range(n) if k not in curtos]
        r = reacoes_pontos([pts[k] for k in fica] + [pts[fica[0]]], [lados[k] for k in fica], crit, pontos,
                           pilares_internos)
        fr = [0.0] * n
        for k, f in zip(fica, r.fracoes):
            fr[k] = f
        return replace(r, fracoes=fr)
    P, reta, peso, A, B = _moncl(pts, lados, crit.fator_engaste)
    pil = list(pilares_internos)
    N = len(P) - 1
    perim = sum(_dist(P[k], P[k + 1]) for k in range(1, N))
    rel = [0.0] + [(_dist(P[k], P[k + 1]) / perim * 10.0 if perim else 0.0) for k in range(1, N)]
    cont = [0] * (N + 1)
    cont_p = [0] * (len(pil) + 1)
    total = 0
    falhas = 0
    for p in pontos:
        if crit.ponderado:
            c, cp, t = _ponderado(p, P, lados, reta, peso, A, B, rel, pil, False)
            if t == 0:
                c, cp, t = _ponderado(p, P, lados, reta, peso, A, B, rel, pil, True)
            if t == 0:
                falhas += 1
                continue
            for k, v in c.items():
                cont[k] += v
            for i, v in cp.items():
                cont_p[i] += v
            total += t
        else:
            r = _atribuir(p, P, lados, reta, peso, A, B, pil)
            if r == 0:
                falhas += 1
                continue
            total += 100
            if r > 0:
                cont[r] += 100
            else:
                cont_p[-r] += 100
    if crit.homogeneiza:
        _homogeneizar(P, lados, cont)
    if total <= 0:
        raise ValueError("nenhum ponto da carga atribuído a apoio")
    fr = [cont[k + 1] / total if lados[k].tipo != "L" else 0.0 for k in range(n)]
    pint = {pid: cont_p[i] / total for i, (pid, _q) in enumerate(pil, start=1) if cont_p[i]}
    return Reacoes("G", fr, pint, falhas)
