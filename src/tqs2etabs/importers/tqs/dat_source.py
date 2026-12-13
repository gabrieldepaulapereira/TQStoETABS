"""Fonte unica do edificio: EDIFICIO.DAT (raiz + plantas) e EDIFICIO.BDE. Nenhum LDF/LST do TQS e lido.

Mesmo caminho do pacote edificio_dat (pasta_plantas): o DAT/BDE vira, em memoria, o texto de um LDF (geometria e
dimensoes, gerador unico gerar_ldf_planta: contornos de laje e eixos de viga como o FXEXTME) e de um LST (tabela
"Definicao de Pisos" do BDE, sombra_niveis), lidos pelos mesmos parsers de antes. Assim o motor nao muda.

As cargas nao estao no gerador do pacote; saem dos objetos do DAT da planta, no formato da secao CARGAS do LDF que
o exportador ja consome (caso 1 = total, 3 = permanentes, 4 = acidentais), regras medidas contra os LDF do TQS:
- laje (CLajes.m_cargalaj)      -> ADI na laje;
- viga (CVigas.m_cargavig)      -> DIS na viga;
- carga linear (CCarLin)        -> DIP na viga quando paralela ao eixo e a no maximo bw/2 dele, cobrindo mais da
                                    metade do comprimento (regra do FXEXTME, cargas._linear_em_viga); senao DIP na
                                    laje que contem o ponto medio (o exportador decide viga/bordo livre/interior);
- carga por area (CCarAre)      -> dono pelo centroide (FXEXTME, cargas_area_fxextme): ARE na laje dona ou DIP
                                    q*A/L na viga dona; sem dono, ARE na laje de maior sobreposicao (com aviso);
- carga adicional (CCarAdi)     -> ADI na laje que contem o ponto;
- valores: cargas.valor_carga (TABCAR por nome, x P.D. em parede; so os carregamentos do caso 1 do pavimento);
  parede com P.D. = 0 no DAT: altura = P.D. do piso acima - h da viga/laje que a recebe (PAREDE-ALTURA-PD-001).
Cargas concentradas (CCarCon) e em pilares nao sao exportadas (como antes, com o LDF).
"""

from __future__ import annotations

import math
import threading
from dataclasses import dataclass, replace
from pathlib import Path

from ...domain.diagnostics import DiagnosticCollector, Source
from .ldf import parse_ldf_text
from .ldf.document import LdfDocument, LdfLoadCase, LdfLoadItem
from .lst import parse_lst_text
from .lst.document import LstDocument

DAT = "EDIFICIO.DAT"
BDE = "EDIFICIO.BDE"


class DatSourceError(RuntimeError):
    """Edificio sem EDIFICIO.DAT/BDE legiveis."""


@dataclass(frozen=True, slots=True)
class DatPlan:
    name: str                    # nome da pasta da planta (= nome no BDE)
    folder: Path
    dat_path: Path
    ldf: LdfDocument
    lst: LstDocument
    is_foundation: bool          # classe 1 do BDE
    info: dict


def _name(obj: dict, prefix: str) -> str:
    return f"{prefix}{obj['ident']['numelem']}"


def _seg_dist(p, a, b) -> float:
    ex, ey = b[0] - a[0], b[1] - a[1]
    L2 = ex * ex + ey * ey
    if L2 < 1e-12:
        return math.hypot(p[0] - a[0], p[1] - a[1])
    t = max(0.0, min(1.0, ((p[0] - a[0]) * ex + (p[1] - a[1]) * ey) / L2))
    return math.hypot(a[0] + t * ex - p[0], a[1] + t * ey - p[1])


def _point_in(p, ring) -> bool:
    x, y = p
    inside = False
    n = len(ring)
    for i in range(n):
        (x1, y1), (x2, y2) = ring[i - 1], ring[i]
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            inside = not inside
    return inside


def _ring_dist(p, ring) -> float:
    return min(_seg_dist(p, ring[i - 1], ring[i]) for i in range(len(ring)))


