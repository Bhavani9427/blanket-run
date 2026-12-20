"""Request payload and domain constraint validators."""

from __future__ import annotations

import base64
import json
import re
import time
from decimal import Decimal, InvalidOperation
from typing import Any

from shared.errors import ValidationError

ALLOWED_BLANKET_TYPES = frozenset(
    {"HEAVY_WOOL", "THERMAL_FLEECE", "QUILT", "KIDS_BLANKET"}
)
ALLOWED_CENTRE_STATUSES = frozenset({"ACTIVE", "INACTIVE"})
ALLOWED_DONATION_STATUSES = frozenset({"PLEDGED", "RECEIVED", "CANCELLED"})
URGENCY_RANK: dict[str, int] = {
    "CRITICAL": 1,
    "HIGH": 2,
    "MEDIUM": 3,
    "LOW": 4,
}
ALLOWED_URGENCIES = frozenset(URGENCY_RANK.keys())
MAX_SPLIT_CHILDREN = 20
MAX_RUN_STEPS = 25
MAX_REDUCTION_RELEASE_TASKS = 25
MAX_TTL_OFFSET_SECONDS = 50 * 365 * 86400
MAX_DONATION_QUANTITY = 100_000
MAX_SHELTER_QUANTITY = 100_000
MAX_CENTRE_MANAGERS = 50
_IDEMPOTENCY_KEY_RE = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")


def parse_json_body(event: dict[str, Any]) -> dict[str, Any]:
    """Parse API Gateway HTTP API JSON body safely (including base64-encoded bodies)."""
    raw = event.get("body")
    if not raw:
        return {}
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and event.get("isBase64Encoded"):
        try:
            raw = base64.b64decode(raw, validate=True).decode("utf-8")
        except Exception as exc:
            raise ValidationError("Request body is not valid base64-encoded UTF-8.") from exc
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError) as exc:
        raise ValidationError("Request body must be valid JSON.") from exc
    if not isinstance(parsed, dict):
        raise ValidationError("Request JSON body must be an object.")
    return parsed


def require_non_empty_str(value: Any, field_name: str) -> str:
    """Validate that a field is a non-empty string."""
    if not isinstance(value, str) or not value.strip():
        raise ValidationError(f"Field '{field_name}' must be a non-empty string.")
    return value.strip()


def require_bounded_str(
    value: Any,
    field_name: str,
    *,
    min_len: int = 1,
    max_len: int = 200,
    disallow_hash: bool = False,
) -> str:
    """Validate a trimmed non-empty string within explicit length bounds."""
    cleaned = require_non_empty_str(value, field_name)
    if len(cleaned) < min_len or len(cleaned) > max_len:
        raise ValidationError(
            f"Field '{field_name}' must be between {min_len} and {max_len} characters."
        )
    if disallow_hash and "#" in cleaned:
        raise ValidationError(f"Field '{field_name}' cannot contain '#'.")
    return cleaned


def require_optional_bounded_str(
    value: Any,
    field_name: str,
    *,
    max_len: int = 500,
) -> str | None:
    """Validate an optional string field, returning None if omitted or blank."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValidationError(f"Field '{field_name}' must be a string.")
    cleaned = value.strip()
    if not cleaned:
        return None
    if len(cleaned) > max_len:
        raise ValidationError(
            f"Field '{field_name}' cannot exceed {max_len} characters."
        )
    return cleaned


def require_positive_int(
    value: Any,
    field_name: str,
    *,
    max_value: int | None = None,
) -> int:
    """Validate that a field is a strictly positive integer (excluding booleans)."""
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValidationError(f"Field '{field_name}' must be a positive integer.")
    if max_value is not None and value > max_value:
        raise ValidationError(
            f"Field '{field_name}' cannot exceed {max_value}."
        )
    return value


def require_decimal_coordinate(
    value: Any,
    field_name: str,
    *,
    min_val: Decimal,
    max_val: Decimal,
) -> Decimal:
    """Validate and convert a geographic coordinate to Decimal for DynamoDB."""
    if isinstance(value, bool) or value is None:
        raise ValidationError(f"Field '{field_name}' must be a valid coordinate.")
    try:
        dec = Decimal(str(value).strip())
    except (InvalidOperation, ValueError) as exc:
        raise ValidationError(f"Field '{field_name}' must be a valid decimal number.") from exc
    if not dec.is_finite() or dec < min_val or dec > max_val:
        raise ValidationError(
            f"Field '{field_name}' must be between {min_val} and {max_val}."
        )
    return dec


def normalize_zone(value: Any) -> str:
    """Validate and normalize a collection-centre zone string."""
    cleaned = require_bounded_str(value, "zone", max_len=64, disallow_hash=True)
    return " ".join(cleaned.split()).upper()


def require_centre_status(value: Any) -> str:
    """Validate collection centre lifecycle status."""
    status = require_non_empty_str(value, "status").upper()
    if status not in ALLOWED_CENTRE_STATUSES:
        raise ValidationError(
            f"Unsupported centre status '{status}'.",
            details={"allowed": sorted(ALLOWED_CENTRE_STATUSES)},
        )
    return status


def validate_manager_ids(value: Any) -> list[str]:
    """Validate a deduplicated list of Cognito subject IDs for CentreManager scope."""
    if not isinstance(value, list):
        raise ValidationError("Field 'assigned_manager_ids' must be a list of user IDs.")
    if len(value) > MAX_CENTRE_MANAGERS:
        raise ValidationError(
            f"Field 'assigned_manager_ids' cannot exceed {MAX_CENTRE_MANAGERS} entries."
        )
    deduped: list[str] = []
    seen: set[str] = set()
    for entry in value:
        sub = require_bounded_str(
            entry, "assigned_manager_ids[]", max_len=128, disallow_hash=True
        )
        if sub not in seen:
            seen.add(sub)
            deduped.append(sub)
    return deduped


def extract_idempotency_key(event: dict[str, Any], required: bool = True) -> str | None:
    """Extract and validate Idempotency-Key header case-insensitively."""
    headers = event.get("headers") or {}
    if not isinstance(headers, dict):
        headers = {}
    raw_key: Any = None
    for k, v in headers.items():
        if isinstance(k, str) and k.lower() == "idempotency-key":
            raw_key = v
            break
    if raw_key is None or (isinstance(raw_key, str) and not raw_key.strip()):
        if required:
            raise ValidationError("Missing required 'Idempotency-Key' header.")
        return None
    if not isinstance(raw_key, str):
        raise ValidationError("Header 'Idempotency-Key' must be a string.")
    key = raw_key.strip()
    if not _IDEMPOTENCY_KEY_RE.match(key):
        raise ValidationError(
            "Header 'Idempotency-Key' must be 1-128 characters of [A-Za-z0-9._:-]."
        )
    return key


def validate_donation_status_filter(value: Any) -> str | None:
    """Validate optional donation status query filter."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    status = require_non_empty_str(value, "status").upper()
    if status not in ALLOWED_DONATION_STATUSES:
        raise ValidationError(
            f"Unsupported donation status filter '{status}'.",
            details={"allowed": sorted(ALLOWED_DONATION_STATUSES)},
        )
    return status


