"""CARGA-AREA-DONO-FXEXTME-001 — dono da carga distribuída por área (objeto DAT 17, CCarAre) como no FXEXTME.

Verificação 0x1400bb5d0 → 0x1400bd530 (dono em obj+0x110), gravação CargasEmLajes 0x14002b240 / CargasEmVigas
0x1400290b0 l.190–222. Unidades do DAT: cm.

1. Centroide de área do polígono (0x14032f120).
2. Viga: a 1ª viga do DAT (ordem do objeto 0; 0x1400f3e10) de mesmo ipisoaux (vtable+0xf0, 0x1400f40b0
   param_4 == 0) cujo contorno (0x1400f4290) contém o centroide: caixa ± DESFOR e 0x14032e6b0 com DESFOR. Todos os
   vértices (menos o de fechamento) precisam passar no mesmo teste; senão erro 0x43.
3. Senão, laje: a 1ª malha do objeto 14 com o ipisoaux da carga (0x140236080, +0x90) que contém o centroide
   (0x140236350: caixa ± tol e 0x14032e6b0 com tol/2) e, sem ela, a 1ª de ipisoaux −1 (0x1400cc790); a laje é a 1ª
   com essa idmalha (0x1400cc920). Todos os vértices no contorno da malha; senão erro 0x43.
4. Nem viga nem laje: erro 0x43 (carga sem dono).

Gravação: laje dona → "L<n> ARE <polígono inteiro> VAL q"; viga dona → vértices projetados no eixo (0x14002b040 →
0x14000fe30), trecho [mín, máx] de comprimento L ≥ 0,001 e "V<n> DIP i j q·|A|/L".

Não lidos (registrados): vtable+0x140 da viga (pula a viga em 0x1400f3e10) — nenhuma viga é pulada; tolerância do
contêiner de malhas (*param_1 em 0x140236350, valor de execução) — usada a DESFOR; caixa da viga (+0xae) — usada
a caixa do contorno.
"""
from __future__ import annotations

import math

from shapely.geometry import Polygon

from .percorrer_malha import _fora_poligono, _fora_seg, _pe

REGRA = "CARGA-AREA-DONO-FXEXTME-001"
EXTENSAO_CM = 10.0      # 0x1400f4290 local_210
LARGURA_PADRAO_CM = 20.0  # 0x14000fe30: largura 0 → 20
L_MIN_CM = 0.001        # 0x1400290b0 local_118


def _d(a, b):
    return math.hypot(b[0] - a[0], b[1] - a[1])


def _dir(a, b):
    L = _d(a, b)
    return None if L < 1e-12 else ((b[0] - a[0]) / L, (b[1] - a[1]) / L)


def _trechos(rede, w):
    """Pontos DAT, excentricidade e largura por trecho (cm)."""
    from .rede_ldf import _exc_trechos
    v = rede.vigas[w]
    n = len(v.pontos) - 1
    exc = _exc_trechos(rede.dat_vigas.get(w) or {})
    exc = [exc[t] if t < len(exc) else 0.0 for t in range(n)]
    bw = [v.bw[t] if t < len(v.bw) else 0.0 for t in range(n)]
    return list(v.pontos), exc, bw


def contorno_viga(rede, w) -> list:
    """0x1400f4290: faces dos trechos (0x140143430, alinhamento 'C' — o FXEXTME grava toda viga como EIXO)
    estendidas 10 cm além das pontas ao longo do eixo; anel fechado."""
    from .contorno_laje import linhas_viga_fxformas
    pts, exc, bw = _trechos(rede, w)
    if len(pts) < 2:
        return []
    ls = linhas_viga_fxformas(pts, exc, bw, "C", 1)   # [((s1, e1), (s2, e2))] por trecho
    anel = []
    u = _dir(pts[0], pts[1])
    if u is not None:
        q = (pts[0][0] - u[0] * EXTENSAO_CM, pts[0][1] - u[1] * EXTENSAO_CM)
        f1, f2 = _pe(*ls[0][0], q), _pe(*ls[0][1], q)
        anel.append(f2)
        if _d(f1, f2) > 0:
            anel.append(f1)
    for (s1, e1), _ in ls:
        anel += [s1, e1]
    u = _dir(pts[-1], pts[-2])
    if u is not None:
        q = (pts[-1][0] - u[0] * EXTENSAO_CM, pts[-1][1] - u[1] * EXTENSAO_CM)
        f1, f2 = _pe(*ls[-1][0], q), _pe(*ls[-1][1], q)
        anel.append(f1)
        if _d(f1, f2) > 0:
            anel.append(f2)
    for _, (s2, e2) in reversed(ls):
        anel += [e2, s2]
    anel.append(anel[0])
    return anel