class _Hosts:
    """Vigas (segmentos do eixo + bw) e lajes (contornos) da planta gerada, em cm."""

    def __init__(self, doc: LdfDocument):
        self.beams: dict[str, list[tuple[tuple, tuple, float]]] = {}
        self.beam_h: dict[str, float] = {}                 # m, maior altura da viga (parede sobre a viga)
        for name, g in doc.beams.items():
            dims = doc.beam_dims.get(name)
            widths = [s.width_cm for s in dims.sections] if dims and dims.sections else [0.0]
            depths = [s.depth_cm for s in dims.sections] if dims and dims.sections else [0.0]
            segs = []
            for k in range(len(g.axis) - 1):
                a, b = doc.nodes.get(g.axis[k].node), doc.nodes.get(g.axis[k + 1].node)
                if a is None or b is None:
                    continue
                segs.append((a, b, widths[min(k, len(widths) - 1)]))
            self.beams[name] = segs
            self.beam_h[name] = max(depths) / 100.0
        self.slabs: dict[str, list[tuple[float, float]]] = {}
        for name, s in doc.slabs.items():
            ring = [doc.nodes[v.node] for v in s.vertices if v.node in doc.nodes]
            if len(ring) >= 3:
                self.slabs[name] = ring

    def beam_for_line(self, p, q) -> tuple[str, list[tuple[float, float]]] | None:
        """Regra do FXEXTME (cargas._linear_em_viga): paralela (seno <= 0,02), afastamento <= bw/2 e cobertura
        projetada > 0,5 do comprimento da linha; a viga de maior cobertura vence. Devolve a viga e os trechos da
        linha (cm, a partir de p) que ficam sobre ela: o TQS so grava a carga onde ha trecho da viga (EX_URBAN
        Garagem3, V14: linha de 280 a 846 cm gravada em 280-490 e 710-841)."""
        dx, dy = q[0] - p[0], q[1] - p[1]
        Ld = math.hypot(dx, dy)
        if Ld < 1e-6:
            return None
        ux, uy = dx / Ld, dy / Ld
        best = None
        for name, segs in self.beams.items():
            pieces = []
            for a, b, bw in segs:
                ex, ey = b[0] - a[0], b[1] - a[1]
                Le = math.hypot(ex, ey)
                if Le <= 0 or abs((ex * uy - ey * ux) / Le) > 0.02:
                    continue
                d = min(_seg_dist(p, a, b), _seg_dist(q, a, b), _seg_dist(a, p, q), _seg_dist(b, p, q))
                if d > bw / 2 + 0.1:
                    continue
                s0 = (a[0] - p[0]) * ux + (a[1] - p[1]) * uy
                s1 = (b[0] - p[0]) * ux + (b[1] - p[1]) * uy
                lo, hi = max(0.0, min(s0, s1)), min(Ld, max(s0, s1))
                if hi - lo > 1e-4:
                    pieces.append((lo, hi))
            pieces.sort()
            merged: list[list[float]] = []
            for lo, hi in pieces:
                if merged and lo <= merged[-1][1] + 1.0:          # emenda de trechos (ate 1 cm)
                    merged[-1][1] = max(merged[-1][1], hi)
                else:
                    merged.append([lo, hi])
            cov = sum(hi - lo for lo, hi in merged)
            if cov > 0.5 * Ld and (best is None or cov > best[0]):
                best = (cov, name, [(lo, hi) for lo, hi in merged])
        return (best[1], best[2]) if best else None

    def slab_at(self, p, tol: float = 1.0) -> str | None:
        for name, ring in self.slabs.items():
            if _point_in(p, ring):
                return name
        near = min(((_ring_dist(p, r), n) for n, r in self.slabs.items()), default=None)
        return near[1] if near and near[0] <= tol else None

    def slab_containing(self, p) -> str | None:
        """Laje que contem o ponto; se varias (sobrepostas), a de menor area."""
        inside = [(abs(sum(r[i - 1][0] * r[i][1] - r[i][0] * r[i - 1][1] for i in range(len(r)))), n)
                  for n, r in self.slabs.items() if _point_in(p, r)]
        return min(inside)[1] if inside else None

    def slab_for_polygon(self, poly) -> str | None:
        try:
            from shapely.geometry import Polygon
            P = Polygon(poly).buffer(0)
            best = None
            for name, ring in self.slabs.items():
                inter = P.intersection(Polygon(ring).buffer(0)).area
                if inter > 1e-6 and (best is None or inter > best[0]):
                    best = (inter, name)
            if best:
                return best[1]
        except Exception:  # noqa: BLE001 - geometria degenerada: cai no centroide
            pass
        cx = sum(x for x, _ in poly) / len(poly)
        cy = sum(y for _, y in poly) / len(poly)
        return self.slab_at((cx, cy), tol=50.0)


