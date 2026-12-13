"""Porte literal do FGREPLA.EXE do TQS (malha de lajes da grelha) — caminho A (10/11/2026).

Decompilação REA/Ghidra; endereços citados em cada função. Unidades: cm (como o GFD). Saída = segmentos de barra
como os do BAR####.TMP (desenhados pelo FGREDES no GRE####.DWG, camadas 233/238), para conferência com
`scripts/edificio_dat/comparar_dwg.py` antes da junção em nós (FGREEXT).

Etapas portadas:
- `varredura` — 0x14003e8e0: linhas paralelas (ângulo, espaçamento, origem) × polígono da varredura
  (lista 1 do registro L do GFD = GFDLAJS_CMM+0xb2f8), pares de pontos de entrada/saída.
"""
from __future__ import annotations

import math

TOL = 0.001  # DAT_14010e280


def _reta_angulo(p, ang):
    """0x14003d6f0: reta por p com ângulo ang (rad): A x + B y + C = 0, A = sen, B = −cos."""
    A, B = math.sin(ang), -math.cos(ang)
    return A, B, -(A * p[0]) - B * p[1]


def _reta_pontos(p, q):
    """0x140042260."""
    return q[1] - p[1], p[0] - q[0], q[0] * p[1] - p[0] * q[1]


def _inter(l1, l2):
    """0x1400422b0: None se paralelas (normais iguais/opostas a 0,001)."""
    a1, b1, c1 = l1
    a2, b2, c2 = l2
    n1, n2 = math.hypot(a1, b1), math.hypot(a2, b2)
    if n1 == 0 or n2 == 0:
        return None
    u1, v1, u2, v2 = b1 / n1, a1 / n1, b2 / n2, a2 / n2
    if not ((abs(u1 - u2) >= 0.001 or abs(v1 - v2) >= 0.001) and (abs(u1 + u2) >= 0.001 or abs(v1 + v2) >= 0.001)):
        return None
    det = b2 * a1 - a2 * b1
    if det == 0:
        return None
    return ((c2 * b1 - c1 * b2) / det, (a2 * c1 - c2 * a1) / det)


def _no_segmento(p, s, e):
    """0x14003d5d0: True se p (sobre a reta s–e) está no segmento (pontas inclusas, folga TOL)."""
    if not ((abs(p[0] - s[0]) >= TOL or abs(p[1] - s[1]) >= TOL) and (abs(p[0] - e[0]) >= TOL or abs(p[1] - e[1]) >= TOL)):
        return True
    if abs(e[0] - s[0]) <= TOL:
        if (e[1] - p[1]) * (p[1] - s[1]) >= 0:
            return not abs(e[1] - s[1]) < TOL
        return False
    return (e[0] - p[0]) * (p[0] - s[0]) >= 0


def _cruz(p1, p2, p5, p6, p7, p8):
    """0x140042b70: (p2 − p1) × (p8 − p6, p7 − p5) — produto vetorial (p2−p1) × (p7−p5, p8−p6)."""
    return (p2[0] - p1[0]) * (p8 - p6) - (p2[1] - p1[1]) * (p7 - p5)


