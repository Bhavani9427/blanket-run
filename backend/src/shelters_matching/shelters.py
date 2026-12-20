"""Shelter request CRUD, requirement increases, and protected requirement reductions."""

from __future__ import annotations

import json
import uuid
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from boto3.dynamodb.conditions import Key

from shared.audit import build_audit_put, record_auth_forbidden
from shared.auth import extract_auth_context, require_owner_or_admin, require_roles
from shared.ddb import (
    build_idempotency_put,
    compute_request_hash,
    deserialize_item,
    execute_idempotent_transaction,
    execute_transaction,
    get_dynamodb_client,
    get_dynamodb_resource,
    get_table_name,
    resolve_idempotent_replay,
    scope_idempotency_key,
    serialize_item,
    serialize_value,
)
from shared.errors import ConflictError, NotFoundError, ValidationError, json_response
from shared.validation import (
    MAX_REDUCTION_RELEASE_TASKS,
    MAX_SHELTER_QUANTITY,
    URGENCY_RANK,
    extract_idempotency_key,
    normalize_zone,
    parse_json_body,
    require_blanket_type,
    require_bounded_str,
    require_decimal_coordinate,
    require_non_negative_int,
    require_optional_bounded_str,
    require_positive_int,
    require_urgency,
)

ALLOWED_SHELTER_STATUSES = frozenset({"OPEN", "FULFILLED", "CANCELLED"})
_LAT_MIN = Decimal("-90")
_LAT_MAX = Decimal("90")
_LNG_MIN = Decimal("-180")
_LNG_MAX = Decimal("180")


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


def get_shelter_request(
    shelter_id: str,
    request_id: str,
    *,
    consistent_read: bool = True,
) -> dict[str, Any] | None:
    """Fetch an authoritative shelter request from ShelterRequestsTable."""
    response = get_dynamodb_client().get_item(
        TableName=get_table_name("SHELTER_REQUESTS_TABLE"),
        Key=serialize_item({"shelter_id": shelter_id, "request_id": request_id}),
        ConsistentRead=consistent_read,
    )
    raw = response.get("Item")
    return deserialize_item(raw) if raw else None


def _shelter_request_dto(item: dict[str, Any]) -> dict[str, Any]:
    dto: dict[str, Any] = {
        "shelter_id": item["shelter_id"],
        "request_id": item["request_id"],
        "shelter_name": item["shelter_name"],
        "zone": item["zone"],
        "lat": item["lat"],
        "lng": item["lng"],
        "item_type": item["item_type"],
        "urgency": item["urgency"],
        "open_status": item["open_status"],
        "requested_qty": int(item["requested_qty"]),
        "remaining_qty": int(item["remaining_qty"]),
        "allocated_qty": int(item["allocated_qty"]),
        "in_transit_qty": int(item["in_transit_qty"]),
        "delivered_qty": int(item["delivered_qty"]),
        "created_by": item["created_by"],
        "created_at": item["created_at"],
        "updated_at": item["updated_at"],
    }
    if item.get("notes"):
        dto["notes"] = item["notes"]
    return dto


