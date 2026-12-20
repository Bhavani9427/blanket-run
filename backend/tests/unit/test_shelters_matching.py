"""Unit tests for Phase 2 Step 2 shelters_matching validation, scoring, and auth."""

from __future__ import annotations

import json

from shelters_matching.handler import lambda_handler as shelters_handler
from shelters_matching.matching import haversine_km


def test_haversine_km_computes_expected_distances() -> None:
    assert haversine_km(-33.8688, 151.2093, -33.8688, 151.2093) == 0.0
    # Sydney CBD (-33.8688, 151.2093) to Parramatta (-33.8150, 151.0011) ~ 20 km
    dist = haversine_km(-33.8688, 151.2093, -33.8150, 151.0011)
    assert 18.0 <= dist <= 23.0


def test_shelters_handler_rejects_unauthenticated_and_unknown_routes() -> None:
    unauth = shelters_handler(
        {"routeKey": "GET /shelters/requests", "requestContext": {}}, None
    )
    assert unauth["statusCode"] == 401

    unknown = shelters_handler(
        {"routeKey": "GET /shelters/unknown", "requestContext": {}}, None
    )
    assert unknown["statusCode"] == 404


def test_donor_cannot_create_shelter_request_or_recommend_matches() -> None:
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
    resp1 = shelters_handler(
        {
            "routeKey": "POST /shelters/requests",
            "requestContext": donor_ctx,
            "headers": {"Idempotency-Key": "k1"},
            "body": json.dumps({}),
        },
        None,
    )
    assert resp1["statusCode"] == 403

    resp2 = shelters_handler(
        {
            "routeKey": "POST /matching/recommend",
            "requestContext": donor_ctx,
            "body": json.dumps({}),
        },
        None,
    )
    assert resp2["statusCode"] == 403
