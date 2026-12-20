"""Integration tests for Phase 1 Centre, Donation, Auth, IDOR, Idempotency, and Audit flows."""

from __future__ import annotations

import json
from typing import Any

import boto3
import pytest
from moto import mock_aws

from donations.handler import lambda_handler as donations_handler
from shared import ddb


def _create_phase0_tables(client: Any) -> None:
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
    sub: str | None = None,
    email: str = "user@example.com",
    groups: list[str] | None = None,
    body: dict[str, Any] | None = None,
    path_params: dict[str, str] | None = None,
    query_params: dict[str, str] | None = None,
    headers: dict[str, str] | None = None,
    token_use: str = "id",
) -> dict[str, Any]:
    req_ctx: dict[str, Any] = {"requestId": f"req-{route_key}"}
    if sub is not None:
        req_ctx["authorizer"] = {
            "jwt": {
                "claims": {
                    "sub": sub,
                    "email": email,
                    "token_use": token_use,
                    "cognito:groups": groups or [],
                }
            }
        }
    evt: dict[str, Any] = {
        "routeKey": route_key,
        "requestContext": req_ctx,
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
        _create_phase0_tables(client)
        yield client
        ddb.get_dynamodb_client.cache_clear()
        ddb.get_dynamodb_resource.cache_clear()


def test_centre_and_donation_lifecycle_with_idempotency_and_audit(ddb_env: Any) -> None:
    # 1. Admin creates a collection centre with assigned manager mgr-1
    create_centre_resp = donations_handler(
        _event(
            "POST /centres",
            sub="admin-1",
            email="admin@example.org",
            groups=["Admin"],
            headers={"Idempotency-Key": "centre-key-1"},
            body={
                "centre_name": "South Delhi Relief Hub",
                "zone": "south delhi",
                "address": "12 Lodhi Road, New Delhi",
                "lat": 28.5918,
                "lng": 77.2273,
                "assigned_manager_ids": ["mgr-1"],
            },
        ),
        None,
    )
    assert create_centre_resp["statusCode"] == 201
    created_data = json.loads(create_centre_resp["body"])
    centre_id = created_data["centre"]["centre_id"]
    assert created_data["centre"]["zone"] == "SOUTH DELHI"
    assert len(created_data["inventory"]) == 4
    assert all(row["available_qty"] == 0 for row in created_data["inventory"])

    # Public GET /centres and GET /centres/{id} omit assigned_manager_ids
    public_list = json.loads(donations_handler(_event("GET /centres"), None)["body"])
    assert public_list["count"] == 1
    assert "assigned_manager_ids" not in public_list["centres"][0]

    public_get = json.loads(
        donations_handler(
            _event("GET /centres/{id}", path_params={"id": centre_id}), None
        )["body"]
    )
    assert "assigned_manager_ids" not in public_get["centre"]
    assert len(public_get["inventory"]) == 4

    # GET /me returns assigned_centres for mgr-1
    me_resp = donations_handler(
        _event("GET /me", sub="mgr-1", email="mgr1@example.org", groups=["CentreManager"]),
        None,
    )
    assert me_resp["statusCode"] == 200
    me_body = json.loads(me_resp["body"])
    assert me_body["primary_role"] == "CentreManager"
    assert [c["centre_id"] for c in me_body["assigned_centres"]] == [centre_id]

    # 2. Admin updates centre name -> inventory projection stays consistent
    patch_resp = donations_handler(
        _event(
            "PATCH /centres/{id}",
            sub="admin-1",
            groups=["Admin"],
            path_params={"id": centre_id},
            body={"centre_name": "Lodhi Relief Hub"},
        ),
        None,
    )
    assert patch_resp["statusCode"] == 200
    assert json.loads(patch_resp["body"])["centre"]["centre_name"] == "Lodhi Relief Hub"

    # 3. Donor pledges donation with Idempotency-Key
    pledge_event = _event(
        "POST /donations",
        sub="donor-1",
        email="donor1@example.org",
        groups=["Donor"],
        headers={"Idempotency-Key": "pledge-key-1"},
        body={
            "centre_id": centre_id,
            "item_type": "HEAVY_WOOL",
            "quantity": 25,
            "notes": "Winter wool blankets",
        },
    )
    pledge_resp = donations_handler(pledge_event, None)
    assert pledge_resp["statusCode"] == 201
    pledge_body = json.loads(pledge_resp["body"])
    donation_id = pledge_body["donation"]["donation_id"]
    assert pledge_body["donation"]["donor_id"] == "donor-1"
    assert pledge_body["donation"]["status"] == "PLEDGED"

    # Identical retry returns exact original response without duplicating donation
    replay_resp = donations_handler(pledge_event, None)
    assert replay_resp["statusCode"] == 201
    assert replay_resp["headers"].get("Idempotency-Replayed") == "true"
    assert json.loads(replay_resp["body"]) == pledge_body

    # Same key with different payload returns 409 IDEMPOTENCY_KEY_MISMATCH
    mismatch_resp = donations_handler(
        _event(
            "POST /donations",
            sub="donor-1",
            email="donor1@example.org",
            groups=["Donor"],
            headers={"Idempotency-Key": "pledge-key-1"},
            body={
                "centre_id": centre_id,
                "item_type": "HEAVY_WOOL",
                "quantity": 99,
            },
        ),
        None,
    )
    assert mismatch_resp["statusCode"] == 409
    assert json.loads(mismatch_resp["body"])["error"] == "IDEMPOTENCY_KEY_MISMATCH"

    # 4. Donor lists own donations
    my_resp = donations_handler(
        _event("GET /donations/my", sub="donor-1", groups=["Donor"]), None
    )
    assert my_resp["statusCode"] == 200
    assert json.loads(my_resp["body"])["count"] == 1

    # 5. Assigned CentreManager lists centre donations & receives donation atomically
    centre_donations_resp = donations_handler(
        _event(
            "GET /centres/{id}/donations",
            sub="mgr-1",
            groups=["CentreManager"],
            path_params={"id": centre_id},
            query_params={"status": "PLEDGED"},
        ),
        None,
    )
    assert centre_donations_resp["statusCode"] == 200
    assert json.loads(centre_donations_resp["body"])["count"] == 1

    receive_event = _event(
        "POST /donations/{id}/receive",
        sub="mgr-1",
        groups=["CentreManager"],
        path_params={"id": donation_id},
        headers={"Idempotency-Key": "receive-key-1"},
        body={"notes": "Counted and stacked"},
    )
    receive_resp = donations_handler(receive_event, None)
    assert receive_resp["statusCode"] == 200
    assert json.loads(receive_resp["body"])["donation"]["status"] == "RECEIVED"

    # Identical retry of receive does NOT double-increment inventory
    receive_replay = donations_handler(receive_event, None)
    assert receive_replay["statusCode"] == 200
    assert receive_replay["headers"].get("Idempotency-Replayed") == "true"

    centre_after = json.loads(
        donations_handler(
            _event("GET /centres/{id}", path_params={"id": centre_id}), None
        )["body"]
    )
    inv_by_type = {r["item_type"]: r for r in centre_after["inventory"]}
    assert inv_by_type["HEAVY_WOOL"]["available_qty"] == 25
    assert inv_by_type["HEAVY_WOOL"]["total_received_qty"] == 25
    assert inv_by_type["QUILT"]["available_qty"] == 0
    assert inv_by_type["QUILT"]["total_received_qty"] == 0

    # Trying to cancel an already RECEIVED donation returns 409
    cancel_after_receive = donations_handler(
        _event(
            "POST /donations/{id}/cancel",
            sub="donor-1",
            groups=["Donor"],
            path_params={"id": donation_id},
            headers={"Idempotency-Key": "cancel-after-receive"},
        ),
        None,
    )
    assert cancel_after_receive["statusCode"] == 409

    # Verify AuditEvents has CENTRE_CREATED, CENTRE_UPDATED, DONATION_PLEDGED, DONATION_RECEIVED
    audit_table = boto3.resource("dynamodb", region_name="ap-southeast-2").Table(
        "blanket-run-dev-AuditEvents"
    )
    centre_events = audit_table.query(
        KeyConditionExpression=boto3.dynamodb.conditions.Key("entity_key").eq(
            f"CENTRE#{centre_id}"
        )
    )["Items"]
    assert [e["event_type"] for e in centre_events] == [
        "CENTRE_CREATED",
        "CENTRE_UPDATED",
    ]
    donation_events = audit_table.query(
        KeyConditionExpression=boto3.dynamodb.conditions.Key("entity_key").eq(
            f"DONATION#{donation_id}"
        )
    )["Items"]
    assert [e["event_type"] for e in donation_events] == [
        "DONATION_PLEDGED",
        "DONATION_RECEIVED",
    ]


def test_idor_rbac_and_audit_forbidden_enforcement(ddb_env: Any) -> None:
    # Create centre assigned only to mgr-1
    centre_resp = donations_handler(
        _event(
            "POST /centres",
            sub="admin-1",
            groups=["Admin"],
            body={
                "centre_name": "North Hub",
                "zone": "NORTH",
                "address": "1 Civil Lines",
                "lat": 28.68,
                "lng": 77.22,
                "assigned_manager_ids": ["mgr-1"],
            },
        ),
        None,
    )
    centre_id = json.loads(centre_resp["body"])["centre"]["centre_id"]

    # Non-admin cannot create or update centre
    non_admin_create = donations_handler(
        _event(
            "POST /centres",
            sub="donor-1",
            groups=["Donor"],
            body={
                "centre_name": "Rogue Hub",
                "zone": "WEST",
                "address": "10 Road",
                "lat": 28.5,
                "lng": 77.1,
            },
        ),
        None,
    )
    assert non_admin_create["statusCode"] == 403

    # Donor-1 pledges a donation
    pledge_resp = donations_handler(
        _event(
            "POST /donations",
            sub="donor-1",
            groups=["Donor"],
            headers={"Idempotency-Key": "donor1-pledge"},
            body={"centre_id": centre_id, "item_type": "QUILT", "quantity": 10},
        ),
        None,
    )
    donation_id = json.loads(pledge_resp["body"])["donation"]["donation_id"]

    # Donor-2 cannot view or cancel Donor-1's donation (IDOR)
    assert (
        donations_handler(
            _event(
                "GET /donations/{id}",
                sub="donor-2",
                groups=["Donor"],
                path_params={"id": donation_id},
            ),
            None,
        )["statusCode"]
        == 403
    )
    assert (
        donations_handler(
            _event(
                "POST /donations/{id}/cancel",
                sub="donor-2",
                groups=["Donor"],
                path_params={"id": donation_id},
                headers={"Idempotency-Key": "donor2-cancel"},
            ),
            None,
        )["statusCode"]
        == 403
    )

    # Unassigned CentreManager mgr-2 cannot list, inspect, or receive centre-1 donations
    assert (
        donations_handler(
            _event(
                "GET /centres/{id}/donations",
                sub="mgr-2",
                groups=["CentreManager"],
                path_params={"id": centre_id},
            ),
            None,
        )["statusCode"]
        == 403
    )
    assert (
        donations_handler(
            _event(
                "POST /donations/{id}/receive",
                sub="mgr-2",
                groups=["CentreManager"],
                path_params={"id": donation_id},
                headers={"Idempotency-Key": "mgr2-receive"},
            ),
            None,
        )["statusCode"]
        == 403
    )

    # Access token (token_use="access") is rejected fail-closed with 401
    assert (
        donations_handler(
            _event(
                "GET /donations/my",
                sub="donor-1",
                groups=["Donor"],
                token_use="access",
            ),
            None,
        )["statusCode"]
        == 401
    )

    # Donor-1 CAN cancel their own PLEDGED donation
    cancel_ok = donations_handler(
        _event(
            "POST /donations/{id}/cancel",
            sub="donor-1",
            groups=["Donor"],
            path_params={"id": donation_id},
            headers={"Idempotency-Key": "donor1-cancel"},
            body={"reason": "Unable to drop off today"},
        ),
        None,
    )
    assert cancel_ok["statusCode"] == 200
    assert json.loads(cancel_ok["body"])["donation"]["status"] == "CANCELLED"

    # Verify AUTH_FORBIDDEN events were appended for denied actors
    audit_table = boto3.resource("dynamodb", region_name="ap-southeast-2").Table(
        "blanket-run-dev-AuditEvents"
    )
    donor2_auth_events = audit_table.query(
        KeyConditionExpression=boto3.dynamodb.conditions.Key("entity_key").eq(
            "AUTH#donor-2"
        )
    )["Items"]
    mgr2_auth_events = audit_table.query(
        KeyConditionExpression=boto3.dynamodb.conditions.Key("entity_key").eq(
            "AUTH#mgr-2"
        )
    )["Items"]
    assert len(donor2_auth_events) == 2
    assert all(e["event_type"] == "AUTH_FORBIDDEN" for e in donor2_auth_events)
    assert len(mgr2_auth_events) == 2
    assert all(e["event_type"] == "AUTH_FORBIDDEN" for e in mgr2_auth_events)


def test_cannot_pledge_to_inactive_centre(ddb_env: Any) -> None:
    centre_resp = donations_handler(
        _event(
            "POST /centres",
            sub="admin-1",
            groups=["Admin"],
            body={
                "centre_name": "Seasonal Hub",
                "zone": "EAST",
                "address": "99 Main St",
                "lat": 28.61,
                "lng": 77.29,
                "status": "INACTIVE",
            },
        ),
        None,
    )
    centre_id = json.loads(centre_resp["body"])["centre"]["centre_id"]

    # Inactive centre is hidden from public GET /centres but visible in GET /admin/centres
    assert json.loads(donations_handler(_event("GET /centres"), None)["body"])["count"] == 0
    assert (
        json.loads(
            donations_handler(
                _event("GET /admin/centres", sub="admin-1", groups=["Admin"]), None
            )["body"]
        )["count"]
        == 1
    )

    pledge_resp = donations_handler(
        _event(
            "POST /donations",
            sub="donor-1",
            groups=["Donor"],
            headers={"Idempotency-Key": "inactive-test"},
            body={"centre_id": centre_id, "item_type": "KIDS_BLANKET", "quantity": 5},
        ),
        None,
    )
    assert pledge_resp["statusCode"] == 409
    assert json.loads(pledge_resp["body"])["error"] == "CENTRE_INACTIVE"
