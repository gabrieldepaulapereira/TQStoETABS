"""API do motor (FastAPI). Rotas finas: validam a entrada, despacham para threads e serializam.

Seguranca local: escuta so em 127.0.0.1 e toda rota (exceto /health) exige o token da sessao
(`X-Engine-Token`, ou `?token=` no WebSocket), gerado pelo app Tauri ao iniciar o motor.
"""

from __future__ import annotations

import asyncio
import os
import time
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Body, Depends, FastAPI, Header, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from . import services as S
from . import settings as CFG
from .jobs import FINAL, JobManager
from .version import APP_VERSION, CORE_VERSION

API = "/api/v1"
# so origens locais (janela Tauri ou Vite em dev); o token da sessao continua obrigatorio
ORIGIN_REGEX = r"^(https?://(localhost|127\.0\.0\.1|tauri\.localhost)(:\d+)?|tauri://localhost)$"


def create_app(token: str | None = None) -> FastAPI:
    token = token if token is not None else os.environ.get("ENGINE_TOKEN", "")
    cfg_app = CFG.load()
    jobs = JobManager()
    started = time.time()

    def cfg_core():
        return S.make_config(cfg_app.get("decimal_separator"))

    def cfg_from(data: dict[str, Any]):
        """Config do nucleo com os criterios do projeto (body `options`), caindo no padrao do app se ausentes."""
        opt = data.get("options") or {}
        return S.make_config(opt.get("decimal_separator") or cfg_app.get("decimal_separator"), opt)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        jobs.bind_loop(asyncio.get_running_loop())
        yield
        jobs.shutdown()

    app = FastAPI(title="Tqs2Etabs — Engine", version=APP_VERSION, lifespan=lifespan)
    app.add_middleware(CORSMiddleware, allow_origin_regex=ORIGIN_REGEX, allow_methods=["*"], allow_headers=["*"])
    app.state.jobs = jobs

    def auth(x_engine_token: str = Header(default="")) -> None:
        if token and x_engine_token != token:
            raise HTTPException(401, "Token invalido.")

    # --- saude ----------------------------------------------------------------
    @app.get(f"{API}/health")
    async def health() -> dict[str, Any]:
        return {
            "ok": True,
            "version": APP_VERSION,
            "core_version": CORE_VERSION,
            "uptime_s": time.time() - started,
            "cpus": CFG.resolve_workers(cfg_app),
            "jobs_running": jobs.running_count(),
            "pid": os.getpid(),
        }

    # --- opcoes ---------------------------------------------------------------
    @app.get(f"{API}/settings", dependencies=[Depends(auth)])
    async def get_settings() -> dict[str, Any]:
        return CFG.describe(cfg_app, CFG.resolve_workers(cfg_app))

    @app.put(f"{API}/settings", dependencies=[Depends(auth)])
    async def put_settings(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
        for k in ("workers", "decimal_separator"):
            if k in data:
                cfg_app[k] = data[k]
        CFG.save(cfg_app)
        return CFG.describe(cfg_app, CFG.resolve_workers(cfg_app))

    @app.get(f"{API}/config", dependencies=[Depends(auth)])
    async def get_config() -> dict[str, Any]:
        """Padroes dos criterios de modelagem (do config/default.toml) para preencher a tela de Criterios."""
        return S.etabs_config_dict(cfg_core())

    # --- importacao TQS -------------------------------------------------------
    @app.post(f"{API}/scan", dependencies=[Depends(auth)])
    async def scan(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
        """Varre a pasta de um edificio TQS e devolve plantas, pisos e diagnosticos."""
        folder = data.get("folder")
        if not folder:
            raise HTTPException(422, "Informe a pasta do edificio ('folder').")
        if not os.path.isdir(folder):
            raise HTTPException(404, f"Pasta nao encontrada: {folder}")
        try:
            bd = await jobs.run_thread(S.scan, folder, cfg_from(data))
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(422, f"Falha ao varrer a pasta: {exc}") from exc
        CFG.add_recent(cfg_app, folder)
        return bd

    @app.post(f"{API}/analyze", dependencies=[Depends(auth)])
    async def analyze(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
        """Le uma planta do EDIFICIO.DAT/BDE ({folder, plan}) e devolve o resumo do modelo intermediario."""
        folder, plan = data.get("folder"), data.get("plan")
        if not folder or not plan or not os.path.isfile(os.path.join(folder, plan, "EDIFICIO.DAT")):
            raise HTTPException(404, f"EDIFICIO.DAT da planta nao encontrado: {folder} / {plan}")
        try:
            return await jobs.run_thread(S.analyze_summary, folder, plan, cfg_core())
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(422, f"Falha ao ler a planta: {exc}") from exc

    # --- conversao (job) ------------------------------------------------------
    @app.post(f"{API}/jobs/convert", dependencies=[Depends(auth)])
    async def start_convert(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
        folder = data.get("folder")
        if not folder or not os.path.isdir(folder):
            raise HTTPException(404, f"Pasta nao encontrada: {folder}")
        output = data.get("output") or None
        job = jobs.submit("convert", S.convert, folder, output, cfg_from(data))
        return job.public()

    # --- validacao no ETABS via COM (job) --------------------------------------
    @app.get(f"{API}/etabs/status", dependencies=[Depends(auth)])
    async def etabs_status() -> dict[str, Any]:
        from . import etabs_com

        return etabs_com.available()

    @app.post(f"{API}/jobs/validate_etabs", dependencies=[Depends(auth)])
    async def start_validate_etabs(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
        """Gera o E2K da pasta, importa no ETABS (instancia propria e oculta) e compara com o que foi escrito;
        `reference` (opcional): .e2k/.$et/.EDB ou snapshot .json do modelo do escritorio."""
        from . import etabs_com

        folder = data.get("folder")
        if not folder or not os.path.isdir(folder):
            raise HTTPException(404, f"Pasta nao encontrada: {folder}")
        reference = data.get("reference") or None
        if reference and not os.path.isfile(reference):
            raise HTTPException(404, f"Modelo de referencia nao encontrado: {reference}")
        st = etabs_com.available()
        if not st["available"]:
            raise HTTPException(422, f"ETABS indisponivel: {st['reason']}")
        job = jobs.submit("validate_etabs", S.validate_etabs, folder, data.get("output") or None, reference, cfg_core())
        return job.public()

    @app.get(f"{API}/jobs/{{job_id}}", dependencies=[Depends(auth)])
    async def get_job(job_id: str) -> dict[str, Any]:
        job = jobs.jobs.get(job_id)
        if job is None:
            raise HTTPException(404, "Job nao encontrado.")
        return job.public(with_result=True)

    @app.delete(f"{API}/jobs/{{job_id}}", dependencies=[Depends(auth)])
    async def cancel_job(job_id: str) -> dict[str, Any]:
        return {"cancelled": jobs.cancel(job_id)}

    # --- eventos de progresso (WebSocket) -------------------------------------
    @app.websocket("/ws/jobs")
    async def ws_jobs(ws: WebSocket) -> None:
        if token and ws.query_params.get("token") != token:
            await ws.close(code=1008)
            return
        await ws.accept()
        q = jobs.subscribe()
        try:
            # estado inicial dos jobs ainda ativos
            for j in list(jobs.jobs.values()):
                if j.status not in FINAL:
                    await ws.send_json({"type": "job", "job": j.public()})
            while True:
                event = await q.get()
                await ws.send_json(event)
        except WebSocketDisconnect:
            pass
        finally:
            jobs.unsubscribe(q)

    return app
