"""Versao do produto desktop e do nucleo de engenharia."""

from __future__ import annotations

APP_VERSION = "0.1.0"  # versao do aplicativo desktop (Tauri + motor)

try:  # versao do nucleo tqs2etabs (pyproject)
    from importlib.metadata import version as _v

    CORE_VERSION = _v("tqs2etabs")
except Exception:  # noqa: BLE001 - pacote nao instalado (rodando de src/ em dev)
    CORE_VERSION = "0.1.0"
