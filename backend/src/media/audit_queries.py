"""Admin-only AuditEvents DynamoDB query handler (MediaFunction)."""

from __future__ import annotations

import base64
import json
from typing import Any

from botocore.exceptions import ClientError

from shared.audit import record_auth_forbidden
from shared.auth import extract_auth_context, require_roles
from shared.ddb import (
    deserialize_item,
    get_dynamodb_client,
    get_table_name,
    serialize_item,
    serialize_value,
)
from shared.errors import ValidationError, json_response
from shared.validation import require_bounded_str

DEFAULT_LIMIT = 25
MAX_LIMIT = 100


def _decode_cursor(raw_cursor: str) -> dict[str, Any]:
    try:
        padded = raw_cursor + "=" * (-len(raw_cursor) % 4)
        decoded = base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8")
        payload = json.loads(decoded)
    except Exception as exc:  # noqa: BLE001
        raise ValidationError("Invalid pagination cursor.") from exc
    if not isinstance(payload, dict) or not payload:
        raise ValidationError("Invalid pagination cursor.")
    for k, v in payload.items():
        if not isinstance(k, str) or not isinstance(v, str) or not v:
            raise ValidationError("Invalid pagination cursor.")
    return payload


def _encode_cursor(last_key: dict[str, Any] | None) -> str | None:
    if not last_key:
        return None
    plain = deserialize_item(last_key)
    encoded = base64.urlsafe_b64encode(
        json.dumps(plain, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).decode("ascii")
    return encoded.rstrip("=")


def _audit_dto(item: dict[str, Any]) -> dict[str, Any]:
    dto: dict[str, Any] = {
        "entity_key": item.get("entity_key", ""),
        "event_sk": item.get("event_sk", ""),
        "event_id": item.get("event_id", ""),
        "event_type": item.get("event_type", ""),
        "actor_id": item.get("actor_id", ""),
        "actor_role": item.get("actor_role", ""),
        "correlation_id": item.get("correlation_id", ""),
        "created_at": item.get("created_at", ""),
    }
    if item.get("reason"):
        dto["reason"] = item["reason"]
    if "before_state" in item:
        dto["before_state"] = item["before_state"]
    if "after_state" in item:
        dto["after_state"] = item["after_state"]
    return dto


def handle_query_audit_events(event: dict[str, Any]) -> dict[str, Any]:
    """GET /audit-events — Admin-only AuditEvents query with cursor pagination."""
    auth = extract_auth_context(event)
    require_roles(auth, {"Admin"}, on_forbidden=record_auth_forbidden)

    qs = event.get("queryStringParameters") or {}
    raw_entity = (qs.get("entity_key") or "").strip()
    raw_actor = (qs.get("actor_id") or "").strip()
    raw_type = (qs.get("event_type") or "").strip()

    provided = [
        ("entity_key", raw_entity),
        ("actor_id", raw_actor),
        ("event_type", raw_type),
    ]
    active_filters = [(name, val) for name, val in provided if val]
    if len(active_filters) != 1:
        raise ValidationError(
            "Provide exactly one query filter: entity_key, actor_id, or event_type."
        )

    filter_name, filter_raw_val = active_filters[0]
    filter_val = require_bounded_str(filter_raw_val, filter_name, max_len=128)

    raw_limit = qs.get("limit")
    if raw_limit is None or str(raw_limit).strip() == "":
        limit = DEFAULT_LIMIT
    else:
        try:
            limit = int(str(raw_limit).strip())
        except ValueError as exc:
            raise ValidationError("limit must be an integer between 1 and 100.") from exc
        if limit < 1 or limit > MAX_LIMIT:
            raise ValidationError("limit must be an integer between 1 and 100.")

    query_kwargs: dict[str, Any] = {
        "TableName": get_table_name("AUDIT_EVENTS_TABLE"),
        "ScanIndexForward": False,
        "Limit": limit,
    }
    if filter_name == "entity_key":
        query_kwargs["KeyConditionExpression"] = "entity_key = :v"
        query_kwargs["ExpressionAttributeValues"] = {":v": serialize_value(filter_val)}
    elif filter_name == "actor_id":
        query_kwargs["IndexName"] = "ByActorTime"
        query_kwargs["KeyConditionExpression"] = "actor_id = :v"
        query_kwargs["ExpressionAttributeValues"] = {":v": serialize_value(filter_val)}
    else:
        query_kwargs["IndexName"] = "ByEventTypeTime"
        query_kwargs["KeyConditionExpression"] = "event_type = :v"
        query_kwargs["ExpressionAttributeValues"] = {":v": serialize_value(filter_val)}

    raw_cursor = (qs.get("cursor") or "").strip()
    if raw_cursor:
        query_kwargs["ExclusiveStartKey"] = serialize_item(_decode_cursor(raw_cursor))

    try:
        resp = get_dynamodb_client().query(**query_kwargs)
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") == "ValidationException":
            raise ValidationError("Invalid pagination cursor for selected filter.") from exc
        raise

    items = [_audit_dto(deserialize_item(raw)) for raw in (resp.get("Items") or [])]
    next_cursor = _encode_cursor(resp.get("LastEvaluatedKey"))
    return json_response(200, {"events": items, "next_cursor": next_cursor})
