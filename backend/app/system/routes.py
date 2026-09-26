from typing import Literal

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.system.readiness import ReadinessService

router = APIRouter()


class LivenessResponse(BaseModel):
    status: Literal["alive"]


class DependencyResponse(BaseModel):
    name: str
    status: Literal["ready", "unavailable"]
    detail: str


class ReadinessResponse(BaseModel):
    status: Literal["ready", "degraded"]
    dependencies: list[DependencyResponse]


@router.get("/health", response_model=LivenessResponse)
def health() -> LivenessResponse:
    return LivenessResponse(status="alive")


@router.get("/readiness", response_model=ReadinessResponse)
def readiness(request: Request) -> ReadinessResponse | JSONResponse:
    service: ReadinessService = request.app.state.readiness_service
    checks = service.check()
    payload = ReadinessResponse(
        status="ready" if all(check.ready for check in checks) else "degraded",
        dependencies=[
            DependencyResponse(
                name=check.name,
                status="ready" if check.ready else "unavailable",
                detail=check.detail,
            )
            for check in checks
        ],
    )
    if payload.status == "degraded":
        return JSONResponse(status_code=503, content=payload.model_dump())
    return payload
