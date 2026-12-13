"""LDF da pasta-sombra com vigas, pilares e lajes (GEOMETRIA/DIMENSOES), gerado do EDIFICIO.DAT.

Ordem e leiaute como o Modelador grava (nós; vigas; pilares; lajes — dimensões de vigas, pilares, lajes).
Nós iguais a menos de 0,2 cm (CRITGRE "precisão para igualar nós" = 0,1–0,2 cm) são unificados.
"""
from __future__ import annotations

import math

from .sombra_lajes import lajes_planta
from .sombra_pilares import numero_ldf, pilares_planta, registro_dimensao, secao_na_planta
from .sombra_vigas import vigas_planta


class TabelaNos:
    def __init__(self, tol=0.2):
        self.pts: list[tuple[float, float]] = []
        self.tol = tol
        self._grade: dict[tuple[int, int], list[int]] = {}

    def no(self, p) -> int:
        gx, gy = int(math.floor(p[0] / 10)), int(math.floor(p[1] / 10))
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for i in self._grade.get((gx + dx, gy + dy), []):
                    if math.dist(self.pts[i], p) < self.tol:
                        return i + 1
        self.pts.append((float(p[0]), float(p[1])))
        self._grade.setdefault((gx, gy), []).append(len(self.pts) - 1)
        return len(self.pts)


def inserir_nos_de_laje(vigas, lajes, tol=0.2):
    """Vértices de contorno de laje sobre o eixo de uma viga (fora das pontas) viram nós 'N' da viga — o TQS
    compartilha esses nós entre laje e viga (medido: nós 'N' extras do EIXO)."""
    pts = [p for l in lajes for p in l.nos]
    for v in vigas:
        k = 0
        while k < len(v.nos) - 1:
            a, b = v.nos[k], v.nos[k + 1]
            L = math.dist(a, b)
            novos = []
            if L > 0:
                for p in pts:
                    t = ((p[0] - a[0]) * (b[0] - a[0]) + (p[1] - a[1]) * (b[1] - a[1])) / (L * L)
                    if tol / L < t < 1 - tol / L:
                        q = (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))
                        if math.dist(p, q) < tol and all(math.dist(p, x) >= tol for _, x in novos):
                            novos.append((t, p))
            novos.sort()
            for t, p in novos:
                k += 1
                v.nos.insert(k, p)
                v.marcadores.insert(k, "N")
                v.secoes.insert(k, v.secoes[k - 1])
                v.opcoes_trecho.insert(k, v.opcoes_trecho[k - 1])
            k += 1


def _lajes_fora_da_estrutura(laj, vig, pil):
    """Lajes com vértice muito além da extensão de vigas e pilares: contorno do DAT mal resolvido
    (ex.: DUBAI L5 GRE com vértice a 448 m; DSA tipo com vértice 15 m além). Folga de 4 m além de vigas e
    pilares: preserva balanços (varandas) e radiers medidos (MANSÃO, Garden B). Só plantas da Visão geral."""
    pts = [p for v in vig for p in v.nos] + [p.no for p in pil]
    if len(pts) < 2:
        return []
    x0, x1 = min(p[0] for p in pts), max(p[0] for p in pts)
    y0, y1 = min(p[1] for p in pts), max(p[1] for p in pts)
    folga_cm = 400.
    x0 -= folga_cm; x1 += folga_cm; y0 -= folga_cm; y1 += folga_cm

    def area(nos):
        n = len(nos)
        return abs(sum(nos[i][0]*nos[(i+1) % n][1]-nos[(i+1) % n][0]*nos[i][1] for i in range(n)))/2

    def area_errada(l):
        # l.area (cm²) = área das FACES (polígono do DAT, = AREA do LDF do TQS); l.nos = polígono pelos EIXOS,
        # maior pela meia largura das vigas (6–17 % em lajes grandes; >1,6 × em lajes pequenas com vigas
        # largas, medido). Só o caso extremo (> 4 ×) é vértice errado (DSA L18: 19,7 m² × 2,1 m² de faces).
        try:
            declarada = float(l.area)
        except (TypeError, ValueError):
            return False
        if len(l.nos) < 3 or declarada <= 0:
            return False
        return area(l.nos)/declarada > 4.
    return [l for l in laj if any(not (x0 <= p[0] <= x1 and y0 <= p[1] <= y1) for p in l.nos) or area_errada(l)]