def _dist(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _igual(a, b, tol=TOL):
    return abs(a[0] - b[0]) < tol and abs(a[1] - b[1]) < tol


def elementos_laje(contorno, vigas_cm, exc_cm: dict | None = None) -> list:
    """Elementos do GREINF.TMP de uma laje (FGREFOR): barras de viga com a laje de um lado (0x140019a50; largura
    = b do trecho) e arestas livres ('L') do contorno da laje no LDF (0x14001a520; largura 0).
    contorno: [(xy, tipo, aux)] do porte do FXEXTME (tipo > 0 viga, 0 com aux −3 = LIV); vigas_cm:
    {identobj: [(a, b, bw)]} (contorno_laje.vigas_cm_da_rede). Devolve [(p1, p2, largura)] em cm."""
    from .contorno_laje import _proj
    out = []
    n = len(contorno)
    for i in range(n):
        p0, t, aux = contorno[i]
        p1 = contorno[(i + 1) % n][0]
        if t > 0:
            # trecho da viga: o que contém o meio da aresta, senão o nó inicial ou o final (a aresta do LDF pode
            # passar da ponta da viga — Master L1, viga 16370 até −1163,5 por dentro do P1)
            m = ((p0[0] + p1[0]) / 2, (p0[1] + p1[1]) / 2)
            bw = 0.0
            achou = False
            e_ = 0.0
            for q in (m, p0, p1):
                for j, (a, b, w) in enumerate(vigas_cm.get(t, [])):
                    tt, dd = _proj(q, a, b)
                    if abs(dd) <= 1.0 and -1.0 <= tt <= _dist(a, b) + 1.0:
                        bw, achou = w, True
                        ex_ = (exc_cm or {}).get(t) or []
                        if j < len(ex_) and ex_[j]:
                            # barra do FGREFOR na linha média: eixo deslocado `exc` à direita do trecho a → b
                            L = _dist(a, b)
                            if L > 0:
                                e_ = ex_[j]
                                nx, ny = (b[1] - a[1]) / L * e_, -(b[0] - a[0]) / L * e_
                                p0, p1 = (p0[0] + nx, p0[1] + ny), (p1[0] + nx, p1[1] + ny)
                        break
                if achou:
                    break
            out.append((p0, p1, bw))
        elif t == 0 and aux == -3:
            out.append((p0, p1, 0.0))
        elif t < 0 and ELEMENTOS_PILAR:
            out.append((p0, p1, 0.0))
    return out


ELEMENTOS_PILAR = False  # ensaio 11/10 (arestas de pilar como elemento): piora 1749 → 1747 — regra errada


def _pe(p1, p2, q):
    """0x1400424d0: pé da perpendicular de q sobre a reta p1–p2."""
    dx, dy = p2[0] - p1[0], p2[1] - p1[1]
    L2 = dx * dx + dy * dy
    if L2 == 0:
        return q
    t = ((q[0] - p1[0]) * dx + (q[1] - p1[1]) * dy) / L2
    return (p1[0] + t * dx, p1[1] + t * dy)


def suprimir_paralelos(p, q, elementos, dmin: float) -> list:
    """0x140006210 (passo 1) + 0x140019cb0/0x140019e40/0x140019ea0: o trecho p–q da varredura vira uma lista de
    pedaços [(a, marca_a, b, marca_b)]; cada elemento (viga ou bordo livre) a ±10° da linha e com as duas pontas
    a ≤ tol da reta (tol = b/2 + 0,001 se dmin ≤ b/2, senão dmin − 0,001; elemento com comprimento ≥ dmin + 0,001)
    tira da lista a sua projeção. Marca 1 = ponta criada pelo corte (não vai ao eixo de viga em 0x140012900)."""
    pecas = [[p, 0, q, 0]]
    for e1, e2, w in elementos:
        meio = w * 0.5
        tol = meio + TOL if dmin <= meio else dmin - TOL
        if _dist(e1, e2) < dmin + TOL:
            continue
        f1 = _pe(p, q, e1)
        if _dist(e1, f1) > tol:
            continue
        f2 = _pe(p, q, e2)
        if _dist(e2, f2) > tol:
            continue
        u = (q[0] - p[0], q[1] - p[1]); v = (e2[0] - e1[0], e2[1] - e1[1])
        cosang = (u[0] * v[0] + u[1] * v[1]) / (math.hypot(*u) * math.hypot(*v) or 1.0)
        ang = math.degrees(math.acos(max(-1.0, min(1.0, cosang))))
        if not (ang <= 10.0 or abs(ang - 180.0) <= 10.0):
            continue
        # 0x1400444b0: posição ao longo da linha (com sinal), não distância
        if (f2[0] - p[0]) * u[0] + (f2[1] - p[1]) * u[1] < (f1[0] - p[0]) * u[0] + (f1[1] - p[1]) * u[1]:
            f1, f2 = f2, f1
        k = 0
        while k < len(pecas):  # 0x140019ea0
            a, ma, b, mb = pecas[k]
            A_em = _no_segmento(f1, a, b)
            B_em = _no_segmento(f2, a, b)
            cortou = True
            if A_em and B_em:
                novo = [f2, 1, b, mb]
                if _dist(novo[0], novo[2]) >= 100.0:  # 0x14001a3e0: pedaço novo só entra com ≥ 100 cm
                    pecas.insert(k + 1, novo)
                pecas[k] = [a, ma, f1, 1]
            elif A_em:
                pecas[k] = [a, ma, f1, 1]
            elif B_em:
                pecas[k] = [f2, 1, b, mb]
            else:
                cortou = False
                if _no_segmento(a, f1, f2) and _no_segmento(b, f1, f2):
                    del pecas[k]
                    continue
            # 0x14001a440 → 0x14001a3e0: pedaço cortado com menos de 100 cm sai
            if cortou and _dist(pecas[k][0], pecas[k][2]) < 100.0:
                del pecas[k]
                continue
            k += 1
    return pecas


def prolongar_ponta(inicio, ponta, elementos, lista1, lista2):
    """0x140012900: leva a ponta (original da varredura) à interseção mais próxima da reta inicio–ponta com um
    elemento da laje (GREINF: eixos de viga e bordas 'L'), do lado da ponta; aceita se a interseção está dentro
    da lista 2 do GFD, se o meio entre ela e a ponta está dentro da lista 1 (ou a distância é ≤ 10 cm) e se a
    distância é ≤ 300 cm. Devolve a ponta (nova ou a mesma)."""
    lab = _reta_pontos(inicio, ponta)
    melhor, X0 = 1e20, None
    for e1, e2, _w in elementos[:100]:
        X = _inter(lab, _reta_pontos(e1, e2))
        if X is None or not _no_segmento(X, e1, e2):
            continue
        if _dist(inicio, X) < _dist(ponta, X):
            continue
        d = _dist(X, ponta)
        if d < melhor:
            melhor, X0 = d, X
    if X0 is None:
        return ponta
    if not _dentro(lista2, X0, TOL):
        return ponta
    m = ((X0[0] + ponta[0]) / 2, (X0[1] + ponta[1]) / 2)
    if not _dentro(lista1, m, TOL) and melhor > 10.0:
        return ponta
    if melhor > 300.0:
        return ponta
    return X0


PROLONGA = True


def _rotacionar(p, ang_graus: float, o):
    """0x140041de0: gira p de ang_graus em torno de o."""
    t = ang_graus * math.pi / 180.0
    c, s = math.cos(t), math.sin(t)
    dx, dy = p[0] - o[0], p[1] - o[1]
    return (dx * c + o[0] - dy * s, dx * s + o[1] + dy * c)


def linha_extra_f29(p, ang_graus: float, esp: float, origem) -> bool:
    """0x140006210 l.418–431 (campo 29): gira a 1ª ponta do pedaço de −ângulo em torno da origem; com
    Δ = |y' − y_o| e n = int(Δ/esp + 0,5), a linha é 'extra' (só existe por causa dos capitéis) se
    |Δ − n·esp| > 0,5. esp = espaçamento SEM a divisão por f29+1 (DAT_140118018)."""
    q = _rotacionar(p, -ang_graus, origem)
    d = abs(q[1] - origem[1])
    n = int(d / esp + 0.5)
    return 0.5 < abs(d - n * esp)


def processar_laje(lista0, lista1, lista2, elementos, furos, pilares, nos_pilar, secoes,
                   ang: float, sx: float, sy: float, origem, dmin: float, capiteis=None, f29: int = 0,
                   f11: int = 0, f12: float = 0.0, secao_familia=None, secoes_pecas=None, f23=None,
                   modo5=None, f5=None, tol_rigida=None, premoldada: bool = False, sem_b590: bool = False) -> list:
    """0x140003fb0 → 0x14003e8e0 → 0x140006210 para uma laje (cm). Devolve [(p, q, tipo, pilar, m1, m2)] com tipo
    'laje' | 'atravessa' | 'face' | 'pilar' (só os dois primeiros viram barra de laje).

    Opcionais (porte literal; os padrões reproduzem o comportamento anterior):
    - capiteis: [(contorno, h, divisor)] — GFDLCP: contorno = GFDCAC+0xc/+0x200c, h = +0x400c (0 → h da laje),
      divisor = +0x4014 (0 → f12 se f11, senão 0); 0x140006210 l.254–417.
    - f29: divisões adicionais p/ capitéis (LAJEPLAN 29): com capitéis a varredura usa esp/(f29+1) e as linhas
      extras fora de capitel não geram barra (l.418–431, 527); dentro do capitel b = esp/(f29+1).
    - secao_familia: {0: {...}, 1: {...}} (0 = família do ângulo, 1 = ângulo+90) com 'esp' (espaçamento da
      varredura, padrão sy/sx), 'b' (largura gravada, padrão esp), 'h' (None = h da laje), 'div' (divisor da
      barra, padrão 0) — ver `secao_nervurada`.
    - secoes_pecas: lista que recebe, em paralelo à saída, um dict por pedaço: b, h, div, capitel, pp1, pp2
      (ponta em pilar → divisor f14/coef. f17 no gravador), familia.
    - f23/modo5/f5/tol_rigida: ver `pedacos_b590`. premoldada (DAT_140118030): sem filtro f29.
      sem_b590 (DAT_140118034, vigota sem prolongamento): grava sem o 0x14001b590.
    Efeitos (LACO_LITERAL): APOIOS_F23, RIGIDAS_PILAR (zerados aqui), PILARES_CORTADOS (acumula na planta; zerar
    com PILARES_CORTADOS.clear() no início de cada planta, como o 0x140012f20)."""
    area = area_poligono(lista0)
    out = []
    APOIOS_F23.clear()
    APOIOS_F23_SAIDA.clear()
    RIGIDAS_PILAR.clear()
    # PILARES_CORTADOS (0x140012f40) NÃO é zerada por laje: o FGREPLA zera a lista uma vez (0x140012f20, chamada no
    # 0x1400012b0 l.440, antes do laço das lajes) e ela acumula os pilares cortados das lajes já processadas
    limpar_rigidas()
    caps = list(capiteis or [])
    for fam, (ang_, esp0) in enumerate(((ang, sy), (ang + 90.0, sx))):
        sec = (secao_familia or {}).get(fam) or {}
        esp = sec.get("esp", esp0)
        if not esp or esp <= 0.0:
            continue
        b_fam = sec.get("b", esp)
        h_fam = sec.get("h")
        div_fam = sec.get("div", 0.0) or 0.0
        # 0x140003fb0 l.194–197: com f29 a varredura usa esp/(f29+1) (sem capitéis as linhas extras não geram
        # barra — l.527 —, então só se divide quando há capitéis: resultado idêntico)
        esp_var = esp / (f29 + 1) if (f29 and caps) else esp
        for p, q in varredura(lista1, ang_, esp_var, origem):
            for a, ma, b, mb in suprimir_paralelos(p, q, elementos, dmin):
                if PROLONGA:  # 0x140006210: fim e depois início, só pontas originais (marca 0) fora de pilar
                    if mb == 0 and not ponta_em_pilar(b, secoes):
                        b = prolongar_ponta(a, b, elementos, lista1, lista2)
                    if ma == 0 and not ponta_em_pilar(a, secoes):
                        a = prolongar_ponta(b, a, elementos, lista1, lista2)
                for a2, b2, m0, m1 in cortar_furos_tqs(a, b, furos, area):
                    # capitéis (0x140006210 l.226–417): lista própria [a2, b2] com h/divisor por ponto
                    pts, hd = [a2, b2], [(0.0, 0.0), (0.0, 0.0)]
                    ini_c = fim_c = None
                    for C, hc, dc in caps:
                        # novos pontos recebem h/divisor deste capitel (l.283–343)
                        fa, fb = _f0e0(a2, b2, C, pts, hd, (hc or 0.0, dc or 0.0))
                        if fa:
                            ini_c = (hc, dc)
                        if fb:
                            fim_c = (hc, dc)
                    hs = [x[0] for x in hd]
                    ds = [x[1] for x in hd]
                    _ordenar_projecao(pts, a2, b2, hs, ds)
                    if ini_c is not None:
                        hs[0], ds[0] = ini_c
                    if fim_c is not None:
                        hs[-1], ds[-1] = fim_c
                    par = 1 if ini_c is not None else 0
                    extra = bool(f29) and esp != 0.0 and not premoldada and \
                        linha_extra_f29(a2, ang_, esp, origem)
                    nc = len(pts)
                    for k in range(1, nc):
                        s0, e0 = pts[k - 1], pts[k]
                        mi = m0 if k == 1 else 0
                        mf = m1 if k == nc - 1 else 0
                        if (par + k) % 2 == 0:  # dentro do capitel
                            capitel = True
                            h = hs[k - 1] if hs[k - 1] != 0.0 else h_fam
                            div = ds[k - 1] if ds[k - 1] != 0.0 else (f12 if f11 else 0.0)
                            d100 = float(f29) + 1.0
                        else:
                            if extra:
                                continue
                            capitel, h, div, d100 = False, h_fam, div_fam, 1.0
                        if not (0.5 < abs(s0[0] - e0[0]) or 0.5 < abs(s0[1] - e0[1])):
                            continue
                        if sem_b590:
                            recs = [{"p": s0, "q": e0, "tipo": "laje", "k": None, "m1": mi, "m2": mf,
                                     "pp1": 0, "pp2": 0}]
                        elif LACO_LITERAL:
                            recs = pedacos_b590(s0, e0, pilares, nos_pilar, mi, mf, f5=f5, f23=f23, modo5=modo5,
                                                tol_rigida=tol_rigida)
                        else:
                            recs = []
                            for s, e, tipo, kk in cortar_pilares(s0, e0, pilares, nos_pilar):
                                # ponta num cruzamento de pilar = 2; nas pontas do trecho, a marca recebida
                                recs.append({"p": s, "q": e, "tipo": tipo, "k": kk,
                                             "m1": mi if _igual(s, s0, 1e-9) else 2,
                                             "m2": mf if _igual(e, e0, 1e-9) else 2,
                                             "pp1": 0 if _igual(s, s0, 1e-9) else 1,
                                             "pp2": 0 if _igual(e, e0, 1e-9) else 1})
                        for r in recs:
                            out.append((r["p"], r["q"], r["tipo"], r["k"], r["m1"], r["m2"]))
                            if secoes_pecas is not None:
                                rig = r["tipo"] in ("face", "pilar")
                                secoes_pecas.append({
                                    "b": -1.0 if rig else b_fam / d100, "h": -1.0 if rig else h,
                                    "div": 0.0 if rig else div, "capitel": capitel,
                                    "pp1": r["pp1"], "pp2": r["pp2"], "familia": fam})
    return out


def bordos_vinculacao(contorno, arestas, face, padrao: int = 0) -> list:
    """Lista de bordos do 0x140022dc0 a partir do porte (sem GFD): arestas do polígono de face (modo 2:
    `face` = contorno_laje.poligono(arestas, 2), um ponto por aresta) com código de engaste ≠ 0 e ≠ 10000
    (10000 = engaste total = tipo 3, plastifica). Devolve [(s, e)] — bordos que tiram a plastificação.
    ``padrao``: código usado nas arestas de viga com código 0 (LAJEPLAN "Engastamento parcial de lajes" × 10000;
    GTHOME 0,8 → 8000: sem ponta plastificada nas bordas sobre viga)."""
    out = []
    n = len(arestas)
    for i in range(min(n, len(contorno))):
        cod = contorno[i][2]
        if contorno[i][1] == 0:  # livre: regra própria (0x140028be0)
            continue
        if not cod and padrao and contorno[i][1] > 0:  # aresta de viga (identobj) sem código próprio
            cod = padrao
        if cod and cod != 10000:
            out.append((face[i], face[(i + 1) % n]))
    return out


def bordos_coef_tipo(contorno, arestas, face) -> list:
    """Bordos vinculados com (s, e, coef, tipo) como o FGREPLA os lê do GFD (0x140022dc0: coeficiente +0x15318 ≠ 0
    ou tipo +0x17cb6 ∉ {0, 1, 2}), a partir do código de engaste do contorno (m_engmalha). Conferido com o GFD
    (ler_gfd): código −1 → (0, 4) articulado (DUBAI Térreo, VITREO Tipo1A); código c ∉ {0, 10000} → (c/10000, 1)
    engaste parcial (VITREO 9900 → 0,99, tipo 1). 10000 (engaste total) e 0 ficam fora, como em bordos_vinculacao."""
    out = []
    n = len(arestas)
    for i in range(min(n, len(contorno))):
        cod = contorno[i][2]
        if contorno[i][1] == 0 or not cod or cod == 10000:
            continue
        if cod == -1:
            out.append((face[i], face[(i + 1) % n], 0.0, 4))
        elif cod > 0:
            out.append((face[i], face[(i + 1) % n], cod / 10000.0, 1))
    return out


def ponta_vinculada(p, outra, bordos, alcance: float = 50.0) -> bool:
    """0x1400236a0: a reta da barra (outra → p) corta um bordo vinculado, num ponto do bordo mais perto de p
    que da outra ponta, dentro da barra ou a ≤ 50 cm de p."""
    lab = _reta_pontos(outra, p)
    for s, e in bordos:
        X = _inter(lab, _reta_pontos(s, e))
        if X is None or not _no_segmento(X, s, e):
            continue
        d_o, d_p = _dist(X, outra), _dist(X, p)
        if d_p <= d_o and (_no_segmento(X, outra, p) or d_p <= alcance):
            return True
    return False


def pontas_plastificadas(pecas, bordas_livres, ponta: float = 1.0, pilares_vinc=(), bordos=(),
                         so_pontas: bool = False) -> list:
    """0x140016980: pontos médios dos trechos plastificados (camada 238 do GRE####.DWG). Só ponta com marca 2,
    barra > 3 × ponta, e ponta fora de borda livre (0x140028be0, 0,01 cm). Falta: vinculação de bordo
    (0x140023280) e o caso 'atravessa'."""
    out = []
    for s, e, tipo, _k, ms, me in pecas:
        if tipo != "laje":
            continue
        L = _dist(s, e)
        if L <= 3.0 * ponta:
            continue
        u = ((e[0] - s[0]) / L, (e[1] - s[1]) / L)
        for p, m, sg in ((s, ms, 1.0), (e, me, -1.0)):
            if m != 2:
                continue
            if any(_dist(_pe(b1, b2, p), p) <= 0.01 and _no_segmento(_pe(b1, b2, p), b1, b2) for b1, b2 in bordas_livres):
                continue
            # ponta na face de pilar com vinculação no contorno da laje (LDF “P13 ENG 0.85”, 0x140023280)
            if any(_dentro(P, p, 0.01) for P in pilares_vinc):
                continue
            # 0x140023280/0x1400236a0: bordo da laje com vinculação cortado pela reta da barra perto da ponta
            if bordos and ponta_vinculada(p, e if sg > 0 else s, bordos):
                continue
            out.append(p if so_pontas else (p[0] + sg * u[0] * ponta / 2, p[1] + sg * u[1] * ponta / 2))
    return out


def ponta_em_pilar(p, secoes) -> bool:
    """0x1400248c0: p dentro (ou sobre, 0,001) da seção de algum pilar (lista 0x140123c90: GFDPIL+0x4a)."""
    return any(_dentro(S, p, TOL) for S in secoes)


def pilar_corta(c49: str, i407a: int, i423a: int, i4116: int) -> bool:
    """Filtro do 0x14001b590 sobre cada pilar do GFD (GFDLPL): 423a = 0 e 4116 = 0 e
    (407a = 0 e c49 ≠ 'N') ou (407a ∉ {2, 3})."""
    if i423a != 0 or i4116 != 0:
        return False
    if i407a == 0:
        return c49 != "N"
    return (i407a & ~1) != 2


def _dentro(P, p, tol=0.01) -> bool:
    """Ponto dentro do contorno (sobre o contorno a ≤ tol conta como dentro). Com tol = 0,001 é o porte literal
    do 0x140042fa0 (`_fa0`, caixa do próprio contorno); outras folgas: teste genérico (não é regra do TQS)."""
    if tol == TOL and len(P) >= 2:
        return _fa0(P, p)
    n = len(P)
    for i in range(n - 1):
        s, e = P[i], P[i + 1]
        f = _pe(s, e, p)
        if _dist(f, p) <= tol and _no_segmento(f, s, e):
            return True
    c = False
    for i in range(n - 1):
        (x1, y1), (x2, y2) = P[i], P[i + 1]
        if (y1 > p[1]) != (y2 > p[1]):
            x = x1 + (p[1] - y1) * (x2 - x1) / (y2 - y1)
            if x > p[0]:
                c = not c
    return c


def _estrito_dentro(P, p, folga=0.01) -> bool:
    """Dentro do contorno e a mais de `folga` de todas as arestas."""
    if not _dentro(P, p, 0.0):
        return False
    for i in range(len(P) - 1):
        f = _pe(P[i], P[i + 1], p)
        if _dist(f, p) <= folga and _no_segmento(f, P[i], P[i + 1]):
            return False
    return True


def _caixa(P, folga: float = 0.0):
    """0x140042d10 / 0x140042c60 (mín./máx. sobre os n pontos do contorno, fechamento incluso) ± folga."""
    xs = [q[0] for q in P]
    ys = [q[1] for q in P]
    return (min(xs) - folga, min(ys) - folga, max(xs) + folga, max(ys) + folga)


def _angulo_vetores(p1, p2, p3, p4, p5, p6, p7, p8) -> float:
    """0x140042a10: ângulo (rad) entre (p3 − p1, p4 − p2) e (p7 − p5, p8 − p6); vetor nulo (< 0,001) → π."""
    v1 = (p3 - p1, p4 - p2)
    n1 = math.hypot(*v1)
    if not TOL <= abs(n1):
        return math.pi
    v2 = (p7 - p5, p8 - p6)
    n2 = math.hypot(*v2)
    if not TOL <= abs(n2):
        return math.pi
    c = (v1[0] * v2[0] + v1[1] * v2[1]) / (n1 * n2)
    return math.acos(max(-1.0, min(1.0, c)))


def _fa0(P, p, caixa=None) -> bool:
    """Porte literal do 0x140042fa0 (True = dentro ou sobre o contorno; o TQS devolve 0 nesse caso).
    caixa = (xmín, ymín, xmáx, ymáx) recebida pelo chamador (o 0x14001b590/0x14001f0e0 passam a caixa do contorno
    ± 0,01; sem caixa usa-se a do contorno). Fora da caixa ± 0,001 → fora. Para cada aresta não degenerada
    (|Δx| + |Δy| ≥ 0,001): p no vértice inicial (|dx| < 0,001 e |dy| < 0,001) → dentro; pé da perpendicular a
    < 0,001 e no segmento (0x14003d5d0) → dentro; senão soma o ângulo π − ∠(p − v0, v1 − p), negativo se
    (p − v0) × (v1 − p) > 0. |Σ| ≈ 2π (0,001 = DAT_14010e288) → dentro."""
    if caixa is None:
        caixa = _caixa(P)
    x0, y0, x1, y1 = caixa
    if not (x0 - TOL <= p[0] <= x1 + TOL and y0 - TOL <= p[1] <= y1 + TOL):
        return False
    n = len(P)
    if n < 2:
        return False
    soma = 0.0
    for l in range(1, n):
        v0, v1 = P[l - 1], P[l]
        if abs(v1[0] - v0[0]) + abs(v1[1] - v0[1]) < TOL:
            continue
        if abs(p[0] - v0[0]) < TOL and abs(p[1] - v0[1]) < TOL:
            return True
        f = _pe(v0, v1, p)
        if _dist(p, f) < TOL and _no_segmento(f, v0, v1):
            return True
        ang = math.pi - _angulo_vetores(v0[0], v0[1], p[0], p[1], p[0], p[1], v1[0], v1[1])
        if _cruz(v0, p, p[0], p[1], v1[0], v1[1]) > 0.0:
            ang = -ang
        soma += ang
    return abs(abs(soma) - 2.0 * math.pi) < TOL


def _eb50(P, p, q, caixa=None) -> bool:
    """Porte literal do 0x14001eb50, chamado só quando o 0x140042fa0 deu p dentro/sobre (True = continua dentro).
    1) Procura a 1ª aresta com o pé F da perpendicular de p a ≤ 0,01 e dentro dela (0x14003d5d0); nenhuma → dentro.
    2) Para cada aresta: não paralela à reta p–q (0x1400422b0) → conta a interseção que cai na aresta E no
       segmento p–q (0x14003d5d0, pontas inclusas); paralela → se F estiver dentro do intervalo da aresta
       (0x14003d5d0 só compara a coordenada — não exige colinearidade) e |q − p| ≥ 0,001, o resultado é o
       0x140042fa0 do ponto p + 1 cm·(q − p)/|q − p| (retorna na hora).
    3) Sem aresta paralela decisiva: vale o 0x140042fa0 de q; com ≥ 2 interseções contadas → dentro."""
    F = None
    n = len(P)
    for l in range(1, n):
        s, e = P[l - 1], P[l]
        f = _pe(s, e, p)
        if not 0.01 < _dist(p, f) and _no_segmento(f, s, e):
            F = f
            break
    if F is None:
        return True
    lpq = _reta_pontos(p, q)
    cont = 0
    for l in range(1, n):
        s, e = P[l - 1], P[l]
        X = _inter(lpq, _reta_pontos(s, e))
        if X is not None:
            if _no_segmento(X, s, e) and _no_segmento(X, p, q):
                cont += 1
        elif _no_segmento(F, s, e):
            L = _dist(p, q)
            if TOL <= L:  # 0x14003e4d0
                return _fa0(P, (p[0] + (q[0] - p[0]) / L * 1.0, p[1] + (q[1] - p[1]) / L * 1.0), caixa)
    dentro_q = _fa0(P, q, caixa)
    if cont < 2:
        return dentro_q
    return True


def ponta_dentro(P, a, b, caixa=None) -> bool:
    """0x140042fa0 + 0x14001eb50 (porte literal): a ponta a do segmento a–b está dentro do contorno P?
    caixa padrão = caixa do contorno ± 0,01 (DAT_140123920), como no 0x14001b590/0x14001f0e0."""
    if caixa is None:
        caixa = _caixa(P, 0.01)
    return _fa0(P, a, caixa) and _eb50(P, a, b, caixa)


def _marca_vertice(P, X) -> tuple:
    """0x14001b590 l.536–585 / 0x14001f0e0 l.335–379: índice 1..n−1 (base 1) do vértice P[k−1] a < 0,01 (x e y)
    de X — o último que servir — e o nº de vértices que serviram."""
    v, c = 0, 0
    for k in range(1, len(P)):
        if abs(P[k - 1][0] - X[0]) < 0.01 and abs(P[k - 1][1] - X[1]) < 0.01:
            v = k
            c += 1
    return v, c


def _remover_vertices_adjacentes(L, marca, n_contorno: int) -> None:
    """0x14001b590 l.593–778 / 0x14001f0e0 l.385–556 (porte literal): repete até estabilizar — para cada i (base 0,
    0..len−2) com marca v ≠ 0, percorre j = i+1… enquanto marca[j] ≠ 0; se marca[j] ∈ {v−1, v+1} (v−1 = 0 →
    n_contorno, valor que nenhuma marca atinge: sem vizinhança pela volta 1↔n−1) remove o ponto j e recomeça.
    `L` e `marca` são listas paralelas (a marca dos pontos que não são deste contorno vale 0 — no TQS é lixo da
    pilha, não reproduzível)."""
    while True:
        tirou = False
        for i in range(len(L) - 1):
            v = marca[i]
            if v == 0:
                continue
            vm = v - 1 if v - 1 != 0 else n_contorno
            vp = v + 1
            j = i + 1
            while j < len(L):
                w = marca[j]
                if w == 0:
                    break
                if w == vm or w == vp:
                    del L[j]
                    del marca[j]
                    tirou = True
                    break
                j += 1
            if tirou:
                break
        if not tirou:
            return


def _f0e0(a, b, P, L, ids=None, ident=None, maximo: int = 100) -> tuple:
    """Porte literal do 0x14001f0e0 (furos — 0x140006210 l.151 — e capitéis — l.267). L = lista GLOBAL de pontos
    do trecho (começa [a, b]; recebe os cruzamentos de todos os contornos), alterada no lugar; ids (opcional) =
    lista paralela de identificadores (param_7), novos pontos recebem `ident`. Devolve (a_dentro, b_dentro)
    (*param_13/*param_14, por 0x140042fa0 + 0x14001eb50).
    - L cheia (len ≥ maximo = DAT_1400ef8a0/8a4 = 100) ou |a−b| < 0,5 em x e y → nada;
    - caixa do contorno ± 0,01: a e b além do mesmo lado → nada;
    - cruzamento X = reta a–b ∩ aresta, X no segmento a–b e na aresta (0x14003d5d0), a ≥ 0,5 de a e de b (em x
      ou y); entra se no máximo 1 ponto de TODA a lista L estiver a < 0,5 (x e y) de X, e se len(L) < maximo;
    - se não (a e b dentro) e (a_dentro + b_dentro + nº de novos) é ímpar: marca de vértice (0,01) dos novos;
      com ≥ 2 marcas, remoção de vértice adjacente sobre a lista inteira (sem volta 1↔n−1)."""
    if ids is None:
        ids = [None] * len(L)
    if len(L) >= maximo:
        return False, False
    if abs(a[0] - b[0]) < 0.5 and abs(a[1] - b[1]) < 0.5:
        return False, False
    cx = _caixa(P, 0.01)
    x0, y0, x1, y1 = cx
    if (a[0] < x0 and b[0] < x0) or (a[1] < y0 and b[1] < y0) or (x1 < a[0] and x1 < b[0]) or \
            (y1 < a[1] and y1 < b[1]):
        return False, False
    fa = ponta_dentro(P, a, b, cx)
    fb = ponta_dentro(P, b, a, cx)
    n0 = len(L)
    lab = _reta_pontos(a, b)
    for l in range(1, len(P)):
        s, e = P[l - 1], P[l]
        X = _inter(lab, _reta_pontos(s, e))
        if X is None or not _no_segmento(X, a, b) or not _no_segmento(X, s, e):
            continue
        if not (0.5 <= abs(a[0] - X[0]) or 0.5 <= abs(a[1] - X[1])):
            continue
        if not (0.5 <= abs(b[0] - X[0]) or 0.5 <= abs(b[1] - X[1])):
            continue
        if sum(1 for q in L if abs(q[0] - X[0]) < 0.5 and abs(q[1] - X[1]) < 0.5) > 1:
            continue
        if len(L) < maximo:
            L.append(X)
            ids.append(ident)
    nk = len(L) - n0
    if not (fa and fb) and (int(fa) + int(fb) + nk) % 2 == 1 and nk > 0:
        marca = [0] * len(L)
        cont = 0
        for i in range(n0, len(L)):
            marca[i], c = _marca_vertice(P, L[i])
            cont += c
        if cont >= 2:
            par = list(zip(L, ids))
            _remover_vertices_adjacentes(par, marca, len(P))
            L[:] = [q for q, _ in par]
            ids[:] = [k for _, k in par]
    return fa, fb


def cruzamentos(a, b, P) -> list:
    """0x14001f0e0 (porte literal) para um contorno só: pontos em que o segmento a–b corta o contorno P (fechado),
    a ≥ 0,5 cm das pontas (em x ou y), deduplicação a 0,5 contra a lista inteira (a, b e os já aceitos) e remoção
    de vértice adjacente quando a paridade é ímpar."""
    L = [a, b]
    _f0e0(a, b, P, L)
    return L[2:]


def area_poligono(P) -> float:
    """0x14003e100 (valor absoluto, como DAT_140118028)."""
    return abs(0.5 * sum(P[i][0] * P[i + 1][1] - P[i + 1][0] * P[i][1] for i in range(len(P) - 1)))


def _ordenar_projecao(L, a, b, *paralelas) -> None:
    """0x140020990 / 0x14001b590 l.1197–1296 / 0x140006210 l.349–405: ordenação por troca (seleção) da lista
    pela chave (p − b)·(b − a), trocando quando chave[j] ≤ chave[i]; só com mais de 2 pontos. As listas
    `paralelas` acompanham as trocas."""
    n = len(L)
    if n <= 2:
        return
    u = (b[0] - a[0], b[1] - a[1])
    ch = [(q[0] - b[0]) * u[0] + (q[1] - b[1]) * u[1] for q in L]
    for i in range(n - 1):
        for j in range(i + 1, n):
            if ch[j] <= ch[i]:
                ch[i], ch[j] = ch[j], ch[i]
                L[i], L[j] = L[j], L[i]
                for X in paralelas:
                    X[i], X[j] = X[j], X[i]


def cortar_furos_tqs(a, b, furos, area_laje: float) -> list:
    """0x140006210 l.135–212 (porte literal): furos (GFDLBU) com área ≤ 0,8 × área da laje (DAT_140118028) entram
    na lista GLOBAL do trecho pelo 0x14001f0e0 (deduplicação contra todos os furos, remoção de vértice adjacente,
    máx. 100 pontos); ordenação 0x140020990; para cada pedaço i = 1..n−1 (base 1): marca inicial 2 se i = 1,
    senão 0; final 2 se i = n−1, senão 0 (pelo índice, mesmo que o vizinho saia); o pedaço sai se |Δx| < 0,5 e
    |Δy| < 0,5 ou se o meio está dentro de algum furo (0x1400252a0 = 0x140042fa0 com a caixa do furo ± 0,01).
    Devolve [(p, q, marca_p, marca_q)]."""
    L = [a, b]
    usados = []
    for F in furos:
        if abs(area_poligono(F)) <= area_laje * 0.8:
            _f0e0(a, b, F, L)
            usados.append((F, _caixa(F, 0.01)))
    _ordenar_projecao(L, a, b)
    n = len(L)
    out = []
    for i in range(1, n):
        p, q = L[i - 1], L[i]
        m0 = 2 if i == 1 else 0
        m1 = 2 if i == n - 1 else 0
        if not (0.5 <= abs(p[0] - q[0]) or 0.5 <= abs(p[1] - q[1])):
            continue
        m = ((p[0] + q[0]) * 0.5, (p[1] + q[1]) * 0.5)
        if any(_fa0(F, m, cx) for F, cx in usados):
            continue
        out.append((p, q, m0, m1))
    return out


def cortar_furos(a, b, furos, area_laje: float) -> list:
    """0x140006210 (laço GFDLBU + 0x14001f0e0 + 0x140020990 + 0x1400252a0): ver `cortar_furos_tqs`. Devolve
    [(p, q)]."""
    return [(p, q) for p, q, _m0, _m1 in cortar_furos_tqs(a, b, furos, area_laje)]


def _dist_reta(p, a, b):
    """0x140042830: distância de p à reta a–b."""
    L = _dist(a, b)
    if L == 0:
        return _dist(p, a)
    return abs((b[0] - a[0]) * (a[1] - p[1]) - (a[0] - p[0]) * (b[1] - a[1])) / L


MESMO_PILAR_PONTA = False  # ligado por Parametros.mesmo_pilar_ponta (grelha.py)
PARIDADE_ESTRITA = False  # paridade pura com pontas estritas: Garden 1700, Modelo 399 (pior) — a marca de
# ponta do TQS não é só “estritamente dentro”: ponta sobre a face vindo de dentro conta como dentro


def _sem_duplo_vertice(xs, P, u):
    """0x14001b590 (LAB_14001c773…): dois pontos a 0,5 cm num vértice do contorno — se a linha atravessa o
    vértice (arestas vizinhas do mesmo lado da direção u) sai um; se só toca, ficam os dois."""
    xs = list(xs)
    i = 0
    while i < len(xs):
        j = next((j for j in range(i + 1, len(xs)) if _igual(xs[i], xs[j], 0.5 + 1e-12)), None)
        k = next((k for k in range(len(P) - 1) if _igual(xs[i], P[k], 0.5 + 1e-12)), None) if j is not None else None
        if j is None or k is None:
            i += 1
            continue
        km = k - 1 if k - 1 >= 0 else len(P) - 2
        kp = k + 1 if k + 1 <= len(P) - 1 else 1
        c1 = (P[k][0] - P[km][0]) * u[1] - (P[k][1] - P[km][1]) * u[0]
        c2 = (P[kp][0] - P[k][0]) * u[1] - (P[kp][1] - P[k][1]) * u[0]
        if c1 * c2 < 0.0:
            i += 1
            continue
        del xs[j]
    return xs


PARIDADE = False  # classificação do 0x14001b590 por id de pilar (em ajuste: 1622/1755 no Garden; o ponto
# médio dá 1714) — falha nos trechos face→face do mesmo pilar: `ponta_dentro` ainda erra em ponta sobre vértice


def _perto_aresta(P, p) -> bool:
    """0x14001b590 (LAB_14001c194/c404): p a ≤ 0,5 cm de uma aresta do contorno (pé da perpendicular dentro)."""
    for i in range(len(P) - 1):
        f = _pe(P[i], P[i + 1], p)
        if _dist(p, f) <= 0.5 and _no_segmento(f, P[i], P[i + 1]):
            return True
    return False


def _pontos_pilar(a, b, P):
    """0x14001b590, por pilar: (pontos de troca dentro/fora ao longo de a–b, estado inicial, tudo_dentro).
    Ver PORTE_FGREPLA.md, “Classificação laje/pilar”."""
    xs = cruzamentos(a, b, P)
    i14, i21 = ponta_dentro(P, a, b), ponta_dentro(P, b, a)
    if len(xs) < int(i14) + int(i21) and not (i14 and i21):
        xs, i14, i21 = [], False, False
        i14 = _perto_aresta(P, a)
        i21 = _perto_aresta(P, b)
    else:
        if not i14:
            i14 = _perto_aresta(P, a)
        if not i21:
            i21 = _perto_aresta(P, b)
        if i14 and i21 and not xs and ponta_dentro(P, a, b) and ponta_dentro(P, b, a):
            return [], True, True
    # 6) ponto duplo em vértice: linha que atravessa o vértice (arestas vizinhas do mesmo lado) → sai um
    u = (b[0] - a[0], b[1] - a[1])
    i = 0
    while i < len(xs):
        j = next((j for j in range(i + 1, len(xs)) if _igual(xs[i], xs[j], 0.5 + 1e-12)), None)
        if j is None:
            i += 1
            continue
        k = next((k for k in range(len(P) - 1) if _igual(xs[i], P[k], 0.5 + 1e-12)), None)
        if k is None:
            i += 1
            continue
        km = k - 1 if k - 1 >= 0 else len(P) - 2
        kp = k + 1 if k + 1 <= len(P) - 1 else 1
        c1 = (P[k][0] - P[km][0]) * u[1] - (P[k][1] - P[km][1]) * u[0]
        c2 = (P[kp][0] - P[k][0]) * u[1] - (P[kp][1] - P[k][1]) * u[0]
        if c1 * c2 < 0.0:
            i += 1
            continue
        del xs[j]
    # 5) paridade: estado final tem de ser i21
    pos = lambda q: (q[0] - a[0]) * u[0] + (q[1] - a[1]) * u[1]  # noqa: E731
    xs.sort(key=pos)
    if xs and ((int(i14) + len(xs)) % 2 == 1) != bool(i21):
        xs.append(xs[-1])
    return xs, bool(i14), False


LACO_LITERAL = False  # ligado por Parametros.laco_pilares_literal (grelha.py): cortar_pilares_tqs
APOIOS_F23: list = []  # pontas (cm) onde o 0x14001b590 chama o 0x1400152c0 (apoio independente na face)


def _no_seg_folga(X, s, e, folga=0.001) -> bool:
    """0x14003d5d0: X no segmento s–e com folga (caixa)."""
    return (min(s[0], e[0]) - folga <= X[0] <= max(s[0], e[0]) + folga
            and min(s[1], e[1]) - folga <= X[1] <= max(s[1], e[1]) + folga)


RIGIDAS_PILAR: list = []  # [(ponta, nó, pilar)] RIGID ponta→nó do pilar gravadas pelo 0x14001b590 (b = h = −1)
PILARES_CORTADOS: set = set()  # 0x140012f40: pilares que contribuíram pontos (entrada do f6, 0x140012fd0)
CRIA_RIGIDAS = True  # LAJEPLAN campo 5 (0x140003e00 → DAT_140123830): 0 → o 0x14001b590 não age
F23 = True  # LAJEPLAN campo 23 (0x1400038e0): apoio elástico independente na face
MODO5 = False  # DAT_14011fd00 == 5 (ACLPOR): sobreposição de pilares força laje
TOL_RIGIDA = 0.2  # DAT_140161980 (CRITGRE, m) × 100 (DAT_14010e100) — 0x140030bc0
MAX_PONTOS = 0x200  # lista global do 0x14001b590 (DAT_140123848 < 0x200)
_RIGIDAS_VISTAS: list = []  # 0x140022880 (lista DAT_140123b80)


def limpar_rigidas() -> None:
    """0x140022860: zera a lista de pontas com RIGID (início de cada laje e entre as passadas do 0x140003fb0)."""
    _RIGIDAS_VISTAS.clear()


def _rigida_nova(p) -> bool:
    """0x140022880: True (e registra p) se nenhuma RIGID saiu ainda de um ponto a ≤ 1e−4 (x e y) de p."""
    for q in _RIGIDAS_VISTAS:
        if abs(p[0] - q[0]) <= 0.0001 and abs(p[1] - q[1]) <= 0.0001:
            return False
    _RIGIDAS_VISTAS.append(p)
    return True


def _sobreposicao_modo5(ids, i) -> bool:
    """0x14001b590 l.1325–1435 (DAT_14011fd00 = 5): ids = ids dos pontos ordenados (None = 0), i = índice base 1
    do pedaço (ponto inicial). Sequência máxima de ids ≠ 0 que contém i (lo..hi); se hi − lo > 2 e algum id se
    repete depois de outro id diferente dentro dela → True (pedaço de laje qualquer que seja a paridade)."""
    n = len(ids)
    lo = j = i
    while j >= 1 and ids[j - 1] is not None:
        lo = j
        j -= 1
    hi = j = i
    while j <= n and ids[j - 1] is not None:
        hi = j
        j += 1
    if not hi - lo > 2:
        return False
    for q in range(lo, hi):
        idq = ids[q - 1]
        outro = False
        for r in range(q + 1, hi + 1):
            if ids[r - 1] != idq:
                outro = True
            elif outro:
                return True
    return False


def _poda_duplo_vertice(L, ids, n0, P, u) -> None:
    """0x14001b590 l.989–1170 (LAB_14001c773): só nos pontos do pilar (índices ≥ n0): para i < j com
    |p_i − p_j| ≤ 0,5 (x e y), para cada vértice V = P[l−1] (l = 1..n−1) com |p_i − V| ≤ 0,5: c1 = (V − ant) × u,
    c2 = (seg − V) × u (0x140042b70; ant/seg cíclicos sobre os vértices 1..n−1); c1·c2 ≥ 0 (a linha atravessa
    o vértice) → remove p_i e recomeça; < 0 → passa ao vértice seguinte."""
    nP = len(P)
    while True:
        tirou = False
        for i in range(n0, len(L) - 1):
            for j in range(i + 1, len(L)):
                if 0.5 < abs(L[i][0] - L[j][0]) or 0.5 < abs(L[i][1] - L[j][1]):
                    continue
                for l in range(1, nP):
                    V = P[l - 1]
                    if 0.5 < abs(L[i][0] - V[0]) or 0.5 < abs(L[i][1] - V[1]):
                        continue
                    lp = l - 1 if l - 1 != 0 else nP - 1
                    ln = l + 1 if l + 1 < nP else 1
                    ant, seg = P[lp - 1], P[ln - 1]
                    c1 = (V[0] - ant[0]) * u[1] - (V[1] - ant[1]) * u[0]
                    c2 = (seg[0] - V[0]) * u[1] - (seg[1] - V[1]) * u[0]
                    if c1 * c2 < 0.0:
                        continue
                    del L[i]
                    del ids[i]
                    tirou = True
                    break
                if tirou:
                    break
            if tirou:
                break
        if not tirou:
            return


def pedacos_b590(a, b, pilares, nos_pilar=None, ma: int = 0, mb: int = 0, f5=None, f23=None, modo5=None,
                 tol_rigida=None) -> list:
    """Porte literal do 0x14001b590 (lido linha a linha). a–b = pedaço que chega do 0x140006210 com as marcas
    ma/mb (*param_13/14). pilares = contornos (GFDPIL+0x426e, só os que passam em `pilar_corta`, na ordem do
    GFD); nos_pilar = {pilar: [nós do GRERES]}. Devolve [dict(p, q, tipo, k, m1, m2, pp1, pp2)]:
    tipo 'laje' (barra de laje: m1/m2 = marcas, pp1/pp2 = flags 86c/870 'ponta em pilar' do gravador),
    'atravessa' (barra de laje pelo pilar, marcas 0), 'face' (barra rígida na aresta do pilar), 'pilar'
    (sem barra). Efeitos: APOIOS_F23 (0x1400152c0), RIGIDAS_PILAR (RIGID ponta→nó), PILARES_CORTADOS.
    Passos (fgrepla.md §1): caixa ±0,01; pontas por 0x140042fa0 + 0x14001eb50; cruzamentos (0x14003d5d0) a ≥ 0,5
    das pontas, deduplicação contra a lista global; vértice adjacente com paridade ímpar; descarte (nk < ia+ib
    e ia+ib ≠ 2); linha toda dentro → retorna; fantasma 1 cm fora da ponta a ≤ 0,5 de aresta; duplicação do
    último ponto; poda de duplo em vértice; ordenação; alternância pelo índice global."""
    f5 = CRIA_RIGIDAS if f5 is None else f5
    f23 = F23 if f23 is None else f23
    modo5 = MODO5 if modo5 is None else modo5
    tol_rigida = TOL_RIGIDA if tol_rigida is None else tol_rigida

    def rec(s, e, tipo, k, m1=0, m2=0, pp1=0, pp2=0):
        return {"p": s, "q": e, "tipo": tipo, "k": k, "m1": m1, "m2": m2, "pp1": pp1, "pp2": pp2}

    if not f5 or (abs(a[0] - b[0]) < 0.5 and abs(a[1] - b[1]) < 0.5):
        return [rec(a, b, "laje", None, ma, mb)]
    L = [a, b]
    ids = [None, None]
    ini = fim = False
    u = (b[0] - a[0], b[1] - a[1])
    Lab = _dist(a, b)
    lab = _reta_pontos(a, b)
    for k, P in enumerate(pilares):
        if len(L) >= MAX_PONTOS:
            continue
        n0 = len(L)
        cx = _caixa(P, 0.01)
        x0, y0, x1, y1 = cx
        if (a[0] < x0 and b[0] < x0) or (a[1] < y0 and b[1] < y0) or (x1 < a[0] and x1 < b[0]) or \
                (y1 < a[1] and y1 < b[1]):
            continue
        ia = ponta_dentro(P, a, b, cx)
        ib = ponta_dentro(P, b, a, cx)
        for l in range(1, len(P)):  # l.272–437
            s, e = P[l - 1], P[l]
            X = _inter(lab, _reta_pontos(s, e))
            if X is None or not _no_segmento(X, a, b) or not _no_segmento(X, s, e):
                continue
            if not (0.5 <= abs(a[0] - X[0]) or 0.5 <= abs(a[1] - X[1])):
                continue
            if not (0.5 <= abs(b[0] - X[0]) or 0.5 <= abs(b[1] - X[1])):
                continue
            if sum(1 for q in L if abs(q[0] - X[0]) < 0.5 and abs(q[1] - X[1]) < 0.5) > 1 or len(L) >= MAX_PONTOS:
                continue
            L.append(X)
            ids.append(k)
        nk = len(L) - n0
        if not (ia and ib) and (int(ia) + int(ib) + nk) % 2 == 1 and nk > 0:  # l.447–781
            marca = [0] * len(L)
            cont = 0
            for i in range(n0, len(L)):
                marca[i], c = _marca_vertice(P, L[i])
                cont += c
            if cont >= 2:
                par = list(zip(L, ids))
                _remover_vertices_adjacentes(par, marca, len(P))
                L[:] = [q for q, _ in par]
                ids[:] = [t for _, t in par]
        if len(L) < n0 + int(ia) + int(ib) and int(ia) + int(ib) != 2:  # l.788–792
            del L[n0:]
            del ids[n0:]
            ia = ib = False
        elif ia and ib and len(L) == n0:  # l.941–944: *param_18 = 0 e retorna
            return [rec(a, b, "pilar", k)]
        if not ia and TOL <= Lab and _perto_aresta(P, a):  # LAB_14001c194: fantasma 1 cm antes de a
            ia = True
            if len(L) < MAX_PONTOS:
                L.append((a[0] + (a[0] - b[0]) / Lab * 1.0, a[1] + (a[1] - b[1]) / Lab * 1.0))
                ids.append(k)
        if not ib and TOL <= Lab and _perto_aresta(P, b):  # LAB_14001c404
            ib = True
            if len(L) < MAX_PONTOS:
                L.append((b[0] + (b[0] - a[0]) / Lab * 1.0, b[1] + (b[1] - a[1]) / Lab * 1.0))
                ids.append(k)
        m = len(L) - n0  # LAB_14001c66b: duplicação do último ponto
        if ((not ia and ib and m % 2 == 0 and m > 1) or (not ia and not ib and m % 2 == 1)
                or (ia and not ib and m % 2 == 0 and m > 1)) and len(L) < MAX_PONTOS:
            L.append(L[-1])
            ids.append(ids[-1])
        ini, fim = ini or ia, fim or ib
        if 0.5 <= abs(a[0] - b[0]) or 0.5 <= abs(a[1] - b[1]):
            _poda_duplo_vertice(L, ids, n0, P, u)
        if len(L) != n0:  # LAB_14001ca47
            ids[n0:] = [k] * (len(L) - n0)
            PILARES_CORTADOS.add(k)
    if not (len(L) > 2 or ini or fim):
        return [rec(a, b, "laje", None, ma, mb)]
    _ordenar_projecao(L, a, b, ids)
    n = len(L)
    out = []
    for i in range(1, n):  # l.1303–1883 (i = DAT_14012384c, base 1)
        s, e = L[i - 1], L[i]
        ks, ke = ids[i - 1], ids[i]
        if abs(s[0] - e[0]) < 0.5 and abs(s[1] - e[1]) < 0.5:
            continue
        laje = (i + int(ini)) % 2 == 1
        if modo5 and ks is not None and _sobreposicao_modo5(ids, i):
            laje = True
        if laje:  # LAB_14001ce68
            pp1 = int(i != int(ini) + 1)
            pp2 = int(i != n - int(fim) - 1)
            out.append(rec(s, e, "laje", None, 2 if pp1 else ma, 2 if pp2 else mb, pp1, pp2))
            continue
        idp = ks if ks is not None else ke  # LAB_14001cfe9
        if ke is not None and idp != ke:
            continue
        ea = ini if i == 1 else False
        eb = fim if i == n - 1 else False
        if ea and eb:
            out.append(rec(s, e, "pilar", idp))
            continue
        nos = (nos_pilar or {}).get(idp) or []
        if not nos:
            out.append(rec(s, e, "pilar", idp))
            continue
        meio = ((s[0] + e[0]) * 0.5, (s[1] + e[1]) * 0.5)
        N, dmin = None, 1e20
        for q in nos:
            d = _dist(meio, q)
            if d < dmin:
                N, dmin = q, d
        if f23:
            # l.1834–1873: o 0x1400152c0 é chamado e o pedaço termina (sem rígida) mesmo que ele não crie o apoio
            # (ponta fora da seção pela caixa exata, ou sem saída do contorno à frente — `saida_152c0`)
            ap = None
            if not ea:
                if eb and tol_f23_ok(s, N):
                    ap = (s, s, e)
            elif not eb and tol_f23_ok(e, N):
                ap = (e, e, s)
            if ap is not None:
                X = saida_152c0(pilares[idp], *ap)
                if X is not None:
                    APOIOS_F23.append(ap[0])
                    APOIOS_F23_SAIDA.append((ap[0], X, idp))
                out.append(rec(s, e, "pilar", idp))
                continue
        # LAB_14001df0a: rígidas
        if not ea and tol_rigida < _dist(s, N) and _rigida_nova(s):
            RIGIDAS_PILAR.append((s, N, idp))
        if not eb and tol_rigida < _dist(e, N) and _rigida_nova(e):
            RIGIDAS_PILAR.append((e, N, idp))
        tipo = "pilar"
        if not ea and not eb and 0.5 < _dist_reta(N, s, e):
            C = pilares[idp]
            sobre = any((_igual(s, C[j], 0.01) and _igual(e, C[j + 1], 0.01))
                        or (_igual(e, C[j], 0.01) and _igual(s, C[j + 1], 0.01)) for j in range(len(C) - 1))
            tipo = "face" if sobre else "atravessa"
        out.append(rec(s, e, tipo, idp))
    return out


APOIOS_F23_SAIDA: list = []  # [(ponta, saída do contorno X, pilar)] paralela a APOIOS_F23 (0x1400152c0)


def saida_152c0(P, p, s, e):
    """Porte literal dos retornos antecipados do 0x1400152c0 (apoio independente na ponta p, direção s→e):
    1) 0x140042fa0 com a caixa EXATA do contorno (0x140042d10/0x140042c60, sem folga): p fora → sem apoio;
    2) para cada aresta (P[l−1], P[l]): X = interseção da reta s–e com a reta da aresta (0x14003d760; paralela →
       ignora), X a ≥ 0,5 de p (|Δx| ou |Δy|), X na aresta (0x14003d5d0) e à frente — (X − e)·(e − s) ≥ 0 ou X a
       ≤ 0,5 (x e y) de e; fica a mais próxima de p (0x140042060). Nenhuma → sem apoio.
    Devolve X (saída do contorno) ou None."""
    if not _fa0(P, p, _caixa(P)):
        return None
    lse = _reta_pontos(s, e)
    melhor, dmin = None, 1e20
    for l in range(1, len(P)):
        v0, v1 = P[l - 1], P[l]
        X = _inter(lse, _reta_pontos(v0, v1))
        if X is None:
            continue
        if not (0.5 <= abs(p[0] - X[0]) or 0.5 <= abs(p[1] - X[1])):
            continue
        if not _no_segmento(X, v0, v1):
            continue
        frente = (X[0] - e[0]) * (e[0] - s[0]) + (X[1] - e[1]) * (e[1] - s[1])
        if not (0.0 <= frente or (abs(X[0] - e[0]) <= 0.5 and abs(X[1] - e[1]) <= 0.5)):
            continue
        d = _dist(p, X)
        if d < dmin:
            melhor, dmin = X, d
    return melhor


def tol_f23_ok(p, N) -> bool:
    """0x14001b590 l.1834–1858: apoio independente (0x1400152c0) só se |p − N|₁ > 0,01."""
    return abs(p[0] - N[0]) + abs(p[1] - N[1]) > 0.01


def cortar_pilares_tqs(a, b, pilares, nos_pilar=None, f5: bool = True) -> list:
    """Porte literal do 0x14001b590 — ver `pedacos_b590`. Devolve [(p, q, tipo, pilar)] (formato antigo)."""
    return [(r["p"], r["q"], r["tipo"], r["k"]) for r in pedacos_b590(a, b, pilares, nos_pilar, f5=f5)]


def cortar_pilares(a, b, pilares, nos_pilar=None) -> list:
    if LACO_LITERAL:
        return cortar_pilares_tqs(a, b, pilares, nos_pilar)
    """0x14001b590: pontos de todos os pilares que cortam (`pilar_corta`) ordenados ao longo de a–b;
    devolve [(p, q, tipo, pilar)] com tipo 'laje' (fora de pilar), 'atravessa' (dentro do pilar, as duas pontas
    em cruzamentos e o nó do pilar mais próximo do meio — GRERES.TMP — a > 0,5 cm da linha: barra de laje
    atravessando) ou 'pilar' (dentro; o TQS liga as faces ao nó com rígidas). nos_pilar: {índice: [nós]}."""
    u = (b[0] - a[0], b[1] - a[1])
    pos = lambda q: (q[0] - a[0]) * u[0] + (q[1] - a[1]) * u[1]  # noqa: E731
    pts = [(a, True, None), (b, True, None)]
    # paridade por pilar (0x14001f0e0): ponta dentro/sobre o contorno (folga 0,01) = estado inicial; cada
    # cruzamento alterna. Paridade inconsistente (pontas dentro + cruzamentos ímpar) → ponto médio p/ esse pilar
    inicio, paridade_ok, ncruz = {}, {}, {}
    if PARIDADE_ESTRITA:
        # 0x14001b590 — paridade por pilar com marcas de ponta estritas (dentro e a > 0,01 da face):
        # estado inicial = ponta inicial dentro; troca a cada cruzamento do pilar; tabela de duplicação do
        # último ponto (LAB_14001c6cd); pedaço de pilar = algum pilar com estado “dentro”.
        u0 = (b[0] - a[0], b[1] - a[1])
        lst, ini = [], {}
        for k, P in enumerate(pilares):
            xs = cruzamentos(a, b, P)
            s_k, e_k = _estrito_dentro(P, a), _estrito_dentro(P, b)
            if not xs and s_k and e_k:
                return [(a, b, "pilar", k)]
            xs = _sem_duplo_vertice(xs, P, u0)
            xs.sort(key=pos)
            n = len(xs)
            dup = ((not s_k and e_k and n % 2 == 0 and n > 1) or (not s_k and not e_k and n % 2 == 1)
                   or (s_k and not e_k and n % 2 == 0 and n > 1))
            if dup:
                xs = xs + [xs[-1]]
            ini[k] = s_k
            lst += [(x, False, k) for x in xs]
        lst.sort(key=lambda t: pos(t[0]))
        seq = [(a, True, None)] + lst + [(b, True, None)]
        est = dict(ini)
        out = []
        for (p, op, kp), (q, oq, _) in zip(seq, seq[1:]):
            if kp is not None:
                est[kp] = not est[kp]
            if _dist(p, q) < TOL:
                continue
            dono = next((k for k in est if est[k]), None)
            if dono is None:
                out.append((p, q, "laje", None))
                continue
            tipo = "pilar"
            m = ((p[0] + q[0]) / 2, (p[1] + q[1]) / 2)
            nos = (nos_pilar or {}).get(dono) or []
            if nos and not op and not oq:
                N = min(nos, key=lambda n_: _dist(n_, m))
                if _dist_reta(N, p, q) > 0.5:
                    C = pilares[dono]
                    sobre = any((_igual(p, C[i], 0.01) and _igual(q, C[i + 1], 0.01))
                                or (_igual(q, C[i], 0.01) and _igual(p, C[i + 1], 0.01)) for i in range(len(C) - 1))
                    tipo = "face" if sobre else "atravessa"
            out.append((p, q, tipo, dono))
        return out
    if PARIDADE:
        # laço de classificação do 0x14001b590: pedaço de pilar = as duas pontas do pedaço com o mesmo id de
        # pilar (pontas do trecho com id 0, ou o id do pilar quando a ponta está dentro dele)
        ida = idb = None
        lst = []
        for k, P in enumerate(pilares):
            xs = cruzamentos(a, b, P)
            d0, d1 = ponta_dentro(P, a, b), ponta_dentro(P, b, a)
            if d0 and d1 and not xs:
                return [(a, b, "pilar", k)]
            if len(xs) < int(d0) + int(d1) and not (d0 and d1):
                xs, d0, d1 = [], False, False
            if d0 and ida is None:
                ida = k
            if d1 and idb is None:
                idb = k
            lst += [(x, False, k) for x in xs]
        lst.sort(key=lambda t: pos(t[0]))
        seq = [(a, True, ida)] + lst + [(b, True, idb)]
        out = []
        for (p, op, kp), (q, oq, kq) in zip(seq, seq[1:]):
            if _dist(p, q) < TOL:
                continue
            if kp is not None and kp == kq:
                tipo = "pilar"
                m = ((p[0] + q[0]) / 2, (p[1] + q[1]) / 2)
                nos = (nos_pilar or {}).get(kp) or []
                if nos and not op and not oq:
                    N = min(nos, key=lambda n: _dist(n, m))
                    if _dist_reta(N, p, q) > 0.5:
                        C = pilares[kp]
                        sobre = any((_igual(p, C[i], 0.01) and _igual(q, C[i + 1], 0.01))
                                    or (_igual(q, C[i], 0.01) and _igual(p, C[i + 1], 0.01))
                                    for i in range(len(C) - 1))
                        tipo = "face" if sobre else "atravessa"
                out.append((p, q, tipo, kp))
            else:
                out.append((p, q, "laje", None))
        return out
    else:
        pilares_iter = list(enumerate(pilares))
    for k, P in pilares_iter:
        xs = cruzamentos(a, b, P)
        # 0x14001b590 (848 == 854, marcas das duas pontas): sem cruzamentos e as duas pontas estritamente dentro
        # do mesmo pilar (além da folga de 0,01 do contorno) → trecho todo no pilar, sem barra. Ponta sobre a
        # face não conta (Topo Res y = −560: laje mantida; Casa de máq. y = −595, pontas 1–2 mm dentro: tirada)
        if not xs and _estrito_dentro(P, a) and _estrito_dentro(P, b):
            return [(a, b, "pilar", k)]
        ncruz[k] = len(xs)
        pts += [(x, False, k) for x in xs]
        # sem cruzamentos: o estado das pontas decide o trecho todo (0x14001eb50; linha entre faces internas de
        # pilar em U = pilar). Com cruzamentos, o pós-processamento de paridade do 0x14001f0e0 (pontos duplos em
        # vértice) ainda não está portado → ponto médio.
        # (10/11) paridade literal ainda não fecha: com `ponta_dentro` (porte de 0x14001eb50) Garden 1691 contra
        # 1714 do ponto médio — falta o laço de classificação do 0x14001b590 e a correção de vértice do
        # 0x14001f0e0. Mantido o ponto médio (paridade_ok = False).
        inicio[k] = False
        paridade_ok[k] = False
    pts.sort(key=lambda t: pos(t[0]))
    estado = dict(inicio)
    out = []
    for (p, op, kp), (q, oq, kq) in zip(pts, pts[1:]):
        if kp is not None:
            estado[kp] = not estado[kp]
        if _dist(p, q) < TOL:
            continue
        m = ((p[0] + q[0]) / 2, (p[1] + q[1]) / 2)
        # 0x140042fa0/0x14001eb50 com a folga DAT_140123920 = 0,01 cm (sobre a face conta como dentro)
        dono = next((k for k, P in enumerate(pilares)
                     if (estado[k] if paridade_ok[k] else _dentro(P, m, 0.01))), None)
        # paridade do 0x14001b590 nas pontas: ponta do trecho estritamente dentro de um pilar (o cruzamento com a
        # face, a < 0,5 cm dela, foi ignorado) → o pedaço que encosta nela é desse pilar (Topo Res y = −595)
        # pedaço inicial: ponta inicial estritamente dentro do pilar k e o pedaço termina num cruzamento do
        # próprio k → dentro de k pela paridade (U da Casa de máq.: ponta 0,2 mm dentro do braço, cruzamento da
        # face ignorado; o ponto médio cai no vão do U)
        if dono is None and op and not oq and kq is not None and _estrito_dentro(pilares[kq], p):
            dono = kq
        # pedaço final com as duas pontas estritamente dentro de k e n ímpar: sem duplicação, o pedaço depois
        # do último cruzamento fica fora (laje de 1,6 cm do U)
        if dono is not None and oq and not op and kp == dono and ncruz.get(dono, 0) % 2 == 1 \
                and _estrito_dentro(pilares[dono], a) and _estrito_dentro(pilares[dono], b):
            dono = None
            out.append((p, q, "laje", None))
            continue
        if dono is None and MESMO_PILAR_PONTA and (op != oq):
            # laço do 0x14001b590 (PARIDADE): pedaço cujas duas pontas têm o id do mesmo pilar — cruzamento do pilar
            # k e ponta da linha sobre/dentro de k (0,01) → pedaço do pilar (DUBAI Reservatório: pilar-caixa P19,
            # linhas que atravessam a parede inferior param na face interna; as que passam pela abertura seguem)
            kx = kq if op else kp
            ponta = p if op else q
            if kx is not None and _dentro(pilares[kx], ponta, 0.01):
                dono = kx
        if dono is None and (op or oq):
            ponta = p if op else q
            for k, P in enumerate(pilares):
                nk = ncruz.get(k, 0)
                if nk == 0 or not _estrito_dentro(P, ponta):
                    continue
                outra = b if op else a
                # tabela de paridade do 0x14001b590 (LAB_14001c6cd): com a outra ponta fora e esta dentro, n par
                # e > 1 → duplica o último ponto e o pedaço desta ponta fica no pilar (Topo Res y = −595, n = 4);
                # com as duas pontas dentro não duplica (V5 Master y = −577,5: laje mantida)
                if not _estrito_dentro(P, outra) and nk % 2 == 0 and nk > 1:
                    dono = k
                    break
        if dono is None:
            out.append((p, q, "laje", None))
            continue
        tipo = "pilar"
        nos = (nos_pilar or {}).get(dono) or []
        if nos and not op and not oq:
            N = min(nos, key=lambda n: _dist(n, m))
            if _dist_reta(N, p, q) > 0.5:
                # pedaço sobre uma aresta do contorno do pilar (pontas em vértices consecutivos a 0,01): barra
                # com seção −1 (rígida na face), não laje
                C = pilares[dono]
                sobre = any((_igual(p, C[i], 0.01) and _igual(q, C[i + 1], 0.01))
                            or (_igual(q, C[i], 0.01) and _igual(p, C[i + 1], 0.01)) for i in range(len(C) - 1))
                tipo = "face" if sobre else "atravessa"
        out.append((p, q, tipo, dono))
    return out


def varredura(polig, ang_graus: float, esp: float, origem) -> list:
    """0x14003e8e0. polig: polígono fechado (último = primeiro), cm. Devolve [(p, q)] — os pares entrada/saída
    de cada linha, na ordem do TQS (linhas na direção perpendicular, pontos ordenados por x, ou por y quando a
    linha é quase vertical)."""
    P = [tuple(map(float, q)) for q in polig]
    n = len(P)
    if n < 3 or esp <= 0:
        return []
    a = math.radians(ang_graus)
    if a < 0:
        a += 2 * math.pi
    if a > 2 * math.pi:
        a -= 2 * math.pi
    if a > math.pi:
        a -= math.pi
    xs = [q[0] for q in P]; ys = [q[1] for q in P]
    x1, y1, x2, y2 = min(xs), min(ys), max(xs), max(ys)
    if x1 == x2 or y1 == y2:
        return []
    if 0.0 < a < math.pi / 2:
        x1, x2 = x2, x1  # FUN_140054be0: troca xmin/xmax
    A, B, C = _reta_angulo((x1, y1), a)
    perp1 = (-B, A, -(-B * x1) - A * y1)
    l2 = _reta_angulo((x2, y2), a)
    fim = _inter(perp1, l2)
    if fim is None:
        return []
    L = _dist((x1, y1), fim)
    if L == 0:
        return []
    d = ((fim[0] - x1) / L, (fim[1] - y1) / L)
    perp_o = (-B, A, -(-B * origem[0]) - A * origem[1])
    pe = _inter((A, B, C), perp_o)
    if pe is None:
        return []
    c8 = _dist(pe, origem)
    e0 = c8 - int(c8 / esp + TOL) * esp
    if (origem[0] - pe[0]) * d[0] + (origem[1] - pe[1]) * d[1] < 0.0:
        e0 = esp - e0
    p0 = (d[0] * e0 + x1, d[1] * e0 + y1)
    nlin = int(_dist(p0, fim) / esp + 1.0)
    chave_x = abs(B) >= 0.01  # 0x14003e8e0: |B| ≥ 0,01 → ordena por x
    dirv = (-B, A)
    # área com sinal (0x14003e8e0, laço do caso colinear)
    area = 0.5 * sum((P[i + 1][1] + P[i][1]) * (P[i + 1][0] - P[i][0]) for i in range(n - 1))
    out = []
    for k in range(nlin):
        q0 = (p0[0] + k * esp * d[0], p0[1] + k * esp * d[1])
        lin = _reta_angulo(q0, a)
        pts = []
        for i in range(n - 1):
            X = _inter(lin, _reta_pontos(P[i], P[i + 1]))
            if X is not None and _no_segmento(X, P[i], P[i + 1]) and len(pts) < 512:
                pts.append(X)
        if not pts:
            continue
        pts.sort(key=(lambda q: q[0]) if chave_x else (lambda q: q[1]))
        vert = lambda q: next((j for j in range(n) if abs(P[j][0] - q[0]) < TOL and abs(P[j][1] - q[1]) < TOL), None)  # noqa: E731
        # 1) pontos repetidos num vértice: fica um
        i = 0
        while i < len(pts) - 1:
            if _igual(pts[i], pts[i + 1], TOL + 1e-15) and vert(pts[i]) is not None:
                del pts[i]
            i += 1
        # 2) vértice: toque (lados opostos ao percorrer) sai; travessia fica; aresta colinear pela orientação
        i = 0
        while i < len(pts):
            j = vert(pts[i])
            if j is None:
                i += 1
                continue
            jm = j - 1 if j - 1 >= 0 else n - 2
            jp = j + 1 if j + 1 <= n - 1 else 1
            v = P[j]
            pts[i] = v
            d1 = _cruz(P[jm], v, 0.0, 0.0, dirv[0], dirv[1])
            d2 = _cruz(v, P[jp], 0.0, 0.0, dirv[0], dirv[1])
            if abs(d1) < TOL or abs(d2) < TOL:
                cr = _cruz(P[jm], v, v[0], v[1], P[jp][0], P[jp][1])
                tira = not (cr * area >= 0.0)
            else:
                tira = d1 * d2 < 0.0
            if tira:
                del pts[i]
            else:
                i += 1
        # 3) par consecutivo que é uma aresta do polígono: saem os dois
        mudou = True
        while mudou and len(pts) > 1:
            mudou = False
            for i in range(len(pts) - 1):
                for j in range(n - 1):
                    a0, a1 = P[j], P[j + 1]
                    if (_igual(pts[i], a0) and _igual(pts[i + 1], a1)) or (_igual(pts[i], a1) and _igual(pts[i + 1], a0)):
                        del pts[i:i + 2]
                        mudou = True
                        break
                if mudou:
                    break
        for i in range(0, len(pts) - 1, 2):
            out.append((pts[i], pts[i + 1]))
    return out


# --------------------------------------------------------------------------------------------------------------
# Malha da laje: espaçamentos, ângulo, origem (0x140019940, campo 27) e nervurada (0x140003fb0 l.153–192)
# --------------------------------------------------------------------------------------------------------------
def _norm180(a: float) -> float:
    """0x140012e20: leva o ângulo (graus) a (0, 180]."""
    while a < 0.0:
        a += 360.0
    while a > 360.0:
        a -= 360.0
    if a > 180.0:
        a -= 180.0
    return a


def malha_laje(f20: float, f21: float, f22: float, f30: float, f31: float, f27: int = 0, ang_laje: float = 0.0,
               inclinada: bool = False, escada: bool = False, f34: float = 0.0, f35: float = 0.0,
               f36: float = 0.0, f37: float = 0.0) -> dict:
    """0x140019940 + 0x140003fb0 l.125–130 (LAJEPLAN; cm e graus). Devolve {'ang', 'esp_ang', 'esp_perp',
    'origem'}: esp_ang = espaçamento das linhas no ângulo (DAT_140113f50; padrão f31), esp_perp = das linhas a
    ângulo+90 (DAT_140113f48; padrão f30). Laje inclinada (GFDLAJS+0x1648e) ou escada (+0x184c6) com f34 ≠ 0:
    esp_perp = f34, esp_ang = f35 (0 → f34), origem = (f36, f37). Sempre: esp_ang = 0 → esp_ang = esp_perp.
    Ângulo = f20; com f27 ≠ 0 (discretização independente, 0x140019880) = ângulo da laje (GFDLAJS+0x1248); a
    origem continua f21/f22. Em processar_laje: ang = 'ang', sy = 'esp_ang', sx = 'esp_perp'."""
    vx, hy, o = f30, f31, (f21, f22)
    if (inclinada or escada) and f34 != 0.0:
        vx, hy, o = f34, (f35 if f35 != 0.0 else f34), (f36, f37)
    if hy == 0.0:
        hy = vx
    return {"ang": ang_laje if f27 else f20, "esp_ang": hy, "esp_perp": vx, "origem": o}


def secao_nervurada(ang_familia: float, geo: dict, f7: int = 0) -> dict:
    """0x140003fb0 l.160–191 (laje nervurada, GFDLAJS+0x1250 ≠ 0), para a família de ângulo ang_familia
    (DAT_140113f70 ou +90). geo (nomes = deslocamentos do GFDLAJS): 'ang' (+0x1248, ângulo da nervura), 'b1'
    (+0x7254), 'b1s' (+0x13300), 'd1' (+0x725c), 'bf1' (+0x72b4), 'b2' (+0x7264), 'b2s' (+0x13308), 'd2'
    (+0x726c), 'bf2' (+0x72cc), 'h' (+0x729c). |ang_familia − ang| (0x140012e20) < 45 ou > 135 → direção 1,
    senão 2: b = b1 (média com b1s se ≠ 0), esp = d1 + b; h = geo['h']; divisor da barra = b/bf se f7 (LAJEPLAN
    'seção T para nervuras') e bf ≠ 0, senão 0. Devolve o dict de `processar_laje(secao_familia=…)`:
    {'esp' (espaçamento da varredura, antes de f29), 'b' (largura gravada), 'h', 'div'}."""
    dif = abs(_norm180(ang_familia) - _norm180(geo.get("ang", 0.0)))
    k = "1" if (dif < 45.0 or dif > 135.0) else "2"
    b = geo.get("b" + k, 0.0) or 0.0
    bs = geo.get("b" + k + "s", 0.0) or 0.0
    if bs != 0.0:
        b = (b + bs) * 0.5
    bf = geo.get("bf" + k, 0.0) or 0.0
    esp = (geo.get("d" + k, 0.0) or 0.0) + b
    div = b / bf if (f7 and bf != 0.0) else 0.0
    return {"esp": esp, "b": b, "h": geo.get("h"), "div": div}


def inercia_t_nervura(b_inf: float, b_sup: float, d: float, hn: float, capa: float, cai: float = 0.0,
                      iner: float = 0.0) -> dict:
    """FXFORMAS 0x14008ad60 + 0x1400c1330 + 0x14008a1b0 (cm): propriedades da nervura de UMA direção gravadas no
    GFD (triplo por direção logo depois de h; conferido byte a byte no FOR0004.GFD do AURORA nervurada
    (12,5/15,5/66/20/8 → 48965,3623 / 19,4384 / 26,7668) e do Mod-Padrão Cobertura (5/9/58/21/4 → 18021,069 /
    14,9285 / 13,8402)).
    - largura média b = (b_inf + b_sup)/2 se b_sup ≠ 0, senão b_inf; mesa bf = b + d (d = DNX = distância média
      entre FACES das nervuras — texto de ajuda do FXFORMAS);
    - I = iner (INER do LDF, inércia dada pelo usuário) se ≠ 0; senão a inércia do polígono do 0x1400c1330: mesa
      bf × capa sobre alma trapezoidal (b_sup no topo, b_inf na base) de altura hn, em torno do centroide;
    - h_eq = (12·I/bf)^(1/3) ("HN-X": maciça de mesma inércia), larg_t = 12·I/h³ com h = hn + capa ("LNX-T":
      largura da seção retangular h de mesma inércia) — é o +0x72b4/+0x72cc que o FGREPLA usa no divisor T.
    cai ≠ 0 (CAI, capa inferior; ramo com mesa inferior do 0x1400c1330) não está portado → ValueError."""
    if cai:
        raise ValueError("nervura com CAI (capa inferior) não portada (0x1400c1330, ramo param_6 ≠ 0)")
    bs = b_sup if b_sup else b_inf
    b = (b_inf + b_sup) * 0.5 if b_sup else b_inf
    bf = b + d
    if bf == 0.0:
        return {"I": 0.0, "h_eq": 0.0, "larg_t": 0.0, "b": b, "bf": 0.0, "h": hn + capa}
    if iner:
        I = iner
    else:
        # polígono do 0x1400c1330 (y para baixo a partir do topo da mesa)
        e_s, e_i = (bf - bs) * 0.5, (bf - b_inf) * 0.5
        P = [(0.0, 0.0), (bf, 0.0), (bf, -capa), (bf - e_s, -capa), (bf - e_i, -capa - hn), (e_i, -capa - hn),
             (e_s, -capa), (0.0, -capa), (0.0, 0.0)]
        A = Sy = Ixx = 0.0
        for (x1, y1), (x2, y2) in zip(P, P[1:]):
            c = x1 * y2 - x2 * y1
            A += c
            Sy += (y1 + y2) * c
            Ixx += (y1 * y1 + y1 * y2 + y2 * y2) * c
        A *= 0.5
        yc = Sy / (6.0 * A)
        I = abs(Ixx / 12.0 - A * yc * yc)
    h = hn + capa
    return {"I": I, "h_eq": (12.0 * I / bf) ** (1.0 / 3.0), "larg_t": 12.0 * I / h ** 3 if h else 0.0,
            "b": b, "bf": bf, "h": h}


def eh_nervurada(geolaj: dict) -> bool:
    """GFDLAJS+0x1250 (ramo nervurado do 0x140003fb0): laje do tipo nervurada (geolaj.itipo == 2). Os demais tipos
    ≠ 0 (3 = vigota, 4 = treliçada, 6 = mista) vão a outro ramo (pré-moldada, 0x14000dbb0) ou disparam o erro
    "laje treliçada" do 0x140003fb0 l.93; nenhum aparece nos edifícios locais."""
    return int((geolaj or {}).get("itipo") or 0) == 2


def geo_nervurada_do_dat(geolaj: dict, ang_laje: float = 0.0) -> dict:
    """CGeoLaj do EDIFICIO.DAT (leitor.ler_geolaj) → campos do GFDLAJS usados no 0x140003fb0 (cm, graus).
    Cadeia: DAT → FXEXTME GravarDimLajes 0x140022190 (LDF " NERV CAPA … HN … LNX DNX LSX … LNY DNY LSY … INER")
    → FXFORMAS 0x1400857e0/0x14008a1b0 → GFD → GFDLAJ. No GFD o registro é LNX, DNX, LNY, DNY, 0, CAPA, 0, HN,
    HN+CAPA, (I, HN-X, LNX-T), (I, HN-Y, LNY-T), …, LSX, LSY — conferido no FOR0004.GFD do AURORA nervurada.
    - direção 1 (+0x7254 b, +0x13300 b sup., +0x725c d, +0x72b4 larg. T) = LNX/LSX/DNX/LNX-T = nervuras
      HORIZONTAIS (texto de ajuda do FXFORMAS), que no DAT são nerv[1] (GravarDimLajes imprime LNX/DNX/LSX de
      geolaj+0x98/+0x90/+0xa0 e LNY/DNY/LSY de +0x78/+0x70/+0x80; +0x70 = nerv[0].dnerv, layout conferido em
      porte_fxextme.md). Direção 2 = nerv[0]. Nos edifícios locais as duas direções são iguais (não há como
      conferir a ordem com um GRE); trocar só se aparecer nervurada assimétrica que desminta.
    - h (+0x729c) = capa + hner (o h do DAT é 0 nas nervuradas);
    - larg. T (+0x72b4/+0x72cc) = inercia_t_nervura(...)['larg_t'], com I = ailajex/ailajey (INER do LDF;
      atribuição X/Y por nome, especulativa) quando ≠ 0;
    - ang (+0x1248) = ângulo da laje (posangpri.ang)."""
    nv = list(geolaj.get("nerv") or [])
    while len(nv) < 2:
        nv.append({})
    capa = float(geolaj.get("capa") or 0.0)
    hn = float(geolaj.get("hner") or 0.0)
    g = {"ang": float(ang_laje or 0.0), "h": capa + hn, "capa": capa, "hn": hn}  # capa: mesa da seção T no GRE
    for k, n, iner in (("1", nv[1], geolaj.get("ailajex")), ("2", nv[0], geolaj.get("ailajey"))):
        bi = float(n.get("bnervinf") or 0.0)
        bs = float(n.get("bnervsup") or 0.0)
        d = float(n.get("dnerv") or 0.0)
        g["b" + k], g["b" + k + "s"], g["d" + k] = bi, bs, d
        g["bf" + k] = inercia_t_nervura(bi, bs, d, hn, capa, float(geolaj.get("cai") or 0.0),
                                        float(iner or 0.0))["larg_t"] if (bi or bs) else 0.0
    return g


def secoes_familia_nervurada(ang_malha: float, geo: dict, f7: int) -> dict:
    """`secao_familia` de processar_laje para laje nervurada: família 0 (linhas no ângulo da malha, DAT_140113f70)
    e família 1 (ângulo + 90), 0x140003fb0 l.160–191 e l.214–246."""
    return {0: secao_nervurada(ang_malha, geo, f7), 1: secao_nervurada(ang_malha + 90.0, geo, f7)}


# --------------------------------------------------------------------------------------------------------------
# Capitéis (GFDLCP/GFDCAC, 0x140006210 l.254–417)
# --------------------------------------------------------------------------------------------------------------
def capiteis_do_dat(capiteis_dat) -> list:
    """Objetos tipo 5 do EDIFICIO.DAT da planta (leitor.ler_capitel) → `capiteis` de processar_laje:
    [(contorno fechado em cm, h cm, divisor)]. GFDCAC: +8 nº de pontos, +0xc/+0x200c x/y = polig, +0x400c = h,
    +0x4014 = divflx (0 → h da laje / f12 se f11, decidido em processar_laje). O 0x140006210 percorre TODOS os
    capitéis da planta (GFDDG2+4) para cada pedaço de linha, sem filtro por laje (imalhas não é usado) — a lista
    é a mesma para todas as lajes. Conferido no MONUMENTAL 4P (13 capitéis, h = 120, div 0, f11 = 1, f12 = 2,
    f29 = 3: barras do TQS com b = 0,20 = 80/4, h = 1,20, I/2, na caixa exata do polígono do DAT) e no VITREO
    13oPav (h = 40, div = 1: I/1)."""
    out = []
    for c in capiteis_dat or ():
        P = [(float(x), float(y)) for x, y in (c.get("polig") or [])]
        if len(P) < 3:
            continue
        if P[0] != P[-1]:
            P.append(P[0])
        out.append((P, float(c.get("h") or 0.0), float(c.get("divflx") or 0.0)))
    return out


# --------------------------------------------------------------------------------------------------------------
# Fechamento de bordo livre (0x14000c3e0, LAJEPLAN 32 e 38)
# --------------------------------------------------------------------------------------------------------------
FECHAMENTOS = []  # 0x140123cd0: chaves (x1, y1, x2, y2, id) já gravadas; zerar uma vez por planta (0x140025a40)


def limpar_fechamentos() -> None:
    """0x140025a40 (chamado no 0x1400012b0 l.471, antes do laço das lajes): zera a lista de fechamentos gravados."""
    FECHAMENTOS.clear()


def _fechamento_novo(p, q, ident) -> bool:
    """0x140025a60/0x140025f70: (p, q, id) já gravado — mesmo id e as 4 coordenadas a < 0,0001, nos dois
    sentidos — → False; senão registra e devolve True."""
    for a, b, i in FECHAMENTOS:
        if i != ident:
            continue
        if all(abs(u - v) < 0.0001 for u, v in zip((*a, *b), (*p, *q))) or \
                all(abs(u - v) < 0.0001 for u, v in zip((*b, *a), (*p, *q))):
            return False
    FECHAMENTOS.append((p, q, ident))
    return True


def _norm360(a: float) -> float:
    """0x140042be0: leva a [0, 360] (|a − 360| < 0,001 → 0)."""
    if a < 0.0:
        while True:
            a += 360.0
            if not a < 0.0:
                break
    while a > 360.0:
        a -= 360.0
    if abs(a - 360.0) < 0.001:
        a = 0.0
    return a


def fechamentos_bordo(livres, area_cm2: float, ang_laje: float, f30: float, f31: float, f32: float, f38: int,
                      h: float, tors: float = 0.0, ident: int = 0, inclinada: bool = False,
                      ang_inclinacao: float = 0.0, escada: bool = False, outras_inclinadas=(),
                      f34: float = 0.0, f35: float = 0.0, f36: float = 0.0, f37: float = 0.0,
                      lajeplan: dict | None = None, bordos=(), bordas_livres=None, byte16330: int = 0) -> list:
    """Porte do 0x14000c3e0 (barras de fechamento de bordo livre), para UMA laje (cm, graus).
    Entradas: livres = [(s, e)] arestas 'L' do contorno (+0x43+i == 'L', +0x174b6[i] == 0 e, fora de laje
    inclinada, +0xa40[i] == 0 — o chamador filtra); area_cm2 = área da lista 0 (0x14003e100 sobre +0x72f8);
    ang_laje = GFDLAJS+0x1248 (ângulo PRÓPRIO da laje, não o da malha); f30/f31 = espaçamentos V/H; h = +0x28
    (nervurada: +0x729c); tors = f3; ident = id da laje (+0x1648a; inclinada: −1 − nº da inclinada).
    Regra (0x14000c3e0):
    1. nada se f32 = 0 (ou GFDLAJS+0x18616 = 0 — chamador) ou área < 0,25 m²;
    2. por aresta (na ordem do contorno): comprimento < 10 cm → nada;
    3. escada (+0x184c6): pula a aresta se alguma OUTRA laje inclinada do pavimento tem uma aresta com as duas
       pontas a ≤ 0,01 desta aresta (pé dentro do segmento) — `outras_inclinadas` = [contorno fechado];
    4. θ = ângulo da aresta (graus); dθ = _norm360(|θ − ang_laje|), > 180 → −180; malha por 0x140019940
       (f30/f31, ou f34…f37 em inclinada/escada; H = 0 → H = V); dθ < 45 ou > 135 → ângulo de referência =
       ang_laje e largura = H·f32 (f31), senão ang_laje + 90 e largura = V·f32 (f30);
    5. inclinada: d = _norm360(|θ − +0x184ce|) (> 180 → −180); 45 < d < 135 → pula;
    6. orienta a aresta no sentido do ângulo de referência (produto escalar com o vetor unitário×100 < 0 →
       troca as pontas);
    7. 0x140025a60: (p, q, ident) já gravado nesta planta → pula (FECHAMENTOS; limpar_fechamentos por planta);
    8. grava (0x140016980): b = largura, h, torção f3, divisor 0, marcas = 2 nas duas pontas se f38 ≠ 0 (senão 0),
       pp = 0, SEM carga, flag de fechamento = 1; DAT_14010d100 = 1 (fora de capitel).
    Efeito de f38 ("articular fechamentos de borda"): marca 2 faz o gravador consultar o bordo vinculado na
    ponta (0x140023280, `bordos`) e copiar coef./tipo de vínculo dele para a ponta da barra; sem bordo
    vinculado, a ponta está sobre a borda livre (0x140028be0) e vira marca 0 (não plastifica). Com f38 = 0 as
    pontas nunca recebem vínculo nem plastificação.
    Devolve [dict(p, q, b, h, m1, m2, registros)] — `registros` = gravar_barra(...) (lajeplan = campos f8/f9/f10/
    f13/f14/f16/f17 como em barras_laje; bordas_livres padrão = livres)."""
    if not f32 or abs(area_cm2) / 10000.0 < 0.25:
        return []
    lp = lajeplan or {}
    bl = list(livres) if bordas_livres is None else list(bordas_livres)
    vx, hy = f30, f31
    if (inclinada or escada) and f34 != 0.0:
        vx, hy = f34, (f35 if f35 != 0.0 else f34)
    if hy == 0.0:
        hy = vx
    out = []
    for s, e in livres:
        s, e = (float(s[0]), float(s[1])), (float(e[0]), float(e[1]))
        if _dist(s, e) < 10.0:
            continue
        if escada and outras_inclinadas:
            pula = False
            for C in outras_inclinadas:
                for k in range(1, len(C)):
                    a, b = C[k - 1], C[k]
                    fa, fb = _pe(s, e, a), _pe(s, e, b)
                    if _dist(a, fa) <= 0.01 and _no_segmento(fa, s, e) and _dist(b, fb) <= 0.01 and \
                            _no_segmento(fb, s, e):
                        pula = True
                        break
                if pula:
                    break
            if pula:
                continue
        th = math.degrees(math.atan2(e[1] - s[1], e[0] - s[0]))
        d = _norm360(abs(th - ang_laje))
        if d > 180.0:
            d -= 180.0
        if d < 45.0 or d > 135.0:
            ref, larg = ang_laje, hy * f32
        else:
            ref, larg = ang_laje + 90.0, vx * f32
        if inclinada:
            d2 = _norm360(abs(th - ang_inclinacao))
            if d2 > 180.0:
                d2 -= 180.0
            if 45.0 < d2 < 135.0:
                continue
        t = math.radians(ref)
        if (e[0] - s[0]) * math.cos(t) * 100.0 + (e[1] - s[1]) * math.sin(t) * 100.0 < 0.0:
            s, e = e, s
        if not _fechamento_novo(s, e, ident):
            continue
        m = 2 if f38 else 0
        regs = gravar_barra(s, e, larg, h, tors=tors, div=0.0, m1=m, m2=m, pp1=0, pp2=0, carrega=False,
                            d100=1.0, f8=lp.get("f8", 0), f9=lp.get("f9", 0.0), f10=lp.get("f10", 0.0),
                            f13=lp.get("f13", 0), f14=lp.get("f14", 0.0), f16=lp.get("f16", 0.0),
                            f17=lp.get("f17", 0.0), byte16330=byte16330, bordos=bordos, bordas_livres=bl)
        out.append({"p": s, "q": e, "b": larg, "h": h, "m1": m, "m2": m, "registros": regs})
    return out


# --------------------------------------------------------------------------------------------------------------
# Gravador da barra (0x140016980) — pontas plastificadas, f13/f14/f16/f17, byte +0x16330, divisor × param_8
# --------------------------------------------------------------------------------------------------------------
def plastifica_laje(f8: int, byte16330: int = 0) -> int:
    """0x140012e80: byte GFDLAJS+0x16330 da laje — bit 8 → sem plastificação (0); senão bit 4 → força (1); senão
    vale o LAJEPLAN campo 8. (A origem do byte no EDIFICIO.DAT não foi identificada: o grelaj.iplastif lido em
    leitor.py é candidato, mas o mapeamento não está verificado.)"""
    if byte16330 & 8:
        return 0
    if byte16330 & 4:
        return 1
    return f8


def _vinculo_bordo(p, outra, bordos):
    """0x140023280 → 0x1400236a0: (coef, tipo) do 1º bordo vinculado cortado pela reta outra→p perto de p, ou None.
    bordos: [(s, e)] (coef = 1, tipo 0 — como bordos_vinculacao) ou [(s, e, coef, tipo)]."""
    for bd in bordos:
        if ponta_vinculada(p, outra, [(bd[0], bd[1])]):
            return (bd[2] if len(bd) > 2 else 1.0), (bd[3] if len(bd) > 3 else 0)
    return None


def _em_borda_livre(p, bordas_livres) -> bool:
    """0x140028be0 (f4 = 0): p a ≤ 0,01 de uma borda livre (pé dentro do segmento)."""
    for b1, b2 in bordas_livres:
        f = _pe(b1, b2, p)
        if _dist(f, p) <= 0.01 and _no_segmento(f, b1, b2):
            return True
    return False


def gravar_barra(p1, p2, b: float, h: float, tors: float = 0.0, div: float = 0.0, m1: int = 0, m2: int = 0,
                 pp1: int = 0, pp2: int = 0, carrega: bool = True, d100: float = 1.0, f8: int = 0,
                 f9: float = 0.0, f10: float = 0.0, f13: int = 0, f14: float = 0.0, f16: float = 0.0,
                 f17: float = 0.0, byte16330: int = 0, bordos=(), bordas_livres=(), vigota=None) -> list:
    """Porte do 0x140016980 (cm; f9 em m como no LAJEPLAN). Devolve os registros que iriam ao BAR####.TMP
    (0x140014770): [dict(p, q, b, h, tors, div, rigida, coef1, coef2, vinc1, vinc2, carrega)], rigida: 0 barra,
    1 rígida (b < 0 ou h < 0), 2 trecho plastificado da ponta.
    - b /= d100 (DAT_14010d100 = f29+1 dentro de capitel; 1 fora); b ou h < 0 → rígida, sem coeficientes.
    - plastificação da laje: plastifica_laje(f8, byte16330) (0x140012e80); o ramo 0x140003f80 da nervurada
      devolve sempre (0, 0) — desligado.
    - ponta i com pp_i = 0 (ponta normal): se plastifica e f10 ≠ 0 → tipo 1, divisor f10, coef. f16;
      pp_i ≠ 0 (ponta em pilar no meio da laje, flags 86c/870 do 0x14001b590): se f13 e f14 ≠ 0 → tipo 2,
      divisor f14, coef. f17 (engaste parcial de pilares no meio). Senão nada.
    - marca 2 → 0x140023280 (bordo vinculado): tipo 1, coef = o do bordo, vinc = 1 (tipo 4), 2 (3), 3 (5).
    - plastifica só se b > 0, h > 0 e L > 3·f9·100. Ponta com marca 2, tipo ≠ 0 e ((coef = 0 e vinc = 0) ou
      vinc = 2): sobre borda livre (0x140028be0) → marca 0; senão a barra principal começa f9·100 adiante.
      O trecho plastificado (ponta original → ponta deslocada; rigida = 2, divisor = divisor da ponta × div se
      div ≠ 0) só é gravado com coef = 0 e vinc = 0.
    - vigota = (dx1, dy1, dx2, dy2) (DAT_14010d10c ≠ 0, 0x1400181b0): pontas deslocadas e os dois trechos
      sempre gravados.
    Não portado: modo alvenaria (DAT_14011fd04 = 1: 0x140027750/27930/27be0) e a carga (0x140031280/13200)."""
    rig = (b < 0.0) or (h < 0.0)
    bb = b if rig else b / d100
    d4 = plastifica_laje(f8, byte16330)
    ponta = f9 * 100.0  # 0x140030bc0

    def tipo_ponta(pp):
        if pp == 0:
            return (1, f10, f16) if (d4 and f10 != 0.0) else (0, 0.0, 0.0)
        return (2, f14, f17) if (f13 and f14 != 0.0) else (0, 0.0, 0.0)

    e0, a0, a8 = tipo_ponta(pp1)
    ec, b0, b8 = tipo_ponta(pp2)
    if rig:
        a8 = b8 = 0.0
    e4 = e8 = 0
    cod = {4: 1, 3: 2, 5: 3}
    if m1 == 2:
        v = _vinculo_bordo(p1, p2, bordos)
        if v is not None:
            e0, a8, e4 = 1, v[0], cod.get(v[1], 0)
    if m2 == 2:
        v = _vinculo_bordo(p2, p1, bordos)
        if v is not None:
            ec, b8, e8 = 1, v[0], cod.get(v[1], 0)
    s, e = p1, p2
    L = _dist(p1, p2)
    plast = bb > 0.0 and h > 0.0 and L > ponta * 3.0
    if plast and vigota is None:
        u = ((p2[0] - p1[0]) / L * ponta, (p2[1] - p1[1]) / L * ponta)
        if m1 == 2 and e0 != 0:
            if (a8 == 0.0 and e4 == 0) or e4 == 2:
                if _em_borda_livre(s, bordas_livres):
                    m1 = 0
                else:
                    s = (s[0] + u[0], s[1] + u[1])
        else:
            a8 = 0.0
        if m2 == 2 and ec != 0:
            if (b8 == 0.0 and e8 == 0) or e8 == 2:
                if _em_borda_livre(e, bordas_livres):
                    m2 = 0
                else:
                    e = (e[0] - u[0], e[1] - u[1])
        else:
            b8 = 0.0
    elif vigota is not None:
        dx1, dy1, dx2, dy2 = vigota
        s = (s[0] + dx1, s[1] + dy1)
        if (0.01 < abs(dx1) or 0.01 < abs(dy1)) and e4 != 3:
            e4 = 1
        e = (e[0] + dx2, e[1] + dy2)
        if (0.01 < abs(dx2) or 0.01 < abs(dy2)) and e4 != 3:  # literal: testa e4 (não e8)
            e8 = 1
    regs = [{"p": s, "q": e, "b": bb, "h": h, "tors": tors, "div": div, "rigida": 1 if rig else 0,
             "coef1": a8, "coef2": b8, "vinc1": e4, "vinc2": e8, "carrega": bool(carrega) and not rig}]
    if div != 0.0:
        a0 *= div
        b0 *= div

    def trecho(x, y, dv):
        return {"p": x, "q": y, "b": bb, "h": h, "tors": tors, "div": dv, "rigida": 2, "coef1": 0.0,
                "coef2": 0.0, "vinc1": 0, "vinc2": 0, "carrega": bool(carrega) and not rig}

    if vigota is not None:
        regs += [trecho(p1, s, a0), trecho(e, p2, b0)]
        return regs
    if plast:
        if m1 == 2 and e0 != 0 and a8 == 0.0 and e4 == 0:
            regs.append(trecho(p1, s, a0))
        if m2 == 2 and ec != 0 and b8 == 0.0 and e8 == 0:
            regs.append(trecho(e, p2, b0))
    return regs


def barras_laje(pecas, secoes_pecas, lajeplan: dict, h_laje: float, tors: float = 0.0, byte16330: int = 0,
                bordos=(), bordas_livres=()) -> list:
    """Aplica `gravar_barra` aos pedaços de `processar_laje(..., secoes_pecas=…)` como o 0x140006210/0x14001b590:
    'laje' com as marcas e flags pp; 'atravessa' com marcas 0 e pp 0; 'face' como rígida (b = h = −1).
    lajeplan: {'f8', 'f9' (m), 'f10', 'f13', 'f14', 'f16', 'f17', 'f29'} (ausentes = 0). h None → h_laje.
    Devolve a lista de registros (ver gravar_barra), na ordem."""
    lp = lajeplan or {}
    d29 = float(lp.get("f29", 0) or 0) + 1.0
    out = []
    for (s, e, tipo, _k, m1, m2), sp in zip(pecas, secoes_pecas):
        if tipo not in ("laje", "atravessa", "face"):
            continue
        h = sp["h"] if sp["h"] is not None else h_laje
        if tipo == "face":
            out += gravar_barra(s, e, -1.0, -1.0, carrega=False)
            continue
        b = sp["b"] * (d29 if sp["capitel"] else 1.0)  # o gravador divide de novo por DAT_14010d100
        pp1, pp2 = (sp["pp1"], sp["pp2"]) if tipo == "laje" else (0, 0)
        out += gravar_barra(s, e, b, h, tors=tors, div=sp["div"], m1=m1 if tipo == "laje" else 0,
                            m2=m2 if tipo == "laje" else 0, pp1=pp1, pp2=pp2,
                            d100=d29 if sp["capitel"] else 1.0, f8=lp.get("f8", 0), f9=lp.get("f9", 0.0),
                            f10=lp.get("f10", 0.0), f13=lp.get("f13", 0), f14=lp.get("f14", 0.0),
                            f16=lp.get("f16", 0.0), f17=lp.get("f17", 0.0), byte16330=byte16330, bordos=bordos,
                            bordas_livres=bordas_livres)
    return out


# --------------------------------------------------------------------------------------------------------------
# Liga pilar isolado (campo 6, 0x140003fb0 l.402–655)
# --------------------------------------------------------------------------------------------------------------
def ligar_pilar_isolado(N, secao, lista0, ang: float, esp_ang: float, esp_perp: float, origem,
                        cortado: bool = False, f6: int = 1) -> list:
    """Porte do 0x140003fb0 l.402–655: nó N (GRERES, flag ≠ 0) de um pilar (423a = 0 e 4112 = 0 — filtro do
    chamador) dentro da lista 0 (0x140042fa0, caixa sem folga) ou com algum vértice da seção dentro; para cada
    família (ângulo/esp_ang e ângulo+90/esp_perp): d = distância de N à linha da malha que passa pela origem;
    d < 0,1 ou |d − n·esp| < 0,1 (n = int(d/esp + 0,1)) → nada; senão linhas n e n+1. Pilar já cortado
    (0x140012fd0, PILARES_CORTADOS) → nada. Devolve os cantos C (até 4: (n,n), (n,n+1), (n+1,n), (n+1,n+1),
    0x14003d760) — uma RIGID N→C para cada (b = h = −1, marcas 0)."""
    if not f6 or not (esp_ang > 0.0 and esp_perp > 0.0):
        return []
    cx = _caixa(lista0)
    if not _fa0(lista0, N, cx) and not any(_fa0(lista0, v, cx) for v in secao):
        return []
    linhas = []
    for a_g, esp in ((ang, esp_ang), (ang + 90.0, esp_perp)):
        t = a_g * math.pi / 180.0
        if t < 0.0:
            t += 2.0 * math.pi
        if t > 2.0 * math.pi:
            t -= 2.0 * math.pi
        if t > math.pi:
            t -= math.pi
        o2 = (math.cos(t) * 100.0 + origem[0], math.sin(t) * 100.0 + origem[1])
        F = _pe(origem, o2, N)
        d = _dist(F, N)
        if d < 0.1:
            return []
        n = int(d / esp + 0.1)
        if abs(d - n * esp) < 0.1:
            return []
        w = ((N[0] - F[0]) / d, (N[1] - F[1]) / d)
        P1 = (n * esp * w[0] + origem[0], n * esp * w[1] + origem[1])
        P2 = (n * esp * w[0] + o2[0], n * esp * w[1] + o2[1])
        P3 = (P1[0] + esp * w[0], P1[1] + esp * w[1])
        P4 = (P2[0] + esp * w[0], P2[1] + esp * w[1])
        linhas.append(((P1, P2), (P3, P4)))
    if cortado:
        return []
    cantos = []
    for la in linhas[0]:
        for lb in linhas[1]:
            X = _inter(_reta_pontos(*la), _reta_pontos(*lb))
            if X is not None:
                cantos.append(X)
    return cantos


# --------------------------------------------------------------------------------------------------------------
# Laje pré-moldada / treliçada (0x14000dbb0, 0x140010a80, 0x14000ea30, 0x140010e80)
# --------------------------------------------------------------------------------------------------------------
def linha_vigota(poligono, insercao, ang_laje: float):
    """0x140010a80 + 0x14000dbb0 l.113–205: eixo de uma vigota (GFDLJPLDF_LERPOLIG: polígono local, ponto de
    inserção, ângulo da laje +0x1248). Interseções do polígono com o eixo x local (reta y = 0; dedup 0,001; no
    máx. 16), ordenadas por x: 1ª e última. Gira por ang_laje em torno de (0, 0) e soma a inserção. Largura b =
    máx(y) − mín(y) do polígono (DAT_140117ff0). Devolve {'p1', 'p2', 'b'} ou None (< 2 interseções)."""
    reta = _reta_angulo((0.0, 0.0), 0.0)
    pts = []
    for l in range(1, len(poligono)):
        s, e = poligono[l - 1], poligono[l]
        X = _inter(reta, _reta_pontos(s, e))
        if X is None or not _no_segmento(X, s, e):
            continue
        if len(pts) > 15:
            break
        if any(abs(X[0] - q[0]) < 0.001 and abs(X[1] - q[1]) < 0.001 for q in pts):
            continue
        pts.append(X)
    if len(pts) < 2:
        return None
    for i in range(len(pts) - 1):
        for j in range(i + 1, len(pts)):
            if pts[j][0] <= pts[i][0]:
                pts[i], pts[j] = pts[j], pts[i]
    p1 = _rotacionar(pts[0], ang_laje, (0.0, 0.0))
    p2 = _rotacionar(pts[-1], ang_laje, (0.0, 0.0))
    ys = [q[1] for q in poligono]
    return {"p1": (p1[0] + insercao[0], p1[1] + insercao[1]), "p2": (p2[0] + insercao[0], p2[1] + insercao[1]),
            "b": max(ys) - min(ys)}


def ponta_vigota(inicio, ponta, pilares, secoes, nos, vigas) -> tuple:
    """0x14000ea30 (chamado quando o 0x140012900 prolongou a ponta): para o 1º pilar (423a = 0) cujo contorno
    contém a ponta (0x140042fa0; o TQS passa antes o contorno por 0x140044520 com 15,0 — use o contorno já
    processado), leva a ponta 15 cm adiante (direção inicio→ponta): dentro da seção (GFDPIL+0x4e) → fica lá;
    senão volta e grava RIGID ponta → nó do pilar (GFDPIL+0x4062/+0x406a; o TQS ainda troca pelo nó de barra
    de viga mais próximo lido do GRE — não portado). Sem pilar: ponta = interseção mais próxima (≤ 100 cm) da
    reta inicio→ponta com os eixos das vigas do contorno (GFDVIC). Devolve (ponta, rigida | None)."""
    for P, S, N in zip(pilares, secoes, nos):
        if not _fa0(P, ponta, _caixa(P)):
            continue
        L = _dist(inicio, ponta)
        if not TOL <= L:
            return ponta, None
        q = (ponta[0] + (ponta[0] - inicio[0]) / L * 15.0, ponta[1] + (ponta[1] - inicio[1]) / L * 15.0)
        if _fa0(S, q, _caixa(S)):
            return q, None
        return ponta, (ponta, N)
    lab = _reta_pontos(inicio, ponta)
    melhor, X0 = 1e99, None
    for V in vigas:
        for l in range(1, len(V)):
            s, e = V[l - 1], V[l]
            X = _inter(lab, _reta_pontos(s, e))
            if X is None or not _no_segmento(X, s, e):
                continue
            d = _dist(X, ponta)
            if d <= 100.0 and d < melhor:
                melhor, X0 = d, X
    return (X0 if X0 is not None else ponta), None


def divisores_vigota(b: float, intereixo: float, I_ret: float, J_ret: float, I_vig: float, J_vig: float) -> tuple:
    """0x14000dbb0 l.186–197: divisor de flexão = I_ret/((b/intereixo)·I_vig) (GFDLAJS+0x18606 = intereixo,
    +0x185e6 = I da vigota) e de torção = J_ret/((b/intereixo)·J_vig) (+0x185de), com I_ret/J_ret da seção b×h
    (SECBHR, biblioteca externa: em m⁴, já ÷ 1e8). Zero quando o denominador é 0."""
    k = b / intereixo if intereixo else 0.0
    d1 = I_ret / (k * I_vig) if k * I_vig != 0.0 else 0.0
    d2 = J_ret / (k * J_vig) if (J_vig != 0.0 and k != 0.0) else 0.0
    return d1, d2


def capa_transversal(ang_laje: float, esp_perp: float, h_capa: float, liga: bool = True, tem_capa: bool = True):
    """0x14000dbb0 l.288–298: com DAT_140161a04 (liga), GFDLAJS+0x185da (tem_capa), h da capa (+0x185fe) ≠ 0 e
    esp_perp (f30/f34) ≠ 0 → varredura a ângulo da laje + 90 com espaçamento = largura = esp_perp, h = h_capa,
    divisores 0. Devolve {'ang', 'esp', 'b', 'h', 'div'} ou None."""
    if not (liga and tem_capa and h_capa != 0.0 and esp_perp != 0.0):
        return None
    return {"ang": ang_laje + 90.0, "esp": esp_perp, "b": esp_perp, "h": h_capa, "div": 0.0}


def carga_barra(q: float, area: float, soma_L: float, r1: float = 0.0, r2: float = 0.0, dz: float = 0.0,
                L_horiz: float = 0.0, fator_inclinada: bool = True) -> float:
    """0x140003fb0 l.65–82 e l.262–289: carga distribuída por barra w = q·A/ΣL/100 (A = GFDLAJS+0x16332, ΣL =
    soma da 1ª passada); × r = r1/r2 se 1 < r < 1,2 (pré-moldada, DAT_140118038/040); × √(Δz² + L²)/L na laje
    inclinada (DAT_14010dc30; Δz = |+0x164a2 − +0x164aa|, L = +0x16492)."""
    w = (q * area / soma_L) / 100.0 if soma_L != 0.0 else 0.0
    if r1 > 0.0 and r2 > 0.0 and 1.0 < r1 / r2 < 1.2:
        w *= r1 / r2
    if fator_inclinada and dz != 0.0 and L_horiz != 0.0:
        w *= math.sqrt(dz * dz + L_horiz * L_horiz) / L_horiz
    return w
