"""Caso de uso 'validate-etabs': gera o .e2k, importa no ETABS (instancia propria, oculta) e confere.

1. pasta TQS -> `convert_building` (o mesmo caminho da CLI `building`, sem nenhuma regra nova);
2. ETABS abre uma COPIA do .e2k e e lido de volta (`EtabsSnapshot`) -> `compare_readback` (fecha o R1);
3. opcional: o modelo de referencia do escritorio (.e2k/.$et/.EDB, ou snapshot .json ja lido) e aberto na MESMA
   sessao e comparado por geometria -> `compare_reference`.

Tudo roda na thread que chama (COM exige uma thread STA unica; o motor usa `engine/etabs_com.py`).
"""

from __future__ import annotations

import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from ..domain.config import Config, load_config
from ..domain.diagnostics import Diagnostic, Level
from ..exporters.etabs.com.reader import read_snapshot
from ..exporters.etabs.com.session import EtabsSession
from ..exporters.etabs.snapshot import EtabsSnapshot
from ..validation.readback import compare_readback
from ..validation.reference import ReferenceComparison, compare_reference
from ..validation.report import format_readback_md, format_reference_md
from .building import BuildingResult, convert_building


@dataclass(frozen=True, slots=True)
class EtabsValidationResult:
    building: BuildingResult
    e2k_path: Path
    snapshot: EtabsSnapshot
    readback: tuple[Diagnostic, ...]
    reference: ReferenceComparison | None = None
    reference_snapshot: EtabsSnapshot | None = None

    @property
    def readback_ok(self) -> bool:
        return not any(d.level == Level.ERROR for d in self.readback)


def _reference_snapshot(session: EtabsSession | None, ref: Path, log: Callable[[str], None]) -> EtabsSnapshot:
    if ref.suffix.lower() == ".json":
        return EtabsSnapshot.load(ref)
    assert session is not None
    ret = session.open_copy(ref)
    snap = read_snapshot(session, str(ref), log)
    snap.open_return_code = ret
    return snap


def validate_in_etabs(folder: Path | str, output: Path | str | None = None, reference: Path | str | None = None,
                      config: Config | None = None, etabs_exe: str | None = None,
                      snapshots_dir: Path | str | None = None,
                      progress: Callable[[float, str], None] | None = None) -> EtabsValidationResult:
    config = config or load_config()
    report = progress or (lambda f, t: None)
    log = lambda m: report(-1.0, m)  # noqa: E731 - mensagem sem fracao
    out = Path(output) if output else Path(tempfile.mkdtemp(prefix="tqs2etabs_val_")) / "modelo.e2k"
    report(0.02, f"Gerando o .e2k de {Path(folder).name}")
    building = convert_building(folder, out, config)
    ref_path = Path(reference) if reference else None
    report(0.30, "Iniciando o ETABS (instancia propria, oculta)")
    with EtabsSession(etabs_exe, log=log) as session:
        report(0.40, "Importando o .e2k gerado no ETABS")
        session.open_copy(out)
        snap = read_snapshot(session, str(out), log)
        ref_snap = None
        if ref_path is not None:
            report(0.65, f"Abrindo a referencia {ref_path.name}")
            ref_snap = _reference_snapshot(session, ref_path, log)
    report(0.85, "Comparando")
    readback = compare_readback(building.description, snap)
    comparison = compare_reference(snap, ref_snap) if ref_snap is not None else None
    if snapshots_dir:
        d = Path(snapshots_dir)
        d.mkdir(parents=True, exist_ok=True)
        snap.save(d / f"{out.stem}.gerado.json")
        if ref_snap is not None and ref_path is not None and ref_path.suffix.lower() != ".json":
            ref_snap.save(d / f"{ref_path.stem}.referencia.json")
    report(1.0, "Validacao concluida")
    return EtabsValidationResult(building, out, snap, readback, comparison, ref_snap)


def format_validation_report(result: EtabsValidationResult) -> str:
    b = result.building
    lines = [f"# Validacao no ETABS — {b.definition.name}", "",
             f"- Pasta TQS: `{b.definition.folder}`",
             f"- E2K gerado: `{result.e2k_path}`",
             f"- Erros do conversor (antes do ETABS): {sum(1 for d in b.diagnostics if d.level == Level.ERROR)}", "",
             format_readback_md(result.readback, result.snapshot.program_version), ""]
    if result.reference is not None:
        lines.append(format_reference_md(result.reference))
    return "\n".join(lines)
