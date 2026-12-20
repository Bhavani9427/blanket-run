"""Transparent rule-based matching recommendation engine (Phase 2)."""

from __future__ import annotations

import math
from decimal import Decimal
from typing import Any

from boto3.dynamodb.conditions import Key

from shared.audit import record_auth_forbidden
from shared.auth import extract_auth_context, require_roles
from shared.ddb import deserialize_item, get_dynamodb_client, get_dynamodb_resource, get_table_name, serialize_item
from shared.errors import NotFoundError, ValidationError, json_response
from shared.validation import (
    MAX_SHELTER_QUANTITY,
    parse_json_body,
    require_blanket_type,
    require_bounded_str,
    require_decimal_coordinate,
    require_positive_int,
    require_urgency,
)
from shelters_matching.shelters import get_shelter_request

_LAT_MIN = Decimal("-90")
_LAT_MAX = Decimal("90")
_LNG_MIN = Decimal("-180")
_LNG_MAX = Decimal("180")
_URGENCY_WEIGHT = {
    "CRITICAL": 40.0,
    "HIGH": 30.0,
    "MEDIUM": 20.0,
    "LOW": 10.0,
}


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Compute great-circle distance in kilometers between two WGS84 points."""
    radius_km = 6371.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lam = math.radians(lng2 - lng1)
    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lam / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return round(radius_km * c, 2)


def _get_centre_item(centre_id: str, item_type: str) -> dict[str, Any] | None:
    resp = get_dynamodb_client().get_item(
        TableName=get_table_name("CENTRE_INVENTORY_TABLE"),
        Key=serialize_item({"centre_id": centre_id, "item_type": item_type}),
        ConsistentRead=True,
    )
    raw = resp.get("Item")
    return deserialize_item(raw) if raw else None


def handle_recommend_matches(event: dict[str, Any]) -> dict[str, Any]:
    """POST /matching/recommend — Rank active centres by urgency, stock, and Haversine distance."""
    auth = extract_auth_context(event)
    require_roles(auth, {"CentreManager", "Admin"}, on_forbidden=record_auth_forbidden)

    body = parse_json_body(event)
    shelter_id = body.get("shelter_id")
    request_id = body.get("request_id")

    if shelter_id or request_id:
        sid = require_bounded_str(shelter_id, "shelter_id", max_len=64, disallow_hash=True)
        rid = require_bounded_str(request_id, "request_id", max_len=64, disallow_hash=True)
        req = get_shelter_request(sid, rid, consistent_read=True)
        if req is None:
            raise NotFoundError(f"Shelter request '{sid}/{rid}' not found.")
        item_type = req["item_type"]
        needed_qty = int(req["remaining_qty"])
        if needed_qty <= 0:
            raise ValidationError("Shelter request has zero remaining quantity to match.")
        shelter_lat = float(req["lat"])
        shelter_lng = float(req["lng"])
        urgency = req["urgency"]
    else:
        item_type = require_blanket_type(body.get("item_type"))
        needed_qty = require_positive_int(
            body.get("required_qty"), "required_qty", max_value=MAX_SHELTER_QUANTITY
        )
        shelter_lat = float(
            require_decimal_coordinate(body.get("lat"), "lat", min_val=_LAT_MIN, max_val=_LAT_MAX)
        )
        shelter_lng = float(
            require_decimal_coordinate(body.get("lng"), "lng", min_val=_LNG_MIN, max_val=_LNG_MAX)
        )
        urgency = require_urgency(body.get("urgency", "MEDIUM"))

    # Discover candidate centres via ByItemTypeZone GSI, then read base table with ConsistentRead=True.
    table = get_dynamodb_resource().Table(get_table_name("CENTRE_INVENTORY_TABLE"))
    gsi_items: list[dict[str, Any]] = []
    query_kwargs: dict[str, Any] = {
        "IndexName": "ByItemTypeZone",
        "KeyConditionExpression": Key("item_type").eq(item_type),
        "Limit": 100,
    }
    while True:
        resp = table.query(**query_kwargs)
        gsi_items.extend(resp.get("Items", []))
        last_key = resp.get("LastEvaluatedKey")
        if not last_key:
            break
        query_kwargs["ExclusiveStartKey"] = last_key

    urgency_score = _URGENCY_WEIGHT[urgency]
    candidates: list[dict[str, Any]] = []
    for idx_item in gsi_items:
        cid = idx_item["centre_id"]
        meta = _get_centre_item(cid, "METADATA")
        if meta is None or meta.get("status") != "ACTIVE":
            continue
        inv = _get_centre_item(cid, item_type)
        if inv is None:
            continue
        available_qty = int(inv.get("available_qty", 0))
        if available_qty <= 0:
            continue

        dist_km = haversine_km(
            shelter_lat, shelter_lng, float(meta["lat"]), float(meta["lng"])
        )
        coverage_ratio = min(available_qty, needed_qty) / float(needed_qty)
        coverage_score = round(coverage_ratio * 50.0, 2)
        distance_penalty = round(min(dist_km, 200.0) * 0.25, 2)
        total_score = round(urgency_score + coverage_score - distance_penalty, 2)

        candidates.append(
            {
                "centre_id": cid,
                "centre_name": meta["centre_name"],
                "zone": meta["zone"],
                "item_type": item_type,
                "available_qty": available_qty,
                "distance_km": dist_km,
                "score": total_score,
                "score_breakdown": {
                    "urgency_score": urgency_score,
                    "coverage_score": coverage_score,
                    "distance_penalty": distance_penalty,
                },
            }
        )

    candidates.sort(
        key=lambda c: (-c["score"], -c["available_qty"], c["distance_km"], c["centre_id"])
    )

    unassigned = needed_qty
    recommendations: list[dict[str, Any]] = []
    for candidate in candidates:
        suggested_qty = min(candidate["available_qty"], unassigned) if unassigned > 0 else 0
        unassigned -= suggested_qty
        recommendations.append({**candidate, "suggested_qty": suggested_qty})

    return json_response(
        200,
        {
            "item_type": item_type,
            "urgency": urgency,
            "needed_qty": needed_qty,
            "covered_qty": needed_qty - unassigned,
            "uncovered_qty": unassigned,
            "recommendations": recommendations,
        },
    )
