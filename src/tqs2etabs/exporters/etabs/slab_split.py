"""Subdivisao de lajes no padrao do escritorio.

Medido em 20 modelos ETABS do escritorio (8 com par TQS + 12 de E:\\MODELOS_EDB_EXEMPLO), 3 pavimentos cada:
  - a laje nunca e atravessada por viga (0-2% do comprimento das vigas no interior de lajes): divide-se em
    toda viga/parede interna, prolongando a linha ate a borda;
  - os paineis sao quadrilateros (mediana de 4 vertices em todos os modelos);
  - os cortes sem apoio saem dos cantos reentrantes: no prolongamento de viga/parede (20-100%), da propria
    borda da laje (ate 57%), ou de vertice a vertice (plantas rotacionadas/curvas, ate 60%);
  - juncoes em T sao aceitas (o auto mesh do ETABS resolve).

Geometria pura em (x, y) [m]; a area total se conserva (so ha cortes, nunca preenchimento/remocao).
"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass, field

XY = tuple[float, float]
Seg = tuple[XY, XY]


@dataclass(frozen=True, slots=True)
class SplitOptions:
    tol: float = 0.01                 # m: pontos mais proximos que isto sao o mesmo
    max_convex_vertices: int = 0      # >0: painel convexo com mais vertices que isto e dividido por diagonal
                                      #     (0 = nunca: fachada curva fica num painel so, como o escritorio)
    reflex_cuts: str = "alignment"    # canto reentrante: "alignment" = so corta no prolongamento de viga/parede
                                      # (sem alinhamento o dente fica, painel nao convexo - MHK/NF/NEX);
                                      # "all" = tambem prolonga a borda e corta vertice a vertice (so quadrilateros)
    support_snap: float = 0.30        # m: "support" - prolongamento chega a ate isto de um apoio
    min_piece_area: float = 0.30      # m2: corte que gera painel menor que isto e descartado
    min_piece_width: float = 0.20     # m: largura media (2A/P) minima de um painel
    internal_min_width: float = 0.50  # m: corte por viga/parede interna nao pode gerar faixa mais estreita
    internal_margin: float = 0.10     # m: apoio so e "interno" se o eixo dista > b/2 + isto da borda
    jog_max: float = 0.50             # m: degrau do contorno ate isto (dente de pilar/face de parede) e
                                      #    achatado sobre a linha do apoio (contorno no eixo, como o escritorio)
    max_vertices: int = 8             # Gabriel 2026-12-13: painel ate 8 vertices (curva/geometria complexa); acima
                                      #     disso divide por reta em X/Y por um vertice (0 = sem limite)
    inclined_cuts: str = "support"    # "support": corte inclinado so sobre viga/parede inclinada existente (>= 90%
                                      #     do corte), sem prolongamento diagonal; "extend": prolonga como antes
    max_iter: int = 400


@dataclass(slots=True)
class SplitResult:
    pieces: list[list[XY]]
    cuts: Counter = field(default_factory=Counter)      # tipo de corte -> quantidade
    jogs: int = 0                                        # degraus do contorno achatados
    area_before: float = 0.0
    area_after: float = 0.0
    skipped: int = 0                                     # cortes desejados recusados (lasca/geometria)


# ----------------------------------------------------------------- primitivas
def area(p: list[XY]) -> float:
    return sum(p[i - 1][0] * p[i][1] - p[i][0] * p[i - 1][1] for i in range(len(p))) / 2


def _perim(p: list[XY]) -> float:
    return sum(math.dist(p[i - 1], p[i]) for i in range(len(p)))


def width(p: list[XY]) -> float:
    P = _perim(p)
    return 2 * abs(area(p)) / P if P > 0 else 0.0


def _dseg(q: XY, a: XY, b: XY) -> float:
    ax, ay = a
    bx, by = b
    L2 = (bx - ax) ** 2 + (by - ay) ** 2
    if L2 < 1e-18:
        return math.dist(q, a)
    t = max(0.0, min(1.0, ((q[0] - ax) * (bx - ax) + (q[1] - ay) * (by - ay)) / L2))
    return math.dist(q, (ax + t * (bx - ax), ay + t * (by - ay)))


def _dline(q: XY, a: XY, b: XY) -> float:
    L = math.dist(a, b)
    return abs((q[0] - a[0]) * (b[1] - a[1]) - (q[1] - a[1]) * (b[0] - a[0])) / L if L > 1e-12 else math.dist(q, a)


def _pip(q: XY, p: list[XY]) -> bool:
    x, y = q
    ins = False
    for i in range(len(p)):
        x1, y1 = p[i - 1]
        x2, y2 = p[i]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            ins = not ins
    return ins


def strictly_inside(q: XY, p: list[XY], tol: float) -> bool:
    return _pip(q, p) and min(_dseg(q, p[i - 1], p[i]) for i in range(len(p))) > tol


def clean(p: list[XY], tol: float) -> list[XY]:
    """Remove vertices repetidos e colineares; devolve anti-horario."""
    q = [v for i, v in enumerate(p) if math.dist(v, p[i - 1]) > tol] if p else []
    changed = True
    while changed and len(q) > 3:
        changed = False
        for i in range(len(q)):
            a, v, b = q[i - 1], q[i], q[(i + 1) % len(q)]
            if _dline(v, a, b) <= tol * 0.5 and _dseg(v, a, b) <= tol:
                del q[i]
                changed = True
                break
    if len(q) >= 3 and area(q) < 0:
        q.reverse()
    return q


def _first_hit(s: XY, d: XY, p: list[XY], tol: float) -> XY | None:
    """Primeiro ponto da borda atingido pelo raio s + t d (t > tol)."""
    best = None
    for i in range(len(p)):
        a, b = p[i - 1], p[i]
        ex, ey = b[0] - a[0], b[1] - a[1]
        den = d[0] * ey - d[1] * ex
        if abs(den) < 1e-12:
            continue
        wx, wy = a[0] - s[0], a[1] - s[1]
        t = (wx * ey - wy * ex) / den
        u = (wx * d[1] - wy * d[0]) / den
        if t > tol and -1e-9 <= u <= 1 + 1e-9 and (best is None or t < best[0]):
            best = (t, (s[0] + t * d[0], s[1] + t * d[1]))
    return best[1] if best else None


def _insert(p: list[XY], q: XY, tol: float) -> tuple[list[XY], int]:
    for i, v in enumerate(p):
        if math.dist(v, q) <= tol:
            return p, i
    best = min(range(len(p)), key=lambda i: _dseg(q, p[i - 1], p[i]))
    i = best                                  # aresta p[i-1] -> p[i]: insere antes de p[i]
    if _dseg(q, p[i - 1], p[i]) > tol * 2:
        raise ValueError("ponto fora da borda")
    out = p[:i] + [q] + p[i:] if i > 0 else p + [q]
    return out, (i if i > 0 else len(p))


def _crosses(a: XY, b: XY, c: XY, d: XY) -> bool:
    def o(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    return o(a, b, c) * o(a, b, d) < -1e-12 and o(c, d, a) * o(c, d, b) < -1e-12


def chord_valid(p: list[XY], P: XY, Q: XY, tol: float) -> bool:
    if math.dist(P, Q) <= 2 * tol:
        return False
    m = ((P[0] + Q[0]) / 2, (P[1] + Q[1]) / 2)
    if not strictly_inside(m, p, tol):
        return False
    for i in range(len(p)):
        if _crosses(P, Q, p[i - 1], p[i]):
            return False
    # nao pode passar por outro vertice no caminho (dividiria em 3)
    for v in p:
        if math.dist(v, P) > tol and math.dist(v, Q) > tol and _dseg(v, P, Q) <= tol:
            return False
    return True


def cut(p: list[XY], P: XY, Q: XY, tol: float) -> tuple[list[XY], list[XY]] | None:
    try:
        p1, _ = _insert(list(p), P, tol)
        p2, j = _insert(p1, Q, tol)
        i = next(k for k, v in enumerate(p2) if math.dist(v, P) <= tol)
    except (ValueError, StopIteration):
        return None
    if i == j:
        return None
    if i > j:
        i, j = j, i
    a = p2[i:j + 1]
    b = p2[j:] + p2[:i + 1]
    a, b = clean(a, tol), clean(b, tol)
    if len(a) < 3 or len(b) < 3:
        return None
    return a, b


def _reflex(p: list[XY]) -> list[int]:
    out = []
    for i in range(len(p)):
        a, v, b = p[i - 1], p[i], p[(i + 1) % len(p)]
        if (v[0] - a[0]) * (b[1] - v[1]) - (v[1] - a[1]) * (b[0] - v[0]) < -1e-9:
            out.append(i)
    return out


def _unit(a: XY, b: XY) -> XY | None:
    L = math.dist(a, b)
    return ((b[0] - a[0]) / L, (b[1] - a[1]) / L) if L > 1e-12 else None


def _coverage(P: XY, Q: XY, sup: list[Seg], tol: float) -> float:
    """Fracao do corte P-Q que fica sobre vigas/paredes colineares."""
    L = math.dist(P, Q)
    col = [(a, b) for a, b in sup if _dline(a, P, Q) <= tol and _dline(b, P, Q) <= tol]
    if not col or L <= 0:
        return 0.0
    n = max(2, int(L / 0.1))
    k = sum(1 for i in range(n + 1)
            if any(_dseg((P[0] + (Q[0] - P[0]) * i / n, P[1] + (Q[1] - P[1]) * i / n), a, b) <= tol for a, b in col))
    return k / (n + 1)


def _axis_aligned(P: XY, Q: XY, tol: float = 1e-3) -> bool:
    return abs(P[0] - Q[0]) <= tol or abs(P[1] - Q[1]) <= tol


def _on_support(a: XY, b: XY, sup: list[Seg], tol: float) -> bool:
    m = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
    return any(_dline(a, c, d) <= tol and _dline(b, c, d) <= tol and _dseg(m, c, d) <= max(tol, 0.5 * math.dist(a, b))
               for c, d in sup)


def _proj(q: XY, a: XY, b: XY) -> XY:
    ux, uy = b[0] - a[0], b[1] - a[1]
    L2 = ux * ux + uy * uy
    t = ((q[0] - a[0]) * ux + (q[1] - a[1]) * uy) / L2
    return (a[0] + t * ux, a[1] + t * uy)


def regularize(poly: list[XY], sup: list[Seg], jog_max: float, tol: float) -> tuple[list[XY], int]:
    """Achata degraus curtos do contorno (X->A, A->B curto, B->Y paralelo a X->A, afastamento <= jog_max):
    fica a linha que esta sobre viga/parede (ou a do bordo mais longo); o outro bordo e levado para ela."""
    p = clean(list(poly), tol)
    n_jogs = 0
    for _ in range(4 * len(p) + 4):
        n = len(p)
        if n < 5:
            break
        done = False
        for k in range(n):
            X, A, B, Y = p[k - 2], p[k - 1], p[k], p[(k + 1) % n]
            if math.dist(A, B) > jog_max:
                continue
            u1, u2 = _unit(X, A), _unit(B, Y)
            if not u1 or not u2 or abs(u1[0] * u2[1] - u1[1] * u2[0]) > 0.17 or u1[0] * u2[0] + u1[1] * u2[1] < 0:
                continue                                    # bordos vizinhos nao paralelos (mesmo sentido)
            if _dline(B, X, A) > jog_max or _dline(B, X, A) <= tol:
                continue
            s1, s2 = _on_support(X, A, sup, tol), _on_support(B, Y, sup, tol)
            keep_first = s1 if s1 != s2 else math.dist(X, A) >= math.dist(B, Y)
            if keep_first:                                  # B->Y vai para a linha X->A
                Y2 = _proj(Y, X, A)
                newp = p[:]
                newp[(k + 1) % n] = Y2
                newp = [v for i, v in enumerate(newp) if i not in ((k - 1) % n, k)]
            else:                                           # X->A vai para a linha B->Y
                X2 = _proj(X, B, Y)
                newp = p[:]
                newp[(k - 2) % n] = X2
                newp = [v for i, v in enumerate(newp) if i not in ((k - 1) % n, k)]
            newp = clean(newp, tol)
            if len(newp) >= 3 and not _self_cross(newp):
                p = newp
                n_jogs += 1
                done = True
                break
        if not done:
            break
    return p, n_jogs


def _self_cross(p: list[XY]) -> bool:
    n = len(p)
    for i in range(n):
        for j in range(i + 2, n):
            if i == 0 and j == n - 1:
                continue
            if _crosses(p[i - 1], p[i], p[j - 1], p[j]):
                return True
    return False


# ----------------------------------------------------------------- algoritmo
def concave_quad(r) -> bool:
    """Area de 4 nos concava: o ETABS 23 nao cria (validado em GPB, NT, NF e NEX: 12 recusadas, 0 aceitas)."""
    if len(r) != 4:
        return False
    sg = [(r[i][0] - r[i - 1][0]) * (r[(i + 1) % 4][1] - r[i][1]) - (r[i][1] - r[i - 1][1]) * (r[(i + 1) % 4][0] - r[i][0])
          for i in range(4)]
    return any(x > 1e-9 for x in sg) and any(x < -1e-9 for x in sg)


def subdivide(poly: list[XY], supports: list[Seg], opt: SplitOptions = SplitOptions()) -> SplitResult:
    """Divide o contorno de uma laje em paineis no padrao do escritorio."""
    tol = opt.tol
    res = SplitResult([])
    start = clean(list(poly), tol)
    if len(start) < 3:
        res.pieces = [list(poly)]
        return res
    sup_w = [(s_[0], s_[1], s_[2] if len(s_) > 2 else 0.0) for s_ in supports if math.dist(s_[0], s_[1]) > 3 * tol]
    sup = [(a, b) for a, b, _ in sup_w]
    sup_pts = [e for a, b in sup for e in (a, b)]
    res.area_before = abs(area(start))
    if opt.jog_max > 0:
        start, res.jogs = regularize(start, sup, opt.jog_max, tol)
    A0 = abs(area(start))
    res.area_after = A0

    def ok(pieces, wmin: float | None = None) -> bool:
        w = opt.min_piece_width if wmin is None else wmin
        # casca triangular e proibida no escritorio: corte que gera triangulo nao e aceito
        return all(len(x) >= 4 and abs(area(x)) >= opt.min_piece_area and width(x) >= w and not _self_cross(x)
                   and not concave_quad(x) for x in pieces)

    # 1) vigas/paredes internas: corta na linha, prolongada ate a borda
    stack, done = [start], []
    it = 0
    while stack and it < opt.max_iter:
        it += 1
        p = stack.pop()
        # todos os cortes possiveis; primeiro o de maior cobertura por apoio real (viga que atravessa o painel
        # inteiro antes da viga que morre em outra: o prolongamento desta para na primeira ja cortada)
        best = None
        for a, b, w in sup_w:
            d = _unit(a, b)
            for f in (0.5, 0.25, 0.75, 0.1, 0.9):
                s_ = (a[0] + f * (b[0] - a[0]), a[1] + f * (b[1] - a[1]))
                # eixo de viga/parede junto a borda (laje desenhada na face): nao e apoio interno
                if not strictly_inside(s_, p, max(tol, w / 2 + opt.internal_margin)):
                    continue
                P = _first_hit(s_, (-d[0], -d[1]), p, tol)
                Q = _first_hit(s_, d, p, tol)
                if P is None or Q is None or not chord_valid(p, P, Q, tol):
                    continue
                cov = _coverage(P, Q, sup, tol)
                if opt.inclined_cuts == "support" and not _axis_aligned(P, Q) and cov < 0.9:
                    res.skipped += 1                 # prolongamento diagonal de viga inclinada: nao corta
                    break
                if best is not None and cov <= best[0] + 1e-9:
                    break
                pieces = cut(p, P, Q, tol)
                if pieces and ok(pieces, max(opt.min_piece_width, opt.internal_min_width)):
                    best = (cov, pieces)
                    break
                res.skipped += 1
        split = best[1] if best else None
        if split:
            res.cuts["viga/parede interna"] += 1
            stack.extend(split)
        else:
            done.append(p)

    # 2) cantos reentrantes -> quadrilateros; 3) convexos com muitos vertices -> diagonal
    stack, final = done, []
    while stack and it < opt.max_iter:
        it += 1
        p = stack.pop()
        best = None
        for i in _reflex(p):
            v = p[i]
            dirs: list[tuple[int, str, XY]] = []
            for a, b in (sup if opt.reflex_cuts != "none" else ()):
                if _dline(v, a, b) <= tol and (math.dist(v, a) > tol or math.dist(v, b) > tol):
                    d = _unit(a, b)
                    dirs += [(0, "alinhamento de viga/parede", d), (0, "alinhamento de viga/parede", (-d[0], -d[1]))]
            if opt.reflex_cuts == "all":
                for nb in (p[i - 1], p[(i + 1) % len(p)]):
                    d = _unit(nb, v)
                    if d:
                        dirs.append((1, "prolongamento da borda", d))
            cands = []
            for pri, kind, d in dirs:
                Q = _first_hit(v, d, p, tol)
                if Q is not None:
                    # "support": o prolongamento so vale se chega num apoio (pilar/parede/no de viga) do outro lado
                    if opt.reflex_cuts == "support" and pri == 0 and \
                            min((math.dist(Q, e) for e in sup_pts), default=1e9) > opt.support_snap:
                        continue
                    cands.append((pri, kind, v, Q))
            for j, w in enumerate(p):
                if opt.reflex_cuts == "all" and abs(j - i) > 1 and {i, j} != {0, len(p) - 1}:
                    cands.append((2, "vertice a vertice", v, w))
            for pri, kind, P, Q in cands:
                if not chord_valid(p, P, Q, tol):
                    continue
                if opt.inclined_cuts == "support" and not _axis_aligned(P, Q) and _coverage(P, Q, sup, tol) < 0.9:
                    continue
                pieces = cut(p, P, Q, tol)
                if not pieces or not ok(pieces):
                    continue
                hits_vertex = any(math.dist(Q, w) <= tol for w in p)
                score = (pri, max(len(x) for x in pieces), 0 if hits_vertex else 1, -min(width(x) for x in pieces))
                if best is None or score < best[0]:
                    best = (score, kind, pieces)
        if best is None and not _reflex(p) and opt.max_convex_vertices > 0 and len(p) > opt.max_convex_vertices:
            n = len(p)
            for i in range(n):
                for j in range(i + 2, n):
                    if i == 0 and j == n - 1:
                        continue
                    pieces = cut(p, p[i], p[j], tol)
                    if pieces and ok(pieces):
                        score = (3, max(len(x) for x in pieces), 0, abs(abs(area(pieces[0])) - abs(area(pieces[1]))))
                        if best is None or score < best[0]:
                            best = (score, "diagonal (convexo)", pieces)
        if best is None:
            final.append(p)
        else:
            res.cuts[best[1]] += 1
            stack.extend(best[2])
    final.extend(stack)
    # 4) limite de cantos: reta em X ou Y por um vertice (nada de diagonal). Arco (curva discretizada) conta como um
    #    trecho so: canto = mudanca de direcao >= 20 graus (Gabriel 2026-12-13: canto arredondado fica inteiro)
    if opt.max_vertices > 0:
        stack, final = final, []
        while stack and it < opt.max_iter:
            it += 1
            p = stack.pop()
            if _sig_corners(p) <= opt.max_vertices:
                final.append(p)
                continue
            best = None
            for v in p:
                for d in ((1.0, 0.0), (-1.0, 0.0), (0.0, 1.0), (0.0, -1.0)):
                    Q = _first_hit(v, d, p, tol)
                    if Q is None or math.dist(v, Q) <= tol or not chord_valid(p, v, Q, tol):
                        continue
                    pieces = cut(p, v, Q, tol)
                    if not pieces or not ok(pieces):
                        continue
                    a0, a1 = abs(area(pieces[0])), abs(area(pieces[1]))
                    score = (max(_sig_corners(x) for x in pieces), -_coverage(v, Q, sup, tol), abs(a0 - a1))
                    if best is None or score < best[0]:
                        best = (score, pieces)
            if best is None:
                final.append(p)
                res.skipped += 1
            else:
                res.cuts["limite de vertices (reta X/Y)"] += 1
                stack.extend(best[1])
        final.extend(stack)
    # conservacao de area (seguranca: em caso de falha numerica, devolve o contorno original)
    if abs(sum(abs(area(x)) for x in final) - A0) > max(1e-3, 1e-4 * A0):
        return SplitResult([start], Counter(), res.skipped + 1)
    res.pieces = final
    return res


def _sig_corners(p, min_turn_deg: float = 20.0) -> int:
    """Cantos de verdade: vertices onde a direcao muda >= `min_turn_deg` (pontos de arco discretizado nao contam)."""
    n = len(p)
    c = 0
    for i in range(n):
        a, b, d = p[i - 1], p[i], p[(i + 1) % n]
        u = (b[0] - a[0], b[1] - a[1]); w = (d[0] - b[0], d[1] - b[1])
        nu, nw = math.hypot(*u), math.hypot(*w)
        if nu < 1e-9 or nw < 1e-9:
            continue
        cosang = max(-1.0, min(1.0, (u[0] * w[0] + u[1] * w[1]) / (nu * nw)))
        if math.degrees(math.acos(cosang)) >= min_turn_deg:
            c += 1
    return c
