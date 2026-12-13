"""Tolerancias e politicas de modelagem (carregadas de config/default.toml)."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parents[3] / "config" / "default.toml"


@dataclass(frozen=True, slots=True)
class Tolerances:
    coordinate_cluster: float = 0.005
    rounding_decimals: int = 2
    node_merge: float = 0.005
    beam_column_snap: float = 0.010
    max_end_extension: float = 0.35
    length_change_warning: float = 0.010
    area_check_relative: float = 0.02
    wall_end_snap: float = 0.15           # viga a menos disto da ponta da parede vai para a ponta (regra C)
    min_opening_area: float = 0.05        # reentrancia menor que isto e simplesmente preenchida
    trim_wall_stub_max: float = 0.15      # toco terminal de parede sem no, menor que isto, e eliminado
    slab_dent_flatten_max: float = 0.20   # degrau de bordo livre menor que isto e achatado (laje cresce)


@dataclass(frozen=True, slots=True)
class ModelingPolicy:
    wall_aspect_ratio: float = 3.0
    polygon_always_wall: bool = True
    ignore_vertical_offsets: bool = True
    stair_area_type: str = "membrane"
    slab_area_type: str = "shell-thin"
    include_load_only_nodes: bool = False
    units: str = "kN_m"
    keep_tqs_origin: bool = True
    pier_leg_merge_max: float = 0.70       # perna <= isto entra no pier da perna principal (GPB/GPA: 0,64 junta, 0,80 nao)
    release_wall_angle: float = 45.0       # viga chegando em parede a mais disto do plano da parede -> articulada
    collinear_angle_tol: float = 10.0      # viga sobre viga com angulo <= isto e continuacao colinear (continua)
    wall_to_wall_continuous: bool = False  # 10 modelos (2026-12-13): parede-parede perpendicular articulada em 80%
    wall_release_if_continuous: bool = True   # False: viga que cruza/segue colinear nao articula na parede (testado: 80% x 82%)
    lb_span_depth_max: float = 3.0         # LB (viga de ligacao entre paredes): vao livre / altura < isto (ACI 318)
    shell_beam_min_depth: float = 2.00     # (1,95 pegava as 40x195 do tipo do CNA, que o escritorio deixa como barra) viga com h >= isto (ou titulo OUT...) vira parede "-CR" (outrigger/LB em casca)
    outrigger_wall_divisions: int = 3      # pavimento com viga-parede: paredes divididas em >= n faixas na vertical
    wall_vertical_divisions: int = 1       # demais pavimentos: 1 = pe-direito inteiro (padrao do escritorio)
    level_merge: float = 0.30              # niveis de divisao mais proximos que isto sao unificados
    orthogonalize: bool = True             # viga pouco inclinada vira reta movendo pilar-frame/no (log por elemento)
    ortho_max_angle: float = 6.0           # graus: desvio maximo de X/Y para endireitar
    ortho_max_move: float = 0.40
    ortho_flatten_sag: float = 0.30      # viga de fachada quase reta (flecha <= isto, m): endireitada como reta
    axis_snap: bool = True                 # vigas/pilares/paredes quase colineares -> eixo comum (log por elemento)
    axis_snap_max: float = 0.40            # m: distancia transversal maxima para juntar no mesmo eixo
    axis_snap_beams: float = 0.20          # m: viga x viga em sequencia (dente) no mesmo eixo
    axis_snap_wall_move: float = 0.25      # m: movimento maximo de parede (mais invasivo que pilar)
    axis_snap_gap: float = 0.60            # m: folga maxima entre corridas de viga em sequencia
    axis_snap_walls: bool = True           # parede pode andar (rigida, sem encurtar) para o eixo comum
    masonry_min_density: float = 0.5    # kN/m2: laje com menos alvenaria que isso fica so com a permanente padrao           # m: deslocamento maximo de no/pilar (mover e melhor que reduzir secao)
    slab_subdivision: str = "office"       # office: divide em toda viga/parede interna e em quadrilateros
                                           # (cantos reentrantes); none: contorno do TQS inteiro
    slab_max_convex_vertices: int = 0      # >0: painel convexo com mais vertices e dividido por diagonal
    slab_reflex_cuts: str = "alignment"    # alignment: canto reentrante so corta no prolongamento de viga/parede;
                                           # all: tambem borda/vertice a vertice (paineis so quadrilateros)
    slab_max_vertices: int = 8             # painel ate 8 vertices; acima divide por reta X/Y (Gabriel 2026-12-13)
    slab_inclined_cuts: str = "support"    # support: corte inclinado so sobre viga/parede inclinada (sem diagonal)
    slab_jog_max: float = 0.50             # degrau do contorno ate isto e achatado sobre a linha do apoio
    slab_min_piece_area: float = 0.30      # m2: corte que gera painel menor e descartado
    slab_min_piece_width: float = 0.20     # m: largura media minima (2A/P) de um painel
    opening_min_area: float = 0.05         # m2: furo de laje menor que isto (passagem de tubo) e ignorado
    merge_triangular_slabs: bool = True    # painel triangular (proibido em casca) e fundido com o vizinho que divide um lado
    core_slab_membrane: bool = True        # laje toda cercada por paredes (nucleo) -> Membrane (confirmar em planta)
    core_slab_max_area: float = 70.0       # m2 (membranas dos modelos do escritorio: mediana 6-11, max 66)
    core_slab_min_wall_fraction: float = 0.5   # parcela do perimetro sobre eixo de parede
    core_slab_max_open_edge: float = 3.0   # cada trecho de bordo fora de parede (verga/porta/shaft) <= isto (m)
    wall_sliver_warn: float = 0.10
    wall_cut_min_spacing: float = 0.25     # corte vindo de outro piso so entra a >= isto de outro corte         # painel de parede menor que isto (apos cortes) gera aviso
    wall_opening_merge_max: float = 1.0    # laminas colineares separadas por vao <= isto sao unidas (furo)
    absorb_offset_slabs: bool = True       # lajes rebaixadas/balanco que compartilham bordo livre entram na laje-mae
    simplify_slab_outlines: bool = True    # reentrancias de bordo livre -> contorno reto + abertura
    openings: str = "opening"              # "opening" = area OPENING no ETABS; "fill" = preenche sem abertura


@dataclass(frozen=True, slots=True)
class GridNaming:
    x_style: str = "letters"                # letters (A, B, ...) | numbers | prefix
    y_style: str = "numbers"                # numbers (1, 2, ...) | letters | prefix
    x_prefix: str = "X"
    y_prefix: str = "Y"
    start_index: int = 1
    secondary_grids_from_beams: bool = False
    grids_at_frame_columns: bool = True     # pilar-frame gera grid X e Y pelo centroide
    boundary_tolerance: float = 0.25        # grid de extremo so e criado se o ultimo estiver a mais que isto
                                            # (0,25 m ignora a meia-espessura tipica de parede/viga)


@dataclass(frozen=True, slots=True)
class EtabsOptions:
    version: str = "23.2.0"
    decimal_separator: str = ","          # o ETABS grava/le o E2K com o separador do Windows (pt-BR: virgula)
    default_material: str = "C40"         # fck de vigas/lajes nao esta no LDF/LST (UNKNOWN)
    concrete_unit_weight: float = 25.0    # kN/m3
    beam_cardinal_point: int = 8          # 8 = topo-centro (padrao do ETABS); 5 = centroide
    apply_releases: bool = False          # ARE/ARD do TQS tambem viram releases (somados as regras do escritorio)
    release_rules: str = "office"         # office: viga sobre viga e chegada em parede > 45 graus (M2+M3, nunca T);
                                          # tqs: so ARE/ARD; none: nenhum release
    assign_piers: bool = True             # paineis de parede recebem PIER "<nome do pilar>"
    split_walls_at_nodes: bool = True     # divide os paineis nos nos de viga/laje sobre o eixo (juntas explicitas)
    base_restraint: str = "UX UY UZ"      # padrao do escritorio: rotulado (111000); engastado = "UX UY UZ RX RY RZ"
    english_story_names: bool = True      # "<n>-<ABREV>" (tabela PT->EN); False = "<n>-<titulo do TQS>"
    story_name_table: dict[str, str] = field(default_factory=dict)    # regex (titulo normalizado) -> modelo, antes da padrao
    story_name_overrides: dict[str, str] = field(default_factory=dict)  # "<indice do piso>" -> nome final
    base_story_name: str = "BASE"
    grid_system: str = "G1"
    floor_mesh_max: float = 1.0
    wall_mesh_max: float = 1.0
    company: str = ""
    export_loads: bool = True             # cargas de uso: ADI de laje e DIS de viga (casos 3 e 4 do LDF)
    include_columns: bool = True          # selecao de elementos a importar
    include_beams: bool = True
    include_slabs: bool = True
    e_overrides: dict[str, float] = field(default_factory=dict)   # classe -> E adotado (MPa); vence CONCRETO.DAT/NBR
    tf_to_kn: float = 10.0               # convencao do TQS e do escritorio (1 tf = 10 kN)
    pattern_dead_extra: str = "SDL"       # caso 3 (permanentes) -> Super Dead
    pattern_live: str = "RLIVE"           # caso 4 (acidentais)  -> Reducible Live (convencao do escritorio)
    pattern_live_type: str = "Reducible Live"
    mass_live_factor: float = 0.25
    office_modifiers: bool = True         # modificadores de secao do escritorio (10 modelos, 2026-12-13)
    beam_i2_mod: float = 0.5              # vigas: I22 (6 de 10 modelos; NT/CNA/GT/NF usam 1,0)
    beam_i3_mod: float = 0.5              # vigas: I33 (10 de 10)
    slab_fm_mod: float = 0.5              # laje ShellThin e parede -CR: f11..m12
    membrane_mod: float = 0.1             # laje Membrane (nucleo): f, m e v
    diaphragm: str = "SRD"                # diafragma semirrigido em todas as lajes ("" = nenhum)
    pattern_live_nr: str = "LIVE"         # acidental >= live_nr_min (areas comuns, 3 kN/m2) -> Live (nao redutivel)
    live_nr_min: float = 2.5              # kN/m2 (NT, GPB: 3,0 em LIVE; 1,4-1,5 dos apartamentos em RLIVE)
    pattern_facade: str = "FACADE"        # carga linear em viga de borda (fachada); "" = fica no SDL
    facade_probe: float = 1.5             # m: viga e de fachada se a 1,5 m de um lado nao ha laje
    template_path: str = ""               # .e2k de referencia: definicoes, casos e combinacoes do escritorio
    template_definitions: bool = True     # materiais, secoes, diafragmas, funcoes e preferencias do template
    template_analysis: bool = True        # load patterns, load cases, mass source e opcoes de analise
    template_combos: bool = True          # combinacoes de carga
    origin_at_min_corner: bool = True     # translada o modelo para que (0,0) seja o canto inferior esquerdo
    bounding_grids: bool = True           # garante grid nos extremos do perimetro (inclui vigas e lajes)


@dataclass(frozen=True, slots=True)
class Config:
    tolerances: Tolerances = Tolerances()
    policy: ModelingPolicy = ModelingPolicy()
    grids: GridNaming = GridNaming()
    etabs: EtabsOptions = EtabsOptions()
    source: str = "<defaults>"


def _build(cls, data: dict[str, Any]):
    names = {f.name for f in fields(cls)}
    unknown = set(data) - names
    if unknown:
        raise ValueError(f"Chaves desconhecidas em [{cls.__name__}]: {sorted(unknown)}")
    return cls(**data)


def load_config(path: Path | str | None = None) -> Config:
    p = Path(path) if path else DEFAULT_CONFIG_PATH
    if not p.exists():
        return Config()
    with open(p, "rb") as fh:
        raw = tomllib.load(fh)
    return Config(
        tolerances=_build(Tolerances, raw.get("tolerances", {})),
        policy=_build(ModelingPolicy, raw.get("policy", {})),
        grids=_build(GridNaming, raw.get("grids", {})),
        etabs=_build(EtabsOptions, raw.get("etabs", {})),
        source=str(p),
    )
