"""Gera o aplicativo desktop: motor Python congelado (PyInstaller) + instalador Tauri (NSIS).

    python tools/build_desktop.py            # motor + instalador
    python tools/build_desktop.py --motor    # so o motor (desktop/src-tauri/motor-dist/Tqs2EtabsEngine.exe)
    python tools/build_desktop.py --app      # so o instalador (reaproveita o motor ja gerado)

Saida: desktop/src-tauri/target/release/bundle/nsis/*-setup.exe
Requisitos: Node + pnpm, Rust (MSVC), `pip install pyinstaller`, e os icones em desktop/src-tauri/icons/
(gere uma vez com `pnpm tauri icon caminho/para/logo.png`). O nucleo tqs2etabs vem de src/.
Espelha tools/build_desktop.py do Walls Design.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
TAURI = ROOT / "desktop" / "src-tauri"
MOTOR_DIST = TAURI / "motor-dist"
BUILD = ROOT / "dist" / "_motor_build"

# bibliotecas que o PyInstaller nao precisa arrastar (o front usa o navegador do Tauri). numpy fica: o shapely
# (leitura do EDIFICIO.DAT, importers/tqs/edificio_dat) depende dele
EXCLUDES = ["streamlit", "plotly", "pandas", "matplotlib", "tkinter", "IPython", "pytest",
            "PySide6", "PyQt5", "PyQt6", "notebook", "setuptools", "pip"]
COLLECT = ["uvicorn", "websockets", "engine", "tqs2etabs", "shapely"]
HIDDEN = ["uvicorn.logging", "uvicorn.loops.auto", "uvicorn.protocols.http.auto",
          "uvicorn.protocols.websockets.auto", "uvicorn.lifespan.on"]
# os TOMLs de configuracao do nucleo (config/default.toml) viajam junto
DATA = [(ROOT / "config", "config")]


def build_motor() -> None:
    if MOTOR_DIST.exists():
        shutil.rmtree(MOTOR_DIST)
    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onedir", "--console",
           "--name", "Tqs2EtabsEngine", "--distpath", str(BUILD / "dist"), "--workpath", str(BUILD / "work"),
           "--specpath", str(BUILD), "--paths", str(ROOT), "--paths", str(SRC)]
    for m in EXCLUDES:
        cmd += ["--exclude-module", m]
    for m in COLLECT:
        cmd += ["--collect-submodules", m]
    for m in HIDDEN:
        cmd += ["--hidden-import", m]
    for src, dst in DATA:
        if src.exists():
            cmd += ["--add-data", f"{src}{os.pathsep}{dst}"]
    cmd.append(str(ROOT / "tools" / "motor_entry.py"))
    subprocess.run(cmd, check=True, cwd=ROOT)
    shutil.copytree(BUILD / "dist" / "Tqs2EtabsEngine", MOTOR_DIST)
    size = sum(f.stat().st_size for f in MOTOR_DIST.rglob("*") if f.is_file()) / 2**20
    print(f"motor: {MOTOR_DIST / 'Tqs2EtabsEngine.exe'} ({size:.0f} MB)")


def build_app() -> None:
    if not (MOTOR_DIST / "Tqs2EtabsEngine.exe").is_file():
        raise SystemExit("motor-dist/Tqs2EtabsEngine.exe nao existe - rode com --motor primeiro.")
    env = dict(os.environ)
    env.setdefault("CARGO_BUILD_JOBS", "2")
    node = shutil.which("node")
    cli = ROOT / "desktop" / "node_modules" / "@tauri-apps" / "cli" / "tauri.js"
    if not node or not cli.is_file():
        raise SystemExit("Node ou @tauri-apps/cli nao encontrados - rode `pnpm install` em desktop/.")
    subprocess.run([node, str(cli), "build"], check=True, cwd=ROOT / "desktop", env=env)
    for f in (TAURI / "target" / "release" / "bundle").rglob("*.exe"):
        print(f"instalador: {f} ({f.stat().st_size / 2**20:.0f} MB)")


if __name__ == "__main__":
    args = set(sys.argv[1:])
    if not args or "--motor" in args:
        build_motor()
    if not args or "--app" in args:
        build_app()
