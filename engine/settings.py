"""Opcoes do aplicativo persistidas em `%LOCALAPPDATA%\\Tqs2Etabs\\settings.json`.

Guarda preferencias do app (nao do projeto): numero de workers, separador decimal do E2K, e a lista de
projetos recentes. Os criterios de engenharia continuam no projeto `.t2e` e na config do nucleo.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from .jobs import usable_cpus

DEFAULTS: dict[str, Any] = {
    "workers": None,          # None/0 = automatico (CPUs logicos)
    "decimal_separator": ",",  # separador do E2K (locale pt-BR usa virgula)
    "recent": [],             # caminhos de .t2e abertos recentemente (mais recente primeiro)
}
MAX_RECENT = 12


def data_dir() -> Path:
    env = os.environ.get("TQS2ETABS_DATA_DIR")
    root = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return Path(env) if env else Path(root) / "Tqs2Etabs"


def settings_path() -> Path:
    return data_dir() / "settings.json"


def load() -> dict[str, Any]:
    out = dict(DEFAULTS)
    try:
        data = json.loads(settings_path().read_text(encoding="utf-8"))
        out.update({k: data[k] for k in DEFAULTS if k in data})
    except Exception:  # noqa: BLE001 - ausente/corrompido -> padroes
        pass
    return out


def save(values: dict[str, Any]) -> None:
    p = settings_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({k: values.get(k, DEFAULTS[k]) for k in DEFAULTS}, indent=2), encoding="utf-8")


def resolve_workers(values: dict[str, Any]) -> int:
    w = values.get("workers")
    return max(1, min(int(w), usable_cpus())) if w else usable_cpus()


def add_recent(values: dict[str, Any], path: str) -> dict[str, Any]:
    recent = [path] + [p for p in values.get("recent", []) if p != path]
    values["recent"] = recent[:MAX_RECENT]
    save(values)
    return values


def describe(values: dict[str, Any], active: int) -> dict[str, Any]:
    return {
        "workers": values.get("workers"),
        "workers_active": active,
        "cpus": usable_cpus(),
        "decimal_separator": values.get("decimal_separator", ","),
        "recent": values.get("recent", []),
    }
