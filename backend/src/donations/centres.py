"""Collection centre and inventory management handlers (Phase 1)."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from boto3.dynamodb.conditions import Key

from shared.audit import build_audit_put, record_auth_forbidden
from shared.auth import extract_auth_context, require_roles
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
    ALLOWED_BLANKET_TYPES,
    extract_idempotency_key,
    normalize_zone,
    parse_json_body,
    require_bounded_str,
    require_centre_status,
    require_decimal_coordinate,
    validate_manager_ids,
)

CENTRE_METADATA_SK = "METADATA"
_LAT_MIN = Decimal("-90")
_LAT_MAX = Decimal("90")
_LNG_MIN = Decimal("-180")
_LNG_MAX = Decimal("180")


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def get_centre_metadata(centre_id: str, *, consistent_read: bool = True) -> dict[str, Any] | None:
    """Fetch a centre's METADATA item from CentreInventoryTable."""
    response = get_dynamodb_client().get_item(
        TableName=get_table_name("CENTRE_INVENTORY_TABLE"),
        Key=serialize_item({"centre_id": centre_id, "item_type": CENTRE_METADATA_SK}),
        ConsistentRead=consistent_read,
    )
    raw = response.get("Item")
    return deserialize_item(raw) if raw else None


def get_centre_records(centre_id: str, *, consistent_read: bool = True) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """Query metadata and all blanket inventory rows for a single centre."""
    table = get_dynamodb_resource().Table(get_table_name("CENTRE_INVENTORY_TABLE"))
    response = table.query(
        KeyConditionExpression=Key("centre_id").eq(centre_id),
        ConsistentRead=consistent_read,
    )
    metadata: dict[str, Any] | None = None
    inventory: list[dict[str, Any]] = []
    for item in response.get("Items", []):
        if item.get("item_type") == CENTRE_METADATA_SK:
            metadata = item
        elif item.get("item_type") in ALLOWED_BLANKET_TYPES:
            inventory.append(
                {
                    "item_type": item["item_type"],
                    "total_received_qty": int(item.get("total_received_qty", 0)),
                    "available_qty": int(item.get("available_qty", 0)),
                    "reserved_qty": int(item.get("reserved_qty", 0)),
                    "in_transit_qty": int(item.get("in_transit_qty", 0)),
                    "delivered_qty": int(item.get("delivered_qty", 0)),
                    "updated_at": item.get("updated_at"),
                }
            )
    inventory.sort(key=lambda row: row["item_type"])
    return metadata, inventory


def _public_centre_dto(metadata: dict[str, Any]) -> dict[str, Any]:
    """Project safe public centre fields (never expose assigned_manager_ids)."""
    return {
        "centre_id": metadata["centre_id"],
        "centre_name": metadata["centre_name"],
        "zone": metadata["zone"],
        "address": metadata["address"],
        "lat": metadata["lat"],
        "lng": metadata["lng"],
        "status": metadata["status"],
        "created_at": metadata.get("created_at"),
        "updated_at": metadata.get("updated_at"),
    }


def _admin_centre_dto(metadata: dict[str, Any]) -> dict[str, Any]:
    """Project full centre fields for Admin consumers."""
    dto = _public_centre_dto(metadata)
    dto["assigned_manager_ids"] = list(metadata.get("assigned_manager_ids") or [])
    return dto


def _query_all_centre_metadata(zone_filter: str | None = None) -> list[dict[str, Any]]:
    """Query all centre METADATA keys via ByItemTypeZone GSI, then load full items."""
    table = get_dynamodb_resource().Table(get_table_name("CENTRE_INVENTORY_TABLE"))
    key_cond = Key("item_type").eq(CENTRE_METADATA_SK)
    if zone_filter:
        key_cond = key_cond & Key("zone_centre_id").begins_with(f"{zone_filter}#")

    index_items: list[dict[str, Any]] = []
    query_kwargs: dict[str, Any] = {
        "IndexName": "ByItemTypeZone",
        "KeyConditionExpression": key_cond,
        "Limit": 100,
    }
    while True:
        resp = table.query(**query_kwargs)
        index_items.extend(resp.get("Items", []))
        last_key = resp.get("LastEvaluatedKey")
        if not last_key:
            break
        query_kwargs["ExclusiveStartKey"] = last_key

    centres: list[dict[str, Any]] = []
    for idx_item in index_items:
        meta = get_centre_metadata(idx_item["centre_id"], consistent_read=False)
        if meta is not None:
            centres.append(meta)
    return centres


