"""Phase 2 handler router for Allocations & Delivery Tasks Lambda."""

from __future__ import annotations

from typing import Any, Callable

from allocations.runs import (
    handle_create_allocation_run,
    handle_get_allocation,
    handle_get_allocation_run,
    handle_retry_allocation_run,
)
from allocations.tasks import (
    handle_cancel_task,
    handle_claim_task,
    handle_list_tasks,
    handle_pickup_task,
    handle_release_task,
    handle_split_task,
    handle_unclaim_task,
)
from shared.errors import (
    AppError,
    NotFoundError,
    error_response,
    unexpected_error_response,
)

_ROUTES: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    "POST /allocation-runs": handle_create_allocation_run,
    "GET /allocation-runs/{run_id}": handle_get_allocation_run,
    "POST /allocation-runs/{run_id}/retry": handle_retry_allocation_run,
    "GET /allocations/{aid}": handle_get_allocation,
    "POST /allocations/{aid}/tasks/{tid}/split": handle_split_task,
    "POST /allocations/{aid}/tasks/{tid}/release": handle_release_task,
    "POST /allocations/{aid}/tasks/{tid}/cancel": handle_cancel_task,
    "GET /tasks": handle_list_tasks,
    "POST /allocations/{aid}/tasks/{tid}/claim": handle_claim_task,
    "POST /allocations/{aid}/tasks/{tid}/unclaim": handle_unclaim_task,
    "POST /allocations/{aid}/tasks/{tid}/pickup": handle_pickup_task,
}


def lambda_handler(event: dict[str, Any], _context: Any) -> dict[str, Any]:
    """Dispatch API Gateway HTTP API v2 routes for allocations and delivery tasks."""
    try:
        route_key = event.get("routeKey", "")
        handler = _ROUTES.get(route_key)
        if handler is None:
            raise NotFoundError(f"Unsupported route: {route_key or '<empty>'}")
        return handler(event)
    except AppError as err:
        return error_response(err)
    except Exception as exc:  # noqa: BLE001
        return unexpected_error_response(exc)
