"""Donation pledge, listing, intake, and cancellation handlers (Phase 1)."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from boto3.dynamodb.conditions import Attr, Key

from donations.centres import CENTRE_METADATA_SK, get_centre_metadata
from shared.audit import build_audit_put, record_auth_forbidden
from shared.auth import (
    extract_auth_context,
    require_centre_scope,
    require_owner_or_admin,
    require_roles,
)
from shared.ddb import (
    build_idempotency_put,
    compute_request_hash,
    deserialize_item,
    execute_idempotent_transaction,
    get_dynamodb_client,
    get_dynamodb_resource,
    get_table_name,
    resolve_idempotent_replay,
    scope_idempotency_key,
    serialize_item,
    serialize_value,
)
from shared.errors import ConflictError, NotFoundError, json_response
from shared.validation import (
    MAX_DONATION_QUANTITY,
    extract_idempotency_key,
    parse_json_body,
    require_blanket_type,
    require_bounded_str,
    require_optional_bounded_str,
    require_positive_int,
    validate_donation_status_filter,
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _get_donation(donation_id: str, *, consistent_read: bool = True) -> dict[str, Any] | None:
    response = get_dynamodb_client().get_item(
        TableName=get_table_name("DONATIONS_TABLE"),
        Key=serialize_item({"donation_id": donation_id}),
        ConsistentRead=consistent_read,
    )
    raw = response.get("Item")
    return deserialize_item(raw) if raw else None


def _donation_dto(item: dict[str, Any]) -> dict[str, Any]:
    dto: dict[str, Any] = {
        "donation_id": item["donation_id"],
        "donor_id": item["donor_id"],
        "donor_email": item.get("donor_email", ""),
        "centre_id": item["centre_id"],
        "centre_name": item.get("centre_name", ""),
        "item_type": item["item_type"],
        "quantity": int(item["quantity"]),
        "status": item["status"],
        "created_at": item["created_at"],
        "updated_at": item.get("updated_at", item["created_at"]),
    }
    if item.get("notes"):
        dto["notes"] = item["notes"]
    if item.get("received_at"):
        dto["received_at"] = item["received_at"]
    if item.get("received_by"):
        dto["received_by"] = item["received_by"]
    if item.get("cancelled_at"):
        dto["cancelled_at"] = item["cancelled_at"]
    if item.get("cancelled_by"):
        dto["cancelled_by"] = item["cancelled_by"]
    return dto


def _json_dumps_safe(payload: dict[str, Any]) -> str:
    return json.dumps(
        payload,
        default=lambda v: int(v)
        if isinstance(v, Decimal) and v % 1 == 0
        else float(v)
        if isinstance(v, Decimal)
        else str(v),
    )


def handle_create_donation(event: dict[str, Any]) -> dict[str, Any]:
    """POST /donations — Donor or Admin pledges a blanket donation to an active centre."""
    auth = extract_auth_context(event)
    require_roles(auth, {"Donor", "Admin"}, on_forbidden=record_auth_forbidden)

    idempotency_key = extract_idempotency_key(event, required=True)
    assert idempotency_key is not None

    body = parse_json_body(event)
    centre_id = require_bounded_str(
        body.get("centre_id"), "centre_id", max_len=64, disallow_hash=True
    )
    item_type = require_blanket_type(body.get("item_type"))
    quantity = require_positive_int(
        body.get("quantity"), "quantity", max_value=MAX_DONATION_QUANTITY
    )
    notes = require_optional_bounded_str(body.get("notes"), "notes", max_len=500)

    scoped_key = scope_idempotency_key(auth.sub, "POST /donations", idempotency_key)
    request_hash = compute_request_hash(
        "POST",
        "/donations",
        {
            "centre_id": centre_id,
            "item_type": item_type,
            "quantity": quantity,
            "notes": notes,
        },
    )
    replay = resolve_idempotent_replay(scoped_key, request_hash)
    if replay is not None:
        return replay

    centre = get_centre_metadata(centre_id, consistent_read=True)
    if centre is None:
        raise NotFoundError(f"Collection centre '{centre_id}' not found.")
    if centre.get("status") != "ACTIVE":
        raise ConflictError(
            f"Collection centre '{centre_id}' is not active.",
            error_code="CENTRE_INACTIVE",
        )

    donation_id = f"DON-{uuid.uuid4().hex[:10].upper()}"
    now_iso = _utc_now_iso()
    donation_item: dict[str, Any] = {
        "donation_id": donation_id,
        "donor_id": auth.sub,
        "donor_email": auth.email,
        "centre_id": centre_id,
        "centre_name": centre["centre_name"],
        "item_type": item_type,
        "quantity": quantity,
        "status": "PLEDGED",
        "created_at": now_iso,
        "updated_at": now_iso,
        "status_created_at": f"PLEDGED#{now_iso}",
    }
    if notes is not None:
        donation_item["notes"] = notes

    response_payload = {"donation": _donation_dto(donation_item)}
    response_body = _json_dumps_safe(response_payload)

    transact_items: list[dict[str, Any]] = [
        {
            "ConditionCheck": {
                "TableName": get_table_name("CENTRE_INVENTORY_TABLE"),
                "Key": serialize_item(
                    {"centre_id": centre_id, "item_type": CENTRE_METADATA_SK}
                ),
                "ConditionExpression": "attribute_exists(centre_id) AND #st = :active",
                "ExpressionAttributeNames": {"#st": "status"},
                "ExpressionAttributeValues": {":active": serialize_value("ACTIVE")},
            }
        },
        {
            "Put": {
                "TableName": get_table_name("DONATIONS_TABLE"),
                "Item": serialize_item(donation_item),
                "ConditionExpression": "attribute_not_exists(donation_id)",
            }
        },
        build_idempotency_put(
            idempotency_key=scoped_key,
            response_code=201,
            response_body=response_body,
            request_hash=request_hash,
        ),
        build_audit_put(
            entity_key=f"DONATION#{donation_id}",
            event_type="DONATION_PLEDGED",
            actor_id=auth.sub,
            actor_role=auth.primary_role,
            correlation_id=auth.request_id,
            after_state=_donation_dto(donation_item),
        ),
    ]

    replay = execute_idempotent_transaction(
        transact_items,
        scoped_key=scoped_key,
        request_hash=request_hash,
        conflict_message="Unable to pledge donation because centre state or key conflicted.",
    )
    if replay is not None:
        return replay

    return json_response(201, response_payload)


def handle_list_my_donations(event: dict[str, Any]) -> dict[str, Any]:
    """GET /donations/my — List donations owned by the authenticated caller."""
    auth = extract_auth_context(event)
    require_roles(auth, {"Donor", "Admin"}, on_forbidden=record_auth_forbidden)

    query_params = event.get("queryStringParameters") or {}
    status_filter = validate_donation_status_filter(query_params.get("status"))

    table = get_dynamodb_resource().Table(get_table_name("DONATIONS_TABLE"))
    query_kwargs: dict[str, Any] = {
        "IndexName": "ByDonor",
        "KeyConditionExpression": Key("donor_id").eq(auth.sub),
        "ScanIndexForward": False,
        "Limit": 100,
    }
    if status_filter is not None:
        query_kwargs["FilterExpression"] = Attr("status").eq(status_filter)

    donations: list[dict[str, Any]] = []
    while len(donations) < 100:
        resp = table.query(**query_kwargs)
        for item in resp.get("Items", []):
            donations.append(_donation_dto(item))
            if len(donations) >= 100:
                break
        last_key = resp.get("LastEvaluatedKey")
        if not last_key:
            break
        query_kwargs["ExclusiveStartKey"] = last_key

    return json_response(200, {"donations": donations, "count": len(donations)})


def handle_get_donation(event: dict[str, Any]) -> dict[str, Any]:
    """GET /donations/{id} — Fetch a single donation with strict IDOR enforcement."""
    auth = extract_auth_context(event)
    require_roles(
        auth,
        {"Donor", "CentreManager", "Admin"},
        on_forbidden=record_auth_forbidden,
    )

    path_params = event.get("pathParameters") or {}
    donation_id = require_bounded_str(
        path_params.get("id"), "id", max_len=64, disallow_hash=True
    )
    donation = _get_donation(donation_id, consistent_read=True)
    if donation is None:
        raise NotFoundError(f"Donation '{donation_id}' not found.")

    if "Admin" not in auth.groups and donation["donor_id"] != auth.sub:
        if "CentreManager" in auth.groups:
            centre = get_centre_metadata(donation["centre_id"], consistent_read=True)
            managers = set((centre or {}).get("assigned_manager_ids") or [])
            require_centre_scope(
                auth,
                donation["centre_id"],
                managers,
                on_forbidden=record_auth_forbidden,
            )
        else:
            require_owner_or_admin(
                auth, donation["donor_id"], on_forbidden=record_auth_forbidden
            )

    return json_response(200, {"donation": _donation_dto(donation)})


def handle_list_centre_donations(event: dict[str, Any]) -> dict[str, Any]:
    """GET /centres/{id}/donations — List donations for a centre (assigned manager or Admin)."""
    auth = extract_auth_context(event)
    require_roles(auth, {"CentreManager", "Admin"}, on_forbidden=record_auth_forbidden)

    path_params = event.get("pathParameters") or {}
    centre_id = require_bounded_str(
        path_params.get("id"), "id", max_len=64, disallow_hash=True
    )
    centre = get_centre_metadata(centre_id, consistent_read=True)
    if centre is None:
        raise NotFoundError(f"Collection centre '{centre_id}' not found.")

    require_centre_scope(
        auth,
        centre_id,
        set(centre.get("assigned_manager_ids") or []),
        on_forbidden=record_auth_forbidden,
    )

    query_params = event.get("queryStringParameters") or {}
    status_filter = validate_donation_status_filter(query_params.get("status"))

    table = get_dynamodb_resource().Table(get_table_name("DONATIONS_TABLE"))
    key_cond = Key("centre_id").eq(centre_id)
    if status_filter is not None:
        key_cond = key_cond & Key("status_created_at").begins_with(f"{status_filter}#")

    resp = table.query(
        IndexName="ByCentreStatus",
        KeyConditionExpression=key_cond,
        ScanIndexForward=False,
        Limit=100,
    )
    donations = [_donation_dto(item) for item in resp.get("Items", [])]
    return json_response(200, {"donations": donations, "count": len(donations)})


def handle_receive_donation(event: dict[str, Any]) -> dict[str, Any]:
    """POST /donations/{id}/receive — Atomically intake donation and increment inventory."""
    auth = extract_auth_context(event)
    require_roles(auth, {"CentreManager", "Admin"}, on_forbidden=record_auth_forbidden)

    idempotency_key = extract_idempotency_key(event, required=True)
    assert idempotency_key is not None

    path_params = event.get("pathParameters") or {}
    donation_id = require_bounded_str(
        path_params.get("id"), "id", max_len=64, disallow_hash=True
    )
    body = parse_json_body(event)
    notes = require_optional_bounded_str(body.get("notes"), "notes", max_len=500)

    scoped_key = scope_idempotency_key(
        auth.sub, f"POST /donations/{donation_id}/receive", idempotency_key
    )
    request_hash = compute_request_hash(
        "POST",
        f"/donations/{donation_id}/receive",
        {"donation_id": donation_id, "notes": notes},
    )
    replay = resolve_idempotent_replay(scoped_key, request_hash)
    if replay is not None:
        return replay

    donation = _get_donation(donation_id, consistent_read=True)
    if donation is None:
        raise NotFoundError(f"Donation '{donation_id}' not found.")

    centre_id = donation["centre_id"]
    centre = get_centre_metadata(centre_id, consistent_read=True)
    if centre is None:
        raise NotFoundError(f"Collection centre '{centre_id}' not found.")

    require_centre_scope(
        auth,
        centre_id,
        set(centre.get("assigned_manager_ids") or []),
        on_forbidden=record_auth_forbidden,
    )

    if donation["status"] != "PLEDGED":
        raise ConflictError(
            f"Donation '{donation_id}' cannot be received in status '{donation['status']}'.",
            error_code="INVALID_DONATION_STATUS",
        )

    now_iso = _utc_now_iso()
    qty = int(donation["quantity"])
    item_type = donation["item_type"]
    new_status_created_at = f"RECEIVED#{donation['created_at']}"

    updated_donation = {
        **donation,
        "status": "RECEIVED",
        "status_created_at": new_status_created_at,
        "received_at": now_iso,
        "received_by": auth.sub,
        "updated_at": now_iso,
    }
    response_payload = {"donation": _donation_dto(updated_donation)}
    response_body = _json_dumps_safe(response_payload)

    transact_items: list[dict[str, Any]] = [
        {
            "Update": {
                "TableName": get_table_name("DONATIONS_TABLE"),
                "Key": serialize_item({"donation_id": donation_id}),
                "UpdateExpression": (
                    "SET #st = :received, status_created_at = :sca, "
                    "received_at = :now, received_by = :actor, updated_at = :now"
                ),
                "ConditionExpression": "attribute_exists(donation_id) AND #st = :pledged",
                "ExpressionAttributeNames": {"#st": "status"},
                "ExpressionAttributeValues": {
                    ":received": serialize_value("RECEIVED"),
                    ":pledged": serialize_value("PLEDGED"),
                    ":sca": serialize_value(new_status_created_at),
                    ":now": serialize_value(now_iso),
                    ":actor": serialize_value(auth.sub),
                },
            }
        },
        {
            "Update": {
                "TableName": get_table_name("CENTRE_INVENTORY_TABLE"),
                "Key": serialize_item({"centre_id": centre_id, "item_type": item_type}),
                "UpdateExpression": "ADD available_qty :qty, total_received_qty :qty SET updated_at = :now",
                "ConditionExpression": "attribute_exists(centre_id) AND attribute_exists(item_type)",
                "ExpressionAttributeValues": {
                    ":qty": serialize_value(qty),
                    ":now": serialize_value(now_iso),
                },
            }
        },
        build_idempotency_put(
            idempotency_key=scoped_key,
            response_code=200,
            response_body=response_body,
            request_hash=request_hash,
        ),
        build_audit_put(
            entity_key=f"DONATION#{donation_id}",
            event_type="DONATION_RECEIVED",
            actor_id=auth.sub,
            actor_role=auth.primary_role,
            correlation_id=auth.request_id,
            before_state={"status": "PLEDGED"},
            after_state={
                "status": "RECEIVED",
                "centre_id": centre_id,
                "item_type": item_type,
                "quantity": qty,
            },
            reason=notes,
        ),
    ]

    replay = execute_idempotent_transaction(
        transact_items,
        scoped_key=scoped_key,
        request_hash=request_hash,
        conflict_message="Donation intake conflicted with a concurrent update.",
        conflict_code="DONATION_RECEIVE_CONFLICT",
    )
    if replay is not None:
        return replay

    return json_response(200, response_payload)


def handle_cancel_donation(event: dict[str, Any]) -> dict[str, Any]:
    """POST /donations/{id}/cancel — Cancel a PLEDGED donation (owner or Admin)."""
    auth = extract_auth_context(event)
    require_roles(auth, {"Donor", "Admin"}, on_forbidden=record_auth_forbidden)

    idempotency_key = extract_idempotency_key(event, required=True)
    assert idempotency_key is not None

    path_params = event.get("pathParameters") or {}
    donation_id = require_bounded_str(
        path_params.get("id"), "id", max_len=64, disallow_hash=True
    )
    body = parse_json_body(event)
    reason = require_optional_bounded_str(body.get("reason"), "reason", max_len=500)

    scoped_key = scope_idempotency_key(
        auth.sub, f"POST /donations/{donation_id}/cancel", idempotency_key
    )
    request_hash = compute_request_hash(
        "POST",
        f"/donations/{donation_id}/cancel",
        {"donation_id": donation_id, "reason": reason},
    )
    replay = resolve_idempotent_replay(scoped_key, request_hash)
    if replay is not None:
        return replay

    donation = _get_donation(donation_id, consistent_read=True)
    if donation is None:
        raise NotFoundError(f"Donation '{donation_id}' not found.")

    require_owner_or_admin(auth, donation["donor_id"], on_forbidden=record_auth_forbidden)

    if donation["status"] != "PLEDGED":
        raise ConflictError(
            f"Donation '{donation_id}' cannot be cancelled in status '{donation['status']}'.",
            error_code="INVALID_DONATION_STATUS",
        )

    now_iso = _utc_now_iso()
    new_status_created_at = f"CANCELLED#{donation['created_at']}"
    updated_donation = {
        **donation,
        "status": "CANCELLED",
        "status_created_at": new_status_created_at,
        "cancelled_at": now_iso,
        "cancelled_by": auth.sub,
        "updated_at": now_iso,
    }
    response_payload = {"donation": _donation_dto(updated_donation)}
    response_body = _json_dumps_safe(response_payload)

    transact_items: list[dict[str, Any]] = [
        {
            "Update": {
                "TableName": get_table_name("DONATIONS_TABLE"),
                "Key": serialize_item({"donation_id": donation_id}),
                "UpdateExpression": (
                    "SET #st = :cancelled, status_created_at = :sca, "
                    "cancelled_at = :now, cancelled_by = :actor, updated_at = :now"
                ),
                "ConditionExpression": "attribute_exists(donation_id) AND #st = :pledged",
                "ExpressionAttributeNames": {"#st": "status"},
                "ExpressionAttributeValues": {
                    ":cancelled": serialize_value("CANCELLED"),
                    ":pledged": serialize_value("PLEDGED"),
                    ":sca": serialize_value(new_status_created_at),
                    ":now": serialize_value(now_iso),
                    ":actor": serialize_value(auth.sub),
                },
            }
        },
        build_idempotency_put(
            idempotency_key=scoped_key,
            response_code=200,
            response_body=response_body,
            request_hash=request_hash,
        ),
        build_audit_put(
            entity_key=f"DONATION#{donation_id}",
            event_type="DONATION_CANCELLED",
            actor_id=auth.sub,
            actor_role=auth.primary_role,
            correlation_id=auth.request_id,
            before_state={"status": "PLEDGED"},
            after_state={"status": "CANCELLED"},
            reason=reason,
        ),
    ]

    replay = execute_idempotent_transaction(
        transact_items,
        scoped_key=scoped_key,
        request_hash=request_hash,
        conflict_message="Donation cancellation conflicted with a concurrent update.",
        conflict_code="DONATION_CANCEL_CONFLICT",
    )
    if replay is not None:
        return replay

    return json_response(200, response_payload)
