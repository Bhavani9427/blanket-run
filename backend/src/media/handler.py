"""Media, Delivery Confirmation, S3 Proof Upload URL, and Admin Audit Lambda handler."""

from __future__ import annotations

from typing import Any

from allocations.tasks import handle_deliver_task
from media.audit_queries import handle_query_audit_events
from media.proofs import handle_create_proof_upload_url
from shared.errors import (
    AppError,
    NotFoundError,
    error_response,
    unexpected_error_response,
)


def lambda_handler(event: dict[str, Any], _context: Any) -> dict[str, Any]:
    """Route delivery confirmation, presigned proof upload URLs, and audit queries."""
    try:
        route_key = event.get("routeKey", "")
        if route_key == "POST /allocations/{aid}/tasks/{tid}/deliver":
            return handle_deliver_task(event)
        if route_key == "POST /allocations/{aid}/tasks/{tid}/proof-url":
            return handle_create_proof_upload_url(event)
        if route_key == "GET /audit-events":
            return handle_query_audit_events(event)
        raise NotFoundError(f"Route '{route_key}' not found.")
    except AppError as err:
        return error_response(err)
    except Exception as exc:  # noqa: BLE001
        return unexpected_error_response(exc)
