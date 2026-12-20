"""Phase 2 handler router for Shelters & Matching Lambda."""

from __future__ import annotations

from typing import Any, Callable

from shared.errors import (
    AppError,
    NotFoundError,
    error_response,
    unexpected_error_response,
)
from shelters_matching.matching import handle_recommend_matches
from shelters_matching.shelters import (
    handle_create_shelter_request,
    handle_list_my_shelter_requests,
    handle_list_shelter_requests,
    handle_reduce_shelter_request,
    handle_update_shelter_request,
)

_ROUTES: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    "GET /shelters/requests": handle_list_shelter_requests,
    "GET /shelters/requests/my": handle_list_my_shelter_requests,
    "POST /shelters/requests": handle_create_shelter_request,
    "PATCH /shelters/{sid}/requests/{rid}": handle_update_shelter_request,
    "POST /shelters/{sid}/requests/{rid}/reduce": handle_reduce_shelter_request,
    "POST /matching/recommend": handle_recommend_matches,
}


def lambda_handler(event: dict[str, Any], _context: Any) -> dict[str, Any]:
    """Dispatch API Gateway HTTP API v2 routes for shelter requests and matching."""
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
