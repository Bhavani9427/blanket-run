"""Typed application errors and API Gateway HTTP API v2 JSON responses."""

from __future__ import annotations

import json
import logging
from decimal import Decimal
from typing import Any

logger = logging.getLogger(__name__)


class AppError(Exception):
    """Base error mapped to an HTTP status code and machine-readable code."""

    def __init__(
        self,
        message: str,
        status_code: int = 500,
        error_code: str = "INTERNAL_ERROR",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.error_code = error_code
        self.details = details or {}


class UnauthorizedError(AppError):
    """Raised when JWT claims are missing or invalid."""

    def __init__(self, message: str = "Authentication required") -> None:
        super().__init__(message, status_code=401, error_code="UNAUTHORIZED")


class ForbiddenError(AppError):
    """Raised when caller lacks the required role, centre scope, or ownership."""

    def __init__(
        self,
        message: str = "Forbidden",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message, status_code=403, error_code="FORBIDDEN", details=details)


class ValidationError(AppError):
    """Raised when request input violates domain schema or bounds."""

    def __init__(
        self,
        message: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            message, status_code=400, error_code="VALIDATION_ERROR", details=details
        )


class NotFoundError(AppError):
    """Raised when a requested entity does not exist."""

    def __init__(self, message: str = "Resource not found") -> None:
        super().__init__(message, status_code=404, error_code="NOT_FOUND")


class ConflictError(AppError):
    """Raised on conditional write failure, state conflict, or double-claim."""

    def __init__(
        self,
        message: str,
        error_code: str = "CONFLICT",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            message, status_code=409, error_code=error_code, details=details
        )


class _DecimalEncoder(json.JSONEncoder):
    def default(self, obj: Any) -> Any:
        if isinstance(obj, Decimal):
            return int(obj) if obj % 1 == 0 else float(obj)
        return super().default(obj)


def json_response(status_code: int, payload: dict[str, Any]) -> dict[str, Any]:
    """Build an API Gateway HTTP API v2 Lambda proxy response."""
    return {
        "statusCode": status_code,
        "headers": {
            "Content-Type": "application/json",
            "Cache-Control": "no-store",
        },
        "body": json.dumps(payload, cls=_DecimalEncoder),
    }


def error_response(err: AppError) -> dict[str, Any]:
    """Convert an AppError into a structured JSON error response."""
    body: dict[str, Any] = {
        "error": err.error_code,
        "message": err.message,
    }
    if err.details:
        body["details"] = err.details
    return json_response(err.status_code, body)


def unexpected_error_response(exc: Exception) -> dict[str, Any]:
    """Log an unhandled exception without leaking internal details to clients."""
    logger.exception("Unhandled exception in Lambda handler: %s", exc)
    return json_response(
        500,
        {
            "error": "INTERNAL_ERROR",
            "message": "An unexpected internal error occurred.",
        },
    )