def get_assigned_centres_for_manager(manager_sub: str) -> list[dict[str, Any]]:
    """Return centres where manager_sub is in assigned_manager_ids."""
    assigned: list[dict[str, Any]] = []
    for meta in _query_all_centre_metadata():
        managers = meta.get("assigned_manager_ids") or []
        if manager_sub in managers:
            assigned.append(_public_centre_dto(meta))
    return assigned


def handle_list_centres(event: dict[str, Any]) -> dict[str, Any]:
    """GET /centres — Public read of active collection centres (optional ?zone=)."""
    query_params = event.get("queryStringParameters") or {}
    raw_zone = query_params.get("zone")
    zone_filter = normalize_zone(raw_zone) if raw_zone and str(raw_zone).strip() else None

    centres = [
        _public_centre_dto(meta)
        for meta in _query_all_centre_metadata(zone_filter=zone_filter)
        if meta.get("status") == "ACTIVE"
    ]
    return json_response(200, {"centres": centres, "count": len(centres)})


def handle_admin_list_centres(event: dict[str, Any]) -> dict[str, Any]:
    """GET /admin/centres — Admin read of all centres including inactive & managers."""
    auth = extract_auth_context(event)
    require_roles(auth, {"Admin"}, on_forbidden=record_auth_forbidden)

    query_params = event.get("queryStringParameters") or {}
    raw_zone = query_params.get("zone")
    zone_filter = normalize_zone(raw_zone) if raw_zone and str(raw_zone).strip() else None

    centres = [
        _admin_centre_dto(meta)
        for meta in _query_all_centre_metadata(zone_filter=zone_filter)
    ]
    return json_response(200, {"centres": centres, "count": len(centres)})


def handle_get_centre(event: dict[str, Any]) -> dict[str, Any]:
    """GET /centres/{id} — Public read of a collection centre and its blanket inventory."""
    path_params = event.get("pathParameters") or {}
    centre_id = require_bounded_str(
        path_params.get("id"), "id", max_len=64, disallow_hash=True
    )
    metadata, inventory = get_centre_records(centre_id, consistent_read=True)
    if metadata is None:
        raise NotFoundError(f"Collection centre '{centre_id}' not found.")

    return json_response(
        200,
        {
            "centre": _public_centre_dto(metadata),
            "inventory": inventory,
        },
    )


