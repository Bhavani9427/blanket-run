"""Unit tests for AuditEvents builder and validation constraints."""

from __future__ import annotations

import base64
import json
import time
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from shared.audit import AUDIT_TTL_SECONDS, build_audit_item
from shared.errors import ValidationError
from shared.validation import (
    extract_idempotency_key,
    normalize_zone,
    parse_json_body,
    require_decimal_coordinate,
    require_non_negative_int,
    require_urgency,
    validate_allocation_steps,
    validate_split_quantities,
    validate_ttl_seconds,
)


def test_build_audit_item_sets_unix_seconds_ttl() -> None:
    now = int(time.time())
    item = build_audit_item(
        entity_key="ALLOC#ALLOC-1",
        event_type="ALLOCATION_CREATED",
        actor_id="mgr-1",
        actor_role="CentreManager",
        correlation_id="req-123",
        after_state={"quantity": 20},
    )
    assert item["entity_key"] == "ALLOC#ALLOC-1"
    assert isinstance(item["ttl"], int)
    assert now < item["ttl"] <= now + AUDIT_TTL_SECONDS + 5


def test_build_audit_item_formats_microseconds_consistently() -> None:
    whole_second = datetime(2026, 12, 18, 10, 0, 0, 0, tzinfo=timezone.utc)
    item = build_audit_item(
        entity_key="CENTRE#CTR-1",
        event_type="CENTRE_CREATED",
        actor_id="admin-1",
        actor_role="Admin",
        correlation_id="req-1",
        after_state={"status": "ACTIVE"},
        now_dt=whole_second,
    )
    assert item["created_at"] == "2026-12-18T10:00:00.000000Z"
    assert item["event_sk"].startswith("2026-12-18T10:00:00.000000Z#")


def test_validate_ttl_seconds_rejects_milliseconds() -> None:
    ms_timestamp = int(time.time() * 1000) + 86400_000
    with pytest.raises(ValidationError):
        validate_ttl_seconds(ms_timestamp)


def test_validate_split_quantities_enforces_exact_sum_and_bounds() -> None:
    assert validate_split_quantities(60, [20, 20, 20]) == [20, 20, 20]
    with pytest.raises(ValidationError):
        validate_split_quantities(60, [30, 20])
    with pytest.raises(ValidationError):
        validate_split_quantities(21, [1] * 21)


def test_parse_json_body_supports_base64() -> None:
    encoded = base64.b64encode(json.dumps({"quantity": 5}).encode("utf-8")).decode("ascii")
    assert parse_json_body({"body": encoded, "isBase64Encoded": True}) == {"quantity": 5}
    with pytest.raises(ValidationError):
        parse_json_body({"body": "not-json"})


def test_coordinate_and_zone_validation() -> None:
    lat = require_decimal_coordinate(28.6139, "lat", min_val=Decimal("-90"), max_val=Decimal("90"))
    assert lat == Decimal("28.6139")
    with pytest.raises(ValidationError):
        require_decimal_coordinate(95, "lat", min_val=Decimal("-90"), max_val=Decimal("90"))
    with pytest.raises(ValidationError):
        require_decimal_coordinate("NaN", "lat", min_val=Decimal("-90"), max_val=Decimal("90"))
    assert normalize_zone("  south   delhi ") == "SOUTH DELHI"
    with pytest.raises(ValidationError):
        normalize_zone("NORTH#DELHI")


def test_extract_idempotency_key_case_insensitive_and_bounded() -> None:
    assert extract_idempotency_key({"headers": {"idempotency-key": "abc-123"}}) == "abc-123"
    with pytest.raises(ValidationError):
        extract_idempotency_key({"headers": {}}, required=True)
    with pytest.raises(ValidationError):
        extract_idempotency_key({"headers": {"Idempotency-Key": "bad#key"}})


def test_phase2_urgency_non_negative_and_allocation_steps_validation() -> None:
    assert require_urgency("critical") == "CRITICAL"
    with pytest.raises(ValidationError):
        require_urgency("EXTREME")

    assert require_non_negative_int(0, "remaining_qty") == 0
    with pytest.raises(ValidationError):
        require_non_negative_int(-1, "remaining_qty")

    steps = validate_allocation_steps(
        [
            {
                "centre_id": "CTR-1",
                "shelter_id": "SHL-1",
                "request_id": "REQ-1",
                "item_type": "HEAVY_WOOL",
                "quantity": 15,
            }
        ]
    )
    assert len(steps) == 1
    assert steps[0]["quantity"] == 15

    with pytest.raises(ValidationError):
        validate_allocation_steps([])
    with pytest.raises(ValidationError):
        validate_allocation_steps([steps[0]] * 26)