def handle_create_shelter_request(event: dict[str, Any]) -> dict[str, Any]:
    """POST /shelters/requests — Create a blanket request for a shelter."""
    auth = extract_auth_context(event)
    require_roles(
        auth,
        {"Requester", "CentreManager", "Admin"},
        on_forbidden=record_auth_forbidden,
    )

    idempotency_key = extract_idempotency_key(event, required=True)
    assert idempotency_key is not None

    body = parse_json_body(event)
    raw_shelter_id = body.get("shelter_id")
    explicit_shelter_id = (
        require_bounded_str(raw_shelter_id, "shelter_id", max_len=64, disallow_hash=True)
        if raw_shelter_id is not None and str(raw_shelter_id).strip()
        else None
    )
    is_requester_only = "Requester" in auth.groups and not (
        {"CentreManager", "Admin"} & auth.groups
    )
    if is_requester_only and explicit_shelter_id is not None:
        raise ValidationError("Requesters cannot specify a custom shelter_id.")
    shelter_name = require_bounded_str(body.get("shelter_name"), "shelter_name", max_len=120)
    zone = normalize_zone(body.get("zone"))
    lat = require_decimal_coordinate(body.get("lat"), "lat", min_val=_LAT_MIN, max_val=_LAT_MAX)
    lng = require_decimal_coordinate(body.get("lng"), "lng", min_val=_LNG_MIN, max_val=_LNG_MAX)
    item_type = require_blanket_type(body.get("item_type"))
    requested_qty = require_positive_int(
        body.get("requested_qty"), "requested_qty", max_value=MAX_SHELTER_QUANTITY
    )
    urgency = require_urgency(body.get("urgency"))
    notes = require_optional_bounded_str(body.get("notes"), "notes", max_len=500)

    scoped_key = scope_idempotency_key(auth.sub, "POST /shelters/requests", idempotency_key)
    request_hash = compute_request_hash(
        "POST",
        "/shelters/requests",
        {
            "shelter_id": explicit_shelter_id,
            "shelter_name": shelter_name,
            "zone": zone,
            "lat": str(lat),
            "lng": str(lng),
            "item_type": item_type,
            "requested_qty": requested_qty,
            "urgency": urgency,
            "notes": notes,
        },
    )
    replay = resolve_idempotent_replay(scoped_key, request_hash)
    if replay is not None:
        return replay

    shelter_id = explicit_shelter_id or f"SHL-{uuid.uuid4().hex[:8].upper()}"

    request_id = f"REQ-{uuid.uuid4().hex[:10].upper()}"
    now_iso = _utc_now_iso()
    item: dict[str, Any] = {
        "shelter_id": shelter_id,
        "request_id": request_id,
        "shelter_name": shelter_name,
        "zone": zone,
        "lat": lat,
        "lng": lng,
        "item_type": item_type,
        "urgency": urgency,
        "open_status": "OPEN",
        "urgency_created": f"{URGENCY_RANK[urgency]}#{now_iso}",
        "requested_qty": requested_qty,
        "remaining_qty": requested_qty,
        "allocated_qty": 0,
        "in_transit_qty": 0,
        "delivered_qty": 0,
        "created_by": auth.sub,
        "created_at": now_iso,
        "updated_at": now_iso,
    }
    if notes is not None:
        item["notes"] = notes

    response_payload = {"request": _shelter_request_dto(item)}
    response_body = _json_dumps_safe(response_payload)

    transact_items = [
        {
            "Put": {
                "TableName": get_table_name("SHELTER_REQUESTS_TABLE"),
                "Item": serialize_item(item),
                "ConditionExpression": "attribute_not_exists(shelter_id) AND attribute_not_exists(request_id)",
            }
        },
        build_idempotency_put(
            idempotency_key=scoped_key,
            response_code=201,
            response_body=response_body,
            request_hash=request_hash,
        ),
        build_audit_put(
            entity_key=f"SHELTER_REQ#{shelter_id}#{request_id}",
            event_type="SHELTER_REQUEST_CREATED",
            actor_id=auth.sub,
            actor_role=auth.primary_role,
            correlation_id=auth.request_id,
            after_state=_shelter_request_dto(item),
        ),
    ]

    replay = execute_idempotent_transaction(
        transact_items,
        scoped_key=scoped_key,
        request_hash=request_hash,
        conflict_message="Failed to create shelter request due to a concurrent conflict.",
    )
    if replay is not None:
        return replay

    return json_response(201, response_payload)


