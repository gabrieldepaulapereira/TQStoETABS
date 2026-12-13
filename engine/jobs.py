"""Gerenciador de jobs do motor: nada de calculo longo roda no event loop.

Portado do Walls Design, simplificado para a Fase 1: um pool de threads para orquestracao e conversao
(o nucleo tqs2etabs e Python puro + I/O, e ja publica progresso pelo callback `progress=`). Os eventos de
progresso (`job`) sao difundidos aos assinantes (WebSocket) pelo event loop.

Progresso e cancelamento: a funcao do job recebe `progress(frac, msg)` e `cancel` (`threading.Event`);
`JobCancelled` interrompe a funcao na proxima chamada de progresso. Um pool de processos (calculo pesado em
paralelo por planta) pode ser adicionado na Fase 2 sem mudar este contrato.
"""

from __future__ import annotations

import asyncio
import os
import threading
import time
import traceback
import uuid
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Callable

QUEUED, RUNNING, DONE, ERROR, CANCELLED = "queued", "running", "done", "error", "cancelled"
FINAL = (DONE, ERROR, CANCELLED)


class JobCancelled(Exception):
    """Levantada pelo callback de progresso quando o job foi cancelado."""


@dataclass
class Job:
    id: str
    kind: str
    status: str = QUEUED
    progress: float = 0.0  # 0..1; -1 = indeterminado
    message: str = ""
    result: Any = None
    error: str | None = None
    created: float = field(default_factory=time.time)
    started: float | None = None
    finished: float | None = None
    cancel: threading.Event = field(default_factory=threading.Event, repr=False)
    future: Future | None = field(default=None, repr=False)

    def public(self, with_result: bool = False) -> dict[str, Any]:
        d: dict[str, Any] = {
            "id": self.id,
            "kind": self.kind,
            "status": self.status,
            "progress": self.progress,
            "message": self.message,
            "error": self.error,
            "created": self.created,
            "started": self.started,
            "finished": self.finished,
            "elapsed_s": (self.finished or time.time()) - self.started if self.started else 0.0,
        }
        if with_result:
            d["result"] = self.result
        return d


def usable_cpus() -> int:
    return max(1, os.cpu_count() or 1)


class JobManager:
    def __init__(self, n_threads: int = 8, keep: int = 200) -> None:
        self.threads = ThreadPoolExecutor(max_workers=n_threads, thread_name_prefix="job")
        self.jobs: dict[str, Job] = {}
        self.keep = keep
        self._lock = threading.Lock()
        self._subs: set[asyncio.Queue] = set()
        self._loop: asyncio.AbstractEventLoop | None = None

    # --- ciclo de vida --------------------------------------------------------
    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def shutdown(self) -> None:
        for j in list(self.jobs.values()):
            if j.status not in FINAL:
                self.cancel(j.id)
        self.threads.shutdown(wait=False, cancel_futures=True)

    def busy(self) -> bool:
        return any(j.status not in FINAL for j in self.jobs.values())

    def running_count(self) -> int:
        return sum(j.status not in FINAL for j in self.jobs.values())

    # --- eventos (WebSocket) --------------------------------------------------
    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=1000)
        self._subs.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._subs.discard(q)

    def _emit(self, job: Job) -> None:
        if self._loop is None or not self._subs:
            return
        event = {"type": "job", "job": job.public(with_result=False)}

        def push() -> None:
            for q in list(self._subs):
                if q.full():
                    try:
                        q.get_nowait()
                    except asyncio.QueueEmpty:
                        pass
                q.put_nowait(event)

        try:
            self._loop.call_soon_threadsafe(push)
        except RuntimeError:  # loop fechado
            pass

    # --- submissao ------------------------------------------------------------
    def submit(self, kind: str, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Job:
        """Executa `fn(*args, progress=..., cancel=..., **kwargs)` numa thread, com progresso ao vivo."""
        job = Job(uuid.uuid4().hex[:12], kind)
        with self._lock:
            self.jobs[job.id] = job
            self._trim()
        job.future = self.threads.submit(self._entry, job, fn, args, kwargs)
        job.future.add_done_callback(lambda f, j=job: self._finish(j, f))
        self._emit(job)
        return job

    def _entry(self, job: Job, fn: Callable[..., Any], args: tuple, kwargs: dict) -> Any:
        job.status, job.started = RUNNING, time.time()
        self._emit(job)

        def progress(frac: float, msg: str = "") -> None:
            if job.cancel.is_set():
                raise JobCancelled()
            job.progress, job.message = float(frac), str(msg)
            self._emit(job)

        return fn(*args, progress=progress, cancel=job.cancel, **kwargs)

    def _finish(self, job: Job, fut: Future) -> None:
        job.finished = time.time()
        job.started = job.started or job.created
        if fut.cancelled() or job.cancel.is_set():
            job.status = CANCELLED
        else:
            exc = fut.exception()
            if exc is None:
                job.status, job.result, job.progress = DONE, fut.result(), 1.0
            elif isinstance(exc, JobCancelled):
                job.status = CANCELLED
            else:
                job.status = ERROR
                job.error = f"{type(exc).__name__}: {exc}"
                job.message = "".join(traceback.format_exception(exc))[-2000:]
        self._emit(job)

    def cancel(self, job_id: str) -> bool:
        job = self.jobs.get(job_id)
        if job is None or job.status in FINAL:
            return False
        job.cancel.set()
        if job.future is not None:
            job.future.cancel()  # so tem efeito se ainda na fila
        return True

    def _trim(self) -> None:
        if len(self.jobs) <= self.keep:
            return
        done = sorted((j for j in self.jobs.values() if j.status in FINAL), key=lambda j: j.finished or 0.0)
        for j in done[: len(self.jobs) - self.keep]:
            self.jobs.pop(j.id, None)

    # --- chamada curta fora do event loop -------------------------------------
    async def run_thread(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self.threads, lambda: fn(*args, **kwargs))
