"""Integration tests for Phase 2 Step 2: Shelter Requests, Matching & Reduction."""

from __future__ import annotations

import json
from typing import Any

import boto3
import pytest
from moto import mock_aws

from donations.handler import lambda_handler as donations_handler
from shared import ddb
from shelters_matching.handler import lambda_handler as shelters_handler


def _create_tables(client: Any) -> None:
    client.create_table(
        TableName="blanket-run-dev-Donations",
        BillingMode="PAY_PER_REQUEST",
        AttributeDefinitions=[
            {"AttributeName": "donation_id", "AttributeType": "S"},
            {"AttributeName": "donor_id", "AttributeType": "S"},
            {"AttributeName": "created_at", "AttributeType": "S"},
            {"AttributeName": "centre_id", "AttributeType": "S"},
            {"AttributeName": "status_created_at", "AttributeType": "S"},
        ],
        KeySchema=[{"AttributeName": "donation_id", "KeyType": "HASH"}],
        GlobalSecondaryIndexes=[
            {
                "IndexName": "ByDonor",
                "KeySchema": [
                    {"AttributeName": "donor_id", "KeyType": "HASH"},
                    {"AttributeName": "created_at", "KeyType": "RANGE"},
                ],
                "Projection": {"ProjectionType": "ALL"},
            },
            {
                "IndexName": "ByCentreStatus",
                "KeySchema": [
                    {"AttributeName": "centre_id", "KeyType": "HASH"},
                    {"AttributeName": "status_created_at", "KeyType": "RANGE"},
                ],
                "Projection": {"ProjectionType": "ALL"},
            },
        ],
    )
    client.create_table(
        TableName="blanket-run-dev-CentreInventory",
        BillingMode="PAY_PER_REQUEST",
        AttributeDefinitions=[
            {"AttributeName": "centre_id", "AttributeType": "S"},
            {"AttributeName": "item_type", "AttributeType": "S"},
            {"AttributeName": "zone_centre_id", "AttributeType": "S"},
        ],
        KeySchema=[
            {"AttributeName": "centre_id", "KeyType": "HASH"},
            {"AttributeName": "item_type", "KeyType": "RANGE"},
        ],
        GlobalSecondaryIndexes=[
            {
                "IndexName": "ByItemTypeZone",
                "KeySchema": [
                    {"AttributeName": "item_type", "KeyType": "HASH"},
                    {"AttributeName": "zone_centre_id", "KeyType": "RANGE"},
                ],
                "Projection": {
                    "ProjectionType": "INCLUDE",
                    "NonKeyAttributes": ["centre_name", "available_qty", "lat", "lng"],
                },
            }
        ],
    )
    client.create_table(
        TableName="blanket-run-dev-ShelterRequests",
        BillingMode="PAY_PER_REQUEST",
        AttributeDefinitions=[
            {"AttributeName": "shelter_id", "AttributeType": "S"},
            {"AttributeName": "request_id", "AttributeType": "S"},
            {"AttributeName": "open_status", "AttributeType": "S"},
            {"AttributeName": "urgency_created", "AttributeType": "S"},
            {"AttributeName": "created_by", "AttributeType": "S"},
            {"AttributeName": "created_at", "AttributeType": "S"},
        ],
        KeySchema=[
            {"AttributeName": "shelter_id", "KeyType": "HASH"},
            {"AttributeName": "request_id", "KeyType": "RANGE"},
        ],
        GlobalSecondaryIndexes=[
            {
                "IndexName": "OpenRequestsByStatus",
                "KeySchema": [
                    {"AttributeName": "open_status", "KeyType": "HASH"},
                    {"AttributeName": "urgency_created", "KeyType": "RANGE"},
                ],
                "Projection": {"ProjectionType": "ALL"},
            },
            {
                "IndexName": "RequestsByCreator",
                "KeySchema": [
                    {"AttributeName": "created_by", "KeyType": "HASH"},
                    {"AttributeName": "created_at", "KeyType": "RANGE"},
                ],
                "Projection": {"ProjectionType": "ALL"},
            },
        ],
    )
    client.create_table(
        TableName="blanket-run-dev-Allocations",
        BillingMode="PAY_PER_REQUEST",
        AttributeDefinitions=[
            {"AttributeName": "allocation_id", "AttributeType": "S"},
            {"AttributeName": "record_sk", "AttributeType": "S"},
            {"AttributeName": "task_status", "AttributeType": "S"},
            {"AttributeName": "created_at", "AttributeType": "S"},
            {"AttributeName": "volunteer_id", "AttributeType": "S"},
            {"AttributeName": "request_id", "AttributeType": "S"},
        ],
        KeySchema=[
            {"AttributeName": "allocation_id", "KeyType": "HASH"},
            {"AttributeName": "record_sk", "KeyType": "RANGE"},
        ],
        GlobalSecondaryIndexes=[
            {
                "IndexName": "TasksByStatusCreated",
                "KeySchema": [
                    {"AttributeName": "task_status", "KeyType": "HASH"},
                    {"AttributeName": "created_at", "KeyType": "RANGE"},
                ],
                "Projection": {"ProjectionType": "ALL"},
            },
            {
                "IndexName": "TasksByVolunteer",
                "KeySchema": [
                    {"AttributeName": "volunteer_id", "KeyType": "HASH"},
                    {"AttributeName": "created_at", "KeyType": "RANGE"},
                ],
                "Projection": {"ProjectionType": "ALL"},
            },
            {
                "IndexName": "AllocationsByRequest",
                "KeySchema": [
                    {"AttributeName": "request_id", "KeyType": "HASH"},
                    {"AttributeName": "created_at", "KeyType": "RANGE"},
                ],
                "Projection": {"ProjectionType": "ALL"},
            },
        ],
    )
    client.create_table(
        TableName="blanket-run-dev-IdempotencyKeys",
        BillingMode="PAY_PER_REQUEST",
        AttributeDefinitions=[{"AttributeName": "idempotency_key", "AttributeType": "S"}],
        KeySchema=[{"AttributeName": "idempotency_key", "KeyType": "HASH"}],
    )
    client.create_table(
        TableName="blanket-run-dev-AuditEvents",
        BillingMode="PAY_PER_REQUEST",
        AttributeDefinitions=[
            {"AttributeName": "entity_key", "AttributeType": "S"},
            {"AttributeName": "event_sk", "AttributeType": "S"},
            {"AttributeName": "actor_id", "AttributeType": "S"},
            {"AttributeName": "event_type", "AttributeType": "S"},
        ],
        KeySchema=[
            {"AttributeName": "entity_key", "KeyType": "HASH"},
            {"AttributeName": "event_sk", "KeyType": "RANGE"},
        ],
        GlobalSecondaryIndexes=[
            {
                "IndexName": "ByActorTime",
                "KeySchema": [
                    {"AttributeName": "actor_id", "KeyType": "HASH"},
                    {"AttributeName": "event_sk", "KeyType": "RANGE"},
                ],
                "Projection": {"ProjectionType": "ALL"},
            },
            {
                "IndexName": "ByEventTypeTime",
                "KeySchema": [
                    {"AttributeName": "event_type", "KeyType": "HASH"},
                    {"AttributeName": "event_sk", "KeyType": "RANGE"},
                ],
                "Projection": {
                    "ProjectionType": "INCLUDE",
                    "NonKeyAttributes": [
                        "actor_id",
                        "actor_role",
                        "reason",
                        "correlation_id",
                        "created_at",
                    ],
                },
            },
        ],
    )


