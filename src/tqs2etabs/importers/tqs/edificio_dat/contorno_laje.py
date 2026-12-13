"""Contorno de laje do GFD (polígonos 1 = eixo, 2 = face, 3 = face externa) a partir do EDIFICIO.DAT — porte do
FXFORMAS (decompilação REA/Ghidra, 10/11/2026; ver PORTE_FGREPLA.md):

- `0x140104750`: lista de nós de eixo da laje; código por aresta: > 0 viga, < 0 pilar, 0 livre.
- `0x1400a9180`: cada aresta tem início S e fim E; aresta de viga deslocada do eixo (b/2 para a laje; modo 1
  subtrai b/2, modo 3 subtrai b); arestas consecutivas viga/livre prolongadas até a interseção, aceita se ela
  ficar a ≤ 1,5·|E_i S_{i+1}| + 0,1 cm de uma das pontas.
- `0x1400a99e0`: aresta de pilar = reta entre o fim deslocado da aresta anterior (viga) e o início deslocado da
  seguinte (viga). Vértices = S de cada aresta.

Os nós de eixo vêm do DAT: aresta de viga do tipo 14 → trecho da viga (pontas do trecho); demais arestas → vértices
do tipo 14. Cadeia de arestas de pilar entre duas vigas cujos eixos se encontram (entalhe de canto) não existe no
LDF e é removida. Unidades: as do DAT (cm).
"""
from __future__ import annotations

import math

TOL_NO = 0.5      # cm: eixos que se encontram no mesmo nó
TOL_TRECHO = 1.0  # cm: folga para achar o trecho da face
MAX_PROLONGA = 150.0  # cm: prolongamento máximo de ponta de viga até o canto (empírico, ver rede_vigas)