def handle_list_shelter_requests(event: dict[str, Any]) -> dict[str, Any]:
    """GET /shelters/requests — List shelter requests ordered by urgency & creation time."""
    auth = extract_auth_context(event)
    require_roles(
        auth,
        {"Volunteer", "CentreManager", "Admin"},
        on_forbidden=record_auth_forbidden,
    )

    params = event.get("queryStringParameters") or {}
    shelter_id = (
        require_bounded_str(params.get("shelter_id"), "shelter_id", max_len=64, disallow_hash=True)
        if params.get("shelter_id") and str(params.get("shelter_id")).strip()
        else None
    )
    raw_status = params.get("status")
    status_filter = "OPEN"
    if raw_status is not None and str(raw_status).strip():
        status_filter = str(raw_status).strip().upper()
        if status_filter not in ALLOWED_SHELTER_STATUSES:
            raise ValidationError(
                f"Unsupported shelter request status '{status_filter}'.",
                details={"allowed": sorted(ALLOWED_SHELTER_STATUSES)},
            )
    item_type_filter = (
        require_blanket_type(params.get("item_type"))
        if params.get("item_type") and str(params.get("item_type")).strip()
        else None
    )
    zone_filter = (
        normalize_zone(params.get("zone"))
        if params.get("zone") and str(params.get("zone")).strip()
        else None
    )

    table = get_dynamodb_resource().Table(get_table_name("SHELTER_REQUESTS_TABLE"))
    if shelter_id is not None:
        resp = table.query(
            KeyConditionExpression=Key("shelter_id").eq(shelter_id),
            ConsistentRead=True,
            Limit=100,
        )
        items = resp.get("Items", [])
    else:
        resp = table.query(
            IndexName="OpenRequestsByStatus",
            KeyConditionExpression=Key("open_status").eq(status_filter),
            ScanIndexForward=True,
            Limit=100,
        )
        items = resp.get("Items", [])

    results = [
        _shelter_request_dto(item)
        for item in items
        if (shelter_id is None or item.get("open_status") == status_filter)
        and (item_type_filter is None or item.get("item_type") == item_type_filter)
        and (zone_filter is None or item.get("zone") == zone_filter)
    ]
    return json_response(200, {"requests": results, "count": len(results)})


def handle_list_my_shelter_requests(event: dict[str, Any]) -> dict[str, Any]:
    """GET /shelters/requests/my — List shelter requests owned by the authenticated caller."""
    auth = extract_auth_context(event)
    require_roles(
        auth,
        {"Requester", "CentreManager", "Admin"},
        on_forbidden=record_auth_forbidden,
    )

    params = event.get("queryStringParameters") or {}
    raw_status = params.get("status")
    status_filter: str | None = None
    if raw_status is not None and str(raw_status).strip():
        status_filter = str(raw_status).strip().upper()
        if status_filter not in ALLOWED_SHELTER_STATUSES:
            raise ValidationError(
                f"Unsupported shelter request status '{status_filter}'.",
                details={"allowed": sorted(ALLOWED_SHELTER_STATUSES)},
            )

    table = get_dynamodb_resource().Table(get_table_name("SHELTER_REQUESTS_TABLE"))
    resp = table.query(
        IndexName="RequestsByCreator",
        KeyConditionExpression=Key("created_by").eq(auth.sub),
        ScanIndexForward=False,
        Limit=100,
    )
    items = resp.get("Items", [])

    results = [
        _shelter_request_dto(item)
        for item in items
        if item.get("created_by") == auth.sub
        and (status_filter is None or item.get("open_status") == status_filter)
    ]
    return json_response(200, {"requests": results, "count": len(results)})


