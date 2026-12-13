"""Caso de uso 'building': pasta do edificio TQS -> modelo ETABS completo (.e2k).

Fluxo: scan_building -> por planta (da mais baixa para a mais alta): analyze + alinhamento
dos eixos dos pilares a planta de referencia + geometry_engine + avisos do TQS ->
EtabsMapper (objetos definidos uma vez, atribuidos a cada piso que usa a planta, com o
material de cada piso) -> .e2k -> releitura e validacao.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Callable

from ..domain.building import BuildingDefinition, PisoDefinition
from ..domain.config import Config, load_config
from ..domain.diagnostics import Diagnostic, DiagnosticCollector, Level, Source
from ..domain.elements import Column
from ..geometry_engine.prumada import harmonize_prumadas, wall_cut_points
from ..exporters.etabs import EtabsDescription, read_e2k_text, verify_export, write_e2k_text
from ..exporters.etabs.mapping import EtabsMapper, ascii_name
from ..geometry_engine import run_engine
from ..geometry_engine.common import fmt
from ..geometry_engine.multi_story import (align_columns_to_reference, lock_columns, thinnest_reference,
                                          translate_column)
from ..importers.tqs.building import scan_building
from .analyze import analyze
from .comparison import compare
from .normalize import NormalizationResult, format_audit_report
from .tqs_warnings import map_tqs_warnings


@dataclass(frozen=True, slots=True)
class PlanResult:
    tag: str
    normalization: NormalizationResult
    stories: tuple[str, ...]
    aligned: int


@dataclass(frozen=True, slots=True)
class BuildingResult:
    definition: BuildingDefinition
    plans: dict[str, PlanResult]
    description: EtabsDescription
    e2k_text: str
    output_path: Path | None
    diagnostics: tuple[Diagnostic, ...]

    @property
    def has_errors(self) -> bool:
        return (any(d.level == Level.ERROR for d in self.definition.diagnostics)
                or any(d.level == Level.ERROR for d in self.diagnostics)
                or any(p.normalization.engine.has_errors for p in self.plans.values()))


def convert_building(folder: Path | str, output: Path | str | None, config: Config | None = None) -> BuildingResult:
    config = config or load_config()
    return convert_building_definition(scan_building(folder, config), output, config)


def convert_building_definition(bd: BuildingDefinition, output: Path | str | None,
                                config: Config | None = None,
                                progress: Callable[[float, str], None] | None = None) -> BuildingResult:
    """Converte uma definicao de edificio (possivelmente editada pelo usuario) em .e2k.
    `progress(fracao, texto)` e chamado a cada planta/etapa (UI)."""
    config = config or load_config()
    report = progress or (lambda f, t: None)
    if not bd.pisos:
        raise ValueError(f"Nenhum pavimento encontrado em {bd.folder}: cada pasta de planta precisa do par "
                         "<planta>.LDF + <planta>.LST com a tabela 'Definicao de Pisos'. Se a pasta informada "
                         "for a pasta-mae, use a pasta do edificio (a que contem as subpastas das plantas).")
    plans: dict[str, PlanResult] = {}
    reference: dict[str, Column] = {}      # pilar -> coluna (com eixos) de referencia da prumada (secao mais fina)
    col_diag = DiagnosticCollector()        # decisoes por prumada (log)

    # ordem de processamento: planta de fundacao, depois plantas na ordem dos pisos
    order: list[str] = []
    if bd.base_plan_tag:
        order.append(bd.base_plan_tag)
    for piso in bd.pisos:
        if piso.plan_tag not in order:
            order.append(piso.plan_tag)

    # 1a passada: leitura de todas as plantas; eixo de referencia de cada prumada = secao de MENOR espessura
    # (Gabriel 2026-12-13: espessuras variam na prumada; no ETABS o eixo e unico, o da secao mais fina)
    analyses = {}
    for i, tag in enumerate(order):
        plan = bd.plans[tag]
        report(0.05 + 0.15 * i / max(len(order), 1), f"Planta {tag}: lendo")
        analyses[tag] = analyze(plan.ldf_path, plan.lst_path, config)
    reference.update(thinnest_reference({t: analyses[t].model for t in order if not bd.plans[t].is_base}, config))

    # 2a passada (votacao): cada planta propoe o movimento dos pilares/paredes (ortogonalizacao, eixo comum);
    # vale para a prumada inteira o movimento com mais pisos a favor (a geometria do tipo manda, nao a da
    # garagem). Depois todas as plantas sao refeitas com os pilares travados: as vigas vao ate eles.
    votes: dict[str, dict[tuple[float, float], int]] = {}
    n_st = {t: max(1, sum(1 for p in bd.pisos if p.plan_tag == t)) for t in order}
    for i, tag in enumerate(order):
        if bd.plans[tag].is_base:
            continue
        report(0.2 + 0.2 * i / max(len(order), 1), f"Planta {tag}: propondo alinhamento de pilares")
        m0 = align_columns_to_reference(analyses[tag].model, reference, config).model
        e0 = run_engine(m0, config).model
        for cid, col in e0.columns.items():
            if cid not in reference or cid not in m0.columns:
                continue
            b = m0.columns[cid].centroid
            key = (round(col.centroid.x - b.x, 2), round(col.centroid.y - b.y, 2))
            if max(abs(key[0]), abs(key[1])) < 0.02:      # arredondamento do motor (mm), nao e decisao
                key = (0.0, 0.0)
            votes.setdefault(cid, {}).setdefault(key, 0)
            votes[cid][key] += n_st[tag]
    for cid, vv in votes.items():
        (dx, dy), nv = max(vv.items(), key=lambda kv: (kv[1], -abs(kv[0][0]) - abs(kv[0][1])))
        total = sum(vv.values())
        if (abs(dx) > 1e-6 or abs(dy) > 1e-6) and 2 * nv <= total:
            col_diag.info("PRU-I-COLUMN-KEPT", f"Prumada {cid}: movimento dx={dx:+.2f} dy={dy:+.2f} m proposto por so "
                          f"{nv} de {total} pisos (sem maioria); mantida", Source.ENGINE, refs=(cid,))
            continue
        if abs(dx) > 1e-6 or abs(dy) > 1e-6:
            reference[cid] = translate_column(reference[cid], dx, dy)
            col_diag.info("PRU-I-COLUMN-MOVED", f"Prumada {cid}: movida dx={dx:+.2f} dy={dy:+.2f} m em todos os pisos "
                          f"(proposto por {nv} de {total} pisos; secao mantida)", Source.ENGINE, refs=(cid,))
    decided = set(reference)

    for i, tag in enumerate(order):
        plan = bd.plans[tag]
        report(0.4 + 0.25 * i / max(len(order), 1), f"Planta {tag}: normalizando e alinhando eixos")
        analysis = analyses[tag]
        model = analysis.model
        step = align_columns_to_reference(model, reference, config)
        model = step.model
        model = lock_columns(model, decided)        # posicao decidida pela prumada: o motor nao move
        engine = run_engine(model, config)
        mapped = map_tqs_warnings(analysis.lst, engine.original, engine.model)
        if mapped:
            engine = replace(engine, model=engine.model.with_diagnostics(mapped))
        norm = NormalizationResult(analysis, engine, compare(engine.original, engine.model), config)
        stories = tuple(p.story_name for p in bd.pisos if p.plan_tag == tag)
        plans[tag] = PlanResult(tag, norm, stories, step.stats.get("shifted", 0))
        for cid, col in engine.model.columns.items():
            reference.setdefault(cid, col)   # pilar so da planta de fundacao (sem prumada nas demais)

    # ------------------------------------------------------------ mapeamento
    report(0.7, "Mapeando stories, materiais, secoes e elementos para o ETABS")
    mapper = EtabsMapper(config, bd.name, bd.concrete_catalog)
    mapper.set_base(bd.base_elevation)
    # regras por prumada (toda a prumada parede se algum trecho e parede) e cortes "de fora a fora"
    active = {t: pr.normalization.model for t, pr in plans.items() if not bd.plans[t].is_base}
    active, pru_diag = harmonize_prumadas(active)
    mapper.diag.items.extend(pru_diag.items)
    mapper.diag.items.extend(col_diag.items)
    mapper.set_wall_cuts(wall_cut_points(active, config.tolerances.node_merge))
    first_piso = {t: min((p.index for p in bd.pisos if p.plan_tag == t), default=10**6) for t in plans}
    master_by_plan: dict[str, str] = {}
    story_names: dict[int, str] = {}
    for piso in bd.pisos:
        similar = master_by_plan.get(piso.plan_tag)
        name = mapper.add_story(piso.story_name, piso.elevation, piso.height, similar)
        master_by_plan.setdefault(piso.plan_tag, name)
        story_names[piso.index] = name
    lowest_plan = bd.pisos[0].plan_tag if bd.pisos else None
    for tag in sorted(active, key=lambda t: first_piso[t]):   # de baixo para cima: numeracao de piers estavel
        pisos_of_plan = [p for p in bd.pisos if p.plan_tag == tag]
        if not pisos_of_plan:
            continue
        names = tuple(story_names[p.index] for p in pisos_of_plan)
        mats = {story_names[p.index]: p.materials for p in pisos_of_plan}
        mapper.add_plan(active[tag], names, plan_key=tag, materials_by_story=mats,
                        name_prefix=f"{tag}.", restrain_base=(tag == lowest_plan))
    desc, map_diags = mapper.build()
    report(0.85, "Escrevendo E2K e validando a exportacao")
    label = Path(output).name if output else f"{ascii_name(bd.name)}.e2k"
    text = write_e2k_text(desc, config.etabs, label)
    e2k = read_e2k_text(text, config.etabs.decimal_separator)
    diags: list[Diagnostic] = list(map_diags)
    first = True
    for tag, pr in plans.items():
        if tag not in active or not any(p.plan_tag == tag for p in bd.pisos):
            continue
        diags.extend(verify_export(active[tag], desc, e2k, plan_key=tag, name_prefix=f"{tag}.",
                                   check_counts=first, include_columns=config.etabs.include_columns,
                                   include_beams=config.etabs.include_beams, include_slabs=config.etabs.include_slabs))
        first = False
    out_path = None
    if output:
        out_path = Path(output)
        out_path.write_text(text, encoding="ascii", errors="replace", newline="\r\n")
    return BuildingResult(bd, plans, desc, text, out_path, tuple(diags))


# ------------------------------------------------------------------ relatorio

# codigos que dizem que o elemento do TQS foi incorporado a outro (nao e perda): laje triangular fundida no vizinho,
# laje toda dentro do furo (shaft), viga sobreposta a outra viga no TQS
_INCORPORATED = {"XPT-I-SLAB-MERGED": "laje triangular fundida na laje vizinha",
                 "XPT-I-SLAB-ALL-HOLE": "laje toda dentro do furo (shaft) do TQS",
                 "EXP-W-BEAM-DUPLICATE": "viga sobreposta a outra viga no TQS (fica a outra)",
                 "MERGE-I-BEAM-COLLAPSED": "viga curta com as duas pontas no mesmo no (ligacao pelo no comum)"}
_LEVEL_ORDER = {Level.ERROR: 0, Level.WARNING: 1, Level.INFO: 2}


@dataclass(frozen=True, slots=True)
class NotExported:
    """Elemento do TQS (pilar, viga ou laje de uma planta) que nao tem nenhum objeto no E2K."""
    plan: str
    stories: tuple[str, ...]
    kind: str                 # pilar | viga | laje
    element: str
    incorporated: bool        # True: juntou-se a outro elemento (nao e perda); False: NAO importado (problema)
    reason: str
    code: str


def not_exported(result: BuildingResult) -> list[NotExported]:
    """Pilares, vigas e lajes do TQS sem nenhum objeto no E2K, por planta, com o motivo registrado pelo conversor.
    Gabriel: o elemento com problema nao entra no modelo, mas o usuario precisa saber claramente qual foi."""
    present: dict[str, set[str]] = {}
    for x in list(result.description.frames) + list(result.description.areas):
        tag = x.name.split(".", 1)[0]
        present.setdefault(tag, set()).update({x.source, *str(x.source).replace("+", " ").split()})
    out: list[NotExported] = []
    for tag, pr in result.plans.items():
        if not pr.stories:
            continue                                   # fundacao: nao vai para o ETABS
        m0 = pr.normalization.analysis.model
        m = pr.normalization.engine.model
        diags = [d for d in m.diagnostics] + [d for d in result.diagnostics if d.message.startswith(f"{tag}:")]
        have = present.get(tag, set())
        for kind, coll in (("pilar", m0.columns), ("viga", m0.beams), ("laje", m0.slabs)):
            for eid in coll:
                if eid in have:
                    continue
                # viga cortada sobre parede vira pedacos V4, V4.2, V4.3...: algum pedaco no E2K = viga importada
                if kind == "viga" and any(p.startswith(eid + ".") and p[len(eid) + 1:].isdigit() and p not in coll
                                          for p in have):
                    continue
                own = sorted((d for d in diags if eid in d.refs and not d.code.startswith("EXP-I-LOAD")),
                             key=lambda d: (_LEVEL_ORDER[d.level], d.code not in _INCORPORATED))
                inc = next((d for d in own if d.code in _INCORPORATED), None)
                over_wall = next((d for d in own if d.code == "OVL-I-BEAM-TRIMMED" and "totalmente sobre parede"
                                  in d.message), None)
                absorbed = next((c for c in m.changes if c.element_id == eid and c.step == "absorb_offset_slabs"), None)
                if inc is not None and (not own or own[0].level != Level.ERROR):
                    out.append(NotExported(tag, pr.stories, kind, eid, True, _INCORPORATED[inc.code] + f" - {inc.message}",
                                           inc.code))
                elif over_wall is not None and own[0].level != Level.ERROR:
                    out.append(NotExported(tag, pr.stories, kind, eid, True,
                                           "viga inteira sobre parede (a parede faz o papel da viga)",
                                           over_wall.code))
                elif absorbed is not None:
                    out.append(NotExported(tag, pr.stories, kind, eid, True,
                                           f"laje rebaixada/em balanco {absorbed.after}", "SLAB-I-ABSORBED"))
                elif own:
                    out.append(NotExported(tag, pr.stories, kind, eid, False, own[0].message, own[0].code))
                else:
                    out.append(NotExported(tag, pr.stories, kind, eid, False,
                                           "sem objeto no E2K e sem motivo registrado pelo conversor - verificar",
                                           "EXP-E-NOT-EXPORTED"))
    return out


def format_building_report(result: BuildingResult, verbose: bool = False) -> str:
    bd = result.definition
    out: list[str] = []
    add = out.append
    add("TQS Building")
    add("------------")
    add(f"Edificio: {bd.name}   Pasta: {bd.folder}")
    add(f"Plantas: {len(bd.plans)}   Pisos: {len(bd.pisos)}   Base: {bd.base_elevation:.2f} m"
        f"{' (planta ' + bd.base_plan_tag + ')' if bd.base_plan_tag else ''}")
    for tag, plan in bd.plans.items():
        pisos = [p.index for p in bd.pisos if p.plan_tag == tag]
        add(f"  {tag:10} {plan.name:20} LDF={Path(plan.ldf_path).name:22} LST={'sim' if plan.lst_path else 'nao':3} "
            f"pisos={pisos if pisos else '(fundacao)'}")
    add("")
    add("Pisos (de baixo para cima)")
    add("--------------------------")
    for p in bd.pisos:
        add(f"  {p.index:2} {p.story_name:16} cota {p.elevation:7.2f}  PD {p.height:5.2f}  planta {p.plan_tag:10} "
            f"pilares {p.materials.get('pilares')}  vigas {p.materials.get('vigas')}  lajes {p.materials.get('lajes')}")
    for k, v in bd.sources.items():
        add(f"  fonte {k}: {v}")
    add("")
    for d in bd.diagnostics:
        if d.level != Level.INFO or verbose:
            add("  " + d.format())
    add("")
    for tag, pr in result.plans.items():
        m = pr.normalization.model
        val = pr.normalization.engine.step("validate_model").stats
        add(f"Plan {tag}: pisos {list(pr.stories) or '(fundacao)'}: {len(m.columns)} pilares, {len(m.beams)} vigas, "
            f"{len(m.slabs)} lajes; eixos alinhados: {pr.aligned}; validacao {val['ERROR']} erros / {val['WARNING']} avisos")
        # log de decisoes de geometria (Gabriel: "pilar movido tanto, viga movida tanto")
        for d in m.diagnostics:
            if d.code in ("ORTHO-I-SUMMARY", "AXIS-I-SUMMARY", "AXIS-I-LINE"):
                add(f"    {d.code}: {d.message}")
        if verbose:
            add(format_audit_report(pr.normalization))
            add("")
    add("")
    add("ETABS generation")
    add("----------------")
    d = result.description
    c = d.counts()
    add(f"Stories: {[s.name for s in d.stories]}")
    add(f"Points: {c['points']}   Frames: {c['frames']} ({c['frame_assignments']} atribuicoes)   "
        f"Areas: {c['walls'] + c['slabs'] + c['openings']} (walls {c['walls']}, slabs {c['slabs']}, openings {c['openings']}; "
        f"{c['area_assignments']} atribuicoes)   Piers: {c['piers']}")
    add(f"Grids: {[g.label + '=' + fmt(g.coordinate) for g in d.grids]}")
    add(f"Materials: {[(m.name, int(m.e_kn_m2 / 1000), m.source) for m in d.materials]}")
    add(f"Frame sections: {[s.name for s in d.frame_sections]}")
    add(f"Shell sections: {[s.name for s in d.shell_sections]}")
    add(f"Restraints at base: {c['restraints']}")
    for note in d.notes:
        add(f"  note: {note}")
    if result.output_path:
        add(f"File: {result.output_path}")
    add("")
    miss = not_exported(result)
    lost = [x for x in miss if not x.incorporated]
    add(f"Elementos do TQS sem objeto no E2K: {len(lost)} NAO importado(s) por problema, "
        f"{len(miss) - len(lost)} incorporado(s) a outro elemento")
    for x in sorted(miss, key=lambda x: (x.incorporated, x.plan, x.kind, x.element)):
        add(f"  {'INCORPORADO' if x.incorporated else 'NAO IMPORTADO'}  {x.plan} {x.kind} {x.element} "
            f"({', '.join(x.stories)}): [{x.code}] {x.reason}")
    add("")
    add("Post-export validation")
    add("----------------------")
    for diag in result.diagnostics:
        if (diag.level != Level.INFO or diag.code.endswith("SUMMARY") or diag.code.startswith("EXP-I-LOAD-")
                or diag.code in ("PRU-I-COLUMN-MOVED", "PRU-I-COLUMN-KEPT") or verbose):
            add("  " + diag.format())
    return "\n".join(out)
