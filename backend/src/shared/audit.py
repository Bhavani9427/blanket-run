"""Append-only AuditEvents record builders (90-day MVP TTL retention)."""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Any

from shared.auth import AuthContext
from shared.ddb import get_dynamodb_client, get_table_name, serialize_item
from shared.validation import validate_ttl_seconds

logger = logging.getLogger(__name__)

AUDIT_RETENTION_DAYS = 90
AUDIT_TTL_SECONDS = AUDIT_RETENTION_DAYS * 86400


def new_event_id() -> str:
    """Generate a unique sortable event identifier."""
    return uuid.uuid4().hex


def build_audit_item(
    entity_key: str,
    event_type: str,
    actor_id: str,
    actor_role: str,
    correlation_id: str,
    after_state: dict[str, Any],
    before_state: dict[str, Any] | None = None,
    reason: str | None = None,
    now_dt: datetime | None = None,
) -> dict[str, Any]:
    """Build a standardized append-only AuditEvents item with 90-day Unix-seconds TTL."""
    now = datetime.now(timezone.utc) if now_dt is None else now_dt
    created_at = now.isoformat(timespec="microseconds").replace("+00:00", "Z")
    event_id = new_event_id()
    now_epoch = int(now.timestamp())
    ttl = validate_ttl_seconds(now_epoch + AUDIT_TTL_SECONDS, now_epoch=now_epoch)

    item: dict[str, Any] = {
        "entity_key": entity_key,
        "event_sk": f"{created_at}#{event_id}",
        "event_id": event_id,
        "event_type": event_type,
        "actor_id": actor_id,
        "actor_role": actor_role,
        "correlation_id": correlation_id,
        "after_state": after_state,
        "created_at": created_at,
        "ttl": ttl,
    }
    if before_state is not None:
        item["before_state"] = before_state
    if reason:
        item["reason"] = reason
    return item


def build_audit_put(
    entity_key: str,
    event_type: str,
    actor_id: str,
    actor_role: str,
    correlation_id: str,
    after_state: dict[str, Any],
    before_state: dict[str, Any] | None = None,
    reason: str | None = None,
) -> dict[str, Any]:
    """Build a TransactWriteItems Put leg targeting BlanketRun-AuditEvents."""
    item = build_audit_item(
        entity_key=entity_key,
        event_type=event_type,
        actor_id=actor_id,
        actor_role=actor_role,
        correlation_id=correlation_id,
        after_state=after_state,
        before_state=before_state,
        reason=reason,
    )
    return {
        "Put": {
            "TableName": get_table_name("AUDIT_EVENTS_TABLE"),
            "Item": serialize_item(item),
            "ConditionExpression": "attribute_not_exists(entity_key) AND attribute_not_exists(event_sk)",
        }
    }


def record_auth_forbidden(auth: AuthContext, reason: str) -> None:
    """Append an AUTH_FORBIDDEN security event for denied authorization checks."""
    try:
        table_name = get_table_name("AUDIT_EVENTS_TABLE")
        item = build_audit_item(
            entity_key=f"AUTH#{auth.sub}",
            event_type="AUTH_FORBIDDEN",
            actor_id=auth.sub,
            actor_role=auth.primary_role,
            correlation_id=auth.request_id,
            after_state={"groups": sorted(auth.groups)},
            reason=reason,
        )
        get_dynamodb_client().put_item(
            TableName=table_name,
            Item=serialize_item(item),
            ConditionExpression="attribute_not_exists(entity_key) AND attribute_not_exists(event_sk)",
        )
    except Exception:  # noqa: BLE001
        # Never mask an authorization denial (403) with a 500 error if audit write fails.
        logger.exception("Failed to append AUTH_FORBIDDEN audit event for subject %s", auth.sub)
