"""Sessao COM com o ETABS — SEMPRE uma instancia propria, oculta, fechada sem salvar ao final.

Regras (seguranca do trabalho do usuario):
- nunca se conecta a um ETABS ja aberto (sem GetObject / GetObjectProcess): instancias abertas sao do usuario;
- todo arquivo e COPIADO para uma pasta temporaria antes de abrir, para que o ETABS escreva os arquivos
  laterais (.$et, .LOG, .ebk ...) la, nunca na pasta do modelo;
- `ApplicationExit(False)` no fim, mesmo com erro.

Todas as chamadas devem partir da mesma thread (apartamento STA) que criou a sessao; quem orquestra
(CLI ou `engine/etabs_com.py`) garante isso.
"""

from __future__ import annotations

import os
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Callable

ETABS_ROOT = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Computers and Structures"
HELPER_PROG_ID = "ETABSv1.Helper"
UNITS_KN_M_C = 6            # eUnits.kN_m_C
ENV_EXE = "TQS2ETABS_ETABS_EXE"


class EtabsComError(RuntimeError):
    """Falha de comunicacao com o ETABS (nao instalado, nao iniciou, OpenFile falhou...)."""


def find_etabs_executables() -> list[Path]:
    """ETABS.exe instalados, do mais novo para o mais antigo (pasta 'ETABS <versao>')."""
    found: list[tuple[int, Path]] = []
    if ETABS_ROOT.is_dir():
        for d in ETABS_ROOT.iterdir():
            m = re.fullmatch(r"ETABS\s*(\d+)", d.name, re.IGNORECASE)
            exe = d / "ETABS.exe"
            if m and exe.is_file():
                found.append((int(m.group(1)), exe))
    return [p for _, p in sorted(found, reverse=True)]


def resolve_etabs_exe(explicit: str | Path | None = None) -> Path:
    cand = explicit or os.environ.get(ENV_EXE)
    if cand:
        p = Path(cand)
        if not p.is_file():
            raise EtabsComError(f"ETABS.exe nao encontrado: {p}")
        return p
    exes = find_etabs_executables()
    if not exes:
        raise EtabsComError(f"Nenhum ETABS instalado em {ETABS_ROOT} (defina {ENV_EXE} com o caminho do ETABS.exe)")
    return exes[0]


def com_available() -> tuple[bool, str]:
    if sys.platform != "win32":
        return False, "A API do ETABS so existe no Windows."
    try:
        import comtypes  # noqa: F401
    except ImportError:
        return False, "Pacote 'comtypes' ausente (pip install comtypes, ou o extra [desktop])."
    if not find_etabs_executables() and not os.environ.get(ENV_EXE):
        return False, f"ETABS nao encontrado em {ETABS_ROOT}."
    return True, ""


def unpack(result: Any, method: str) -> list[Any]:
    """comtypes devolve [saidas ByRef..., codigo]; levanta se o codigo != 0."""
    if not isinstance(result, (list, tuple)):
        return [result]
    if result and isinstance(result[-1], int) and result[-1] != 0:
        raise EtabsComError(f"{method} retornou {result[-1]}")
    return list(result[:-1])


class EtabsSession:
    """Uso: `with EtabsSession() as s: snap = s.open_and_read(path)` (ver `reader.read_snapshot`)."""

    def __init__(self, exe: str | Path | None = None, visible: bool = False,
                 log: Callable[[str], None] | None = None) -> None:
        self.exe = resolve_etabs_exe(exe)
        self.visible = visible
        self.log = log or (lambda m: None)
        self.etabs: Any = None
        self.sap: Any = None
        self.version = ""
        self._tmp = Path(tempfile.mkdtemp(prefix="tqs2etabs_etabs_"))

    # ----------------------------------------------------------------- ciclo de vida
    def start(self) -> "EtabsSession":
        ok, why = com_available()
        if not ok:
            raise EtabsComError(why)
        import comtypes
        import comtypes.client

        try:
            comtypes.CoInitialize()
        except OSError:
            pass                                   # ja inicializado nesta thread
        try:
            helper = comtypes.client.CreateObject(HELPER_PROG_ID)
            import comtypes.gen.ETABSv1 as etabs_v1  # gerado pelo CreateObject acima

            helper = helper.QueryInterface(etabs_v1.cHelper)
        except Exception as exc:  # noqa: BLE001
            raise EtabsComError(f"Falha ao criar {HELPER_PROG_ID} (ETABS registrado?): {exc}") from exc
        self.log(f"Iniciando instancia propria do ETABS: {self.exe}")
        t0 = time.time()
        # CreateObject(caminho) SEMPRE cria um processo novo: nunca reaproveita o ETABS do usuario
        self.etabs = helper.CreateObject(str(self.exe))
        if self.etabs is None:
            raise EtabsComError("A API nao conseguiu criar a instancia do ETABS.")
        ret = self.etabs.ApplicationStart()
        if ret != 0:
            raise EtabsComError(f"ApplicationStart retornou {ret}")
        if not self.visible:
            self.etabs.Hide()
        self.sap = self.etabs.SapModel
        self.version = str(unpack(self.sap.GetVersion(), "GetVersion")[0])
        self.log(f"ETABS {self.version} pronto em {time.time() - t0:.0f} s")
        return self

    def close(self) -> None:
        try:
            if self.etabs is not None:
                self.etabs.ApplicationExit(False)
        except Exception:  # noqa: BLE001 - o processo pode ja ter morrido
            pass
        finally:
            self.etabs = None
            self.sap = None
            shutil.rmtree(self._tmp, ignore_errors=True)

    def __enter__(self) -> "EtabsSession":
        return self.start()

    def __exit__(self, *exc: Any) -> None:
        self.close()

    # ----------------------------------------------------------------- arquivos
    def open_copy(self, path: str | Path) -> int:
        """Copia o modelo (.e2k/.$et/.edb) para a pasta temporaria e o abre. Devolve o codigo do OpenFile."""
        src = Path(path)
        if not src.is_file():
            raise EtabsComError(f"Arquivo nao encontrado: {src}")
        sub = self._tmp / f"m{len(list(self._tmp.iterdir()))}"
        sub.mkdir()
        dst = sub / src.name
        shutil.copy2(src, dst)
        self.log(f"Abrindo copia de {src.name} no ETABS")
        t0 = time.time()
        ret = self.sap.File.OpenFile(str(dst))
        self.log(f"OpenFile = {ret} ({time.time() - t0:.0f} s)")
        if ret != 0:
            raise EtabsComError(f"O ETABS nao abriu {src.name} (OpenFile retornou {ret})")
        self.sap.SetPresentUnits(UNITS_KN_M_C)
        return ret