def handle_create_centre(event: dict[str, Any]) -> dict[str, Any]:
    """POST /centres — Admin-only creation of a centre and its 4 blanket inventory rows."""
    auth = extract_auth_context(event)
    require_roles(auth, {"Admin"}, on_forbidden=record_auth_forbidden)

    body = parse_json_body(event)
    centre_name = require_bounded_str(body.get("centre_name"), "centre_name", max_len=120)
    zone = normalize_zone(body.get("zone"))
    address = require_bounded_str(body.get("address"), "address", max_len=250)
    lat = require_decimal_coordinate(body.get("lat"), "lat", min_val=_LAT_MIN, max_val=_LAT_MAX)
    lng = require_decimal_coordinate(body.get("lng"), "lng", min_val=_LNG_MIN, max_val=_LNG_MAX)
    assigned_managers = (
        validate_manager_ids(body.get("assigned_manager_ids"))
        if "assigned_manager_ids" in body and body.get("assigned_manager_ids") is not None
        else []
    )
    status = (
        require_centre_status(body.get("status"))
        if "status" in body and body.get("status") is not None
        else "ACTIVE"
    )

    idempotency_key = extract_idempotency_key(event, required=False)
    scoped_key = (
        scope_idempotency_key(auth.sub, "POST /centres", idempotency_key)
        if idempotency_key
        else None
    )
    request_hash = compute_request_hash(
        "POST",
        "/centres",
        {
            "centre_name": centre_name,
            "zone": zone,
            "address": address,
            "lat": str(lat),
            "lng": str(lng),
            "assigned_manager_ids": assigned_managers,
            "status": status,
        },
    )
    if scoped_key is not None:
        replay = resolve_idempotent_replay(scoped_key, request_hash)
        if replay is not None:
            return replay

    centre_id = f"CTR-{uuid.uuid4().hex[:8].upper()}"
    now_iso = _utc_now_iso()
    zone_centre_id = f"{zone}#{centre_id}"
    table_name = get_table_name("CENTRE_INVENTORY_TABLE")

    metadata_item: dict[str, Any] = {
        "centre_id": centre_id,
        "item_type": CENTRE_METADATA_SK,
        "zone": zone,
        "zone_centre_id": zone_centre_id,
        "centre_name": centre_name,
        "address": address,
        "lat": lat,
        "lng": lng,
        "status": status,
        "assigned_manager_ids": assigned_managers,
        "created_at": now_iso,
        "updated_at": now_iso,
    }

    transact_items: list[dict[str, Any]] = [
        {
            "Put": {
                "TableName": table_name,
                "Item": serialize_item(metadata_item),
                "ConditionExpression": "attribute_not_exists(centre_id) AND attribute_not_exists(item_type)",
            }
        }
    ]

    inventory_rows: list[dict[str, Any]] = []
    for blanket_type in sorted(ALLOWED_BLANKET_TYPES):
        inv_item = {
            "centre_id": centre_id,
            "item_type": blanket_type,
            "zone_centre_id": zone_centre_id,
            "centre_name": centre_name,
            "lat": lat,
            "lng": lng,
            "total_received_qty": 0,
            "available_qty": 0,
            "reserved_qty": 0,
            "in_transit_qty": 0,
            "delivered_qty": 0,
            "updated_at": now_iso,
        }
        transact_items.append(
            {
                "Put": {
                    "TableName": table_name,
                    "Item": serialize_item(inv_item),
                    "ConditionExpression": "attribute_not_exists(centre_id) AND attribute_not_exists(item_type)",
                }
            }
        )
        inventory_rows.append(
            {
                "item_type": blanket_type,
                "total_received_qty": 0,
                "available_qty": 0,
                "reserved_qty": 0,
                "in_transit_qty": 0,
                "delivered_qty": 0,
                "updated_at": now_iso,
            }
        )

    transact_items.append(
        build_audit_put(
            entity_key=f"CENTRE#{centre_id}",
            event_type="CENTRE_CREATED",
            actor_id=auth.sub,
            actor_role=auth.primary_role,
            correlation_id=auth.request_id,
            after_state=_admin_centre_dto(metadata_item),
        )
    )

    response_payload = {
        "centre": _admin_centre_dto(metadata_item),
        "inventory": inventory_rows,
    }
    response_body = json.dumps(response_payload, default=lambda v: int(v) if isinstance(v, Decimal) and v % 1 == 0 else float(v) if isinstance(v, Decimal) else str(v))

    if scoped_key is not None:
        transact_items.append(
            build_idempotency_put(
                idempotency_key=scoped_key,
                response_code=201,
                response_body=response_body,
                request_hash=request_hash,
            )
        )
        replay = execute_idempotent_transaction(
            transact_items,
            scoped_key=scoped_key,
            request_hash=request_hash,
            conflict_message="Failed to create centre due to a concurrent conflict.",
        )
        if replay is not None:
            return replay
    else:
        execute_transaction(
            transact_items,
            conflict_message="Failed to create centre due to a concurrent conflict.",
        )

    return json_response(201, response_payload)


