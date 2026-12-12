"""Ponto de entrada do motor: `python -m engine.main [--port N] [--token T] [--parent-pid PID]`.

Imprime `ENGINE_READY port=<porta>` no stdout quando o servidor esta de pe (o app Tauri le essa linha).
Com `--parent-pid`, o motor se encerra sozinho quando o processo pai (a janela) deixa de existir.
"""

from __future__ import annotations

import argparse
import os
import socket
import sys
import threading
import time


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _pid_alive(pid: int) -> bool:
    if os.name == "nt":
        import ctypes

        h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = ctypes.c_ulong()
        ok = ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code))
        ctypes.windll.kernel32.CloseHandle(h)
        return bool(ok) and code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _watch_parent(pid: int) -> None:
    while _pid_alive(pid):
        time.sleep(2.0)
    os._exit(0)


def main(argv: list[str] | None = None) -> None:
    import uvicorn

    from .app import create_app

    ap = argparse.ArgumentParser(prog="tqs2etabs-engine")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--token", default=os.environ.get("ENGINE_TOKEN", ""))
    ap.add_argument("--parent-pid", type=int, default=0)
    ns = ap.parse_args(argv)
    port = ns.port or _free_port()
    if ns.parent_pid:
        threading.Thread(target=_watch_parent, args=(ns.parent_pid,), daemon=True).start()
    app = create_app(ns.token)
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", access_log=False)
    server = uvicorn.Server(config)

    def announce() -> None:
        while not server.started:
            time.sleep(0.05)
        print(f"ENGINE_READY port={port}", flush=True)

    threading.Thread(target=announce, daemon=True).start()
    server.run()


if __name__ == "__main__":
    sys.exit(main())