def gerar_planta(raiz: dict, dat_planta: dict | None, planta: str, ordem: list[str], laminas_dsc=None,
                 filtrar_lajes: bool = False, descartadas: list | None = None, repetida: bool = False,
                 contornos: dict | None = None, eixos: dict | None = None, buracos: list | None = None,
                 nos_pilares: dict | None = None):
    """(texto_ldf, pilares, vigas, lajes). ``filtrar_lajes``: descarta lajes com vértice fora da estrutura
    (registradas em ``descartadas``). ``contornos``: contornos literais por malha (sombra_lajes.contornos_da_rede);
    sem eles, o contorno aproximado pelos eixos. ``buracos``: BURACO de laje dentro de laje
    (pasta_plantas.contornos_literais). Os CAPITEL saem sempre dos objetos tipo 5 do DAT."""
    num_pilar, sec_por_id = {}, {}
    for p in raiz["objetos"].get(1, []):
        for s in p["secoes"]:
            num_pilar[s["identobj"]] = numero_ldf(p)
            sec_por_id[s["identobj"]] = s
    from .sombra_pilares import planta_nascimento
    nascendo = {s["identobj"] for p in raiz["objetos"].get(1, []) if p["icodnasce"] == 1
                and planta_nascimento(p, ordem) == planta for s in p["secoes"][:1]}
    vig = vigas_planta(dat_planta, num_pilar, nascendo) if dat_planta else []
    for v in vig:
        if v.identobj in (eixos or {}):
            v.aplicar_eixo(eixos[v.identobj])
    # nó do pilar = nó da primeira viga que o cita com P<n> (já levado ao cruzamento de eixos); o BASE da
    # seção é calculado a partir dele, então o contorno do pilar não muda com a escolha do nó
    no_pilar = {}
    dat_por_id = {d["identobj"]: d for d in (dat_planta or {}).get("objetos", {}).get(0, [])}
    for v in vig:
        for k, n in enumerate(dat_por_id[v.identobj]["nos"]):
            for oc in n["objcruz"]:
                if oc["ilista"] == 13 and oc["identobj"] not in no_pilar:
                    # com o eixo literal, o nó do pilar é o da entrada não inserida desse nó do DAT
                    q = next((p for p, _m, t, ins in (eixos or {}).get(v.identobj, ()) if t == k and not ins), None) \
                        if v.identobj in (eixos or {}) else v.nos[k]
                    if q is not None:
                        no_pilar[oc["identobj"]] = q
    if nos_pilares:
        # SOMBRA-NO-PILAR-LITERAL-001: nó do pilar do FXEXTME (GerarNosDeAmarracao 0x14001d9b0) no lugar do 1º nó de viga
        no_pilar.update(nos_pilares)
    pil = pilares_planta(raiz, dat_planta, planta, ordem, laminas_dsc=laminas_dsc, no_forcado=no_pilar,
                         repetida=repetida)
    for p in pil:
        no_pilar.setdefault(p.identobj_secao, p.no)
    laj = lajes_planta(dat_planta, vig, no_pilar, num_pilar) if dat_planta else []
    for l in laj:
        if l.malha in (contornos or {}):
            l.nos, l.tokens_no = [p for p, _ in contornos[l.malha]], [t for _, t in contornos[l.malha]]
    if filtrar_lajes:
        fora = _lajes_fora_da_estrutura(laj, vig, pil)
        if fora:
            if descartadas is not None:
                descartadas.extend(f"L{l.numero}" for l in fora)
            fora_ids = {id(l) for l in fora}
            laj = [l for l in laj if id(l) not in fora_ids]
    inserir_nos_de_laje([v for v in vig if v.identobj not in (eixos or {})], laj)
    tab = TabelaNos()
    l_vigas = []
    for v in vig:
        tit = f" '{v.titulo}'" if v.titulo else ""
        toks = "".join(f" {tab.no(p):5d}{m}" for p, m in zip(v.nos, v.marcadores))
        l_vigas.append(f"  V{v.numero:<5d}{tit} EIXO{toks}")
    l_pil = []
    for p in pil:
        tit = f"'{p.titulo}' " if p.titulo else ""
        l_pil.append(f"  P{p.numero:<5d} {tit}{tab.no(p.no):<5d} {p.estado}" + "".join(" " + f for f in p.flags))
        # LDF-BASE-NO-TABELA-001: BASE = nó DA TABELA − canto (GravarDimPilares 0x1400200e0); nó unificado a outro (≤ 0,2 cm)
        # deslocava o contorno (MANSÃO 06_G3Lazer P501: 25,000 × 25,053)
        q = tab.pts[tab.no(p.no) - 1]
        if q != tuple(p.no) and p.identobj_secao in sec_por_id:
            antes = registro_dimensao(p.numero, sec_por_id[p.identobj_secao], p.no)
            if p.dimensao.startswith(antes):
                p.dimensao = registro_dimensao(p.numero, sec_por_id[p.identobj_secao], q) + p.dimensao[len(antes):]
    l_laj = []
    for l in laj:
        tit = f" '{l.titulo}'" if l.titulo else ""
        regs = [(tab.no(p), toks) for p, toks in zip(l.nos, l.tokens_no)]
        regs = [r for k, r in enumerate(regs) if len(regs) < 4 or r[0] != regs[(k + 1) % len(regs)][0]]
        nos = "".join(f" {no:5d}" + "".join(" " + t for t in toks) for no, toks in regs)
        l_laj.append(f"  L{l.numero:<5d}{tit}" + "".join(" " + a for a in l.atributos)
                     + f" AREA {l.area:.2f}{nos} ANG {l.angulo:.3f}")
    # BURACO por índice: os nós entram na tabela ANTES de ela ser gravada (malha-furo sem laje tem nós próprios)
    l_bur = []
    for b in buracos or ():
        corpo = ("".join(f" {tab.no(p):5d};" for p in b["pontos"]) if b["nos"]
                 else "".join(f" {x:.6f},{y:.6f};" for x, y in b["pontos"]))
        l_bur.append(f"  BURACO {corpo}  NVD -1")
    linhas = ["$ LDF gerado de EDIFICIO.DAT (pasta-sombra)", ""]
    # SOMBRA-TMATERIAIS-001: o TQS grava em todo LDF a tabela de materiais não padrão do catálogo (objeto tipo 22
    # da raiz) antes de GEOMETRIA (PBM-EST-AP-TA-R00: 43 LDF; γ/E/G/ν/α iguais ao catálogo). Pilar com MAT 'x'
    # (PILAR-MAT-LDF-001) lê dela. O 6º campo do TQS (90000) não está no catálogo e não é gravado.
    mats = [m for c in raiz["objetos"].get(22, []) for m in (c.get("materiais") or [])]
    if mats:
        linhas += ["TMATERIAIS"] + [f"   '{m['nome']}' {m['gama']:.9f} {m['E']:.9f} {m['G']:.9f} {m['poisson']:.9f} "
                                    f"{m['alfa']:.9f}" for m in mats] + ["FIM"]
    linhas += ["GEOMETRIA", "DEFINE ESCALA 50.00"]
    linhas += [f"   {i:6d}   {x:16.6f}, {y:14.6f}" for i, (x, y) in enumerate(tab.pts, 1)]
    linhas += ["$     Geometria de vigas"] + l_vigas + ["$     Geometria de pilares"] + l_pil
    linhas += ["$     Geometria de lajes"] + l_laj
    # SOMBRA-BURACO-CAPITEL-001. BURACO: GravarGeolajes 0x14001efa0 → 0x14003d430 ("$ Buracos ficticios - laje
    # dentro de laje"; índices " %5d;" fechados ou coordenadas " %.6f,%.6f;"; "  NVD -1"). CAPITEL: GravarCapiteis
    # 0x14002f7a0 (objeto 5 da planta: "CAPITEL " + " HC %.1f;" se h ≠ 0 + " DF %.1f;" se ≠ 0 + pontos + "  NVD 207";
    # 179/179 iguais ao LDF do TQS em 30 edifícios; DF = divflx do DAT, por posição, sem caso ≠ 0 para conferir).
    if l_bur:
        linhas += ["$ Buracos ficticios - laje dentro de laje"] + l_bur
    caps = (dat_planta or {}).get("objetos", {}).get(5) or []
    if caps:
        linhas.append("$     Capiteis")
        for c in caps:
            pts = [(q["x"], q["y"]) if isinstance(q, dict) else q for q in (c.get("polig") or [])]
            if len(pts) < 3:
                continue
            cab = (f" HC {c['h']:.1f};" if c.get("h") else "") + (f" DF {c['divflx']:.1f};" if c.get("divflx") else "")
            linhas.append("CAPITEL " + cab + "".join(f" {x:.6f},{y:.6f};" for x, y in pts) + "  NVD 207")
    # SOMBRA-VNERV-001: fôrmas de nervurada (CForNer, tipo 6) como as VNERV do LDF do TQS (ponto, ESX/ESY = tamx/tamy;
    # AURORA 38oPav: 383 = 383, mesmas coordenadas). Desenho para os leitores de geometria; o quantitativo usa.
    for c in ((dat_planta or {}).get("objetos", {}).get(6) or []):
        linhas.append(f"  VNERV {c['pt'][0]:.6f}, {c['pt'][1]:.6f} ANG {c['ang']:9.5f} ESX {c['tamx']:.4f} "
                      f"ESY {c['tamy']:.4f}")
    linhas += ["FIM", "", "DIMENSOES", "$     Dimensões de vigas"]
    for v in vig:
        s = "".join(f" S{k} {b:.1f}/{h:.1f}{o}" for k, ((b, h), o) in enumerate(zip(v.secoes, v.opcoes_trecho), 1))
        L = sum(math.dist(a, b) for a, b in zip(v.nos, v.nos[1:]))
        b0, h0 = v.secoes[0] if v.secoes else (0.0, 0.0)
        linhas.append(f"  V{v.numero:<5d}{s}{''.join(' ' + t for t in v.atributos)} VOL {b0 * L:.2f} {b0 * h0 * L:.2f}"
                      + "".join(" " + t for t in v.atributos_fim))
    linhas.append("$     Dimensões de pilares")
    for p in pil:
        linhas.append(p.dimensao)
        if p.laminas:
            linhas.append(f"     LAMINAS {p.numero} {len(p.laminas)}")
            for lam in p.laminas:
                linhas.append("         " + " ".join(f"{x:.6f},{y:.6f};" for x, y in lam))
    linhas.append("$     Dimensões de lajes")
    linhas += [l.dimensao for l in laj]
    linhas += ["FIM", ""]
    return "\n".join(linhas), pil, vig, laj
