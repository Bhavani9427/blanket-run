"""Phase 1 handler router for Donations, Centres, and Caller Identity (/me)."""

from __future__ import annotations

import os
from typing import Any, Callable

from donations.centres import (
    get_assigned_centres_for_manager,
    handle_admin_list_centres,
    handle_create_centre,
    handle_get_centre,
    handle_list_centres,
    handle_update_centre,
)
from donations.donations import (
    handle_cancel_donation,
    handle_create_donation,
    handle_get_donation,
    handle_list_centre_donations,
    handle_list_my_donations,
    handle_receive_donation,
)
from shared.auth import extract_auth_context
from shared.errors import (
    AppError,
    NotFoundError,
    error_response,
    json_response,
    unexpected_error_response,
)


def _handle_health(_event: dict[str, Any]) -> dict[str, Any]:
    return json_response(
        200,
        {
            "status": "ok",
            "service": "blanket-run",
            "region": os.environ.get("AWS_REGION", "ap-southeast-2"),
            "environment": os.environ.get("ENVIRONMENT", "dev"),
            "phase": "phase-1-auth-centres-donations",
        },
    )


def _handle_get_me(event: dict[str, Any]) -> dict[str, Any]:
    """GET /me — Return verified Cognito identity, groups, and assigned centres."""
    auth = extract_auth_context(event)
    assigned_centres = (
        get_assigned_centres_for_manager(auth.sub)
        if "CentreManager" in auth.groups
        else []
    )
    return json_response(
        200,
        {
            "sub": auth.sub,
            "email": auth.email,
            "groups": sorted(auth.groups),
            "primary_role": auth.primary_role,
            "assigned_centres": assigned_centres,
        },
    )


_ROUTES: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    "GET /health": _handle_health,
    "GET /me": _handle_get_me,
    "GET /centres": handle_list_centres,
    "GET /admin/centres": handle_admin_list_centres,
    "GET /centres/{id}": handle_get_centre,
    "POST /centres": handle_create_centre,
    "PATCH /centres/{id}": handle_update_centre,
    "GET /centres/{id}/donations": handle_list_centre_donations,
    "POST /donations": handle_create_donation,
    "GET /donations/my": handle_list_my_donations,
    "GET /donations/{id}": handle_get_donation,
    "POST /donations/{id}/receive": handle_receive_donation,
    "POST /donations/{id}/cancel": handle_cancel_donation,
}


def lambda_handler(event: dict[str, Any], _context: Any) -> dict[str, Any]:
    """Dispatch API Gateway HTTP API v2 routes for Phase 1 endpoints."""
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