def handle_update_centre(event: dict[str, Any]) -> dict[str, Any]:
    """PATCH /centres/{id} — Admin-only centre metadata & manager assignment update."""
    auth = extract_auth_context(event)
    require_roles(auth, {"Admin"}, on_forbidden=record_auth_forbidden)

    path_params = event.get("pathParameters") or {}
    centre_id = require_bounded_str(
        path_params.get("id"), "id", max_len=64, disallow_hash=True
    )
    body = parse_json_body(event)
    if not body:
        raise ValidationError("Request body must include at least one field to update.")

    allowed_fields = {
        "centre_name",
        "zone",
        "address",
        "lat",
        "lng",
        "status",
        "assigned_manager_ids",
    }
    unknown_fields = set(body.keys()) - allowed_fields
    if unknown_fields:
        raise ValidationError(
            "Unsupported fields in centre update payload.",
            details={"unknown_fields": sorted(unknown_fields)},
        )

    existing_meta, existing_inv = get_centre_records(centre_id, consistent_read=True)
    if existing_meta is None:
        raise NotFoundError(f"Collection centre '{centre_id}' not found.")

    new_name = (
        require_bounded_str(body["centre_name"], "centre_name", max_len=120)
        if "centre_name" in body
        else existing_meta["centre_name"]
    )
    new_zone = (
        normalize_zone(body["zone"]) if "zone" in body else existing_meta["zone"]
    )
    new_address = (
        require_bounded_str(body["address"], "address", max_len=250)
        if "address" in body
        else existing_meta["address"]
    )
    new_lat = (
        require_decimal_coordinate(body["lat"], "lat", min_val=_LAT_MIN, max_val=_LAT_MAX)
        if "lat" in body
        else existing_meta["lat"]
    )
    new_lng = (
        require_decimal_coordinate(body["lng"], "lng", min_val=_LNG_MIN, max_val=_LNG_MAX)
        if "lng" in body
        else existing_meta["lng"]
    )
    new_status = (
        require_centre_status(body["status"])
        if "status" in body
        else existing_meta["status"]
    )
    new_managers = (
        validate_manager_ids(body["assigned_manager_ids"])
        if "assigned_manager_ids" in body
        else list(existing_meta.get("assigned_manager_ids") or [])
    )

    now_iso = _utc_now_iso()
    new_zone_centre_id = f"{new_zone}#{centre_id}"
    table_name = get_table_name("CENTRE_INVENTORY_TABLE")
    expected_updated_at = existing_meta["updated_at"]

    transact_items: list[dict[str, Any]] = [
        {
            "Update": {
                "TableName": table_name,
                "Key": serialize_item({"centre_id": centre_id, "item_type": CENTRE_METADATA_SK}),
                "UpdateExpression": (
                    "SET centre_name = :cn, #z = :z, zone_centre_id = :zci, "
                    "address = :addr, lat = :lat, lng = :lng, #st = :st, "
                    "assigned_manager_ids = :mgrs, updated_at = :now"
                ),
                "ConditionExpression": (
                    "attribute_exists(centre_id) AND attribute_exists(item_type) "
                    "AND updated_at = :expected_updated_at"
                ),
                "ExpressionAttributeNames": {"#z": "zone", "#st": "status"},
                "ExpressionAttributeValues": {
                    ":cn": serialize_value(new_name),
                    ":z": serialize_value(new_zone),
                    ":zci": serialize_value(new_zone_centre_id),
                    ":addr": serialize_value(new_address),
                    ":lat": serialize_value(new_lat),
                    ":lng": serialize_value(new_lng),
                    ":st": serialize_value(new_status),
                    ":mgrs": serialize_value(new_managers),
                    ":now": serialize_value(now_iso),
                    ":expected_updated_at": serialize_value(expected_updated_at),
                },
            }
        }
    ]

    projection_changed = (
        new_name != existing_meta["centre_name"]
        or new_zone != existing_meta["zone"]
        or new_lat != existing_meta["lat"]
        or new_lng != existing_meta["lng"]
    )
    if projection_changed:
        for inv_row in existing_inv:
            transact_items.append(
                {
                    "Update": {
                        "TableName": table_name,
                        "Key": serialize_item(
                            {"centre_id": centre_id, "item_type": inv_row["item_type"]}
                        ),
                        "UpdateExpression": (
                            "SET centre_name = :cn, zone_centre_id = :zci, "
                            "lat = :lat, lng = :lng, updated_at = :now"
                        ),
                        "ConditionExpression": (
                            "attribute_exists(centre_id) AND attribute_exists(item_type)"
                        ),
                        "ExpressionAttributeValues": {
                            ":cn": serialize_value(new_name),
                            ":zci": serialize_value(new_zone_centre_id),
                            ":lat": serialize_value(new_lat),
                            ":lng": serialize_value(new_lng),
                            ":now": serialize_value(now_iso),
                        },
                    }
                }
            )

    updated_meta = {
        **existing_meta,
        "centre_name": new_name,
        "zone": new_zone,
        "zone_centre_id": new_zone_centre_id,
        "address": new_address,
        "lat": new_lat,
        "lng": new_lng,
        "status": new_status,
        "assigned_manager_ids": new_managers,
        "updated_at": now_iso,
    }
    transact_items.append(
        build_audit_put(
            entity_key=f"CENTRE#{centre_id}",
            event_type="CENTRE_UPDATED",
            actor_id=auth.sub,
            actor_role=auth.primary_role,
            correlation_id=auth.request_id,
            before_state=_admin_centre_dto(existing_meta),
            after_state=_admin_centre_dto(updated_meta),
        )
    )

    execute_transaction(
        transact_items,
        conflict_message="Centre was modified concurrently; please retry.",
        conflict_code="CENTRE_UPDATE_CONFLICT",
    )

    returned_inventory = (
        [{**row, "updated_at": now_iso} for row in existing_inv]
        if projection_changed
        else existing_inv
    )

    return json_response(
        200,
        {
            "centre": _admin_centre_dto(updated_meta),
            "inventory": returned_inventory,
        },
    )