def _minus_columns(p, q, pieces, columns) -> list[tuple[float, float]]:
    """Trechos (cm ao longo de p->q) fora dos pilares: o TQS nao grava carga linear de viga sobre o pilar
    (EX_URBAN Garagem3, V14 x P9 220x28: carga em 280-490 e 710-841)."""
    if not columns:
        return pieces
    from shapely.geometry import LineString
    from shapely.ops import unary_union
    L = math.hypot(q[0] - p[0], q[1] - p[1])
    ux, uy = (q[0] - p[0]) / L, (q[1] - p[1]) / L
    cols = unary_union(columns)
    out = []
    for lo, hi in pieces:
        seg = LineString([(p[0] + ux * lo, p[1] + uy * lo), (p[0] + ux * hi, p[1] + uy * hi)])
        rest = seg.difference(cols)
        for g in getattr(rest, "geoms", [rest]):
            if g.is_empty or g.length < 0.1:
                continue
            ss = [(c[0] - p[0]) * ux + (c[1] - p[1]) * uy for c in g.coords]
            out.append((max(0.0, min(ss)), min(L, max(ss))))
    return sorted(out)


def plan_loads(doc: LdfDocument, dat: dict, tabcar: dict, diag: DiagnosticCollector,
               plan: str, columns=(), pd_above: float = 0.0,
               rede=None) -> tuple[tuple[LdfLoadCase, ...], dict[int, tuple[float, float]]]:
    """Casos 1/3/4 (formato da secao CARGAS do LDF) dos objetos de carga do DAT da planta. ``columns``:
    contornos dos pilares da planta (cm, shapely), para descontar a carga linear de viga sobre eles.
    ``pd_above`` (m): P.D. do piso acima do 1o piso da planta; parede da TABCAR com P.D. = 0 no DAT tem altura
    pd_above - h do elemento que a recebe (viga ou laje), regra PAREDE-ALTURA-PD-001 do pacote (LAGOM B4 7oPAV:
    "'CI14_190' PERM * 2.72"); sem isso a carga saia 0.
    ``rede``: rede LDF do FXEXTME (rede_ldf.rede_da_planta) para o dono da carga por area (viga ou laje, pelo
    centroide; cargas_area_fxextme). Sem ela, ARE na laje de maior sobreposicao."""
    from .edificio_dat.cargas import _h_laje_m, valor_carga, valor_parede_sem_pd
    slab_h = {_name(l, "L"): _h_laje_m(l) for l in dat.get("objetos", {}).get(2, [])}
    O = dat.get("objetos", {})
    hosts = _Hosts(doc)
    nodes: dict[int, tuple[float, float]] = {}
    next_node = [max(doc.nodes, default=0) + 1]

    def node(pt) -> int:
        n = next_node[0]
        next_node[0] += 1
        nodes[n] = (round(pt[0], 4), round(pt[1], 4))
        return n

    per_case: dict[int, list[LdfLoadItem]] = {1: [], 3: [], 4: []}

    def put(kind, elem, carga, nodes_=(), region=None, h_host=None, scale=1.0):
        if h_host is not None and pd_above:
            (vp, wp), (va, wa) = (valor_parede_sem_pd(carga, c, tabcar) for c in ("cperm", "cacid"))
            hw = max(pd_above - h_host, 0.0)
            vp, va = vp + wp * hw, va + wa * hw
        else:
            vp = valor_carga(carga, "cperm", tabcar)
            va = valor_carga(carga, "cacid", tabcar)
        vp, va = vp * scale, va * scale
        for case, v in ((1, vp + va), (3, vp), (4, va)):
            if abs(v) > 1e-9:
                per_case[case].append(LdfLoadItem(elem, kind, v, tuple(nodes_), region))

    lost = 0
    for laj in O.get(2, []):
        name = _name(laj, "L")
        if name in doc.slabs:
            put("ADI", name, laj.get("cargalaj"), h_host=slab_h.get(name, 0.0))
    # carga adicional (CCarAdi): ADI na laje que contem o ponto, a de menor area se houver sobreposicao (cargas.py
    # do pacote; ABC VITREO Mesa_Polias: "L7 ADI 'CONCRE10' ACID" alem da carga propria da laje)
    for ad in O.get(19, []):
        host = hosts.slab_containing(tuple(ad["pt"]))
        if host is None:
            lost += 1
            continue
        put("ADI", host, ad.get("carga"))
    for vig in O.get(0, []):
        name = _name(vig, "V")
        if name in doc.beams:
            # parede com P.D. = 0 tambem na carga da viga (o pacote nao trata; o TQS sim: ABC VITREO Res_Sup,
            # "V1 DIS 'BLOC14R3' PERM * 2.88")
            put("DIS", name, vig.get("cargavig"), h_host=hosts.beam_h.get(name, 0.0))
    for cl in O.get(16, []):
        p, q = tuple(cl["pt1"]), tuple(cl["pt2"])
        if math.hypot(q[0] - p[0], q[1] - p[1]) < 1e-3:
            continue
        on_beam = hosts.beam_for_line(p, q)
        if on_beam:
            name, pieces = on_beam
            pieces = _minus_columns(p, q, pieces, columns)
            L = math.hypot(q[0] - p[0], q[1] - p[1])
            ux, uy = (q[0] - p[0]) / L, (q[1] - p[1]) / L
            for lo, hi in pieces:
                a = p if lo < 1e-3 else (p[0] + ux * lo, p[1] + uy * lo)
                b = q if hi > L - 1e-3 else (p[0] + ux * hi, p[1] + uy * hi)
                put("DIP", name, cl.get("carga"), (node(a), node(b)), h_host=hosts.beam_h.get(name, 0.0))
            continue
        host = hosts.slab_at(((p[0] + q[0]) / 2, (p[1] + q[1]) / 2))
        if host is None:
            lost += 1
            continue
        put("DIP", host, cl.get("carga"), (node(p), node(q)), h_host=slab_h.get(host, 0.0))
    beam_by_id = {v.get("identobj"): _name(v, "V") for v in O.get(0, [])}
    slab_by_id = {l.get("identobj"): _name(l, "L") for l in O.get(2, [])}
    no_owner = 0
    for ca in O.get(17, []):
        raw = [tuple(x) for x in ca.get("polig") or []]
        poly = raw[:-1] if len(raw) > 1 and raw[0] == raw[-1] else raw
        if len(poly) < 3:
            continue
        owner = None
        if rede is not None:
            from .edificio_dat.cargas_area_fxextme import dono_carga_area, trecho_na_viga
            closed = [list(p) for p in poly] + [list(poly[0])]
            owner = dono_carga_area(rede, dat, closed, int(ca.get("ipisoaux") or 0))
            if owner is None:
                no_owner += 1
        if owner and owner[0] == "viga" and beam_by_id.get(owner[1]) in doc.beams:
            # viga dona (FXEXTME 0x1400290b0): "V<n> DIP i j q*|A|/L" no trecho do eixo entre as projecoes extremas
            # dos vertices (ABC VITREO Infraest, V213: 'JARDIM50' PERM*0.75)
            cad, L = trecho_na_viga(rede, owner[1], closed)
            if not cad or L <= 0:
                lost += 1
                continue
            A = abs(sum(poly[i - 1][0] * poly[i][1] - poly[i][0] * poly[i - 1][1] for i in range(len(poly)))) / 2
            name = beam_by_id[owner[1]]
            for a, b in zip(cad, cad[1:]):
                if math.hypot(b[0] - a[0], b[1] - a[1]) > 1e-6:
                    put("DIP", name, ca.get("carga"), (node(a), node(b)), scale=A / L / 100.0)
            continue
        host = slab_by_id.get(owner[1]) if owner and owner[0] == "laje" else None
        if host not in doc.slabs:
            host = hosts.slab_for_polygon(poly)
        if host is None:
            lost += 1
            continue
        put("ARE", host, ca.get("carga"), region=tuple(poly))
    if no_owner:
        diag.warning("DAT-W-AREA-LOAD-OWNER", f"{plan}: {no_owner} cargas por area sem viga nem laje dona pela regra "
                     "do TQS (o TQS acusa erro); aplicadas na laje de maior sobreposicao", Source.PARSER)
    if lost:
        diag.warning("DAT-W-LOAD-UNPLACED", f"{plan}: {lost} cargas lineares/por area/adicionais do DAT fora de viga e de laje: "
                     "nao exportadas", Source.PARSER)
    n_con = len(O.get(15, []))
    if n_con:
        diag.info("DAT-I-LOAD-SKIPPED", f"{plan}: {n_con} cargas concentradas do DAT nao exportadas (o conversor nao "
                  "exporta cargas concentradas)", Source.PARSER)
    desc = {1: "Todas permanentes e acidentais", 3: "Cargas permanentes", 4: "Cargas acidentais"}
    return tuple(LdfLoadCase(c, desc[c], tuple(per_case[c])) for c in (1, 3, 4)), nodes


