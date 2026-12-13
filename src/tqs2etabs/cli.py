"""CLI: `tqs2etabs building <pasta>` (edificio) e `tqs2etabs analyze|normalize|export <pasta> <planta>`.

Fonte unica: EDIFICIO.DAT/BDE (nenhum LDF/LST do TQS e lido)."""

from __future__ import annotations

import argparse
import sys
from dataclasses import replace
from pathlib import Path

from .application.analyze import format_summary, model_to_json
from .application.building import convert_building, format_building_report
from .application.export import export_normalized, format_export_report
from .application.normalize import format_audit_report, normalize_analysis
from .domain.config import load_config
from .domain.diagnostics import Level


def _plan_analysis(folder: Path, plan: str, config):
    """Planta <plan> do edificio <folder>, lida do EDIFICIO.DAT/BDE (nenhum LDF/LST do TQS)."""
    from .domain.building import PlanDefinition
    from .application.analyze import analyze_plan
    pd = PlanDefinition(plan, plan, str(folder / plan), str(folder / plan / "EDIFICIO.DAT"), str(folder))
    return analyze_plan(pd, config)


def _check_plan(folder: Path, plan: str) -> bool:
    for f in (folder / "EDIFICIO.DAT", folder / "EDIFICIO.BDE", folder / plan / "EDIFICIO.DAT"):
        if not f.exists():
            print(f"Arquivo nao encontrado: {f}", file=sys.stderr)
            return False
    return True


