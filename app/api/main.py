"""FastAPI application factory and error handlers."""

from typing import Optional

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.agent.graph import IncidentTriageWorkflow
from app.api.routes import build_router
from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.services.run_store import InMemoryRunStore


def create_app(
    settings: Optional[Settings] = None,
    workflow: Optional[IncidentTriageWorkflow] = None,
    run_store: Optional[InMemoryRunStore] = None,
) -> FastAPI:
    """Create and configure the FastAPI backend application."""
    cfg = settings or get_settings()
    configure_logging(cfg.log_level, extra_secrets=[cfg.llm_api_key])

    api = FastAPI(
        title=cfg.app_name,
        version=cfg.app_version,
        description="Backend API for Autonomous IT Incident Triage Agent.",
    )

    api.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origins_list,
        allow_credentials=False,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
    )

    api.state.settings = cfg
    api.state.workflow = workflow or IncidentTriageWorkflow(settings=cfg)
    api.state.run_store = run_store or InMemoryRunStore()

    @api.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        request: Request,
        exc: RequestValidationError,
    ) -> JSONResponse:
        field_errors = []
        for err in exc.errors():
            loc = ".".join(str(part) for part in err.get("loc", ()))
            field_errors.append(
                {
                    "field": loc,
                    "message": err.get("msg", "Invalid value"),
                    "type": err.get("type", "validation_error"),
                }
            )
        return JSONResponse(
            status_code=400,
            content={
                "error": "Invalid incident ticket payload",
                "details": field_errors,
            },
        )

    api.include_router(build_router(cfg))
    return api


app = create_app()