def require_blanket_type(value: Any) -> str:
    """Validate blanket item type against the approved catalog."""
    item_type = require_non_empty_str(value, "item_type")
    if item_type not in ALLOWED_BLANKET_TYPES:
        raise ValidationError(
            f"Unsupported item_type '{item_type}'.",
            details={"allowed": sorted(ALLOWED_BLANKET_TYPES)},
        )
    return item_type


def validate_split_quantities(parent_qty: int, quantities: Any) -> list[int]:
    """Validate task split counts (2 <= k <= 20) and exact quantity conservation."""
    if not isinstance(quantities, list):
        raise ValidationError("Field 'quantities' must be a list of positive integers.")
    if len(quantities) < 2 or len(quantities) > MAX_SPLIT_CHILDREN:
        raise ValidationError(
            f"Task split requires between 2 and {MAX_SPLIT_CHILDREN} child tasks."
        )
    validated = [require_positive_int(q, "quantities[]") for q in quantities]
    if sum(validated) != parent_qty:
        raise ValidationError(
            "Child task quantities must sum exactly to the parent task quantity.",
            details={"parent_qty": parent_qty, "child_sum": sum(validated)},
        )
    return validated


def validate_ttl_seconds(ttl_epoch: int, now_epoch: int | None = None) -> int:
    """Guard against millisecond timestamps or string dates in DynamoDB TTL attributes."""
    if isinstance(ttl_epoch, bool) or not isinstance(ttl_epoch, int):
        raise ValidationError("TTL must be an integer Unix epoch timestamp in seconds.")
    now = int(time.time()) if now_epoch is None else now_epoch
    if ttl_epoch <= now:
        raise ValidationError("TTL must be in the future.")
    if ttl_epoch > now + MAX_TTL_OFFSET_SECONDS:
        raise ValidationError(
            "TTL exceeds 50 years; verify timestamp is in Unix seconds, not milliseconds."
        )
    return ttl_epoch


def require_non_negative_int(
    value: Any,
    field_name: str,
    *,
    max_value: int | None = None,
) -> int:
    """Validate that a field is a non-negative integer (excluding booleans)."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValidationError(f"Field '{field_name}' must be a non-negative integer.")
    if max_value is not None and value > max_value:
        raise ValidationError(f"Field '{field_name}' cannot exceed {max_value}.")
    return value


def require_urgency(value: Any) -> str:
    """Validate shelter request urgency against the approved priority tiers."""
    urgency = require_non_empty_str(value, "urgency").upper()
    if urgency not in ALLOWED_URGENCIES:
        raise ValidationError(
            f"Unsupported urgency '{urgency}'.",
            details={"allowed": sorted(ALLOWED_URGENCIES)},
        )
    return urgency


def validate_allocation_steps(value: Any) -> list[dict[str, Any]]:
    """Validate AllocationRun steps (1..25) and each step's schema."""
    if not isinstance(value, list) or not value:
        raise ValidationError("Field 'steps' must be a non-empty list.")
    if len(value) > MAX_RUN_STEPS:
        raise ValidationError(
            f"AllocationRun cannot exceed {MAX_RUN_STEPS} steps."
        )
    validated: list[dict[str, Any]] = []
    for idx, raw_step in enumerate(value):
        if not isinstance(raw_step, dict):
            raise ValidationError(f"steps[{idx}] must be an object.")
        validated.append(
            {
                "centre_id": require_bounded_str(
                    raw_step.get("centre_id"),
                    f"steps[{idx}].centre_id",
                    max_len=64,
                    disallow_hash=True,
                ),
                "shelter_id": require_bounded_str(
                    raw_step.get("shelter_id"),
                    f"steps[{idx}].shelter_id",
                    max_len=64,
                    disallow_hash=True,
                ),
                "request_id": require_bounded_str(
                    raw_step.get("request_id"),
                    f"steps[{idx}].request_id",
                    max_len=64,
                    disallow_hash=True,
                ),
                "item_type": require_blanket_type(raw_step.get("item_type")),
                "quantity": require_positive_int(
                    raw_step.get("quantity"),
                    f"steps[{idx}].quantity",
                    max_value=MAX_SHELTER_QUANTITY,
                ),
            }
        )
    return validated