def _with_template(config, template: Path | None):
    """--template <arquivo.e2k> entra na configuracao do exportador."""
    if not template:
        return config
    if not template.exists():
        print(f"Template nao encontrado: {template}", file=sys.stderr)
        raise SystemExit(2)
    return replace(config, etabs=replace(config.etabs, template_path=str(template)))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="tqs2etabs", description="Conversor TQS (EDIFICIO.DAT/BDE) -> ETABS")
    sub = ap.add_subparsers(dest="cmd", required=True)

    an = sub.add_parser("analyze", help="Le uma planta do EDIFICIO.DAT/BDE, monta o modelo intermediario e imprime o resumo")
    an.add_argument("folder", type=Path, help="pasta do edificio (EDIFICIO.DAT e EDIFICIO.BDE)")
    an.add_argument("plan", help="nome da planta (pasta)")
    an.add_argument("--config", type=Path, default=None, help="TOML de configuracao (padrao: config/default.toml)")
    an.add_argument("-v", "--verbose", action="store_true")
    an.add_argument("--json", type=Path, default=None, help="Grava o modelo intermediario em JSON")

    no = sub.add_parser("normalize", help="analyze + motor geometrico; imprime o relatorio de auditoria")
    no.add_argument("folder", type=Path)
    no.add_argument("plan")
    no.add_argument("--config", type=Path, default=None)
    no.add_argument("-v", "--verbose", action="store_true", help="inclui clusters e todos os registros de alteracao")
    no.add_argument("--report", type=Path, default=None, help="grava o relatorio em arquivo texto")
    no.add_argument("--json", type=Path, default=None, help="grava o modelo normalizado em JSON")

    ex = sub.add_parser("export", help="normalize + gera o .e2k de UMA planta e valida o que foi escrito")
    ex.add_argument("folder", type=Path)
    ex.add_argument("plan")
    ex.add_argument("--config", type=Path, default=None)
    ex.add_argument("-o", "--out", type=Path, required=True, help="arquivo .e2k de saida")
    ex.add_argument("--report", type=Path, default=None, help="grava o relatorio completo em arquivo texto")
    ex.add_argument("--template", type=Path, default=None, help=".e2k de referencia: materiais, secoes, casos e "
                    "combinacoes do escritorio")

    bl = sub.add_parser("building", help="pasta do edificio TQS -> modelo ETABS completo (.e2k)")
    bl.add_argument("folder", type=Path)
    bl.add_argument("--config", type=Path, default=None)
    bl.add_argument("-o", "--out", type=Path, required=True, help="arquivo .e2k de saida")
    bl.add_argument("--report", type=Path, default=None)
    bl.add_argument("-v", "--verbose", action="store_true", help="inclui a auditoria de cada planta")
    bl.add_argument("--template", type=Path, default=None, help=".e2k de referencia: materiais, secoes, casos e "
                    "combinacoes do escritorio")

    va = sub.add_parser("validate-etabs", help="gera o .e2k, importa no ETABS (via COM, instancia propria e oculta) "
                        "e confere; opcionalmente compara com o modelo de referencia do escritorio")
    va.add_argument("folder", type=Path)
    va.add_argument("-o", "--out", type=Path, default=None, help="arquivo .e2k gerado (padrao: pasta temporaria)")
    va.add_argument("--reference", type=Path, default=None, help="modelo de referencia (.e2k, .$et, .EDB ou snapshot .json)")
    va.add_argument("--report", type=Path, default=None, help="grava o relatorio Markdown")
    va.add_argument("--snapshots", type=Path, default=None, help="pasta onde gravar os snapshots JSON lidos do ETABS")
    va.add_argument("--etabs-exe", default=None, help="ETABS.exe a usar (padrao: o mais novo instalado)")
    va.add_argument("--config", type=Path, default=None)
    va.add_argument("--template", type=Path, default=None)

    sn = sub.add_parser("etabs-snapshot", help="abre uma copia do modelo no ETABS (oculto) e grava o snapshot JSON")
    sn.add_argument("model", type=Path, help=".e2k, .$et ou .EDB")
    sn.add_argument("-o", "--out", type=Path, required=True)
    sn.add_argument("--etabs-exe", default=None)

    cs = sub.add_parser("compare-snapshots", help="compara dois snapshots JSON (gerado x referencia) sem abrir o ETABS")
    cs.add_argument("generated", type=Path)
    cs.add_argument("reference", type=Path)
    cs.add_argument("--report", type=Path, default=None)

    args = ap.parse_args(argv)
    if args.cmd == "analyze":
        if not _check_plan(args.folder, args.plan):
            return 2
        result = _plan_analysis(args.folder, args.plan, load_config(args.config))
        print(format_summary(result, verbose=args.verbose))
        if args.json:
            args.json.write_text(model_to_json(result.model), encoding="utf-8")
            print(f"\nModelo gravado em {args.json}")
        return 1 if any(d.level == Level.ERROR for d in result.model.diagnostics) else 0
    if args.cmd == "normalize":
        if not _check_plan(args.folder, args.plan):
            return 2
        cfg = load_config(args.config)
        result = normalize_analysis(_plan_analysis(args.folder, args.plan, cfg), cfg)
        text = format_audit_report(result, verbose=args.verbose)
        print(text)
        if args.report:
            args.report.write_text(text, encoding="utf-8")
            print(f"\nRelatorio gravado em {args.report}")
        if args.json:
            args.json.write_text(model_to_json(result.model), encoding="utf-8")
            print(f"Modelo normalizado gravado em {args.json}")
        return 1 if result.engine.has_errors else 0
    if args.cmd == "export":
        if not _check_plan(args.folder, args.plan):
            return 2
        cfg = _with_template(load_config(args.config), args.template)
        result = export_normalized(normalize_analysis(_plan_analysis(args.folder, args.plan, cfg), cfg), args.out, cfg)
        text = format_export_report(result)
        print(text)
        if args.report:
            args.report.write_text(text, encoding="utf-8")
        return 1 if result.has_errors else 0
    if args.cmd == "building":
        if not args.folder.is_dir():
            print(f"Pasta nao encontrada: {args.folder}", file=sys.stderr)
            return 2
        result = convert_building(args.folder, args.out, _with_template(load_config(args.config), args.template))
        text = format_building_report(result, verbose=args.verbose)
        print(text)
        if args.report:
            args.report.write_text(text, encoding="utf-8")
        return 1 if result.has_errors else 0
    if args.cmd == "validate-etabs":
        from .application.validate_etabs import format_validation_report, validate_in_etabs

        if not args.folder.is_dir():
            print(f"Pasta nao encontrada: {args.folder}", file=sys.stderr)
            return 2
        res = validate_in_etabs(args.folder, args.out, args.reference,
                                _with_template(load_config(args.config), args.template), args.etabs_exe,
                                args.snapshots, progress=lambda f, t: print(f"  .. {t}", file=sys.stderr))
        text = format_validation_report(res)
        print(text)
        if args.report:
            args.report.write_text(text, encoding="utf-8")
        return 0 if res.readback_ok else 1
    if args.cmd == "etabs-snapshot":
        from .exporters.etabs.com.reader import snapshot_of_file

        snap = snapshot_of_file(str(args.model), args.etabs_exe, log=lambda m: print(f"  .. {m}", file=sys.stderr))
        snap.save(args.out)
        print(f"{snap.counts()}\nSnapshot gravado em {args.out}")
        return 0
    if args.cmd == "compare-snapshots":
        from .exporters.etabs.snapshot import EtabsSnapshot
        from .validation.reference import compare_reference
        from .validation.report import format_reference_md

        text = format_reference_md(compare_reference(EtabsSnapshot.load(args.generated), EtabsSnapshot.load(args.reference)))
        print(text)
        if args.report:
            args.report.write_text(text, encoding="utf-8")
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