def _steel_beam_dims(dat: dict, raiz_dat: dict) -> int:
    """Viga de secao nao parametrica (perfil do catalogo, geovig.secaonp, b = h = 0 no DAT): b = bf e h = d do
    catalogo da raiz (objeto 22, dims [tw, d, bf, tf, ...]), como o TQS grava no LDF (EX_FLAMBOYANT 14oPAV, V26
    'W 610 x 217,0' -> 32.8 x 62.8). Sem isso o gerador escreve 0 x 0 e a viga nao e exportada. Devolve quantas."""
    cat = {}
    for c in raiz_dat.get("objetos", {}).get(22, []):
        for sec in c.get("secoes") or []:
            dims = sec.get("dims") or []
            if len(dims) >= 3 and dims[1] > 0 and dims[2] > 0:
                cat[sec.get("nome")] = (float(dims[2]), float(dims[1]))
    n = 0
    for v in dat.get("objetos", {}).get(0, []):
        for g in [v.get("geovig")] + [no.get("geovig") for no in v.get("nos") or []]:
            if g and not g.get("b") and not g.get("h") and g.get("secaonp") in cat:
                g["b"], g["h"] = cat[g["secaonp"]]
                n += 1
    return n


class DatBuilding:
    """Le o EDIFICIO.DAT/BDE uma vez e gera as plantas sob demanda (cache por processo)."""

    def __init__(self, root: Path | str):
        from .edificio_dat.cadastro_bde import ler_cadastro_bde
        from .edificio_dat.laminas_fxextme import gerador_laminas
        from .edificio_dat.leitor import ler_dat
        from .edificio_dat.sombra_niveis import pisos_bde
        from .edificio_dat.sombra_pilares import ordem_plantas
        from .edificio_dat.tabcar import ler_tabcar
        self.root = Path(root)
        for f in (DAT, BDE):
            if not (self.root / f).is_file():
                raise DatSourceError(f"{f} nao encontrado na pasta do edificio ({self.root})")
        self.cadastro = ler_cadastro_bde(self.root / BDE)
        self.raiz_dat = ler_dat(self.root / DAT)
        self.ordem = ordem_plantas(self.cadastro)
        self.pisos = pisos_bde(self.root, self.cadastro)
        tab = self.root / "TABCAR.DAT"
        self.tabcar = ler_tabcar(tab) if tab.is_file() else {}
        self._laminas = gerador_laminas(self.root)
        self._plans: dict[str, DatPlan] = {}
        self._lock = threading.Lock()

    @property
    def plan_names(self) -> list[str]:
        return [p.nome for p in self.cadastro.plantas]

    def plan(self, name: str) -> DatPlan:
        with self._lock:
            if name not in self._plans:
                self._plans[name] = self._build(name)
            return self._plans[name]

    def _build(self, name: str) -> DatPlan:
        from .edificio_dat.leitor import ler_dat
        from .edificio_dat.pasta_plantas import gerar_ldf_planta
        from .edificio_dat.sombra_niveis import texto_lst
        planta = next(p for p in self.cadastro.plantas if p.nome == name)
        folder = self.root / name
        dat_path = folder / DAT
        if not dat_path.is_file():
            raise DatSourceError(f"Planta {name}: {DAT} nao encontrado em {folder}")
        dat = ler_dat(dat_path)
        _steel_beam_dims(dat, self.raiz_dat)
        texto, _pil, _vig, _laj, info = gerar_ldf_planta(self.root, self.raiz_dat, dat, planta, self.ordem,
                                                         laminas=self._laminas)
        header = (f"$     Pasta {folder}\n"
                  f"$     Pavimento {name}       Projeto {planta.projeto}\n"
                  f"$     Edificio  {self.cadastro.nome or self.root.name}       Projeto 1\n"
                  f"$     Gerado do EDIFICIO.DAT/BDE\n")
        ldf = parse_ldf_text(header + texto, str(dat_path))
        diag = DiagnosticCollector()
        from .edificio_dat.rede_ldf import pilares_planta_cm
        columns = list(pilares_planta_cm(self.raiz_dat, name, self.ordem).values())
        pd = {p.numero: p.pe_direito_m for ps in self.pisos.values() for p in ps}
        n0 = (planta.pisos or (planta.primeiro_piso,))[0]
        pd_above = float(pd.get(n0 + 1) or pd.get(n0) or 0.0)       # grelha._pd_piso_acima do pacote
        rede = None
        if dat.get("objetos", {}).get(17):
            from .edificio_dat.rede_ldf import rede_da_planta, tolerancia_desfor
            try:
                nasc: dict = {}
                rede = rede_da_planta(dat, pilares_planta_cm(self.raiz_dat, name, self.ordem, nasc, {}), nasc,
                                      tolerancia_desfor(self.root))
            except Exception as exc:  # noqa: BLE001 - sem rede: ARE pela maior sobreposicao, com aviso
                diag.warning("DAT-W-AREA-LOAD-REDE", f"{name}: rede do FXEXTME nao montada ({exc}); cargas por area "
                             "na laje de maior sobreposicao", Source.PARSER)
        cases, extra = plan_loads(ldf, dat, self.tabcar, diag, name, columns, pd_above, rede)
        incl = [v for v in self.raiz_dat.get("objetos", {}).get(0, [])
                if (v.get("inclinado") or {}).get("plasup") == name or (v.get("inclinado") or {}).get("plainf") == name]
        if incl:
            # vigas inclinadas entre plantas (DAT da raiz, CInfo3D; no LDF do TQS: V8xxx 'VRn' EIXO PSUP/PINF)
            diag.warning("DAT-W-INCLINED-BEAM", f"{name}: {len(incl)} vigas inclinadas entre plantas (EDIFICIO.DAT da "
                         "raiz) ainda nao geradas a partir do DAT: nao exportadas", Source.PARSER)
        ldf = replace(ldf, nodes={**ldf.nodes, **extra}, load_cases=cases,
                      diagnostics=ldf.diagnostics + diag.as_tuple())
        lst = parse_lst_text(texto_lst(name, self.pisos[name], projeto=planta.projeto), str(self.root / BDE))
        # cota e P.D. exatos do BDE (o texto do LST tem 2 casas: P.D. 2,625 viraria 2,63; BLUE VIEW)
        exact = {p.numero: p for p in self.pisos[name]}
        lst = replace(lst, stories=tuple(
            replace(s, elevation_m=exact[s.index].cota_m, height_m=exact[s.index].pe_direito_m) if s.index in exact
            else s for s in lst.stories))
        info = {**info, "pisos": len(self.pisos[name])}
        return DatPlan(name, folder, dat_path, ldf, lst, planta.fundacao, info)


_CACHE: dict[tuple, DatBuilding] = {}
_CACHE_LOCK = threading.Lock()


def _signature(root: Path) -> tuple:
    sig = [str(root.resolve()).lower()]
    for f in sorted(root.glob("*/" + DAT)) + [root / DAT, root / BDE, root / "TABCAR.DAT"]:
        if f.is_file():
            st = f.stat()
            sig.append((str(f), st.st_size, st.st_mtime_ns))
    return tuple(sig)


def open_building(root: Path | str) -> DatBuilding:
    """DatBuilding em cache enquanto nenhum DAT/BDE/TABCAR mudar (varredura e conversao no mesmo processo)."""
    root = Path(root)
    key = _signature(root)
    with _CACHE_LOCK:
        if key not in _CACHE:
            for k in [k for k in _CACHE if k[0] == key[0]]:
                del _CACHE[k]
            _CACHE[key] = DatBuilding(root)
        return _CACHE[key]