def _dist(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _proj(p, a, b):
    """(t, distância) de p à reta a→b (t em unidades de comprimento a partir de a)."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    L = math.hypot(dx, dy) or 1e-12
    ux, uy = dx / L, dy / L
    t = (p[0] - a[0]) * ux + (p[1] - a[1]) * uy
    d = (p[1] - a[1]) * ux - (p[0] - a[0]) * uy  # > 0 à esquerda de a→b
    return t, d


def _inter(a, b, c, d):
    x1, y1 = a; x2, y2 = b; x3, y3 = c; x4, y4 = d
    den = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    if abs(den) < 1e-12 * max(1.0, _dist(a, b) * _dist(c, d)):
        return None
    t = ((x1 - x3) * (y3 - y4) - (y1 - y3) * (x3 - x4)) / den
    return (x1 + t * (x2 - x1), y1 + t * (y2 - y1))


def _offset(a, b, dist):
    """Segmento a→b deslocado `dist` para a esquerda."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    L = math.hypot(dx, dy) or 1e-12
    nx, ny = -dy / L, dx / L
    return (a[0] + nx * dist, a[1] + ny * dist), (b[0] + nx * dist, b[1] + ny * dist)


def _trecho_da_face(p0, p1, trechos):
    """Trecho (a, b, bw) cujo eixo fica a ~bw/2 da aresta de face p0→p1 e a cobre."""
    melhor = None
    for a, b, bw in trechos:
        L = _dist(a, b)
        if L < 1e-9:
            continue
        t0, d0 = _proj(p0, a, b)
        t1, d1 = _proj(p1, a, b)
        if abs(d0 - d1) > TOL_TRECHO or abs(abs(d0) - bw / 2) > max(TOL_TRECHO, 0.1 * bw):
            continue
        if min(t0, t1) < -bw - TOL_TRECHO or max(t0, t1) > L + bw + TOL_TRECHO:
            continue
        erro = abs(abs(d0) - bw / 2)
        if melhor is None or erro < melhor[0]:
            melhor = (erro, (a, b, bw))
    return None if melhor is None else melhor[1]


def _cruzamentos_contorno(P, a, b) -> int:
    """Número de pontos em que o segmento a→b corta o contorno do polígono P (FXEXTME 0x14014ead0/0x14014f570)."""
    from shapely.geometry import LineString
    if _dist(a, b) < 1e-9:
        return 0
    I = LineString([a, b]).intersection(P.exterior)
    if I.is_empty:
        return 0
    if I.geom_type == "Point":
        return 1
    if I.geom_type == "MultiPoint":
        return len(I.geoms)
    return 2  # trecho sobre o contorno


def _interceptar_vv(nos_a, nos_b, ponta, P, tol_dentro=1e-3):
    """FXEXTME InterceptarVV (0x14000f100) para a ponta `ponta` (0/1) da viga A contra os trechos de B.
    Devolve (X, j, modo) — j = trecho de B, modo 0 no trecho, −1 além do fim, +1 antes do início — ou None."""
    from shapely.geometry import Point
    if ponta == 0:
        p_ant, p_fim = nos_a[1], nos_a[0]
    else:
        p_ant, p_fim = nos_a[-2], nos_a[-1]
    nb = len(nos_b)
    for j in range(nb - 1):
        s0, s1 = nos_b[j], nos_b[j + 1]
        X = _inter(p_ant, p_fim, s0, s1)
        if X is None:
            continue
        L = _dist(s0, s1)
        t = ((X[0] - s0[0]) * (s1[0] - s0[0]) + (X[1] - s0[1]) * (s1[1] - s0[1])) / (L * L)
        modo, ref = 0, s1
        if t > 1 + 1e-9:            # além do fim do trecho: só no último
            if j + 1 < nb - 1:
                continue
            modo = -1
        elif t < -1e-9:             # antes do início: só no primeiro
            if j > 0:
                continue
            modo, ref = 1, s0
        # X adiante da ponta de A (parâmetro ≥ −0,01 a partir da ponta, no sentido ponta anterior → ponta)
        d = _dist(p_ant, p_fim)
        u = ((X[0] - p_fim[0]) * (p_fim[0] - p_ant[0]) + (X[1] - p_fim[1]) * (p_fim[1] - p_ant[1])) / d
        if u < -0.01:
            continue
        if P.distance(Point(X)) > tol_dentro:
            continue
        if _cruzamentos_contorno(P, p_fim, X) >= 2 or _cruzamentos_contorno(P, ref, X) >= 2:
            continue
        return X, j, modo
    return None


def rede_vigas_tqs(vigas, pilares_cm):
    """Nós de eixo do LDF — porte do FXEXTME `CExtMe::GerarInterPil2` (0x14000ea00) + `InterceptarVV`.
    vigas: {identobj: (nós [pontos em cm], cruz [objcruz por nó], larguras [cm por trecho])};
    pilares_cm: {identobj: Polygon em cm}. Para cada pilar, as vigas com nó ligado a ele (objcruz ilista 13);
    se forem exatamente duas e não ligadas entre si (nenhum nó de uma cita a outra, ilista 0), cada ponta é
    prolongada até o cruzamento dos eixos dentro do pilar; se nenhuma ponta da viga serve, o cruzamento vira nó
    no meio dela (viga que passa pelo pilar). Devolve {identobj: [(a, b, bw), ...]}."""
    nos = {w: [tuple(p) for p in v[0]] for w, v in vigas.items()}
    bws = {w: list(v[2]) for w, v in vigas.items()}
    cruz = {w: v[1] for w, v in vigas.items()}
    cantos: set = set()

    def ligadas(w, outro):
        return any(c.get("ilista") == 0 and c.get("identobj") == outro for no in cruz[w] for c in (no or []))

    for pid, P in pilares_cm.items():
        B = [w for w in nos if len(nos[w]) >= 2
             and any(c.get("ilista") == 13 and c.get("identobj") == pid for no in cruz[w] for c in (no or []))]
        if len(B) != 2:
            continue
        for a, b in ((B[0], B[1]), (B[1], B[0])):
            if ligadas(b, a):
                continue
            feito = False
            for ponta in (0, 1):
                r = _interceptar_vv(nos[a], nos[b], ponta, P)
                if r is None:
                    continue
                X = r[0]
                # o nó antigo da ponta fica (vira nó interno); o trecho novo até o canto é marcado
                if ponta == 0:
                    if _dist(X, nos[a][0]) > 1e-6:
                        nos[a].insert(0, X)
                        bws[a].insert(0, bws[a][0])
                else:
                    if _dist(X, nos[a][-1]) > 1e-6:
                        nos[a].append(X)
                        bws[a].append(bws[a][-1])
                cantos.add(_chave_pt(X))
                feito = True
            if feito:
                continue
            for ponta in (0, 1):  # ponta de B no trecho de A: o cruzamento vira nó de A
                r = _interceptar_vv(nos[b], nos[a], ponta, P)
                if r is None:
                    continue
                X, j, modo = r
                if modo == 0 and _dist(X, nos[a][j]) > 1e-6 and _dist(X, nos[a][j + 1]) > 1e-6:
                    nos[a].insert(j + 1, X)
                    bws[a].insert(j + 1, bws[a][j])
                elif modo == -1 and _dist(X, nos[a][-1]) > 1e-6:
                    nos[a].append(X)
                    bws[a].append(bws[a][-1])
                elif modo == 1 and _dist(X, nos[a][0]) > 1e-6:
                    nos[a].insert(0, X)
                    bws[a].insert(0, bws[a][0])
                cantos.add(_chave_pt(X))
                break
    out = {}
    for w, ps in nos.items():
        out[w] = [(ps[i], ps[i + 1], bws[w][min(i, len(bws[w]) - 1)]) for i in range(len(ps) - 1)
                  if _dist(ps[i], ps[i + 1]) > 1e-6]
    rede_vigas_tqs.cantos = cantos
    return out


def _chave_pt(p):
    return (round(p[0], 4), round(p[1], 4))


def rede_vigas(vigas_cm, pilares_cm):
    """Nós de eixo do LDF (FXEXTME): pilar em que terminam pontas de exatamente duas vigas cujos eixos se cruzam
    dentro dele → as duas pontas vão para o cruzamento (canto; Modelo Programa: V1/V2 em 22 = (−7,5; 27,5)).
    Levantamento Modelo + Garden B (LDF como gabarito): 66 prolongadas, 207 mantidas com 3+ vigas no pilar,
    10 exceções (paredes longas). Devolve cópia de vigas_cm com as pontas ajustadas."""
    from shapely.geometry import Point
    out = {w: [list(t) for t in ts] for w, ts in vigas_cm.items()}
    # nós de cada viga: (viga, [(i_trecho, 0/1)...] que compartilham o nó, ponto, direção do eixo)
    nos = []
    for w, ts in out.items():
        for i, t in enumerate(ts):
            nos.append((w, [(i, 0)] + ([(i - 1, 1)] if i > 0 else []), t[0], (t[0], t[1]), i == 0))
        if ts:
            nos.append((w, [(len(ts) - 1, 1)], ts[-1][1], (ts[-1][0], ts[-1][1]), True))
    for pid, P in pilares_cm.items():
        Pb = P.buffer(0.5)
        dentro = [n for n in nos if Pb.contains(Point(n[2]))]
        if len({n[0] for n in dentro}) != 2 or not any(n[4] for n in dentro):
            continue
        porviga = {}
        for n in dentro:
            porviga.setdefault(n[0], []).append(n)
        (wa, na), (wb, nb) = porviga.items()
        x = _inter(*na[0][3], *nb[0][3])
        if x is None or not Pb.contains(Point(x)):
            continue
        # cada ponta vai ao cruzamento só se estiver perto dele: pilar-parede em L (Primeiro tipo, 29650: pontas a
        # 2–3 m) fica como está; Garagem 1, pilar 19025: a ponta a 42,6 cm vai, a de 279,8 cm não; maior
        # prolongamento observado no LDF: 147,5 cm (Garagem 1, viga 16743)
        for w, lista in porviga.items():
            for _, refs, pt, _, _ in lista:
                if _dist(pt, x) > MAX_PROLONGA:
                    continue
                for i, k in refs:
                    out[w][i][k] = x
    return {w: [tuple(t) for t in ts if _dist(t[0], t[1]) > 1e-6] for w, ts in out.items()}


def arestas_eixo(polig, rotulos, vigas_cm, pilares_cm=None, cantos=None):
    """Arestas do contorno de eixo: lista de dicts {cod, S, E, bw, lado} na ordem do tipo 14.
    polig: vértices do tipo 14 (sem repetir o primeiro no fim, ou repetindo); rotulos[i] = barra do tipo 14 da
    aresta polig[i]→polig[i+1]; vigas_cm: {identobj: [(a, b, bw), ...]} em cm; pilares_cm: {identobj: Polygon}
    em cm (entalhe de canto = cruzamento dos eixos dentro do pilar)."""
    pilares_cm = pilares_cm or {}
    pts = [tuple(p) for p in polig]
    if len(pts) > 1 and _dist(pts[0], pts[-1]) < 1e-9:
        pts = pts[:-1]
    n = min(len(pts), len(rotulos))
    brutas = []
    for i in range(n):
        p0, p1 = pts[i], pts[(i + 1) % n]
        r = rotulos[i]
        if r.get("id1") == 0 and r.get("id4") in vigas_cm:
            tr = _trecho_da_face(p0, p1, vigas_cm[r["id4"]])
            if tr is not None:
                a, b, bw = tr
                # orienta o trecho no sentido da aresta do contorno
                if _proj(p1, a, b)[0] < _proj(p0, a, b)[0]:
                    a, b = b, a
                lado = 1.0 if _proj(p0, a, b)[1] > 0 else -1.0  # laje à esquerda (+) ou à direita (−) do eixo
                brutas.append({"cod": 1, "viga": r["id4"], "S": a, "E": b, "bw": bw, "lado": lado,
                               "face": (p0, p1), "rotulo": r})
                continue
        cod = -1 if r.get("id1") == 13 else 0
        brutas.append({"cod": cod, "S": p0, "E": p1, "bw": 0.0, "lado": 0.0, "face": (p0, p1),
                       "pilar": r.get("id4") if cod == -1 else None, "rotulo": r})
    # funde arestas consecutivas do mesmo trecho
    fund = []
    for e in brutas:
        if fund and e["cod"] == 1 and fund[-1]["cod"] == 1 and fund[-1]["S"] == e["S"] and fund[-1]["E"] == e["E"]:
            continue
        fund.append(dict(e))
    if len(fund) > 1 and fund[0]["cod"] == 1 and fund[-1]["cod"] == 1 and fund[0]["S"] == fund[-1]["S"] \
            and fund[0]["E"] == fund[-1]["E"]:
        fund.pop()
    # aresta de viga vizinha de aresta de pilar segue pelo trecho novo até o nó de canto (rede_vigas_tqs);
    # vizinha de contorno auxiliar/bordo para no nó antigo (Primeiro tipo, pilar-parede em L 29650)
    cantos = cantos if cantos is not None else getattr(rede_vigas_tqs, "cantos", set())
    m = len(fund)

    def canto_alem(e, lado):
        """Nó de canto alcançado pelo trecho colinear que continua a aresta de viga e além de `lado`."""
        p = e[lado]
        for a, b, _ in vigas_cm.get(e["viga"], []):
            for u, v in ((a, b), (b, a)):
                if _dist(u, p) < 1e-6 and _chave_pt(v) in cantos and abs(_proj(v, e["S"], e["E"])[1]) < 1e-3:
                    return v
        return None

    if cantos:
        # LDF (Garden, Primeiro tipo, L5): a viga 18952 vai ao canto 54, mas a laje usa o nó antigo 27/31 e sai por
        # aresta de pilar até o contorno auxiliar; só segue ao canto se, do outro lado da cadeia de pilar, a outra
        # viga chega ao mesmo canto (Modelo L1: V1/V2 no nó 22)
        novos = {}
        for k, e in enumerate(fund):
            if e["cod"] != 1:
                continue
            for lado, passo in (("E", 1), ("S", -1)):
                j = (k + passo) % m
                if fund[j]["cod"] != -1:
                    continue
                while fund[j]["cod"] == -1 and j != k:
                    j = (j + passo) % m
                outra = fund[j]
                if outra["cod"] != 1:
                    continue
                x = canto_alem(e, lado)
                if x is None:
                    continue
                y = canto_alem(outra, "S" if lado == "E" else "E")
                if y is None:
                    # a outra viga pode passar pelo canto (nó inserido no meio dela)
                    if not any(_dist(v, x) < 1e-6 for a, b, _ in vigas_cm.get(outra["viga"], []) for v in (a, b)):
                        continue
                elif _dist(x, y) > 1e-6:
                    continue
                novos[(k, lado)] = x
        for (k, lado), x in novos.items():
            fund[k][lado] = x
        # a outra viga que passa pelo canto começa/termina nele
        for k, e in enumerate(fund):
            if e["cod"] != 1:
                continue
            for lado, passo in (("S", -1), ("E", 1)):
                j = (k + passo) % m
                while fund[j]["cod"] == -1 and j != k:
                    j = (j + passo) % m
                if j == k or fund[j]["cod"] != 1:
                    continue
                x = novos.get((j, "E" if lado == "S" else "S"))
                if x is not None and _dist(e[lado], x) > 1e-6 and abs(_proj(x, e["S"], e["E"])[1]) < 1e-3:
                    e[lado] = x
    # remove cadeias de pilar entre duas vigas cujos eixos se encontram (entalhe de canto)
    if m == 0:
        return []
    remover = set()
    i = 0
    visitados = 0
    while visitados < m:
        if fund[i % m]["cod"] == -1:
            j = i
            while fund[j % m]["cod"] == -1 and j - i < m:
                j += 1
            A, B = fund[(i - 1) % m], fund[j % m]
            if A["cod"] == 1 and B["cod"] == 1:
                # no LDF as duas vigas se ligam pelo nó do pilar (sem aresta de pilar): eixos que se tocam ou cuja
                # interseção passa no critério de aceite do 0x1400a9180
                # (pontas já levadas ao nó de canto por rede_vigas)
                if _dist(A["E"], B["S"]) <= TOL_NO:
                    remover.update(k % m for k in range(i, j))
            visitados += j - i
            i = j
        else:
            i += 1
            visitados += 1
    return [e for k, e in enumerate(fund) if k not in remover]


def poligono(arestas, modo: int) -> list[tuple[float, float]]:
    """modo 1 = eixo, 2 = face, 3 = face externa (FXFORMAS `DAT_140c28628`)."""
    ajuste = {1: 1, 2: 0, 3: 2}[modo]  # param_4 do 0x1400a9180: 1 → −b/2, 2 → −b
    S, E = [], []
    for e in arestas:
        if e["cod"] == 1:
            d = e["bw"] / 2 - ajuste * e["bw"] / 2
            s, t = _offset(e["S"], e["E"], d * e["lado"])
        else:
            s, t = e["S"], e["E"]
        S.append(s); E.append(t)
    n = len(arestas)
    # prolongamento de arestas consecutivas viga/livre até a interseção
    for i in range(n):
        k = (i + 1) % n
        if arestas[i]["cod"] < 0 or arestas[k]["cod"] < 0:
            continue
        x = _inter(S[i], E[i], S[k], E[k])
        if x is None:
            continue
        lim = 1.5 * _dist(E[i], S[k]) + 0.1
        if _dist(E[i], x) <= lim or _dist(S[k], x) <= lim:
            E[i] = x
            S[k] = x
    # arestas de pilar ligam as pontas das vigas vizinhas
    for i in range(n):
        if arestas[i]["cod"] != -1:
            continue
        a, b = arestas[(i - 1) % n], arestas[(i + 1) % n]
        if a["cod"] == 1:
            S[i] = E[(i - 1) % n]
        if b["cod"] == 1:
            E[i] = S[(i + 1) % n]
    return S + [S[0]] if S else []


def vigas_cm_da_rede(rede) -> dict:
    """{identobj: [(a, b, bw)]} em cm com os trechos crus do DAT (rede_ldf.Rede.vigas: nós e largura efetiva por
    trecho) — o FXFORMAS desloca pelo trecho da viga do LDF, sem recorte nos pilares."""
    return {w: [(v.pontos[i], v.pontos[i + 1], v.bw[i]) for i in range(min(len(v.bw), len(v.pontos) - 1))]
            for w, v in rede.vigas.items()}


def arestas_do_ldf(contorno, vigas_cm):
    """Arestas do FXFORMAS a partir do contorno de laje do LDF (percorrer_malha.contornos_ldf, já em cm):
    contorno = [(xy, tipo, aux)], tipo > 0 viga (identobj), < 0 pilar, 0 livre; a aresta vai do nó i ao i+1.
    vigas_cm: {identobj: [(a, b, bw)]} em cm (bw da aresta = trecho da viga que contém o meio da aresta)."""
    n = len(contorno)
    if n < 3:
        return []
    pts = [c[0] for c in contorno]
    area2 = sum(pts[i][0] * pts[(i + 1) % n][1] - pts[(i + 1) % n][0] * pts[i][1] for i in range(n))
    lado = 1.0 if area2 > 0 else -1.0  # anti-horário: laje à esquerda das arestas
    ar = []
    for i in range(n):
        p0, p1 = pts[i], pts[(i + 1) % n]
        tipo = contorno[i][1]
        if tipo > 0:
            # trecho da viga (0x140102990): o que contém o meio da aresta; senão o que contém o nó inicial ou o final
            # (a aresta pode seguir além da ponta da viga). Desloca-se a própria aresta do LDF (Tipo 50MPa L1:
            # vértice do GFD em 250,028 = nó, não a reta do trecho em 250,005).
            m = ((p0[0] + p1[0]) / 2, (p0[1] + p1[1]) / 2)
            tr = None
            for q in (m, p0, p1):
                for a, b, w in vigas_cm.get(tipo, []):
                    t, d = _proj(q, a, b)
                    if abs(d) <= 1.0 and -1.0 <= t <= _dist(a, b) + 1.0:
                        tr = (a, b, w)
                        break
                if tr:
                    break
            if tr is not None:
                ar.append({"cod": 1, "viga": tipo, "S": p0, "E": p1, "bw": tr[2], "lado": lado})
                continue
        ar.append({"cod": -1 if tipo < 0 else 0, "S": p0, "E": p1, "bw": 0.0, "lado": 0.0})
    return ar  # uma aresta por nó do LDF (o FXFORMAS mantém os nós colineares)


# ====================================================================== FXFORMAS literal (porte de 11/11)
EPS_LINHA = 0.001  # DAT_1404ab600 do FXFORMAS (0x1401af880: trecho mais curto que isto não é deslocado)


def _desloca_esq(a, b, off):
    """FXFORMAS 0x1401af880 chamado com −off: segmento a→b deslocado `off` para a ESQUERDA (normal (−dy, dx)/L);
    L < 0,001 → sem deslocamento."""
    L = _dist(a, b)
    if L < EPS_LINHA:
        return a, b
    nx, ny = -(b[1] - a[1]) / L, (b[0] - a[0]) / L
    return (a[0] + nx * off, a[1] + ny * off), (b[0] + nx * off, b[1] + ny * off)


def linhas_viga_fxformas(nos, exc, bw, alinhamento: str = "C", modo143: int = 1):
    """FXFORMAS 0x140143430: linhas 1 e 2 deslocadas de cada trecho i (nós i → i+1; e = excentricidade, b =
    largura do trecho). Alinhamento do LDF (lido em 0x14004ae10: EIXO → 'C', FD → 'D', FE → 'E'; DAT_140dda2b8 =
    'C', DAT_140dda2bc = 'E'): 'C' → off1 = b/2 − e, off2 = −e − b/2; 'E' → off1 = −e, off2 = −e − b; outro ('D') →
    off2 = −e, off1 = −e + b. Modo 2 (param_4): off1 −= b/2. Devolve [((s1, e1), (s2, e2))] por trecho."""
    out = []
    for i in range(len(nos) - 1):
        e = exc[i] if i < len(exc) else 0.0
        b = bw[i] if i < len(bw) else 0.0
        if alinhamento == "C":
            o1, o2 = b * 0.5 - e, -e - b * 0.5
        elif alinhamento == "E":
            o1, o2 = -e, -e - b
        else:
            o2, o1 = -e, -e + b
        if modo143 == 2:
            o1 -= b * 0.5
        out.append((_desloca_esq(nos[i], nos[i + 1], o1), _desloca_esq(nos[i], nos[i + 1], o2)))
    return out


def poligono_pilar_dimensao(tipo: str, dims, no_xy, base_xy=(0.0, 0.0), ang_graus: float = 0.0, *,
                            lamina: int = 1, n_laminas: int = 1, n_pontos: int | None = None,
                            vertice_ref: int = 0x7F, desloc_ref=(0.0, 0.0)):
    """FXFORMAS 0x140148810 completo: polígono da seção do pilar a partir da DIMENSAO do LDF.
    ``dims`` = valores da DIMENSAO da seção a partir de DAT_140cbc080[sec] (FUN_14006c8a0), todas as lâminas em
    sequência. Lâmina k = ``lamina`` (DAT_1404e984c; 0 → 1; ``n_laminas`` = byte +3 de DAT_140cbdfc4: 1 → k = 1;
    k < 0 ou k > n → erro INSPIL). Códigos lidos do .rdata: 'R' 0x140dda358, 'L' 0x35c/0x370, 'I' 0x360, 'U' 0x364,
    'C' 0x368, 'G' 0x36c.
    - R: (b, h) = dims[2(k−1)…]: (0,0) (b,0) (b,h) (0,h);
    - L/I: d1..d4 = dims[4(k−1)…]; L: (0,0) (d1,0) (d1,d4) (d3,d4) (d3,d2) (0,d2); I: (0,0) (d1,0) (d1,d2)
      (d1−d3,d2) (d1−d3,d4) (0,d4);
    - U: d1..d3 = dims[3(k−1)…]: x = 0, d1, d1, d1−d3, d1−d3, d3, d3, 0; y = 0, 0, d2, d2, d3, d3, d2, d2;
    - C: d = dims[k−1]; 16 pontos (cos, sin)(j·π/8)·d/2;
    - G: n = ``n_pontos`` (DAT_140c99da0[sec]) pares (x, y) a partir de dims[(2k−2)·n].
    BASE (DAT_140c8e21c/DAT_140c9209c): com ``vertice_ref`` (byte DAT_140cbb8b3[sec]) ≠ 0x7F: em R/L/I/U com
    vértice 0, BASE −= ((1 − d1/d1_lâmina1)·Δx, (1 − d2/d2_lâmina1)·Δy); senão, vértice v ≠ 0 → BASE += (x_v − Δx,
    y_v − Δy) (vértice 1-based do polígono local), com (Δx, Δy) = ``desloc_ref`` (DAT_140d3d708[sec],
    DAT_140d41588[sec]; significado não identificado). Translada de (nó − BASE), gira o ângulo (GRAUS, 0x1401af5c0
    conferido: ·π/180) em torno do nó e fecha se |Δx| > 0,1 ou |Δy| > 0,1 entre o 1º e o último.
    No FXFORMAS, as listas do contorno (0x1400970d0 e família 0x140097fc0/0x140098aa0/0x14009ac60/0x14009a940) só
    chamam esta rotina para seção 'R' (DAT_140dd6a68): L/I/U/C/G servem ao desenho, não à rede/contornos."""
    k = lamina or 1
    if n_laminas == 1:
        k = 1
    elif k < 0 or n_laminas < k:
        raise ValueError("INSPIL: lâmina fora da faixa")
    d = list(dims)
    if tipo == "R":
        r1, r2 = d[0], d[1]
        p = 2 * k - 2
        d1, d2 = d[p], d[p + 1]
        loc = [(0.0, 0.0), (d1, 0.0), (d1, d2), (0.0, d2)]
    elif tipo in ("L", "I"):
        r1, r2 = d[0], d[1]
        p = 4 * k - 4
        d1, d2, d3, d4 = d[p:p + 4]
        if tipo == "L":
            loc = [(0.0, 0.0), (d1, 0.0), (d1, d4), (d3, d4), (d3, d2), (0.0, d2)]
        else:
            loc = [(0.0, 0.0), (d1, 0.0), (d1, d2), (d1 - d3, d2), (d1 - d3, d4), (0.0, d4)]
    elif tipo == "U":
        r1, r2 = d[0], d[1]
        p = 3 * k - 3
        d1, d2, d3 = d[p:p + 3]
        xs = [0.0, d1, d1, d1 - d3, d1 - d3, d3, d3, 0.0]
        ys = [0.0, 0.0, d2, d2, (d2 - d2) + d3, (d2 - d2) + d3, d2, d2]
        loc = list(zip(xs, ys))
    elif tipo == "C":
        r = d[k - 1] * 0.5
        loc = [(math.cos(j * 0.39269908169872414) * r, math.sin(j * 0.39269908169872414) * r) for j in range(16)]
    elif tipo == "G":
        n = int(n_pontos or 0)
        p = (2 * k - 2) * n
        loc = [(d[p + 2 * i], d[p + 2 * i + 1]) for i in range(n)]
    else:
        raise ValueError(f"seção {tipo!r} desconhecida")
    bx, by = base_xy
    if vertice_ref != 0x7F:
        if tipo in ("R", "L", "I", "U") and vertice_ref == 0:
            bx -= (1.0 - d1 / r1) * desloc_ref[0]
            by -= (1.0 - d2 / r2) * desloc_ref[1]
        elif vertice_ref != 0:
            bx = (loc[vertice_ref - 1][0] - desloc_ref[0]) + bx
            by = (loc[vertice_ref - 1][1] - desloc_ref[1]) + by
    dx, dy = no_xy[0] - bx, no_xy[1] - by
    pts = [(x + dx, y + dy) for x, y in loc]
    if ang_graus:
        a = ang_graus * math.pi / 180.0
        c, s = math.cos(a), math.sin(a)
        pts = [((x - no_xy[0]) * c + no_xy[0] - (y - no_xy[1]) * s, (x - no_xy[0]) * s + no_xy[1] + (y - no_xy[1]) * c)
               for x, y in pts]
    if abs(pts[0][0] - pts[-1][0]) > 0.1 or abs(pts[0][1] - pts[-1][1]) > 0.1:
        pts.append(pts[0])
    return pts


def poligono_pilar_ldf(tipo: str, dims, no_xy, base_xy=(0.0, 0.0), ang_graus: float = 0.0):
    """FXFORMAS 0x140148810 para 'R' (b, h) e 'C' (d), lâmina 1, sem vértice de referência: (0,0), (b,0), (b,h),
    (0,h) / 16 pontos, passo π/8, raio d/2. Translada de (nó − BASE), gira pelo ângulo em torno do nó e fecha se
    1º ≠ último a > 0,1. Forma completa (L/I/U/G, lâminas, vértice de referência): poligono_pilar_dimensao."""
    if tipo in ("L", "I", "U", "G"):
        return poligono_pilar_dimensao(tipo, dims, no_xy, base_xy, ang_graus)
    if tipo == "R":
        b, h = dims[0], dims[1]
        loc = [(0.0, 0.0), (b, 0.0), (b, h), (0.0, h)]
    elif tipo == "C":
        r = dims[0] * 0.5
        loc = [(math.cos(k * math.pi / 8) * r, math.sin(k * math.pi / 8) * r) for k in range(16)]
    else:
        raise ValueError(f"seção {tipo!r} não portada")
    dx, dy = no_xy[0] - base_xy[0], no_xy[1] - base_xy[1]
    pts = [(x + dx, y + dy) for x, y in loc]
    if ang_graus:
        c, s = math.cos(math.radians(ang_graus)), math.sin(math.radians(ang_graus))
        pts = [(no_xy[0] + (x - no_xy[0]) * c - (y - no_xy[1]) * s, no_xy[1] + (x - no_xy[0]) * s + (y - no_xy[1]) * c)
               for x, y in pts]
    if abs(pts[0][0] - pts[-1][0]) > 0.1 or abs(pts[0][1] - pts[-1][1]) > 0.1:
        pts.append(pts[0])
    return pts


def _retangulo(P):
    """Seção 'R' (DAT_140dd6a68): polígono de 4 vértices com ângulos retos; devolve os 4 vértices na ordem do DAT
    (o LDF começa no canto da BASE e segue ao longo de b — mesma convenção assumida) ou None."""
    pts = list(P.exterior.coords)[:-1]
    if len(pts) != 4:
        return None
    for i in range(4):
        a, b, c = pts[i - 1], pts[i], pts[(i + 1) % 4]
        u = (a[0] - b[0], a[1] - b[1]); w = (c[0] - b[0], c[1] - b[1])
        if abs(u[0] * w[0] + u[1] * w[1]) > 1e-6 * max(1.0, math.hypot(*u) * math.hypot(*w)):
            return None
    return pts


def listas_gfd_fxformas(rede, cont, pilares_cm: dict, modo: int, alinhamento: str = "C") -> list:
    """Listas 0/1/2 do GFD (modo 0 = face, 1 = eixo, 2 = face externa) — porte literal do FXFORMAS:
    0x14009bd00 (aresta não-viga = nós do LDF; aresta de viga = linha 1 ou 2 de 0x140143430 do trecho da viga
    na lista do LDF: ida → linha 2 se modo 2, senão 1; volta → linha 2 se modo 0, senão 1; 0x140143430 em modo 2
    quando modo == 1), 0x1400970d0 [(1) arestas de viga consecutivas não degeneradas (|dx|+|dy| ≥ 0,01) unidas na
    interseção das retas se ela fica a ≤ |E_i S_j| + 0,01 de uma das pontas; (2) par pilar/viga com pilar 'R':
    a ponta da aresta de PILAR junto à viga vai ao cruzamento da reta da viga com a linha média 1 (meio v1v2 →
    meio v3v4) ou, se paralela, a linha média 2 (meio v1v4 → meio v2v3), se o ponto cai dentro do pilar] e
    0x14009b8b0 (tirar_espigoes). cont = contorno do LDF [(nó, tipo, aux, …)] (percorrer_malha.contornos_ldf);
    rede = rede_ldf.Rede após a eliminação. O FXEXTME grava toda viga como EIXO → alinhamento 'C'."""
    from shapely.geometry import Point
    from .percorrer_malha import tirar_espigoes
    from .rede_ldf import _exc_trechos
    n = len(cont)
    if n < 3:
        return []
    xy = rede.xy
    linhas = {}

    def lin(w):
        if w not in linhas:
            v = rede.vigas[w]
            L = v.lista
            nos = [xy(e.no) for e in L]
            exc_dat = _exc_trechos(rede.dat_vigas.get(w) or {})
            npt = len(v.pontos)
            tr = [min(e.trecho, npt - 2) for e in L[:-1]]
            exc = [exc_dat[t] if 0 <= t < len(exc_dat) else 0.0 for t in tr]
            bw = [v.bw[t] if 0 <= t < len(v.bw) else 0.0 for t in tr]
            linhas[w] = (L, linhas_viga_fxformas(nos, exc, bw, alinhamento, 2 if modo == 1 else 1))
        return linhas[w]
    S, E, cod = [], [], []
    for i in range(n):
        a, t = cont[i][0], cont[i][1]
        b = cont[(i + 1) % n][0]
        s, e = xy(a), xy(b)
        c = 1 if t > 0 else (-1 if t < 0 else 0)
        if t > 0 and t in rede.vigas:
            L, ls = lin(t)
            for p in range(len(L)):
                if L[p].no != a:
                    continue
                if p + 1 < len(L) and L[p + 1].no == b:
                    s, e = ls[p][1] if modo == 2 else ls[p][0]
                    break
                if p - 1 >= 0 and L[p - 1].no == b:
                    l2 = ls[p - 1][1] if modo == 0 else ls[p - 1][0]
                    s, e = l2[1], l2[0]
                    break
        S.append(s); E.append(e); cod.append(c)

    def degen(k):
        return abs(S[k][0] - E[k][0]) + abs(S[k][1] - E[k][1]) < 0.01
    # (1)
    for i in range(n):
        if cod[i] <= 0 or degen(i):
            continue
        j = i
        ok = False
        while True:
            j = (j + 1) % n
            if cod[j] < 1:
                break
            if not degen(j):
                ok = True
                break
        if not ok:
            continue
        X = _inter(S[i], E[i], S[j], E[j])
        if X is None:
            continue
        d0 = _dist(E[i], S[j])
        if _dist(X, E[i]) <= d0 + 0.01 or _dist(X, S[j]) <= d0 + 0.01:
            E[i] = X
            S[j] = X
    # LISTAS-GFD-SEM-PILAR-R-001: a parte (2) da 0x1400970d0 (ponta da aresta de pilar 'R' até a linha média) não tem efeito
    # nas listas gravadas no GFD: em 20 edifícios nenhuma laje bate só com ela e ~150 batem só sem ela (24/11; NORTH R4,
    # 006-AP 19 de 29 lajes amostradas). O motivo (conteúdo de 0x140c8b343/0x14072e470 naquele ponto) não foi localizado.
    pts = []
    for s, e in zip(S, E):
        pts += [s, e]
    return tirar_espigoes(pts)


def contorno_rotulado(polig, rotulos, vigas_cm, pilares_cm=None, modo: int = 2):
    """Contorno do GFD (modo 2 = face, o que o FGREPLA hachura) com o rótulo do tipo 14 de cada aresta
    (id1 = 0 viga / 13 pilar / outros), para o gerador da grelha. Devolve (pontos fechados, rótulos)."""
    ar = arestas_eixo(polig, rotulos, vigas_cm, pilares_cm)
    if len(ar) < 3:
        return None, None
    pts = poligono(ar, modo)
    return pts, [e["rotulo"] for e in ar]
