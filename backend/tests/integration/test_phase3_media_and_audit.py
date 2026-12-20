"""Integration tests for MediaFunction proof-url and Admin audit-events endpoints."""

from __future__ import annotations

import json
import os
from typing import Any

import boto3
import pytest
from moto import mock_aws

from allocations.handler import lambda_handler as allocations_handler
from donations.handler import lambda_handler as donations_handler
from media.handler import lambda_handler as media_handler
from shelters_matching.handler import lambda_handler as shelters_handler
from tests.integration.test_phase2_allocations_delivery import _create_tables, _event


@pytest.fixture
def aws_env(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setenv("AWS_DEFAULT_REGION", "ap-southeast-2")
    monkeypatch.setenv("AWS_REGION", "ap-southeast-2")
    monkeypatch.setenv("DONATIONS_TABLE", "blanket-run-dev-Donations")
    monkeypatch.setenv("CENTRE_INVENTORY_TABLE", "blanket-run-dev-CentreInventory")
    monkeypatch.setenv("SHELTER_REQUESTS_TABLE", "blanket-run-dev-ShelterRequests")
    monkeypatch.setenv("ALLOCATIONS_TABLE", "blanket-run-dev-Allocations")
    monkeypatch.setenv("IDEMPOTENCY_TABLE", "blanket-run-dev-IdempotencyKeys")
    monkeypatch.setenv("AUDIT_EVENTS_TABLE", "blanket-run-dev-AuditEvents")
    monkeypatch.setenv("PROOFS_BUCKET", "blanket-run-dev-proofs-test")
    monkeypatch.setenv(
        "ALERTS_TOPIC_ARN",
        "arn:aws:sns:ap-southeast-2:249647757270:blanket-run-dev-alerts",
    )
    with mock_aws():
        client = boto3.client("dynamodb", region_name="ap-southeast-2")
        _create_tables(client)
        s3 = boto3.client("s3", region_name="ap-southeast-2")
        s3.create_bucket(
            Bucket="blanket-run-dev-proofs-test",
            CreateBucketConfiguration={"LocationConstraint": "ap-southeast-2"},
        )
        yield client


def _seed_claimed_task(aws_env: Any) -> tuple[str, str]:
    c_resp = donations_handler(
        _event(
            "POST /centres",
            sub="admin-1",
            groups=["Admin"],
            headers={"Idempotency-Key": "p3-c1"},
            body={
                "centre_name": "Proof Hub",
                "zone": "CBD",
                "address": "1 Proof St",
                "lat": -33.86,
                "lng": 151.20,
                "assigned_manager_ids": ["mgr-1"],
            },
        ),
        None,
    )
    cid = json.loads(c_resp["body"])["centre"]["centre_id"]
    d_resp = donations_handler(
        _event(
            "POST /donations",
            sub="donor-1",
            groups=["Donor"],
            headers={"Idempotency-Key": "p3-d1"},
            body={"centre_id": cid, "item_type": "HEAVY_WOOL", "quantity": 10},
        ),
        None,
    )
    did = json.loads(d_resp["body"])["donation"]["donation_id"]
    donations_handler(
        _event(
            "POST /donations/{id}/receive",
            sub="mgr-1",
            groups=["CentreManager"],
            path_params={"id": did},
            headers={"Idempotency-Key": "p3-r1"},
        ),
        None,
    )
    sr_resp = shelters_handler(
        _event(
            "POST /shelters/requests",
            sub="mgr-1",
            groups=["CentreManager"],
            headers={"Idempotency-Key": "p3-sr1"},
            body={
                "shelter_name": "Proof Shelter",
                "zone": "CBD",
                "lat": -33.87,
                "lng": 151.21,
                "item_type": "HEAVY_WOOL",
                "requested_qty": 10,
                "urgency": "HIGH",
            },
        ),
        None,
    )
    req = json.loads(sr_resp["body"])["request"]
    run_resp = allocations_handler(
        _event(
            "POST /allocation-runs",
            sub="mgr-1",
            groups=["CentreManager"],
            headers={"Idempotency-Key": "p3-run1"},
            body={
                "steps": [
                    {
                        "centre_id": cid,
                        "shelter_id": req["shelter_id"],
                        "request_id": req["request_id"],
                        "item_type": "HEAVY_WOOL",
                        "quantity": 10,
                    }
                ]
            },
        ),
        None,
    )
    step = json.loads(run_resp["body"])["run"]["steps"][0]
    aid, tid = step["allocation_id"], step["task_id"]
    allocations_handler(
        _event(
            "POST /allocations/{aid}/tasks/{tid}/claim",
            sub="vol-1",
            groups=["Volunteer"],
            path_params={"aid": aid, "tid": tid},
            headers={"Idempotency-Key": "p3-claim1"},
        ),
        None,
    )
    return aid, tid


def test_proof_upload_url_auth_validation_and_deliver_integration(aws_env: Any) -> None:
    aid, tid = _seed_claimed_task(aws_env)

    # Unauthenticated fails closed
    no_auth = media_handler(
        {
            "routeKey": "POST /allocations/{aid}/tasks/{tid}/proof-url",
            "pathParameters": {"aid": aid, "tid": tid},
            "body": json.dumps({"content_type": "image/jpeg"}),
        },
        None,
    )
    assert no_auth["statusCode"] == 401

    # Donor / CentreManager forbidden
    donor_denied = media_handler(
        _event(
            "POST /allocations/{aid}/tasks/{tid}/proof-url",
            sub="donor-1",
            groups=["Donor"],
            path_params={"aid": aid, "tid": tid},
            body={"content_type": "image/jpeg"},
        ),
        None,
    )
    assert donor_denied["statusCode"] == 403

    # CLAIMED (not IN_TRANSIT) -> 409 INVALID_TASK_STATUS
    not_in_transit = media_handler(
        _event(
            "POST /allocations/{aid}/tasks/{tid}/proof-url",
            sub="vol-1",
            groups=["Volunteer"],
            path_params={"aid": aid, "tid": tid},
            body={"content_type": "image/jpeg"},
        ),
        None,
    )
    assert not_in_transit["statusCode"] == 409
    assert json.loads(not_in_transit["body"])["error"] == "INVALID_TASK_STATUS"

    # Pickup -> IN_TRANSIT
    allocations_handler(
        _event(
            "POST /allocations/{aid}/tasks/{tid}/pickup",
            sub="vol-1",
            groups=["Volunteer"],
            path_params={"aid": aid, "tid": tid},
            headers={"Idempotency-Key": "p3-pickup"},
        ),
        None,
    )

    # Other volunteer forbidden (ownership check)
    other_vol = media_handler(
        _event(
            "POST /allocations/{aid}/tasks/{tid}/proof-url",
            sub="vol-2",
            groups=["Volunteer"],
            path_params={"aid": aid, "tid": tid},
            body={"content_type": "image/jpeg"},
        ),
        None,
    )
    assert other_vol["statusCode"] == 403

    # Invalid content_type and oversized file rejected
    bad_mime = media_handler(
        _event(
            "POST /allocations/{aid}/tasks/{tid}/proof-url",
            sub="vol-1",
            groups=["Volunteer"],
            path_params={"aid": aid, "tid": tid},
            body={"content_type": "application/pdf"},
        ),
        None,
    )
    assert bad_mime["statusCode"] == 400

    too_big = media_handler(
        _event(
            "POST /allocations/{aid}/tasks/{tid}/proof-url",
            sub="vol-1",
            groups=["Volunteer"],
            path_params={"aid": aid, "tid": tid},
            body={"content_type": "image/png", "file_size_bytes": 10_000_000},
        ),
        None,
    )
    assert too_big["statusCode"] == 400

    # Valid presigned URL generation
    ok_resp = media_handler(
        _event(
            "POST /allocations/{aid}/tasks/{tid}/proof-url",
            sub="vol-1",
            groups=["Volunteer"],
            path_params={"aid": aid, "tid": tid},
            body={"content_type": "image/jpeg", "file_size_bytes": 123456},
        ),
        None,
    )
    assert ok_resp["statusCode"] == 200
    data = json.loads(ok_resp["body"])
    assert data["proof_s3_key"].startswith(f"proofs/{aid}/{tid}/")
    assert data["proof_s3_key"].endswith(".jpg")
    assert data["expires_in"] == 300
    assert data["content_type"] == "image/jpeg"
    assert "blanket-run-dev-proofs-test" in data["upload_url"]

    # Reject proof_s3_key belonging to another task, another allocation, or using traversal
    for idx, bad_key in enumerate(
        [
            f"proofs/{aid}/TASK-OTHER/file.jpg",
            f"proofs/ALLOC-OTHER/{tid}/file.jpg",
            f"proofs/{aid}/{tid}/../other.jpg",
            f"proofs/{aid}/{tid}/",
        ]
    ):
        bad_deliver = media_handler(
            _event(
                "POST /allocations/{aid}/tasks/{tid}/deliver",
                sub="vol-1",
                groups=["Volunteer"],
                path_params={"aid": aid, "tid": tid},
                headers={"Idempotency-Key": f"p3-bad-proof-{idx}"},
                body={"proof_s3_key": bad_key},
            ),
            None,
        )
        assert bad_deliver["statusCode"] == 400

    # Deliver with valid task-specific proof_s3_key
    deliver_resp = media_handler(
        _event(
            "POST /allocations/{aid}/tasks/{tid}/deliver",
            sub="vol-1",
            groups=["Volunteer"],
            path_params={"aid": aid, "tid": tid},
            headers={"Idempotency-Key": "p3-deliver"},
            body={"notes": "Left at reception", "proof_s3_key": data["proof_s3_key"]},
        ),
        None,
    )
    assert deliver_resp["statusCode"] == 200
    delivered_task = json.loads(deliver_resp["body"])["task"]
    assert delivered_task["task_status"] == "DELIVERED"
    assert delivered_task["proof_s3_key"] == data["proof_s3_key"]


def test_deliver_without_proof_succeeds(aws_env: Any) -> None:
    aid, tid = _seed_claimed_task(aws_env)
    allocations_handler(
        _event(
            "POST /allocations/{aid}/tasks/{tid}/pickup",
            sub="vol-1",
            groups=["Volunteer"],
            path_params={"aid": aid, "tid": tid},
            headers={"Idempotency-Key": "p3-no-proof-pickup"},
        ),
        None,
    )
    resp = media_handler(
        _event(
            "POST /allocations/{aid}/tasks/{tid}/deliver",
            sub="vol-1",
            groups=["Volunteer"],
            path_params={"aid": aid, "tid": tid},
            headers={"Idempotency-Key": "p3-no-proof-deliver"},
            body={"notes": "Handed over directly"},
        ),
        None,
    )
    assert resp["statusCode"] == 200
    task = json.loads(resp["body"])["task"]
    assert task["task_status"] == "DELIVERED"
    assert "proof_s3_key" not in task


def test_admin_audit_events_query_authorization_filters_and_pagination(aws_env: Any) -> None:
    aid, tid = _seed_claimed_task(aws_env)

    # Non-Admin denied (403)
    for role, sub in [("Volunteer", "vol-1"), ("CentreManager", "mgr-1"), ("Donor", "donor-1")]:
        denied = media_handler(
            {
                **_event("GET /audit-events", sub=sub, groups=[role]),
                "queryStringParameters": {"actor_id": "mgr-1"},
            },
            None,
        )
        assert denied["statusCode"] == 403

    # Missing filter / multiple filters / invalid cursor -> 400
    assert (
        media_handler(
            {**_event("GET /audit-events", sub="admin-1", groups=["Admin"]), "queryStringParameters": {}},
            None,
        )["statusCode"]
        == 400
    )
    assert (
        media_handler(
            {
                **_event("GET /audit-events", sub="admin-1", groups=["Admin"]),
                "queryStringParameters": {"actor_id": "mgr-1", "event_type": "TASK_CLAIMED"},
            },
            None,
        )["statusCode"]
        == 400
    )
    assert (
        media_handler(
            {
                **_event("GET /audit-events", sub="admin-1", groups=["Admin"]),
                "queryStringParameters": {"actor_id": "mgr-1", "cursor": "not-valid-b64!"},
            },
            None,
        )["statusCode"]
        == 400
    )

    # Paginated query by actor_id (ByActorTime GSI)
    page1_resp = media_handler(
        {
            **_event("GET /audit-events", sub="admin-1", groups=["Admin"]),
            "queryStringParameters": {"actor_id": "mgr-1", "limit": "2"},
        },
        None,
    )
    assert page1_resp["statusCode"] == 200
    page1 = json.loads(page1_resp["body"])
    assert len(page1["events"]) == 2
    assert page1["next_cursor"]

    page2_resp = media_handler(
        {
            **_event("GET /audit-events", sub="admin-1", groups=["Admin"]),
            "queryStringParameters": {
                "actor_id": "mgr-1",
                "limit": "2",
                "cursor": page1["next_cursor"],
            },
        },
        None,
    )
    assert page2_resp["statusCode"] == 200
    page2 = json.loads(page2_resp["body"])
    assert len(page2["events"]) >= 1
    assert {e["event_id"] for e in page1["events"]}.isdisjoint(
        {e["event_id"] for e in page2["events"]}
    )

    # Query by entity_key and by event_type (ByEventTypeTime GSI)
    assert any(
        e["event_type"] == "TASK_CLAIMED"
        for e in json.loads(
            media_handler(
                {
                    **_event("GET /audit-events", sub="admin-1", groups=["Admin"]),
                    "queryStringParameters": {"entity_key": f"ALLOC#{aid}"},
                },
                None,
            )["body"]
        )["events"]
    )

    by_type = media_handler(
        {
            **_event("GET /audit-events", sub="admin-1", groups=["Admin"]),
            "queryStringParameters": {"event_type": "AUTH_FORBIDDEN"},
        },
        None,
    )
    assert by_type["statusCode"] == 200
    assert len(json.loads(by_type["body"])["events"]) == 3