def _event(
    route_key: str,
    *,
    sub: str,
    groups: list[str],
    body: dict[str, Any] | None = None,
    path_params: dict[str, str] | None = None,
    query_params: dict[str, str] | None = None,
    headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    evt: dict[str, Any] = {
        "routeKey": route_key,
        "requestContext": {
            "requestId": f"req-{route_key}",
            "authorizer": {
                "jwt": {
                    "claims": {
                        "sub": sub,
                        "email": f"{sub}@example.org",
                        "token_use": "id",
                        "cognito:groups": groups,
                    }
                }
            },
        },
        "headers": headers or {},
    }
    if body is not None:
        evt["body"] = json.dumps(body)
    if path_params is not None:
        evt["pathParameters"] = path_params
    if query_params is not None:
        evt["queryStringParameters"] = query_params
    return evt


@pytest.fixture
def ddb_env():
    with mock_aws():
        ddb.get_dynamodb_client.cache_clear()
        ddb.get_dynamodb_resource.cache_clear()
        client = boto3.client("dynamodb", region_name="ap-southeast-2")
        _create_tables(client)
        yield client
        ddb.get_dynamodb_client.cache_clear()
        ddb.get_dynamodb_resource.cache_clear()


def _seed_centre_with_stock(
    *,
    name: str,
    zone: str,
    lat: float,
    lng: float,
    item_type: str,
    qty: int,
    status: str = "ACTIVE",
    key_suffix: str,
) -> str:
    c_resp = donations_handler(
        _event(
            "POST /centres",
            sub="admin-1",
            groups=["Admin"],
            headers={"Idempotency-Key": f"c-{key_suffix}"},
            body={
                "centre_name": name,
                "zone": zone,
                "address": f"1 {name} Way",
                "lat": lat,
                "lng": lng,
                "status": status,
                "assigned_manager_ids": ["mgr-1"],
            },
        ),
        None,
    )
    centre_id = json.loads(c_resp["body"])["centre"]["centre_id"]
    if qty > 0 and status == "ACTIVE":
        d_resp = donations_handler(
            _event(
                "POST /donations",
                sub="donor-1",
                groups=["Donor"],
                headers={"Idempotency-Key": f"d-{key_suffix}"},
                body={"centre_id": centre_id, "item_type": item_type, "quantity": qty},
            ),
            None,
        )
        donation_id = json.loads(d_resp["body"])["donation"]["donation_id"]
        donations_handler(
            _event(
                "POST /donations/{id}/receive",
                sub="mgr-1",
                groups=["CentreManager"],
                path_params={"id": donation_id},
                headers={"Idempotency-Key": f"r-{key_suffix}"},
            ),
            None,
        )
    return centre_id


def test_shelter_request_crud_matching_and_idempotency(ddb_env: Any) -> None:
    near_cid = _seed_centre_with_stock(
        name="Sydney CBD Hub",
        zone="CBD",
        lat=-33.8688,
        lng=151.2093,
        item_type="HEAVY_WOOL",
        qty=40,
        key_suffix="near",
    )
    far_cid = _seed_centre_with_stock(
        name="Parramatta Hub",
        zone="WEST",
        lat=-33.8150,
        lng=151.0011,
        item_type="HEAVY_WOOL",
        qty=30,
        key_suffix="far",
    )
    _seed_centre_with_stock(
        name="Inactive Hub",
        zone="NORTH",
        lat=-33.8688,
        lng=151.2093,
        item_type="HEAVY_WOOL",
        qty=0,
        status="INACTIVE",
        key_suffix="inactive",
    )

    # Create LOW and CRITICAL requests -> listing must sort CRITICAL first
    low_evt = _event(
        "POST /shelters/requests",
        sub="mgr-1",
        groups=["CentreManager"],
        headers={"Idempotency-Key": "req-low-1"},
        body={
            "shelter_name": "Harbour Shelter",
            "zone": "CBD",
            "lat": -33.8700,
            "lng": 151.2100,
            "item_type": "HEAVY_WOOL",
            "requested_qty": 20,
            "urgency": "LOW",
        },
    )
    low_resp = shelters_handler(low_evt, None)
    assert low_resp["statusCode"] == 201
    low_req = json.loads(low_resp["body"])["request"]

    # Idempotent replay
    replay = shelters_handler(low_evt, None)
    assert replay["statusCode"] == 201
    assert replay["headers"].get("Idempotency-Replayed") == "true"

    # Mismatched payload on same key -> 409
    mismatch = shelters_handler(
        _event(
            "POST /shelters/requests",
            sub="mgr-1",
            groups=["CentreManager"],
            headers={"Idempotency-Key": "req-low-1"},
            body={
                "shelter_name": "Harbour Shelter",
                "zone": "CBD",
                "lat": -33.8700,
                "lng": 151.2100,
                "item_type": "HEAVY_WOOL",
                "requested_qty": 99,
                "urgency": "LOW",
            },
        ),
        None,
    )
    assert mismatch["statusCode"] == 409

    crit_resp = shelters_handler(
        _event(
            "POST /shelters/requests",
            sub="mgr-1",
            groups=["CentreManager"],
            headers={"Idempotency-Key": "req-crit-1"},
            body={
                "shelter_name": "Central Shelter",
                "zone": "CBD",
                "lat": -33.8690,
                "lng": 151.2095,
                "item_type": "HEAVY_WOOL",
                "requested_qty": 60,
                "urgency": "CRITICAL",
            },
        ),
        None,
    )
    assert crit_resp["statusCode"] == 201
    crit_req = json.loads(crit_resp["body"])["request"]

    listed = json.loads(
        shelters_handler(
            _event("GET /shelters/requests", sub="vol-1", groups=["Volunteer"]), None
        )["body"]
    )
    assert [r["request_id"] for r in listed["requests"]] == [
        crit_req["request_id"],
        low_req["request_id"],
    ]

    # Cross-manager IDOR on PATCH -> 403
    idor_patch = shelters_handler(
        _event(
            "PATCH /shelters/{sid}/requests/{rid}",
            sub="mgr-2",
            groups=["CentreManager"],
            path_params={"sid": crit_req["shelter_id"], "rid": crit_req["request_id"]},
            body={"requested_qty": 70},
        ),
        None,
    )
    assert idor_patch["statusCode"] == 403

    # Owner increases requirement from 60 -> 70; PATCH rejects decrease
    bad_decrease = shelters_handler(
        _event(
            "PATCH /shelters/{sid}/requests/{rid}",
            sub="mgr-1",
            groups=["CentreManager"],
            path_params={"sid": crit_req["shelter_id"], "rid": crit_req["request_id"]},
            body={"requested_qty": 50},
        ),
        None,
    )
    assert bad_decrease["statusCode"] == 400

    ok_patch = shelters_handler(
        _event(
            "PATCH /shelters/{sid}/requests/{rid}",
            sub="mgr-1",
            groups=["CentreManager"],
            path_params={"sid": crit_req["shelter_id"], "rid": crit_req["request_id"]},
            body={"requested_qty": 70},
        ),
        None,
    )
    assert ok_patch["statusCode"] == 200
    assert json.loads(ok_patch["body"])["request"]["remaining_qty"] == 70

    # Matching recommends Sydney CBD Hub first (closer & more stock), then Parramatta Hub
    match_resp = shelters_handler(
        _event(
            "POST /matching/recommend",
            sub="mgr-1",
            groups=["CentreManager"],
            body={
                "shelter_id": crit_req["shelter_id"],
                "request_id": crit_req["request_id"],
            },
        ),
        None,
    )
    assert match_resp["statusCode"] == 200
    match_body = json.loads(match_resp["body"])
    assert match_body["covered_qty"] == 70
    assert match_body["uncovered_qty"] == 0
    recs = match_body["recommendations"]
    assert [r["centre_id"] for r in recs] == [near_cid, far_cid]
    assert recs[0]["suggested_qty"] == 40
    assert recs[1]["suggested_qty"] == 30


def test_requirement_reduction_partial_release_and_protected_quantities(ddb_env: Any) -> None:
    centre_id = _seed_centre_with_stock(
        name="Sydney Hub",
        zone="CBD",
        lat=-33.8688,
        lng=151.2093,
        item_type="QUILT",
        qty=50,
        key_suffix="quilt",
    )
    req_resp = shelters_handler(
        _event(
            "POST /shelters/requests",
            sub="mgr-1",
            groups=["CentreManager"],
            headers={"Idempotency-Key": "req-quilt-1"},
            body={
                "shelter_name": "South Shelter",
                "zone": "CBD",
                "lat": -33.87,
                "lng": 151.21,
                "item_type": "QUILT",
                "requested_qty": 50,
                "urgency": "HIGH",
            },
        ),
        None,
    )
    req = json.loads(req_resp["body"])["request"]
    sid, rid = req["shelter_id"], req["request_id"]

    # Seed two allocations directly (simulating Step 3 allocation state):
    # ALLOC-1: 20 CLAIMED (protected), 10 OPEN_FOR_CLAIM
    # ALLOC-2: 15 OPEN_FOR_CLAIM; remaining_qty = 5
    ddb_res = boto3.resource("dynamodb", region_name="ap-southeast-2")
    req_table = ddb_res.Table("blanket-run-dev-ShelterRequests")
    req_table.update_item(
        Key={"shelter_id": sid, "request_id": rid},
        UpdateExpression="SET remaining_qty = :rem, allocated_qty = :alloc",
        ExpressionAttributeValues={":rem": 5, ":alloc": 45},
    )
    inv_table = ddb_res.Table("blanket-run-dev-CentreInventory")
    inv_table.update_item(
        Key={"centre_id": centre_id, "item_type": "QUILT"},
        UpdateExpression="SET available_qty = :avail, reserved_qty = :res",
        ExpressionAttributeValues={":avail": 5, ":res": 45},
    )
    alloc_table = ddb_res.Table("blanket-run-dev-Allocations")
    for item in (
        {
            "allocation_id": "ALLOC-1",
            "record_sk": "ALLOC",
            "centre_id": centre_id,
            "shelter_id": sid,
            "request_id": rid,
            "item_type": "QUILT",
            "allocated_qty": 30,
            "open_task_qty": 10,
            "claimed_task_qty": 20,
            "in_transit_qty": 0,
            "delivered_qty": 0,
            "released_qty": 0,
            "cancelled_qty": 0,
            "status": "ACTIVE",
            "created_at": "2026-12-18T10:00:00Z",
        },
        {
            "allocation_id": "ALLOC-1",
            "record_sk": "TASK#T1",
            "task_id": "T1",
            "centre_id": centre_id,
            "shelter_id": sid,
            "request_id": rid,
            "item_type": "QUILT",
            "quantity": 20,
            "task_status": "CLAIMED",
            "volunteer_id": "vol-1",
            "created_at": "2026-12-18T10:00:01Z",
        },
        {
            "allocation_id": "ALLOC-1",
            "record_sk": "TASK#T2",
            "task_id": "T2",
            "centre_id": centre_id,
            "shelter_id": sid,
            "request_id": rid,
            "item_type": "QUILT",
            "quantity": 10,
            "task_status": "OPEN_FOR_CLAIM",
            "created_at": "2026-12-18T10:00:02Z",
        },
        {
            "allocation_id": "ALLOC-2",
            "record_sk": "ALLOC",
            "centre_id": centre_id,
            "shelter_id": sid,
            "request_id": rid,
            "item_type": "QUILT",
            "allocated_qty": 15,
            "open_task_qty": 15,
            "claimed_task_qty": 0,
            "in_transit_qty": 0,
            "delivered_qty": 0,
            "released_qty": 0,
            "cancelled_qty": 0,
            "status": "ACTIVE",
            "created_at": "2026-12-18T10:01:00Z",
        },
        {
            "allocation_id": "ALLOC-2",
            "record_sk": "TASK#T3",
            "task_id": "T3",
            "centre_id": centre_id,
            "shelter_id": sid,
            "request_id": rid,
            "item_type": "QUILT",
            "quantity": 15,
            "task_status": "OPEN_FOR_CLAIM",
            "created_at": "2026-12-18T10:01:01Z",
        },
    ):
        alloc_table.put_item(Item=item)

    # Reducing below claimed (20) -> 409 PROTECTED_QUANTITY_VIOLATION
    blocked = shelters_handler(
        _event(
            "POST /shelters/{sid}/requests/{rid}/reduce",
            sub="mgr-1",
            groups=["CentreManager"],
            path_params={"sid": sid, "rid": rid},
            headers={"Idempotency-Key": "red-blocked"},
            body={"new_requested_qty": 15},
        ),
        None,
    )
    assert blocked["statusCode"] == 409
    assert json.loads(blocked["body"])["error"] == "PROTECTED_QUANTITY_VIOLATION"

    # Reduce 50 -> 28 (reduction = 22: absorbs 5 remaining + releases 15 from T3 + partial 2 from T2)
    reduced = shelters_handler(
        _event(
            "POST /shelters/{sid}/requests/{rid}/reduce",
            sub="mgr-1",
            groups=["CentreManager"],
            path_params={"sid": sid, "rid": rid},
            headers={"Idempotency-Key": "red-ok"},
            body={"new_requested_qty": 28, "reason": "Beds consolidated"},
        ),
        None,
    )
    assert reduced["statusCode"] == 200
    red_body = json.loads(reduced["body"])
    assert red_body["released_qty"] == 17
    assert red_body["request"]["requested_qty"] == 28
    assert red_body["request"]["remaining_qty"] == 0
    assert red_body["request"]["allocated_qty"] == 28

    # Verify conservation on CentreInventory: total_received=50, available=22, reserved=28
    inv = inv_table.get_item(Key={"centre_id": centre_id, "item_type": "QUILT"})["Item"]
    assert int(inv["total_received_qty"]) == 50
    assert int(inv["available_qty"]) == 22
    assert int(inv["reserved_qty"]) == 28

    # Verify T1 (CLAIMED) untouched, T2 partially reduced to 8, T3 RELEASED
    t1 = alloc_table.get_item(Key={"allocation_id": "ALLOC-1", "record_sk": "TASK#T1"})["Item"]
    t2 = alloc_table.get_item(Key={"allocation_id": "ALLOC-1", "record_sk": "TASK#T2"})["Item"]
    t3 = alloc_table.get_item(Key={"allocation_id": "ALLOC-2", "record_sk": "TASK#T3"})["Item"]
    assert t1["task_status"] == "CLAIMED" and int(t1["quantity"]) == 20
    assert t2["task_status"] == "OPEN_FOR_CLAIM" and int(t2["quantity"]) == 8
    assert t3["task_status"] == "RELEASED"


def test_requester_role_lifecycle_ownership_and_idor_denials(
    ddb_env: Any,
) -> None:
    _ = ddb_env

    # 1. Requester A cannot specify an arbitrary shelter_id
    custom_id_res = shelters_handler(
        _event(
            "POST /shelters/requests",
            sub="req-user-a",
            groups=["Requester"],
            headers={"Idempotency-Key": "req-a-custom-shl"},
            body={
                "shelter_id": "SHL-HIJACK",
                "shelter_name": "Shelter A",
                "zone": "CHENNAI",
                "lat": 13.0827,
                "lng": 80.2707,
                "item_type": "HEAVY_WOOL",
                "requested_qty": 15,
                "urgency": "HIGH",
            },
        ),
        None,
    )
    assert custom_id_res["statusCode"] == 400

    # 2. Requester A creates a valid request (auto-generated shelter_id)
    create_a = shelters_handler(
        _event(
            "POST /shelters/requests",
            sub="req-user-a",
            groups=["Requester"],
            headers={"Idempotency-Key": "req-a-1"},
            body={
                "shelter_name": "North Chennai Shelter",
                "zone": "CHENNAI",
                "lat": 13.0827,
                "lng": 80.2707,
                "item_type": "HEAVY_WOOL",
                "requested_qty": 15,
                "urgency": "HIGH",
                "notes": "Night shelter beds",
            },
        ),
        None,
    )
    assert create_a["statusCode"] == 201
    req_a = json.loads(create_a["body"])["request"]
    assert req_a["shelter_id"].startswith("SHL-")
    assert req_a["created_by"] == "req-user-a"

    # 3. Requester B creates their own request
    create_b = shelters_handler(
        _event(
            "POST /shelters/requests",
            sub="req-user-b",
            groups=["Requester"],
            headers={"Idempotency-Key": "req-b-1"},
            body={
                "shelter_name": "South Chennai Shelter",
                "zone": "CHENNAI",
                "lat": 13.0012,
                "lng": 80.2565,
                "item_type": "QUILT",
                "requested_qty": 10,
                "urgency": "MEDIUM",
            },
        ),
        None,
    )
    assert create_b["statusCode"] == 201
    req_b = json.loads(create_b["body"])["request"]

    # 4. Requester A sees ONLY their own request via GET /shelters/requests/my
    my_a = shelters_handler(
        _event(
            "GET /shelters/requests/my",
            sub="req-user-a",
            groups=["Requester"],
            query_params={"status": "OPEN"},
        ),
        None,
    )
    assert my_a["statusCode"] == 200
    my_a_body = json.loads(my_a["body"])
    assert my_a_body["count"] == 1
    assert my_a_body["requests"][0]["request_id"] == req_a["request_id"]

    # 5. Requester A can update their own request
    patch_own = shelters_handler(
        _event(
            "PATCH /shelters/{sid}/requests/{rid}",
            sub="req-user-a",
            groups=["Requester"],
            path_params={"sid": req_a["shelter_id"], "rid": req_a["request_id"]},
            body={"requested_qty": 20, "urgency": "CRITICAL"},
        ),
        None,
    )
    assert patch_own["statusCode"] == 200
    assert json.loads(patch_own["body"])["request"]["requested_qty"] == 20

    # 6. Requester A CANNOT update Requester B's request (IDOR -> 403)
    patch_other = shelters_handler(
        _event(
            "PATCH /shelters/{sid}/requests/{rid}",
            sub="req-user-a",
            groups=["Requester"],
            path_params={"sid": req_b["shelter_id"], "rid": req_b["request_id"]},
            body={"requested_qty": 50},
        ),
        None,
    )
    assert patch_other["statusCode"] == 403

    # 7. Requester A CANNOT access global shelter listings, reduce, matching, or donations
    global_list = shelters_handler(
        _event("GET /shelters/requests", sub="req-user-a", groups=["Requester"]),
        None,
    )
    assert global_list["statusCode"] == 403

    reduce_res = shelters_handler(
        _event(
            "POST /shelters/{sid}/requests/{rid}/reduce",
            sub="req-user-a",
            groups=["Requester"],
            path_params={"sid": req_a["shelter_id"], "rid": req_a["request_id"]},
            headers={"Idempotency-Key": "req-a-reduce"},
            body={"new_requested_qty": 5},
        ),
        None,
    )
    assert reduce_res["statusCode"] == 403

    match_res = shelters_handler(
        _event(
            "POST /matching/recommend",
            sub="req-user-a",
            groups=["Requester"],
            body={"shelter_id": req_a["shelter_id"], "request_id": req_a["request_id"]},
        ),
        None,
    )
    assert match_res["statusCode"] == 403

    donate_res = donations_handler(
        _event(
            "POST /donations",
            sub="req-user-a",
            groups=["Requester"],
            headers={"Idempotency-Key": "req-a-donate"},
            body={"centre_id": "CTR-1", "item_type": "HEAVY_WOOL", "quantity": 5},
        ),
        None,
    )
    assert donate_res["statusCode"] == 403
