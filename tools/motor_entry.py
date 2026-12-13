"""Entry point do motor para o PyInstaller (congela engine/ + tqs2etabs num Tqs2EtabsEngine.exe)."""

from __future__ import annotations

import multiprocessing as mp

from engine.main import main

if __name__ == "__main__":
    mp.freeze_support()
    main()