def handle_update_shelter_request(event: dict[str, Any]) -> dict[str, Any]:
    """PATCH /shelters/{sid}/requests/{rid} — Increase requirement or update urgency/notes."""
    auth = extract_auth_context(event)
    require_roles(
        auth,
        {"Requester", "CentreManager", "Admin"},
        on_forbidden=record_auth_forbidden,
    )

    path_params = event.get("pathParameters") or {}
    shelter_id = require_bounded_str(
        path_params.get("sid"), "sid", max_len=64, disallow_hash=True
    )
    request_id = require_bounded_str(
        path_params.get("rid"), "rid", max_len=64, disallow_hash=True
    )
    body = parse_json_body(event)
    if not body:
        raise ValidationError("Request body must include at least one field to update.")

    allowed_fields = {"requested_qty", "urgency", "notes"}
    unknown_fields = set(body.keys()) - allowed_fields
    if unknown_fields:
        raise ValidationError(
            "Unsupported fields in shelter request update.",
            details={"unknown_fields": sorted(unknown_fields)},
        )

    existing = get_shelter_request(shelter_id, request_id, consistent_read=True)
    if existing is None:
        raise NotFoundError(f"Shelter request '{shelter_id}/{request_id}' not found.")

    require_owner_or_admin(auth, existing["created_by"], on_forbidden=record_auth_forbidden)
    if existing.get("open_status") == "CANCELLED":
        raise ConflictError(
            "Cancelled shelter requests cannot be updated.",
            error_code="INVALID_REQUEST_STATUS",
        )

    old_requested = int(existing["requested_qty"])
    old_remaining = int(existing["remaining_qty"])
    new_requested = (
        require_positive_int(
            body["requested_qty"], "requested_qty", max_value=MAX_SHELTER_QUANTITY
        )
        if "requested_qty" in body
        else old_requested
    )
    if new_requested < old_requested:
        raise ValidationError(
            "Decreasing requested_qty must use POST /shelters/{sid}/requests/{rid}/reduce."
        )

    new_urgency = (
        require_urgency(body["urgency"])
        if "urgency" in body
        else existing["urgency"]
    )
    new_notes = (
        require_optional_bounded_str(body["notes"], "notes", max_len=500)
        if "notes" in body
        else existing.get("notes")
    )

    delta = new_requested - old_requested
    new_remaining = old_remaining + delta
    new_open_status = "OPEN" if new_remaining > 0 else existing["open_status"]
    new_urgency_created = f"{URGENCY_RANK[new_urgency]}#{existing['created_at']}"
    now_iso = _utc_now_iso()

    updated = {
        **existing,
        "requested_qty": new_requested,
        "remaining_qty": new_remaining,
        "urgency": new_urgency,
        "urgency_created": new_urgency_created,
        "open_status": new_open_status,
        "updated_at": now_iso,
    }
    if new_notes is not None:
        updated["notes"] = new_notes
    elif "notes" in updated:
        del updated["notes"]

    transact_items = [
        {
            "Update": {
                "TableName": get_table_name("SHELTER_REQUESTS_TABLE"),
                "Key": serialize_item({"shelter_id": shelter_id, "request_id": request_id}),
                "UpdateExpression": (
                    "SET requested_qty = :rq, remaining_qty = :rem, urgency = :urg, "
                    "urgency_created = :uc, open_status = :os, updated_at = :now"
                    + (", notes = :notes" if new_notes is not None else " REMOVE notes")
                ),
                "ConditionExpression": (
                    "attribute_exists(shelter_id) AND attribute_exists(request_id) "
                    "AND updated_at = :expected_updated_at AND requested_qty = :expected_rq"
                ),
                "ExpressionAttributeValues": {
                    ":rq": serialize_value(new_requested),
                    ":rem": serialize_value(new_remaining),
                    ":urg": serialize_value(new_urgency),
                    ":uc": serialize_value(new_urgency_created),
                    ":os": serialize_value(new_open_status),
                    ":now": serialize_value(now_iso),
                    ":expected_updated_at": serialize_value(existing["updated_at"]),
                    ":expected_rq": serialize_value(old_requested),
                    **(
                        {":notes": serialize_value(new_notes)}
                        if new_notes is not None
                        else {}
                    ),
                },
            }
        },
        build_audit_put(
            entity_key=f"SHELTER_REQ#{shelter_id}#{request_id}",
            event_type="SHELTER_REQUEST_UPDATED",
            actor_id=auth.sub,
            actor_role=auth.primary_role,
            correlation_id=auth.request_id,
            before_state=_shelter_request_dto(existing),
            after_state=_shelter_request_dto(updated),
        ),
    ]

    execute_transaction(
        transact_items,
        conflict_message="Shelter request was modified concurrently; please retry.",
        conflict_code="SHELTER_REQUEST_UPDATE_CONFLICT",
    )
    return json_response(200, {"request": _shelter_request_dto(updated)})


def _load_request_allocations_and_tasks(
    request_id: str,
) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    """
    Discover allocation_ids via AllocationsByRequest GSI, then read authoritative
    ALLOC headers and TASK items from AllocationsTable with ConsistentRead=True.
    """
    alloc_table = get_dynamodb_resource().Table(get_table_name("ALLOCATIONS_TABLE"))
    gsi_items: list[dict[str, Any]] = []
    query_kwargs: dict[str, Any] = {
        "IndexName": "AllocationsByRequest",
        "KeyConditionExpression": Key("request_id").eq(request_id),
        "Limit": 100,
    }
    while True:
        resp = alloc_table.query(**query_kwargs)
        gsi_items.extend(resp.get("Items", []))
        last_key = resp.get("LastEvaluatedKey")
        if not last_key:
            break
        query_kwargs["ExclusiveStartKey"] = last_key

    allocation_ids = sorted(
        {
            item["allocation_id"]
            for item in gsi_items
            if isinstance(item.get("allocation_id"), str)
            and not item["allocation_id"].startswith("RUN#")
        }
    )

    alloc_headers: dict[str, dict[str, Any]] = {}
    tasks: list[dict[str, Any]] = []
    for aid in allocation_ids:
        part_resp = alloc_table.query(
            KeyConditionExpression=Key("allocation_id").eq(aid),
            ConsistentRead=True,
        )
        for rec in part_resp.get("Items", []):
            sk = rec.get("record_sk", "")
            if sk == "ALLOC":
                alloc_headers[aid] = rec
            elif sk.startswith("TASK#"):
                tasks.append(rec)
    return alloc_headers, tasks


