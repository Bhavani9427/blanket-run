"""Unit tests for Phase 2 Step 3 allocations and media delivery handlers."""

from __future__ import annotations

import json

from allocations.handler import lambda_handler as allocations_handler
from allocations.runs import _summarize_run_status
from media.handler import lambda_handler as media_handler


def test_allocations_and_media_handlers_fail_closed_without_jwt() -> None:
    assert (
        allocations_handler(
            {"routeKey": "GET /tasks", "requestContext": {}}, None
        )["statusCode"]
        == 401
    )
    assert (
        media_handler(
            {
                "routeKey": "POST /allocations/{aid}/tasks/{tid}/deliver",
                "pathParameters": {"aid": "A1", "tid": "T1"},
                "requestContext": {},
                "headers": {"Idempotency-Key": "k1"},
            },
            None,
        )["statusCode"]
        == 401
    )
    assert (
        media_handler(
            {"routeKey": "GET /audit-events", "requestContext": {}}, None
        )["statusCode"]
        == 401
    )


def test_summarize_run_status_classification() -> None:
    assert _summarize_run_status([{"status": "COMMITTED"}]) == "COMPLETED"
    assert (
        _summarize_run_status([{"status": "COMMITTED"}, {"status": "FAILED"}])
        == "PARTIAL"
    )
    assert _summarize_run_status([{"status": "FAILED"}]) == "FAILED"


def test_donor_cannot_access_allocation_or_delivery_endpoints() -> None:
    donor_ctx = {
        "requestId": "req-1",
        "authorizer": {
            "jwt": {
                "claims": {
                    "sub": "donor-1",
                    "token_use": "id",
                    "cognito:groups": ["Donor"],
                }
            }
        },
    }
    assert (
        allocations_handler(
            {
                "routeKey": "POST /allocation-runs",
                "requestContext": donor_ctx,
                "headers": {"Idempotency-Key": "k1"},
                "body": json.dumps({"steps": []}),
            },
            None,
        )["statusCode"]
        == 403
    )
    assert (
        media_handler(
            {
                "routeKey": "POST /allocations/{aid}/tasks/{tid}/deliver",
                "pathParameters": {"aid": "A1", "tid": "T1"},
                "requestContext": donor_ctx,
                "headers": {"Idempotency-Key": "k2"},
                "body": json.dumps({}),
            },
            None,
        )["statusCode"]
        == 403
    )
