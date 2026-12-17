"""FastAPI route definitions for liveness, triage execution, and run lookup."""

from fastapi import APIRouter, HTTPException, Request

from app.api.schemas import HealthResponse, TicketRequest, TriageResponse
from app.core.config import Settings


def build_router(settings: Settings) -> APIRouter:
    """Create API router bound to application settings."""
    router = APIRouter()

    @router.get("/health", response_model=HealthResponse, tags=["System"])
    def health_check() -> HealthResponse:
        return HealthResponse(
            status="ok",
            service=settings.app_name,
            version=settings.app_version,
        )

    @router.post("/api/v1/incidents/triage", response_model=TriageResponse, tags=["Triage"])
    def triage_incident(ticket: TicketRequest, request: Request) -> TriageResponse:
        workflow = request.app.state.workflow
        run_store = request.app.state.run_store
        response: TriageResponse = workflow.run(ticket)
        run_store.save(response)
        return response

    @router.get("/api/v1/incidents/{run_id}", response_model=TriageResponse, tags=["Triage"])
    def get_triage_run(run_id: str, request: Request) -> TriageResponse:
        run_store = request.app.state.run_store
        result = run_store.get(run_id)
        if result is None:
            raise HTTPException(
                status_code=404,
                detail=f"Triage run '{run_id}' was not found in current session store.",
            )
        return result

    return router