def handle_reduce_shelter_request(event: dict[str, Any]) -> dict[str, Any]:
    """POST /shelters/{sid}/requests/{rid}/reduce — Reduce requirement safely."""
    auth = extract_auth_context(event)
    require_roles(auth, {"CentreManager", "Admin"}, on_forbidden=record_auth_forbidden)

    idempotency_key = extract_idempotency_key(event, required=True)
    assert idempotency_key is not None

    path_params = event.get("pathParameters") or {}
    shelter_id = require_bounded_str(
        path_params.get("sid"), "sid", max_len=64, disallow_hash=True
    )
    request_id = require_bounded_str(
        path_params.get("rid"), "rid", max_len=64, disallow_hash=True
    )
    body = parse_json_body(event)
    new_requested_qty = require_non_negative_int(
        body.get("new_requested_qty"),
        "new_requested_qty",
        max_value=MAX_SHELTER_QUANTITY,
    )
    reason = require_optional_bounded_str(body.get("reason"), "reason", max_len=500)

    scoped_key = scope_idempotency_key(
        auth.sub,
        f"POST /shelters/{shelter_id}/requests/{request_id}/reduce",
        idempotency_key,
    )
    request_hash = compute_request_hash(
        "POST",
        f"/shelters/{shelter_id}/requests/{request_id}/reduce",
        {
            "shelter_id": shelter_id,
            "request_id": request_id,
            "new_requested_qty": new_requested_qty,
            "reason": reason,
        },
    )
    replay = resolve_idempotent_replay(scoped_key, request_hash)
    if replay is not None:
        return replay

    existing = get_shelter_request(shelter_id, request_id, consistent_read=True)
    if existing is None:
        raise NotFoundError(f"Shelter request '{shelter_id}/{request_id}' not found.")

    require_owner_or_admin(auth, existing["created_by"], on_forbidden=record_auth_forbidden)

    old_requested = int(existing["requested_qty"])
    old_remaining = int(existing["remaining_qty"])
    old_allocated = int(existing["allocated_qty"])
    in_transit_qty = int(existing["in_transit_qty"])
    delivered_qty = int(existing["delivered_qty"])

    if new_requested_qty > old_requested:
        raise ValidationError(
            "new_requested_qty cannot exceed current requested_qty; use PATCH to increase."
        )

    alloc_headers, tasks = _load_request_allocations_and_tasks(request_id)
    claimed_qty = sum(
        int(t["quantity"]) for t in tasks if t.get("task_status") == "CLAIMED"
    )
    protected_qty = claimed_qty + in_transit_qty + delivered_qty
    if new_requested_qty < protected_qty:
        raise ConflictError(
            "Cannot reduce requirement below claimed, in-transit, and delivered quantities.",
            error_code="PROTECTED_QUANTITY_VIOLATION",
            details={
                "new_requested_qty": new_requested_qty,
                "protected_qty": protected_qty,
                "claimed_qty": claimed_qty,
                "in_transit_qty": in_transit_qty,
                "delivered_qty": delivered_qty,
            },
        )

    total_reduction = old_requested - new_requested_qty
    absorb_from_remaining = min(old_remaining, total_reduction)
    release_needed = total_reduction - absorb_from_remaining
    new_remaining = old_remaining - absorb_from_remaining
    new_allocated = old_allocated - release_needed

    open_tasks = sorted(
        [t for t in tasks if t.get("task_status") == "OPEN_FOR_CLAIM"],
        key=lambda t: (t.get("created_at", ""), t.get("task_id", "")),
        reverse=True,
    )

    released_task_summaries: list[dict[str, Any]] = []
    task_updates: list[dict[str, Any]] = []
    alloc_release_deltas: dict[str, int] = defaultdict(int)
    inv_release_deltas: dict[tuple[str, str], int] = defaultdict(int)
    now_iso = _utc_now_iso()

    remaining_to_release = release_needed
    for task in open_tasks:
        if remaining_to_release <= 0:
            break
        task_qty = int(task["quantity"])
        aid = task["allocation_id"]
        sk = task["record_sk"]
        centre_id = task["centre_id"]
        item_type = task["item_type"]

        if task_qty <= remaining_to_release:
            release_qty = task_qty
            task_updates.append(
                {
                    "Update": {
                        "TableName": get_table_name("ALLOCATIONS_TABLE"),
                        "Key": serialize_item({"allocation_id": aid, "record_sk": sk}),
                        "UpdateExpression": (
                            "SET task_status = :released, released_at = :now, updated_at = :now"
                        ),
                        "ConditionExpression": (
                            "attribute_exists(allocation_id) AND task_status = :open "
                            "AND quantity = :expected_qty"
                        ),
                        "ExpressionAttributeValues": {
                            ":released": serialize_value("RELEASED"),
                            ":open": serialize_value("OPEN_FOR_CLAIM"),
                            ":expected_qty": serialize_value(task_qty),
                            ":now": serialize_value(now_iso),
                        },
                    }
                }
            )
            released_task_summaries.append(
                {
                    "allocation_id": aid,
                    "task_id": task["task_id"],
                    "action": "FULL_RELEASE",
                    "released_qty": release_qty,
                }
            )
        else:
            release_qty = remaining_to_release
            new_task_qty = task_qty - release_qty
            task_updates.append(
                {
                    "Update": {
                        "TableName": get_table_name("ALLOCATIONS_TABLE"),
                        "Key": serialize_item({"allocation_id": aid, "record_sk": sk}),
                        "UpdateExpression": "SET quantity = :new_qty, updated_at = :now",
                        "ConditionExpression": (
                            "attribute_exists(allocation_id) AND task_status = :open "
                            "AND quantity = :expected_qty"
                        ),
                        "ExpressionAttributeValues": {
                            ":new_qty": serialize_value(new_task_qty),
                            ":open": serialize_value("OPEN_FOR_CLAIM"),
                            ":expected_qty": serialize_value(task_qty),
                            ":now": serialize_value(now_iso),
                        },
                    }
                }
            )
            released_task_summaries.append(
                {
                    "allocation_id": aid,
                    "task_id": task["task_id"],
                    "action": "PARTIAL_RELEASE",
                    "released_qty": release_qty,
                    "remaining_task_qty": new_task_qty,
                }
            )

        alloc_release_deltas[aid] += release_qty
        inv_release_deltas[(centre_id, item_type)] += release_qty
        remaining_to_release -= release_qty

    if remaining_to_release > 0:
        raise ConflictError(
            "Insufficient open un-claimed allocations to satisfy requirement reduction.",
            error_code="INSUFFICIENT_RELEASABLE_ALLOCATIONS",
            details={"unreleased_shortfall": remaining_to_release},
        )

    if len(task_updates) > MAX_REDUCTION_RELEASE_TASKS:
        raise ConflictError(
            f"Reduction spans {len(task_updates)} tasks, exceeding max {MAX_REDUCTION_RELEASE_TASKS} per transaction.",
            error_code="REDUCTION_TX_LIMIT_EXCEEDED",
        )

    new_open_status = (
        "CANCELLED"
        if new_requested_qty == 0 and protected_qty == 0
        else ("FULFILLED" if new_remaining == 0 else "OPEN")
    )

    updated_request = {
        **existing,
        "requested_qty": new_requested_qty,
        "remaining_qty": new_remaining,
        "allocated_qty": new_allocated,
        "open_status": new_open_status,
        "updated_at": now_iso,
    }

    transact_items: list[dict[str, Any]] = [
        {
            "Update": {
                "TableName": get_table_name("SHELTER_REQUESTS_TABLE"),
                "Key": serialize_item({"shelter_id": shelter_id, "request_id": request_id}),
                "UpdateExpression": (
                    "SET requested_qty = :rq, remaining_qty = :rem, "
                    "allocated_qty = :alloc, open_status = :os, updated_at = :now"
                ),
                "ConditionExpression": (
                    "attribute_exists(shelter_id) AND attribute_exists(request_id) "
                    "AND updated_at = :expected_updated_at AND requested_qty = :expected_rq"
                ),
                "ExpressionAttributeValues": {
                    ":rq": serialize_value(new_requested_qty),
                    ":rem": serialize_value(new_remaining),
                    ":alloc": serialize_value(new_allocated),
                    ":os": serialize_value(new_open_status),
                    ":now": serialize_value(now_iso),
                    ":expected_updated_at": serialize_value(existing["updated_at"]),
                    ":expected_rq": serialize_value(old_requested),
                },
            }
        }
    ]
    transact_items.extend(task_updates)

    for aid, delta in alloc_release_deltas.items():
        header = alloc_headers.get(aid)
        if header is None:
            raise ConflictError(f"Missing ALLOC header for '{aid}'.")
        new_alloc_status = (
            "RELEASED"
            if int(header["open_task_qty"]) == delta
            and int(header.get("claimed_task_qty", 0)) == 0
            and int(header.get("in_transit_qty", 0)) == 0
            and int(header.get("delivered_qty", 0)) == 0
            else "PARTIALLY_RELEASED"
        )
        transact_items.append(
            {
                "Update": {
                    "TableName": get_table_name("ALLOCATIONS_TABLE"),
                    "Key": serialize_item({"allocation_id": aid, "record_sk": "ALLOC"}),
                    "UpdateExpression": (
                        "SET open_task_qty = open_task_qty - :d, "
                        "released_qty = released_qty + :d, #st = :st, updated_at = :now"
                    ),
                    "ConditionExpression": (
                        "attribute_exists(allocation_id) AND open_task_qty >= :d"
                    ),
                    "ExpressionAttributeNames": {"#st": "status"},
                    "ExpressionAttributeValues": {
                        ":d": serialize_value(delta),
                        ":st": serialize_value(new_alloc_status),
                        ":now": serialize_value(now_iso),
                    },
                }
            }
        )

    for (centre_id, item_type), delta in inv_release_deltas.items():
        transact_items.append(
            {
                "Update": {
                    "TableName": get_table_name("CENTRE_INVENTORY_TABLE"),
                    "Key": serialize_item({"centre_id": centre_id, "item_type": item_type}),
                    "UpdateExpression": (
                        "SET available_qty = available_qty + :d, "
                        "reserved_qty = reserved_qty - :d, updated_at = :now"
                    ),
                    "ConditionExpression": (
                        "attribute_exists(centre_id) AND attribute_exists(item_type) "
                        "AND reserved_qty >= :d"
                    ),
                    "ExpressionAttributeValues": {
                        ":d": serialize_value(delta),
                        ":now": serialize_value(now_iso),
                    },
                }
            }
        )

    if len(transact_items) + 2 > 100:
        raise ConflictError(
            "Requirement reduction exceeds DynamoDB 100-item transaction limit.",
            error_code="REDUCTION_TX_LIMIT_EXCEEDED",
        )

    response_payload = {
        "request": _shelter_request_dto(updated_request),
        "released_qty": release_needed,
        "released_tasks": released_task_summaries,
    }
    response_body = _json_dumps_safe(response_payload)

    transact_items.append(
        build_idempotency_put(
            idempotency_key=scoped_key,
            response_code=200,
            response_body=response_body,
            request_hash=request_hash,
        )
    )
    transact_items.append(
        build_audit_put(
            entity_key=f"SHELTER_REQ#{shelter_id}#{request_id}",
            event_type="REQUIREMENT_REDUCED",
            actor_id=auth.sub,
            actor_role=auth.primary_role,
            correlation_id=auth.request_id,
            before_state={"requested_qty": old_requested, "allocated_qty": old_allocated},
            after_state={
                "requested_qty": new_requested_qty,
                "allocated_qty": new_allocated,
                "released_qty": release_needed,
                "released_tasks": released_task_summaries,
            },
            reason=reason,
        )
    )

    replay = execute_idempotent_transaction(
        transact_items,
        scoped_key=scoped_key,
        request_hash=request_hash,
        conflict_message="Requirement reduction conflicted with a concurrent claim or update.",
        conflict_code="REQUIREMENT_REDUCTION_CONFLICT",
    )
    if replay is not None:
        return replay

    return json_response(200, response_payload)
