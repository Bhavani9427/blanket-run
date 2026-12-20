"""Delivery task split, release, cancel, claim, unclaim, pickup, and delivery."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from boto3.dynamodb.conditions import Key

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
from shared.errors import ConflictError, ForbiddenError, NotFoundError, ValidationError, json_response
from shared.validation import (
    extract_idempotency_key,
    parse_json_body,
    require_bounded_str,
    require_optional_bounded_str,
    validate_split_quantities,
)

ALLOWED_TASK_STATUSES = frozenset(
    {
        "OPEN_FOR_CLAIM",
        "SPLIT",
        "CLAIMED",
        "IN_TRANSIT",
        "DELIVERED",
        "RELEASED",
        "CANCELLED",
    }
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _json_dumps_safe(payload: dict[str, Any]) -> str:
    return json.dumps(
        payload,
        default=lambda v: int(v)
        if isinstance(v, Decimal) and v % 1 == 0
        else float(v)
        if isinstance(v, Decimal)
        else str(v),
    )


def _get_task(aid: str, tid: str) -> dict[str, Any] | None:
    resp = get_dynamodb_client().get_item(
        TableName=get_table_name("ALLOCATIONS_TABLE"),
        Key=serialize_item({"allocation_id": aid, "record_sk": f"TASK#{tid}"}),
        ConsistentRead=True,
    )
    raw = resp.get("Item")
    return deserialize_item(raw) if raw else None


def _get_alloc_header(aid: str) -> dict[str, Any] | None:
    resp = get_dynamodb_client().get_item(
        TableName=get_table_name("ALLOCATIONS_TABLE"),
        Key=serialize_item({"allocation_id": aid, "record_sk": "ALLOC"}),
        ConsistentRead=True,
    )
    raw = resp.get("Item")
    return deserialize_item(raw) if raw else None


def _get_centre_meta(centre_id: str) -> dict[str, Any] | None:
    resp = get_dynamodb_client().get_item(
        TableName=get_table_name("CENTRE_INVENTORY_TABLE"),
        Key=serialize_item({"centre_id": centre_id, "item_type": "METADATA"}),
        ConsistentRead=True,
    )
    raw = resp.get("Item")
    return deserialize_item(raw) if raw else None


def _task_dto(item: dict[str, Any]) -> dict[str, Any]:
    dto: dict[str, Any] = {
        "allocation_id": item["allocation_id"],
        "task_id": item["task_id"],
        "centre_id": item["centre_id"],
        "shelter_id": item["shelter_id"],
        "request_id": item["request_id"],
        "item_type": item["item_type"],
        "quantity": int(item["quantity"]),
        "task_status": item["task_status"],
        "parent_task_id": item.get("parent_task_id"),
        "child_task_ids": list(item.get("child_task_ids") or []),
        "created_at": item["created_at"],
        "updated_at": item["updated_at"],
    }
    if item.get("volunteer_id"):
        dto["volunteer_id"] = item["volunteer_id"]
    if item.get("claimed_at"):
        dto["claimed_at"] = item["claimed_at"]
    if item.get("picked_up_at"):
        dto["picked_up_at"] = item["picked_up_at"]
    if item.get("delivered_at"):
        dto["delivered_at"] = item["delivered_at"]
    if item.get("proof_s3_key"):
        dto["proof_s3_key"] = item["proof_s3_key"]
    return dto


def _extract_aid_tid(event: dict[str, Any]) -> tuple[str, str]:
    params = event.get("pathParameters") or {}
    aid = require_bounded_str(params.get("aid"), "aid", max_len=64, disallow_hash=True)
    tid = require_bounded_str(params.get("tid"), "tid", max_len=64, disallow_hash=True)
    return aid, tid


def handle_list_tasks(event: dict[str, Any]) -> dict[str, Any]:
    """GET /tasks — List open tasks or tasks assigned to the authenticated volunteer."""
    auth = extract_auth_context(event)
    require_roles(
        auth,
        {"Volunteer", "CentreManager", "Admin"},
        on_forbidden=record_auth_forbidden,
    )

    params = event.get("queryStringParameters") or {}
    mine = str(params.get("mine", "")).strip().lower() == "true"
    table = get_dynamodb_resource().Table(get_table_name("ALLOCATIONS_TABLE"))

    if mine:
        resp = table.query(
            IndexName="TasksByVolunteer",
            KeyConditionExpression=Key("volunteer_id").eq(auth.sub),
            ScanIndexForward=False,
            Limit=100,
        )
        items = resp.get("Items", [])
    else:
        status_filter = str(params.get("status") or "OPEN_FOR_CLAIM").strip().upper()
        if status_filter not in ALLOWED_TASK_STATUSES:
            from shared.errors import ValidationError

            raise ValidationError(
                f"Unsupported task status '{status_filter}'.",
                details={"allowed": sorted(ALLOWED_TASK_STATUSES)},
            )
        resp = table.query(
            IndexName="TasksByStatusCreated",
            KeyConditionExpression=Key("task_status").eq(status_filter),
            ScanIndexForward=True,
            Limit=100,
        )
        items = resp.get("Items", [])

    tasks = [_task_dto(item) for item in items]
    return json_response(200, {"tasks": tasks, "count": len(tasks)})


def handle_split_task(event: dict[str, Any]) -> dict[str, Any]:
    """POST /allocations/{aid}/tasks/{tid}/split — Split OPEN_FOR_CLAIM task into 2..20 children."""
    auth = extract_auth_context(event)
    require_roles(auth, {"CentreManager", "Admin"}, on_forbidden=record_auth_forbidden)

    idempotency_key = extract_idempotency_key(event, required=True)
    assert idempotency_key is not None

    aid, tid = _extract_aid_tid(event)
    body = parse_json_body(event)
    raw_quantities = body.get("quantities")

    scoped_key = scope_idempotency_key(
        auth.sub, f"POST /allocations/{aid}/tasks/{tid}/split", idempotency_key
    )
    request_hash = compute_request_hash(
        "POST",
        f"/allocations/{aid}/tasks/{tid}/split",
        {"aid": aid, "tid": tid, "quantities": raw_quantities},
    )
    replay = resolve_idempotent_replay(scoped_key, request_hash)
    if replay is not None:
        return replay

    parent = _get_task(aid, tid)
    if parent is None:
        raise NotFoundError(f"Task '{aid}/{tid}' not found.")

    meta = _get_centre_meta(parent["centre_id"])
    require_centre_scope(
        auth,
        parent["centre_id"],
        set((meta or {}).get("assigned_manager_ids") or []),
        on_forbidden=record_auth_forbidden,
    )

    if parent["task_status"] != "OPEN_FOR_CLAIM":
        raise ConflictError(
            f"Only OPEN_FOR_CLAIM tasks can be split (current: {parent['task_status']}).",
            error_code="INVALID_TASK_STATUS",
        )

    quantities = validate_split_quantities(int(parent["quantity"]), raw_quantities)
    now_iso = _utc_now_iso()
    child_items: list[dict[str, Any]] = []
    child_ids: list[str] = []

    for q in quantities:
        cid = f"TASK-{uuid.uuid4().hex[:10].upper()}"
        child_ids.append(cid)
        child_items.append(
            {
                "allocation_id": aid,
                "record_sk": f"TASK#{cid}",
                "task_id": cid,
                "parent_task_id": tid,
                "run_id": parent.get("run_id"),
                "centre_id": parent["centre_id"],
                "shelter_id": parent["shelter_id"],
                "request_id": parent["request_id"],
                "item_type": parent["item_type"],
                "quantity": q,
                "task_status": "OPEN_FOR_CLAIM",
                "child_task_ids": [],
                "created_at": now_iso,
                "updated_at": now_iso,
            }
        )

    updated_parent = {
        **parent,
        "task_status": "SPLIT",
        "child_task_ids": child_ids,
        "updated_at": now_iso,
    }
    response_payload = {
        "parent_task": _task_dto(updated_parent),
        "children": [_task_dto(c) for c in child_items],
    }
    response_body = _json_dumps_safe(response_payload)

    transact_items: list[dict[str, Any]] = [
        {
            "Update": {
                "TableName": get_table_name("ALLOCATIONS_TABLE"),
                "Key": serialize_item({"allocation_id": aid, "record_sk": f"TASK#{tid}"}),
                "UpdateExpression": "SET task_status = :split, child_task_ids = :cids, updated_at = :now",
                "ConditionExpression": "attribute_exists(allocation_id) AND task_status = :open",
                "ExpressionAttributeValues": {
                    ":split": serialize_value("SPLIT"),
                    ":open": serialize_value("OPEN_FOR_CLAIM"),
                    ":cids": serialize_value(child_ids),
                    ":now": serialize_value(now_iso),
                },
            }
        }
    ]
    for c in child_items:
        transact_items.append(
            {
                "Put": {
                    "TableName": get_table_name("ALLOCATIONS_TABLE"),
                    "Item": serialize_item(c),
                    "ConditionExpression": "attribute_not_exists(allocation_id)",
                }
            }
        )

    transact_items.append(
        build_idempotency_put(
            idempotency_key=scoped_key,
            response_code=201,
            response_body=response_body,
            request_hash=request_hash,
        )
    )
    transact_items.append(
        build_audit_put(
            entity_key=f"ALLOC#{aid}",
            event_type="TASK_SPLIT",
            actor_id=auth.sub,
            actor_role=auth.primary_role,
            correlation_id=auth.request_id,
            before_state={"task_id": tid, "quantity": int(parent["quantity"])},
            after_state={"parent_task_id": tid, "child_task_ids": child_ids, "quantities": quantities},
        )
    )

    replay = execute_idempotent_transaction(
        transact_items,
        scoped_key=scoped_key,
        request_hash=request_hash,
        conflict_message="Task split conflicted with a concurrent state change.",
        conflict_code="TASK_SPLIT_CONFLICT",
    )
    if replay is not None:
        return replay

    return json_response(201, response_payload)


def _release_or_cancel_task(
    event: dict[str, Any],
    *,
    action: str,
) -> dict[str, Any]:
    """Shared transactional path for releasing OPEN_FOR_CLAIM or cancelling OPEN/CLAIMED tasks."""
    auth = extract_auth_context(event)
    require_roles(auth, {"CentreManager", "Admin"}, on_forbidden=record_auth_forbidden)

    idempotency_key = extract_idempotency_key(event, required=True)
    assert idempotency_key is not None

    aid, tid = _extract_aid_tid(event)
    body = parse_json_body(event)
    reason = require_optional_bounded_str(body.get("reason"), "reason", max_len=500)

    route = f"POST /allocations/{aid}/tasks/{tid}/{action}"
    scoped_key = scope_idempotency_key(auth.sub, route, idempotency_key)
    request_hash = compute_request_hash(
        "POST",
        f"/allocations/{aid}/tasks/{tid}/{action}",
        {"aid": aid, "tid": tid, "reason": reason},
    )
    replay = resolve_idempotent_replay(scoped_key, request_hash)
    if replay is not None:
        return replay

    task = _get_task(aid, tid)
    if task is None:
        raise NotFoundError(f"Task '{aid}/{tid}' not found.")

    meta = _get_centre_meta(task["centre_id"])
    require_centre_scope(
        auth,
        task["centre_id"],
        set((meta or {}).get("assigned_manager_ids") or []),
        on_forbidden=record_auth_forbidden,
    )

    current_status = task["task_status"]
    if action == "release":
        if current_status != "OPEN_FOR_CLAIM":
            raise ConflictError(
                f"Only OPEN_FOR_CLAIM tasks can be released (current: {current_status}).",
                error_code="INVALID_TASK_STATUS",
            )
        target_status = "RELEASED"
        alloc_bucket = "open_task_qty"
        alloc_counter = "released_qty"
        audit_type = "TASK_RELEASED"
    else:
        if current_status not in {"OPEN_FOR_CLAIM", "CLAIMED"}:
            raise ConflictError(
                f"Cannot cancel task in status '{current_status}'.",
                error_code="INVALID_TASK_STATUS",
            )
        if current_status == "CLAIMED" and "Admin" not in auth.groups:
            record_auth_forbidden(
                auth,
                f"CentreManager {auth.sub} attempted to cancel CLAIMED task {tid}",
            )
            raise ForbiddenError("Only Admin can cancel an already claimed task.")
        target_status = "CANCELLED"
        alloc_bucket = "open_task_qty" if current_status == "OPEN_FOR_CLAIM" else "claimed_task_qty"
        alloc_counter = "cancelled_qty"
        audit_type = "TASK_CANCELLED"

    qty = int(task["quantity"])
    now_iso = _utc_now_iso()
    updated_task = {**task, "task_status": target_status, "updated_at": now_iso}
    response_payload = {"task": _task_dto(updated_task)}
    response_body = _json_dumps_safe(response_payload)

    transact_items = [
        {
            "Update": {
                "TableName": get_table_name("ALLOCATIONS_TABLE"),
                "Key": serialize_item({"allocation_id": aid, "record_sk": f"TASK#{tid}"}),
                "UpdateExpression": "SET task_status = :target, updated_at = :now",
                "ConditionExpression": "attribute_exists(allocation_id) AND task_status = :expected",
                "ExpressionAttributeValues": {
                    ":target": serialize_value(target_status),
                    ":expected": serialize_value(current_status),
                    ":now": serialize_value(now_iso),
                },
            }
        },
        {
            "Update": {
                "TableName": get_table_name("ALLOCATIONS_TABLE"),
                "Key": serialize_item({"allocation_id": aid, "record_sk": "ALLOC"}),
                "UpdateExpression": (
                    f"SET {alloc_bucket} = {alloc_bucket} - :qty, "
                    f"{alloc_counter} = {alloc_counter} + :qty, updated_at = :now"
                ),
                "ConditionExpression": f"attribute_exists(allocation_id) AND {alloc_bucket} >= :qty",
                "ExpressionAttributeValues": {
                    ":qty": serialize_value(qty),
                    ":now": serialize_value(now_iso),
                },
            }
        },
        {
            "Update": {
                "TableName": get_table_name("CENTRE_INVENTORY_TABLE"),
                "Key": serialize_item(
                    {"centre_id": task["centre_id"], "item_type": task["item_type"]}
                ),
                "UpdateExpression": (
                    "SET available_qty = available_qty + :qty, "
                    "reserved_qty = reserved_qty - :qty, updated_at = :now"
                ),
                "ConditionExpression": (
                    "attribute_exists(centre_id) AND attribute_exists(item_type) "
                    "AND reserved_qty >= :qty"
                ),
                "ExpressionAttributeValues": {
                    ":qty": serialize_value(qty),
                    ":now": serialize_value(now_iso),
                },
            }
        },
        {
            "Update": {
                "TableName": get_table_name("SHELTER_REQUESTS_TABLE"),
                "Key": serialize_item(
                    {"shelter_id": task["shelter_id"], "request_id": task["request_id"]}
                ),
                "UpdateExpression": (
                    "SET allocated_qty = allocated_qty - :qty, "
                    "remaining_qty = remaining_qty + :qty, open_status = :open, updated_at = :now"
                ),
                "ConditionExpression": (
                    "attribute_exists(shelter_id) AND attribute_exists(request_id) "
                    "AND allocated_qty >= :qty"
                ),
                "ExpressionAttributeValues": {
                    ":qty": serialize_value(qty),
                    ":open": serialize_value("OPEN"),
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
            entity_key=f"ALLOC#{aid}",
            event_type=audit_type,
            actor_id=auth.sub,
            actor_role=auth.primary_role,
            correlation_id=auth.request_id,
            before_state={"task_id": tid, "task_status": current_status},
            after_state={"task_id": tid, "task_status": target_status, "quantity": qty},
            reason=reason,
        ),
    ]

    replay = execute_idempotent_transaction(
        transact_items,
        scoped_key=scoped_key,
        request_hash=request_hash,
        conflict_message=f"Task {action} conflicted with a concurrent update.",
        conflict_code=f"TASK_{action.upper()}_CONFLICT",
    )
    if replay is not None:
        return replay

    return json_response(200, response_payload)


def handle_release_task(event: dict[str, Any]) -> dict[str, Any]:
    """POST /allocations/{aid}/tasks/{tid}/release."""
    return _release_or_cancel_task(event, action="release")


def handle_cancel_task(event: dict[str, Any]) -> dict[str, Any]:
    """POST /allocations/{aid}/tasks/{tid}/cancel."""
    return _release_or_cancel_task(event, action="cancel")


def handle_claim_task(event: dict[str, Any]) -> dict[str, Any]:
    """POST /allocations/{aid}/tasks/{tid}/claim — Atomically claim an OPEN_FOR_CLAIM task."""
    auth = extract_auth_context(event)
    require_roles(auth, {"Volunteer", "Admin"}, on_forbidden=record_auth_forbidden)

    idempotency_key = extract_idempotency_key(event, required=True)
    assert idempotency_key is not None

    aid, tid = _extract_aid_tid(event)
    scoped_key = scope_idempotency_key(
        auth.sub, f"POST /allocations/{aid}/tasks/{tid}/claim", idempotency_key
    )
    request_hash = compute_request_hash(
        "POST", f"/allocations/{aid}/tasks/{tid}/claim", {"aid": aid, "tid": tid}
    )
    replay = resolve_idempotent_replay(scoped_key, request_hash)
    if replay is not None:
        return replay

    task = _get_task(aid, tid)
    if task is None:
        raise NotFoundError(f"Task '{aid}/{tid}' not found.")
    if task["task_status"] != "OPEN_FOR_CLAIM":
        raise ConflictError(
            f"Task '{tid}' is not open for claim (current: {task['task_status']}).",
            error_code="TASK_ALREADY_CLAIMED",
        )

    qty = int(task["quantity"])
    now_iso = _utc_now_iso()
    updated_task = {
        **task,
        "task_status": "CLAIMED",
        "volunteer_id": auth.sub,
        "claimed_at": now_iso,
        "updated_at": now_iso,
    }
    response_payload = {"task": _task_dto(updated_task)}
    response_body = _json_dumps_safe(response_payload)

    transact_items = [
        {
            "Update": {
                "TableName": get_table_name("ALLOCATIONS_TABLE"),
                "Key": serialize_item({"allocation_id": aid, "record_sk": f"TASK#{tid}"}),
                "UpdateExpression": (
                    "SET task_status = :claimed, volunteer_id = :vol, "
                    "claimed_at = :now, updated_at = :now"
                ),
                "ConditionExpression": (
                    "attribute_exists(allocation_id) AND task_status = :open "
                    "AND attribute_not_exists(volunteer_id)"
                ),
                "ExpressionAttributeValues": {
                    ":claimed": serialize_value("CLAIMED"),
                    ":open": serialize_value("OPEN_FOR_CLAIM"),
                    ":vol": serialize_value(auth.sub),
                    ":now": serialize_value(now_iso),
                },
            }
        },
        {
            "Update": {
                "TableName": get_table_name("ALLOCATIONS_TABLE"),
                "Key": serialize_item({"allocation_id": aid, "record_sk": "ALLOC"}),
                "UpdateExpression": (
                    "SET open_task_qty = open_task_qty - :qty, "
                    "claimed_task_qty = claimed_task_qty + :qty, updated_at = :now"
                ),
                "ConditionExpression": "attribute_exists(allocation_id) AND open_task_qty >= :qty",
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
            entity_key=f"ALLOC#{aid}",
            event_type="TASK_CLAIMED",
            actor_id=auth.sub,
            actor_role=auth.primary_role,
            correlation_id=auth.request_id,
            before_state={"task_id": tid, "task_status": "OPEN_FOR_CLAIM"},
            after_state={"task_id": tid, "task_status": "CLAIMED", "volunteer_id": auth.sub},
        ),
    ]

    replay = execute_idempotent_transaction(
        transact_items,
        scoped_key=scoped_key,
        request_hash=request_hash,
        conflict_message="Task was already claimed or modified concurrently.",
        conflict_code="TASK_CLAIM_CONFLICT",
    )
    if replay is not None:
        return replay

    return json_response(200, response_payload)


def handle_unclaim_task(event: dict[str, Any]) -> dict[str, Any]:
    """POST /allocations/{aid}/tasks/{tid}/unclaim — Return a CLAIMED task to OPEN_FOR_CLAIM."""
    auth = extract_auth_context(event)
    require_roles(
        auth,
        {"Volunteer", "CentreManager", "Admin"},
        on_forbidden=record_auth_forbidden,
    )

    idempotency_key = extract_idempotency_key(event, required=True)
    assert idempotency_key is not None

    aid, tid = _extract_aid_tid(event)
    scoped_key = scope_idempotency_key(
        auth.sub, f"POST /allocations/{aid}/tasks/{tid}/unclaim", idempotency_key
    )
    request_hash = compute_request_hash(
        "POST", f"/allocations/{aid}/tasks/{tid}/unclaim", {"aid": aid, "tid": tid}
    )
    replay = resolve_idempotent_replay(scoped_key, request_hash)
    if replay is not None:
        return replay

    task = _get_task(aid, tid)
    if task is None:
        raise NotFoundError(f"Task '{aid}/{tid}' not found.")

    if "Admin" not in auth.groups:
        if "CentreManager" in auth.groups and task.get("volunteer_id") != auth.sub:
            meta = _get_centre_meta(task["centre_id"])
            require_centre_scope(
                auth,
                task["centre_id"],
                set((meta or {}).get("assigned_manager_ids") or []),
                on_forbidden=record_auth_forbidden,
            )
        else:
            require_owner_or_admin(
                auth, str(task.get("volunteer_id") or ""), on_forbidden=record_auth_forbidden
            )

    if task["task_status"] != "CLAIMED":
        raise ConflictError(
            f"Only CLAIMED tasks can be unclaimed (current: {task['task_status']}).",
            error_code="INVALID_TASK_STATUS",
        )

    qty = int(task["quantity"])
    now_iso = _utc_now_iso()
    updated_task = {
        **task,
        "task_status": "OPEN_FOR_CLAIM",
        "updated_at": now_iso,
    }
    updated_task.pop("volunteer_id", None)
    updated_task.pop("claimed_at", None)
    response_payload = {"task": _task_dto(updated_task)}
    response_body = _json_dumps_safe(response_payload)

    transact_items = [
        {
            "Update": {
                "TableName": get_table_name("ALLOCATIONS_TABLE"),
                "Key": serialize_item({"allocation_id": aid, "record_sk": f"TASK#{tid}"}),
                "UpdateExpression": (
                    "SET task_status = :open, updated_at = :now "
                    "REMOVE volunteer_id, claimed_at"
                ),
                "ConditionExpression": "attribute_exists(allocation_id) AND task_status = :claimed",
                "ExpressionAttributeValues": {
                    ":open": serialize_value("OPEN_FOR_CLAIM"),
                    ":claimed": serialize_value("CLAIMED"),
                    ":now": serialize_value(now_iso),
                },
            }
        },
        {
            "Update": {
                "TableName": get_table_name("ALLOCATIONS_TABLE"),
                "Key": serialize_item({"allocation_id": aid, "record_sk": "ALLOC"}),
                "UpdateExpression": (
                    "SET claimed_task_qty = claimed_task_qty - :qty, "
                    "open_task_qty = open_task_qty + :qty, updated_at = :now"
                ),
                "ConditionExpression": "attribute_exists(allocation_id) AND claimed_task_qty >= :qty",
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
            entity_key=f"ALLOC#{aid}",
            event_type="TASK_UNCLAIMED",
            actor_id=auth.sub,
            actor_role=auth.primary_role,
            correlation_id=auth.request_id,
            before_state={"task_id": tid, "task_status": "CLAIMED"},
            after_state={"task_id": tid, "task_status": "OPEN_FOR_CLAIM"},
        ),
    ]

    replay = execute_idempotent_transaction(
        transact_items,
        scoped_key=scoped_key,
        request_hash=request_hash,
        conflict_message="Task unclaim conflicted with a concurrent update.",
        conflict_code="TASK_UNCLAIM_CONFLICT",
    )
    if replay is not None:
        return replay

    return json_response(200, response_payload)


def handle_pickup_task(event: dict[str, Any]) -> dict[str, Any]:
    """POST /allocations/{aid}/tasks/{tid}/pickup — Transition CLAIMED -> IN_TRANSIT."""
    auth = extract_auth_context(event)
    require_roles(auth, {"Volunteer", "Admin"}, on_forbidden=record_auth_forbidden)

    idempotency_key = extract_idempotency_key(event, required=True)
    assert idempotency_key is not None

    aid, tid = _extract_aid_tid(event)
    scoped_key = scope_idempotency_key(
        auth.sub, f"POST /allocations/{aid}/tasks/{tid}/pickup", idempotency_key
    )
    request_hash = compute_request_hash(
        "POST", f"/allocations/{aid}/tasks/{tid}/pickup", {"aid": aid, "tid": tid}
    )
    replay = resolve_idempotent_replay(scoped_key, request_hash)
    if replay is not None:
        return replay

    task = _get_task(aid, tid)
    if task is None:
        raise NotFoundError(f"Task '{aid}/{tid}' not found.")

    require_owner_or_admin(
        auth, str(task.get("volunteer_id") or ""), on_forbidden=record_auth_forbidden
    )
    if task["task_status"] != "CLAIMED":
        raise ConflictError(
            f"Only CLAIMED tasks can be picked up (current: {task['task_status']}).",
            error_code="INVALID_TASK_STATUS",
        )

    qty = int(task["quantity"])
    now_iso = _utc_now_iso()
    updated_task = {
        **task,
        "task_status": "IN_TRANSIT",
        "picked_up_at": now_iso,
        "updated_at": now_iso,
    }
    response_payload = {"task": _task_dto(updated_task)}
    response_body = _json_dumps_safe(response_payload)

    cond_expr = "attribute_exists(allocation_id) AND task_status = :claimed"
    cond_vals: dict[str, Any] = {
        ":transit": serialize_value("IN_TRANSIT"),
        ":claimed": serialize_value("CLAIMED"),
        ":now": serialize_value(now_iso),
    }
    if "Admin" not in auth.groups:
        cond_expr += " AND volunteer_id = :actor"
        cond_vals[":actor"] = serialize_value(auth.sub)

    transact_items = [
        {
            "Update": {
                "TableName": get_table_name("ALLOCATIONS_TABLE"),
                "Key": serialize_item({"allocation_id": aid, "record_sk": f"TASK#{tid}"}),
                "UpdateExpression": "SET task_status = :transit, picked_up_at = :now, updated_at = :now",
                "ConditionExpression": cond_expr,
                "ExpressionAttributeValues": cond_vals,
            }
        },
        {
            "Update": {
                "TableName": get_table_name("ALLOCATIONS_TABLE"),
                "Key": serialize_item({"allocation_id": aid, "record_sk": "ALLOC"}),
                "UpdateExpression": (
                    "SET claimed_task_qty = claimed_task_qty - :qty, "
                    "in_transit_qty = in_transit_qty + :qty, updated_at = :now"
                ),
                "ConditionExpression": "attribute_exists(allocation_id) AND claimed_task_qty >= :qty",
                "ExpressionAttributeValues": {
                    ":qty": serialize_value(qty),
                    ":now": serialize_value(now_iso),
                },
            }
        },
        {
            "Update": {
                "TableName": get_table_name("CENTRE_INVENTORY_TABLE"),
                "Key": serialize_item(
                    {"centre_id": task["centre_id"], "item_type": task["item_type"]}
                ),
                "UpdateExpression": (
                    "SET reserved_qty = reserved_qty - :qty, "
                    "in_transit_qty = if_not_exists(in_transit_qty, :zero) + :qty, updated_at = :now"
                ),
                "ConditionExpression": (
                    "attribute_exists(centre_id) AND attribute_exists(item_type) "
                    "AND reserved_qty >= :qty"
                ),
                "ExpressionAttributeValues": {
                    ":qty": serialize_value(qty),
                    ":zero": serialize_value(0),
                    ":now": serialize_value(now_iso),
                },
            }
        },
        {
            "Update": {
                "TableName": get_table_name("SHELTER_REQUESTS_TABLE"),
                "Key": serialize_item(
                    {"shelter_id": task["shelter_id"], "request_id": task["request_id"]}
                ),
                "UpdateExpression": (
                    "SET allocated_qty = allocated_qty - :qty, "
                    "in_transit_qty = in_transit_qty + :qty, updated_at = :now"
                ),
                "ConditionExpression": (
                    "attribute_exists(shelter_id) AND attribute_exists(request_id) "
                    "AND allocated_qty >= :qty"
                ),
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
            entity_key=f"ALLOC#{aid}",
            event_type="TASK_PICKED_UP",
            actor_id=auth.sub,
            actor_role=auth.primary_role,
            correlation_id=auth.request_id,
            before_state={"task_id": tid, "task_status": "CLAIMED"},
            after_state={"task_id": tid, "task_status": "IN_TRANSIT", "quantity": qty},
        ),
    ]

    replay = execute_idempotent_transaction(
        transact_items,
        scoped_key=scoped_key,
        request_hash=request_hash,
        conflict_message="Task pickup conflicted with a concurrent cancellation or update.",
        conflict_code="TASK_PICKUP_CONFLICT",
    )
    if replay is not None:
        return replay

    return json_response(200, response_payload)


def handle_deliver_task(event: dict[str, Any]) -> dict[str, Any]:
    """POST /allocations/{aid}/tasks/{tid}/deliver — Transition IN_TRANSIT -> DELIVERED."""
    auth = extract_auth_context(event)
    require_roles(auth, {"Volunteer", "Admin"}, on_forbidden=record_auth_forbidden)

    idempotency_key = extract_idempotency_key(event, required=True)
    assert idempotency_key is not None

    aid, tid = _extract_aid_tid(event)
    body = parse_json_body(event)
    notes = require_optional_bounded_str(body.get("notes"), "notes", max_len=500)
    proof_s3_key = require_optional_bounded_str(
        body.get("proof_s3_key"), "proof_s3_key", max_len=256
    )
    if proof_s3_key is not None:
        expected_prefix = f"proofs/{aid}/{tid}/"
        if (
            not proof_s3_key.startswith(expected_prefix)
            or len(proof_s3_key) <= len(expected_prefix)
            or ".." in proof_s3_key.split("/")
        ):
            raise ValidationError(
                f"proof_s3_key must start with '{expected_prefix}' and contain no path traversal."
            )

    scoped_key = scope_idempotency_key(
        auth.sub, f"POST /allocations/{aid}/tasks/{tid}/deliver", idempotency_key
    )
    request_hash = compute_request_hash(
        "POST",
        f"/allocations/{aid}/tasks/{tid}/deliver",
        {"aid": aid, "tid": tid, "notes": notes, "proof_s3_key": proof_s3_key},
    )
    replay = resolve_idempotent_replay(scoped_key, request_hash)
    if replay is not None:
        return replay

    task = _get_task(aid, tid)
    if task is None:
        raise NotFoundError(f"Task '{aid}/{tid}' not found.")

    require_owner_or_admin(
        auth, str(task.get("volunteer_id") or ""), on_forbidden=record_auth_forbidden
    )
    if task["task_status"] != "IN_TRANSIT":
        raise ConflictError(
            f"Only IN_TRANSIT tasks can be delivered (current: {task['task_status']}).",
            error_code="INVALID_TASK_STATUS",
        )

    qty = int(task["quantity"])
    now_iso = _utc_now_iso()
    updated_task = {
        **task,
        "task_status": "DELIVERED",
        "delivered_at": now_iso,
        "updated_at": now_iso,
    }
    if proof_s3_key is not None:
        updated_task["proof_s3_key"] = proof_s3_key

    response_payload = {"task": _task_dto(updated_task)}
    response_body = _json_dumps_safe(response_payload)

    cond_expr = "attribute_exists(allocation_id) AND task_status = :transit"
    cond_vals: dict[str, Any] = {
        ":delivered": serialize_value("DELIVERED"),
        ":transit": serialize_value("IN_TRANSIT"),
        ":now": serialize_value(now_iso),
    }
    if "Admin" not in auth.groups:
        cond_expr += " AND volunteer_id = :actor"
        cond_vals[":actor"] = serialize_value(auth.sub)
    if proof_s3_key is not None:
        cond_vals[":proof"] = serialize_value(proof_s3_key)

    header = _get_alloc_header(aid)
    new_alloc_status = (
        "COMPLETED"
        if header is not None
        and int(header.get("open_task_qty", 0)) == 0
        and int(header.get("claimed_task_qty", 0)) == 0
        and int(header.get("in_transit_qty", 0)) == qty
        else (header.get("status", "ACTIVE") if header else "ACTIVE")
    )

    transact_items = [
        {
            "Update": {
                "TableName": get_table_name("ALLOCATIONS_TABLE"),
                "Key": serialize_item({"allocation_id": aid, "record_sk": f"TASK#{tid}"}),
                "UpdateExpression": (
                    "SET task_status = :delivered, delivered_at = :now, updated_at = :now"
                    + (", proof_s3_key = :proof" if proof_s3_key is not None else "")
                ),
                "ConditionExpression": cond_expr,
                "ExpressionAttributeValues": cond_vals,
            }
        },
        {
            "Update": {
                "TableName": get_table_name("ALLOCATIONS_TABLE"),
                "Key": serialize_item({"allocation_id": aid, "record_sk": "ALLOC"}),
                "UpdateExpression": (
                    "SET in_transit_qty = in_transit_qty - :qty, "
                    "delivered_qty = delivered_qty + :qty, #st = :alloc_st, updated_at = :now"
                ),
                "ConditionExpression": "attribute_exists(allocation_id) AND in_transit_qty >= :qty",
                "ExpressionAttributeNames": {"#st": "status"},
                "ExpressionAttributeValues": {
                    ":qty": serialize_value(qty),
                    ":alloc_st": serialize_value(new_alloc_status),
                    ":now": serialize_value(now_iso),
                },
            }
        },
        {
            "Update": {
                "TableName": get_table_name("CENTRE_INVENTORY_TABLE"),
                "Key": serialize_item(
                    {"centre_id": task["centre_id"], "item_type": task["item_type"]}
                ),
                "UpdateExpression": (
                    "SET in_transit_qty = in_transit_qty - :qty, "
                    "delivered_qty = if_not_exists(delivered_qty, :zero) + :qty, updated_at = :now"
                ),
                "ConditionExpression": (
                    "attribute_exists(centre_id) AND attribute_exists(item_type) "
                    "AND in_transit_qty >= :qty"
                ),
                "ExpressionAttributeValues": {
                    ":qty": serialize_value(qty),
                    ":zero": serialize_value(0),
                    ":now": serialize_value(now_iso),
                },
            }
        },
        {
            "Update": {
                "TableName": get_table_name("SHELTER_REQUESTS_TABLE"),
                "Key": serialize_item(
                    {"shelter_id": task["shelter_id"], "request_id": task["request_id"]}
                ),
                "UpdateExpression": (
                    "SET in_transit_qty = in_transit_qty - :qty, "
                    "delivered_qty = delivered_qty + :qty, updated_at = :now"
                ),
                "ConditionExpression": (
                    "attribute_exists(shelter_id) AND attribute_exists(request_id) "
                    "AND in_transit_qty >= :qty"
                ),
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
            entity_key=f"ALLOC#{aid}",
            event_type="TASK_DELIVERED",
            actor_id=auth.sub,
            actor_role=auth.primary_role,
            correlation_id=auth.request_id,
            before_state={"task_id": tid, "task_status": "IN_TRANSIT"},
            after_state={"task_id": tid, "task_status": "DELIVERED", "quantity": qty},
            reason=notes,
        ),
    ]

    replay = execute_idempotent_transaction(
        transact_items,
        scoped_key=scoped_key,
        request_hash=request_hash,
        conflict_message="Delivery confirmation conflicted with a concurrent update.",
        conflict_code="TASK_DELIVERY_CONFLICT",
    )
    if replay is not None:
        return replay

    return json_response(200, response_payload)
