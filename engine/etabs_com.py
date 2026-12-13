"""ETABS via COM no motor: uma unica thread STA dedicada (padrao do Walls Design).

A API do ETABS (comtypes) exige que todas as chamadas a um objeto COM partam da thread (apartamento) que o
criou. Por isso existe um executor de 1 thread que inicializa o COM em modo STA; os jobs (threads do
JobManager) apenas submetem a funcao e esperam. Cada validacao abre e FECHA a sua propria instancia do ETABS
(nunca se conecta a um ETABS do usuario) — ver `tqs2etabs.exporters.etabs.com.session`.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

_EXEC: ThreadPoolExecutor | None = None


def _init_sta() -> None:
    try:
        import comtypes

        comtypes.CoInitializeEx(comtypes.COINIT_APARTMENTTHREADED)
    except Exception:  # noqa: BLE001 - sem comtypes: o erro aparece ao iniciar a sessao
        pass


def executor() -> ThreadPoolExecutor:
    global _EXEC
    if _EXEC is None:
        _EXEC = ThreadPoolExecutor(max_workers=1, thread_name_prefix="etabs-com", initializer=_init_sta)
    return _EXEC


def available() -> dict[str, Any]:
    from tqs2etabs.exporters.etabs.com import com_available, find_etabs_executables

    ok, why = com_available()
    return {"available": ok, "reason": why, "executables": [str(p) for p in find_etabs_executables()]}


def run_in_sta(fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    """Executa `fn` na thread STA e espera o resultado (chamado de uma thread de job)."""
    return executor().submit(fn, *args, **kwargs).result()


def shutdown() -> None:
    global _EXEC
    if _EXEC is not None:
        _EXEC.shutdown(wait=False, cancel_futures=True)
        _EXEC = None
