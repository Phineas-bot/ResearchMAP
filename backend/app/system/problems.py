import logging
from collections.abc import Awaitable, Callable
from typing import Any
from uuid import UUID, uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.system.observability import correlation_scope

LOGGER = logging.getLogger(__name__)
REQUEST_ID_HEADER = "X-Request-ID"


class ProblemDetail(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "code": "validation_failed",
                "message": "The request contains invalid fields.",
                "details": {
                    "field_errors": [
                        {
                            "field": "body.title",
                            "message": "Field required",
                            "type": "missing",
                        }
                    ]
                },
                "request_id": "82a66293-6d12-491f-a461-70e7392b1277",
            }
        }
    )

    code: str
    message: str
    details: dict[str, Any]
    request_id: str


class ProblemResponse(BaseModel):
    error: ProblemDetail


class ApplicationProblem(Exception):
    """A domain failure mapped to the stable API problem envelope.

    Messages and details must be safe to show to the caller: they may not reveal
    records, credentials, or internal state outside the caller's authority.
    """

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details or {}


def _request_id(request: Request) -> str:
    value = getattr(request.state, "request_id", None)
    return value if isinstance(value, str) else str(uuid4())


def _problem(
    request: Request,
    *,
    status_code: int,
    code: str,
    message: str,
    details: dict[str, Any] | None = None,
) -> JSONResponse:
    payload = ProblemResponse(
        error=ProblemDetail(
            code=code,
            message=message,
            details=details or {},
            request_id=_request_id(request),
        )
    )
    return JSONResponse(status_code=status_code, content=payload.model_dump())


async def _http_exception_handler(
    request: Request,
    exception: Exception,
) -> JSONResponse:
    assert isinstance(exception, StarletteHTTPException)
    problems = {
        400: ("bad_request", "The request could not be processed."),
        401: ("unauthorized", "Authentication is required."),
        403: ("forbidden", "You are not allowed to perform this action."),
        404: ("not_found", "Resource not found."),
        405: ("method_not_allowed", "Method not allowed."),
        409: ("conflict", "The request conflicts with current state."),
        413: ("payload_too_large", "The request payload is too large."),
        415: ("unsupported_media_type", "The request media type is not supported."),
        429: ("rate_limited", "Too many requests."),
        503: ("service_unavailable", "The service is temporarily unavailable."),
    }
    code, message = problems.get(
        exception.status_code,
        ("request_failed", "The request could not be completed."),
    )
    return _problem(
        request,
        status_code=exception.status_code,
        code=code,
        message=message,
    )


async def _application_problem_handler(
    request: Request,
    exception: Exception,
) -> JSONResponse:
    assert isinstance(exception, ApplicationProblem)
    return _problem(
        request,
        status_code=exception.status_code,
        code=exception.code,
        message=exception.message,
        details=exception.details,
    )


async def _validation_exception_handler(
    request: Request,
    exception: Exception,
) -> JSONResponse:
    assert isinstance(exception, RequestValidationError)
    field_errors = [
        {
            "field": ".".join(str(part) for part in error["loc"]),
            "message": error["msg"],
            "type": error["type"],
        }
        for error in exception.errors()
    ]
    return _problem(
        request,
        status_code=422,
        code="validation_failed",
        message="The request contains invalid fields.",
        details={"field_errors": field_errors},
    )


async def _unexpected_exception_handler(
    request: Request,
    _exception: Exception,
) -> JSONResponse:
    request_id = _request_id(request)
    LOGGER.error("Unhandled request failure request_id=%s", request_id)
    return _problem(
        request,
        status_code=500,
        code="internal_error",
        message="An unexpected error occurred.",
    )


def install_problem_handling(app: FastAPI) -> None:
    @app.middleware("http")
    async def correlate_request(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        supplied = request.headers.get(REQUEST_ID_HEADER)
        try:
            request_id = str(UUID(supplied)) if supplied is not None else str(uuid4())
        except ValueError:
            request_id = str(uuid4())
        request.state.request_id = request_id
        with correlation_scope(request_id):
            response = await call_next(request)
        response.headers[REQUEST_ID_HEADER] = request_id
        return response

    app.add_exception_handler(StarletteHTTPException, _http_exception_handler)
    app.add_exception_handler(RequestValidationError, _validation_exception_handler)
    app.add_exception_handler(ApplicationProblem, _application_problem_handler)
    app.add_exception_handler(Exception, _unexpected_exception_handler)