def _dentro(C, p, tol_caixa, tol_pol) -> bool:
    xs = [c[0] for c in C]; ys = [c[1] for c in C]
    if not (min(xs) - tol_caixa <= p[0] <= max(xs) + tol_caixa and min(ys) - tol_caixa <= p[1] <= max(ys) + tol_caixa):
        return False
    return _fora_poligono(C, p, tol_pol) == 0


def _vertices(polig):
    pts = [(float(x), float(y)) for x, y in polig]
    if len(pts) > 1 and _d(pts[0], pts[-1]) < 1e-9:
        pts = pts[:-1]
    return pts


def dono_carga_area(rede, dat: dict, polig_cm, ipisoaux: int):
    """('viga', identobj) | ('laje', identobj) | None (erro 0x43 do TQS)."""
    tol = rede.tol
    vs = _vertices(polig_cm)
    if len(vs) < 3:
        return None
    c = Polygon(vs).centroid
    cent = (c.x, c.y)
    for v in dat["objetos"].get(0, []):
        w = v.get("identobj")
        if w not in rede.vigas or int(v.get("ipisoaux") or 0) != ipisoaux:
            continue
        C = contorno_viga(rede, w)
        if len(C) >= 4 and _dentro(C, cent, tol, tol):
            return ("viga", w) if all(_dentro(C, p, tol, tol) for p in vs) else None
    m14 = (dat["objetos"].get(14) or [None])[0]
    if not m14:
        return None
    malhas = m14["malhas"]

    def achar(piso):
        for k, m in enumerate(malhas):
            if int(m.get("ipisoaux") or 0) == piso and len(m.get("polig") or []) >= 3 \
                    and _dentro(m["polig"], cent, tol, tol / 2):
                return k
        return -1
    k = achar(ipisoaux)
    if k < 0:
        k = achar(-1)
    if k < 0:
        return None
    laje = next((l for l in dat["objetos"].get(2, []) if l.get("idmalha") == k), None)
    if laje is None:
        return None
    C = malhas[k]["polig"]
    return ("laje", laje["identobj"]) if all(_dentro(C, p, tol, tol / 2) for p in vs) else None


def projetar_na_viga(rede, w, p):
    """0x14000fe30: (ponto projetado, abscissa acumulada) na cadeia de nós LDF da viga (cm)."""
    v = rede.vigas[w]
    L = v.lista
    nos = [rede.xy(e.no) for e in L]
    _, exc, bw = _trechos(rede, w)
    npt = len(v.pontos)
    tol = rede.tol_mod

    def larg(k):
        t = min(L[k].trecho, npt - 2)
        b = bw[t] if 0 <= t < len(bw) else 0.0
        e = exc[t] if 0 <= t < len(exc) else 0.0
        return (b or LARGURA_PADRAO_CM) + abs(e)
    s = 0.0
    for k in range(len(nos) - 1):
        a, b = nos[k], nos[k + 1]
        f = _pe(a, b, p)
        if _d(f, p) <= larg(k):
            perto_a = abs(f[0] - a[0]) <= tol and abs(f[1] - a[1]) <= tol
            perto_b = abs(f[0] - b[0]) <= tol and abs(f[1] - b[1]) <= tol
            if not _fora_seg(f, a, b) or perto_a or perto_b:
                return f, s + _d(f, a)
        s += _d(a, b)
    total = s
    a, b = nos[0], nos[1]
    f = _pe(a, b, p)
    if (a[0] - b[0]) * (f[0] - a[0]) + (a[1] - b[1]) * (f[1] - a[1]) > 0:
        return a, 0.0
    a, b = nos[-2], nos[-1]
    f = _pe(a, b, p)
    if (b[0] - a[0]) * (f[0] - b[0]) + (b[1] - a[1]) * (f[1] - b[1]) > 0:
        return b, total
    s = 0.0
    for k in range(len(nos) - 1):
        a, b = nos[k], nos[k + 1]
        if _d(a, p) < larg(k):
            return a, s
        if _d(b, p) < larg(k):
            return b, s + _d(a, b)
        s += _d(a, b)
    return None, total


def trecho_na_viga(rede, w, polig_cm):
    """0x14002b040: menor e maior abscissa dos vértices projetados → [(x, y)…] (cm) da cadeia LDF entre elas e L."""
    vs = [(float(x), float(y)) for x, y in polig_cm][:-1] if len(polig_cm) > 1 else []
    proj = [projetar_na_viga(rede, w, p) for p in vs]
    proj = [(q, s) for q, s in proj if q is not None]
    if not proj:
        return [], 0.0
    (q0, s0), (q1, s1) = min(proj, key=lambda t: t[1]), max(proj, key=lambda t: t[1])
    L = s1 - s0
    if L < L_MIN_CM:
        return [], L
    nos = [rede.xy(e.no) for e in rede.vigas[w].lista]
    cad, s = [q0], 0.0
    for k in range(len(nos) - 1):
        s += _d(nos[k], nos[k + 1])
        if s0 < s < s1:
            cad.append(nos[k + 1])
    cad.append(q1)
    return cad, L
