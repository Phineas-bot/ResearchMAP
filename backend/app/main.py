from fastapi import FastAPI

from app.system.problems import ProblemResponse, install_problem_handling
from app.system.readiness import ReadinessService, build_readiness_service
from app.system.routes import router as system_router


def create_app(readiness_service: ReadinessService | None = None) -> FastAPI:
    app = FastAPI(
        title="ResearchMAP API",
        version="0.1.0",
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
        responses={
            400: {"model": ProblemResponse, "description": "Invalid request"},
            404: {"model": ProblemResponse, "description": "Resource not found"},
            422: {"model": ProblemResponse, "description": "Validation failed"},
            500: {"model": ProblemResponse, "description": "Unexpected server error"},
        },
    )
    install_problem_handling(app)
    app.state.readiness_service = readiness_service or build_readiness_service()
    app.include_router(system_router, prefix="/api/v1/system", tags=["system"])
    return app


app = create_app()
