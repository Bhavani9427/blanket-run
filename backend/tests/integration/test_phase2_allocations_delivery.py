"""Integration tests for Phase 2 Step 3: AllocationRuns, Splits, Claim, Pickup, Deliver."""

from __future__ import annotations

import json
from typing import Any

import boto3
import pytest
from moto import mock_aws

from allocations.handler import lambda_handler as allocations_handler
from donations.handler import lambda_handler as donations_handler
from media.handler import lambda_handler as media_handler
from shared import ddb
from shelters_matching.handler import lambda_handler as shelters_handler
from tests.integration.test_phase2_shelters_matching import _create_tables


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


def _assert_all_invariants(
    centre_id: str,
    item_type: str,
    shelter_id: str,
    request_id: str,
    allocation_id: str,
) -> None:
    res = boto3.resource("dynamodb", region_name="ap-southeast-2")
    inv = res.Table("blanket-run-dev-CentreInventory").get_item(
        Key={"centre_id": centre_id, "item_type": item_type}
    )["Item"]
    assert int(inv["total_received_qty"]) == (
        int(inv["available_qty"])
        + int(inv["reserved_qty"])
        + int(inv.get("in_transit_qty", 0))
        + int(inv.get("delivered_qty", 0))
    )

    req = res.Table("blanket-run-dev-ShelterRequests").get_item(
        Key={"shelter_id": shelter_id, "request_id": request_id}
    )["Item"]
    assert int(req["requested_qty"]) == (
        int(req["remaining_qty"])
        + int(req["allocated_qty"])
        + int(req["in_transit_qty"])
        + int(req["delivered_qty"])
    )

    alloc = res.Table("blanket-run-dev-Allocations").get_item(
        Key={"allocation_id": allocation_id, "record_sk": "ALLOC"}
    )["Item"]
    assert int(alloc["allocated_qty"]) == (
        int(alloc["open_task_qty"])
        + int(alloc["claimed_task_qty"])
        + int(alloc["in_transit_qty"])
        + int(alloc["delivered_qty"])
        + int(alloc["released_qty"])
        + int(alloc["cancelled_qty"])
    )


def test_full_allocation_split_claim_unclaim_pickup_and_deliver_lifecycle(ddb_env: Any) -> None:
    # Seed centre with 50 HEAVY_WOOL
    c_resp = donations_handler(
        _event(
            "POST /centres",
            sub="admin-1",
            groups=["Admin"],
            headers={"Idempotency-Key": "c1"},
            body={
                "centre_name": "Sydney Central Hub",
                "zone": "CBD",
                "address": "10 George St",
                "lat": -33.8688,
                "lng": 151.2093,
                "assigned_manager_ids": ["mgr-1"],
            },
        ),
        None,
    )
    centre_id = json.loads(c_resp["body"])["centre"]["centre_id"]
    d_resp = donations_handler(
        _event(
            "POST /donations",
            sub="donor-1",
            groups=["Donor"],
            headers={"Idempotency-Key": "d1"},
            body={"centre_id": centre_id, "item_type": "HEAVY_WOOL", "quantity": 50},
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
            headers={"Idempotency-Key": "r1"},
        ),
        None,
    )

    # Seed shelter request for 50 HEAVY_WOOL
    req_resp = shelters_handler(
        _event(
            "POST /shelters/requests",
            sub="mgr-1",
            groups=["CentreManager"],
            headers={"Idempotency-Key": "sr1"},
            body={
                "shelter_name": "Harbour Shelter",
                "zone": "CBD",
                "lat": -33.8700,
                "lng": 151.2100,
                "item_type": "HEAVY_WOOL",
                "requested_qty": 50,
                "urgency": "CRITICAL",
            },
        ),
        None,
    )
    req = json.loads(req_resp["body"])["request"]
    sid, rid = req["shelter_id"], req["request_id"]

    # Execute AllocationRun for all 50 blankets
    run_evt = _event(
        "POST /allocation-runs",
        sub="mgr-1",
        groups=["CentreManager"],
        headers={"Idempotency-Key": "run-1"},
        body={
            "steps": [
                {
                    "centre_id": centre_id,
                    "shelter_id": sid,
                    "request_id": rid,
                    "item_type": "HEAVY_WOOL",
                    "quantity": 50,
                }
            ]
        },
    )
    run_resp = allocations_handler(run_evt, None)
    assert run_resp["statusCode"] == 201
    run = json.loads(run_resp["body"])["run"]
    assert run["status"] == "COMPLETED"
    aid = run["steps"][0]["allocation_id"]
    root_tid = run["steps"][0]["task_id"]
    _assert_all_invariants(centre_id, "HEAVY_WOOL", sid, rid, aid)

    # Idempotent replay of AllocationRun
    run_replay = allocations_handler(run_evt, None)
    assert run_replay["statusCode"] == 201
    assert run_replay["headers"].get("Idempotency-Replayed") == "true"

    # Split 50 -> [20, 30]
    split_resp = allocations_handler(
        _event(
            "POST /allocations/{aid}/tasks/{tid}/split",
            sub="mgr-1",
            groups=["CentreManager"],
            path_params={"aid": aid, "tid": root_tid},
            headers={"Idempotency-Key": "split-1"},
            body={"quantities": [20, 30]},
        ),
        None,
    )
    assert split_resp["statusCode"] == 201
    split_body = json.loads(split_resp["body"])
    assert split_body["parent_task"]["task_status"] == "SPLIT"
    child1, child2 = split_body["children"]
    _assert_all_invariants(centre_id, "HEAVY_WOOL", sid, rid, aid)

    # Volunteer-1 claims child1 (20), unclaims, then re-claims
    claim1 = allocations_handler(
        _event(
            "POST /allocations/{aid}/tasks/{tid}/claim",
            sub="vol-1",
            groups=["Volunteer"],
            path_params={"aid": aid, "tid": child1["task_id"]},
            headers={"Idempotency-Key": "claim-1"},
        ),
        None,
    )
    assert claim1["statusCode"] == 200
    assert json.loads(claim1["body"])["task"]["task_status"] == "CLAIMED"
    _assert_all_invariants(centre_id, "HEAVY_WOOL", sid, rid, aid)

    unclaim1 = allocations_handler(
        _event(
            "POST /allocations/{aid}/tasks/{tid}/unclaim",
            sub="vol-1",
            groups=["Volunteer"],
            path_params={"aid": aid, "tid": child1["task_id"]},
            headers={"Idempotency-Key": "unclaim-1"},
        ),
        None,
    )
    assert unclaim1["statusCode"] == 200
    assert json.loads(unclaim1["body"])["task"]["task_status"] == "OPEN_FOR_CLAIM"
    _assert_all_invariants(centre_id, "HEAVY_WOOL", sid, rid, aid)

    allocations_handler(
        _event(
            "POST /allocations/{aid}/tasks/{tid}/claim",
            sub="vol-1",
            groups=["Volunteer"],
            path_params={"aid": aid, "tid": child1["task_id"]},
            headers={"Idempotency-Key": "claim-2"},
        ),
        None,
    )

    # Volunteer-2 cannot pickup Volunteer-1's task (IDOR -> 403)
    idor_pickup = allocations_handler(
        _event(
            "POST /allocations/{aid}/tasks/{tid}/pickup",
            sub="vol-2",
            groups=["Volunteer"],
            path_params={"aid": aid, "tid": child1["task_id"]},
            headers={"Idempotency-Key": "idor-p"},
        ),
        None,
    )
    assert idor_pickup["statusCode"] == 403

    # Volunteer-1 picks up child1 -> IN_TRANSIT
    pickup1 = allocations_handler(
        _event(
            "POST /allocations/{aid}/tasks/{tid}/pickup",
            sub="vol-1",
            groups=["Volunteer"],
            path_params={"aid": aid, "tid": child1["task_id"]},
            headers={"Idempotency-Key": "pickup-1"},
        ),
        None,
    )
    assert pickup1["statusCode"] == 200
    assert json.loads(pickup1["body"])["task"]["task_status"] == "IN_TRANSIT"
    _assert_all_invariants(centre_id, "HEAVY_WOOL", sid, rid, aid)

    # Cannot cancel IN_TRANSIT task
    bad_cancel = allocations_handler(
        _event(
            "POST /allocations/{aid}/tasks/{tid}/cancel",
            sub="admin-1",
            groups=["Admin"],
            path_params={"aid": aid, "tid": child1["task_id"]},
            headers={"Idempotency-Key": "bad-cancel"},
        ),
        None,
    )
    assert bad_cancel["statusCode"] == 409

    # Volunteer-1 delivers child1 via MediaFunction -> DELIVERED
    deliver_evt = _event(
        "POST /allocations/{aid}/tasks/{tid}/deliver",
        sub="vol-1",
        groups=["Volunteer"],
        path_params={"aid": aid, "tid": child1["task_id"]},
        headers={"Idempotency-Key": "deliver-1"},
        body={"notes": "Signed by shelter coordinator"},
    )
    deliver1 = media_handler(deliver_evt, None)
    assert deliver1["statusCode"] == 200
    assert json.loads(deliver1["body"])["task"]["task_status"] == "DELIVERED"
    _assert_all_invariants(centre_id, "HEAVY_WOOL", sid, rid, aid)

    # Idempotent replay of deliver
    deliver_replay = media_handler(deliver_evt, None)
    assert deliver_replay["statusCode"] == 200
    assert deliver_replay["headers"].get("Idempotency-Replayed") == "true"

    # CentreManager releases open child2 (30) back to available inventory
    rel2 = allocations_handler(
        _event(
            "POST /allocations/{aid}/tasks/{tid}/release",
            sub="mgr-1",
            groups=["CentreManager"],
            path_params={"aid": aid, "tid": child2["task_id"]},
            headers={"Idempotency-Key": "rel-2"},
            body={"reason": "Vehicle unavailable"},
        ),
        None,
    )
    assert rel2["statusCode"] == 200
    assert json.loads(rel2["body"])["task"]["task_status"] == "RELEASED"
    _assert_all_invariants(centre_id, "HEAVY_WOOL", sid, rid, aid)


def test_allocation_run_retry_distinguishes_permanent_vs_retryable(ddb_env: Any) -> None:
    c_resp = donations_handler(
        _event(
            "POST /centres",
            sub="admin-1",
            groups=["Admin"],
            headers={"Idempotency-Key": "c-ret"},
            body={
                "centre_name": "Retry Hub",
                "zone": "CBD",
                "address": "1 Road",
                "lat": -33.86,
                "lng": 151.20,
                "assigned_manager_ids": ["mgr-1"],
            },
        ),
        None,
    )
    centre_id = json.loads(c_resp["body"])["centre"]["centre_id"]
    req_resp = shelters_handler(
        _event(
            "POST /shelters/requests",
            sub="mgr-1",
            groups=["CentreManager"],
            headers={"Idempotency-Key": "sr-ret"},
            body={
                "shelter_name": "Retry Shelter",
                "zone": "CBD",
                "lat": -33.87,
                "lng": 151.21,
                "item_type": "QUILT",
                "requested_qty": 10,
                "urgency": "HIGH",
            },
        ),
        None,
    )
    req = json.loads(req_resp["body"])["request"]
    sid, rid = req["shelter_id"], req["request_id"]

    # Zero stock -> permanent business failure (retryable=False)
    run_resp = allocations_handler(
        _event(
            "POST /allocation-runs",
            sub="mgr-1",
            groups=["CentreManager"],
            headers={"Idempotency-Key": "run-perm"},
            body={
                "steps": [
                    {
                        "centre_id": centre_id,
                        "shelter_id": sid,
                        "request_id": rid,
                        "item_type": "QUILT",
                        "quantity": 10,
                    }
                ]
            },
        ),
        None,
    )
    run_body = json.loads(run_resp["body"])["run"]
    assert run_body["status"] == "FAILED"
    assert run_body["steps"][0]["error_code"] == "INSUFFICIENT_STOCK"
    assert run_body["steps"][0]["retryable"] is False

    # Retrying a run with only permanent failures -> 409 NO_RETRYABLE_STEPS
    retry_perm = allocations_handler(
        _event(
            "POST /allocation-runs/{run_id}/retry",
            sub="mgr-1",
            groups=["CentreManager"],
            path_params={"run_id": run_body["run_id"]},
            headers={"Idempotency-Key": "retry-perm"},
        ),
        None,
    )
    assert retry_perm["statusCode"] == 409
    assert json.loads(retry_perm["body"])["error"] == "NO_RETRYABLE_STEPS"


def test_allocation_run_get_and_retry_centre_scope_authorization(ddb_env: Any) -> None:
    # Seed Centre-1 (assigned only to mgr-1) with 20 QUILT and a shelter request
    c_resp = donations_handler(
        _event(
            "POST /centres",
            sub="admin-1",
            groups=["Admin"],
            headers={"Idempotency-Key": "c-scope"},
            body={
                "centre_name": "Scoped Hub",
                "zone": "CBD",
                "address": "1 Scope St",
                "lat": -33.86,
                "lng": 151.20,
                "assigned_manager_ids": ["mgr-1"],
            },
        ),
        None,
    )
    centre_id = json.loads(c_resp["body"])["centre"]["centre_id"]
    d_resp = donations_handler(
        _event(
            "POST /donations",
            sub="donor-1",
            groups=["Donor"],
            headers={"Idempotency-Key": "d-scope"},
            body={"centre_id": centre_id, "item_type": "QUILT", "quantity": 20},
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
            headers={"Idempotency-Key": "r-scope"},
        ),
        None,
    )

    req_resp = shelters_handler(
        _event(
            "POST /shelters/requests",
            sub="mgr-1",
            groups=["CentreManager"],
            headers={"Idempotency-Key": "sr-scope"},
            body={
                "shelter_name": "Scope Shelter",
                "zone": "CBD",
                "lat": -33.87,
                "lng": 151.21,
                "item_type": "QUILT",
                "requested_qty": 20,
                "urgency": "HIGH",
            },
        ),
        None,
    )
    req = json.loads(req_resp["body"])["request"]
    sid, rid = req["shelter_id"], req["request_id"]

    # Seed a PARTIAL/FAILED run with a retryable step on centre_id
    run_id = "RUN-SCOPE-TEST"
    boto3.resource("dynamodb", region_name="ap-southeast-2").Table(
        "blanket-run-dev-Allocations"
    ).put_item(
        Item={
            "allocation_id": f"RUN#{run_id}",
            "record_sk": "META",
            "run_id": run_id,
            "status": "FAILED",
            "steps": [
                {
                    "centre_id": centre_id,
                    "shelter_id": sid,
                    "request_id": rid,
                    "item_type": "QUILT",
                    "quantity": 10,
                    "status": "FAILED",
                    "error_code": "TRANSIENT_TX_CONFLICT",
                    "retryable": True,
                }
            ],
            "created_by": "mgr-1",
            "created_at": "2026-12-18T10:00:00Z",
            "updated_at": "2026-12-18T10:00:00Z",
        }
    )

    # 1. Assigned CentreManager (mgr-1) can GET the run
    ok_get = allocations_handler(
        _event(
            "GET /allocation-runs/{run_id}",
            sub="mgr-1",
            groups=["CentreManager"],
            path_params={"run_id": run_id},
        ),
        None,
    )
    assert ok_get["statusCode"] == 200

    # 2. Unassigned CentreManager (mgr-2) cannot GET another centre's run (403)
    denied_get = allocations_handler(
        _event(
            "GET /allocation-runs/{run_id}",
            sub="mgr-2",
            groups=["CentreManager"],
            path_params={"run_id": run_id},
        ),
        None,
    )
    assert denied_get["statusCode"] == 403

    # 3. Unassigned CentreManager (mgr-2) cannot RETRY another centre's run (403)
    denied_retry = allocations_handler(
        _event(
            "POST /allocation-runs/{run_id}/retry",
            sub="mgr-2",
            groups=["CentreManager"],
            path_params={"run_id": run_id},
            headers={"Idempotency-Key": "mgr2-retry-denied"},
        ),
        None,
    )
    assert denied_retry["statusCode"] == 403

    # 4. Admin can GET and RETRY runs across any centre (200)
    admin_get = allocations_handler(
        _event(
            "GET /allocation-runs/{run_id}",
            sub="admin-1",
            groups=["Admin"],
            path_params={"run_id": run_id},
        ),
        None,
    )
    assert admin_get["statusCode"] == 200

    admin_retry = allocations_handler(
        _event(
            "POST /allocation-runs/{run_id}/retry",
            sub="admin-1",
            groups=["Admin"],
            path_params={"run_id": run_id},
            headers={"Idempotency-Key": "admin-retry-ok"},
        ),
        None,
    )
    assert admin_retry["statusCode"] == 200
    assert json.loads(admin_retry["body"])["run"]["status"] == "COMPLETED"

    # Verify AUTH_FORBIDDEN events recorded for mgr-2
    audit_events = boto3.resource("dynamodb", region_name="ap-southeast-2").Table(
        "blanket-run-dev-AuditEvents"
    ).query(
        KeyConditionExpression=boto3.dynamodb.conditions.Key("entity_key").eq(
            "AUTH#mgr-2"
        )
    )["Items"]
    assert len(audit_events) == 2
    assert all(e["event_type"] == "AUTH_FORBIDDEN" for e in audit_events)


def test_allocation_run_timeout_crash_recovery_resumes_only_uncommitted_steps(
    ddb_env: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Simulate a mid-run Lambda timeout after step 0 commits:
    - RUN#<run_id> and IN_PROGRESS idempotency record are already persisted.
    - Same Idempotency-Key concurrent/re-sent while IN_PROGRESS returns 409 IDEMPOTENCY_IN_PROGRESS;
      different payload with same key returns 409 IDEMPOTENCY_KEY_MISMATCH.
    - POST /allocation-runs/{run_id}/retry resumes ONLY step 1 (PENDING), never re-executing step 0.
    - Repeated retry returns 409 NO_RETRYABLE_STEPS and preserves inventory conservation.
    """
    from allocations import runs as runs_mod

    c_resp = donations_handler(
        _event(
            "POST /centres",
            sub="admin-1",
            groups=["Admin"],
            headers={"Idempotency-Key": "c-crash"},
            body={
                "centre_name": "Crash Recovery Centre",
                "zone": "CBD",
                "address": "1 Crash Recovery St",
                "lat": -33.86,
                "lng": 151.20,
                "assigned_manager_ids": ["mgr-1"],
            },
        ),
        None,
    )
    centre_id = json.loads(c_resp["body"])["centre"]["centre_id"]
    d_resp = donations_handler(
        _event(
            "POST /donations",
            sub="donor-1",
            groups=["Donor"],
            headers={"Idempotency-Key": "d-crash"},
            body={"centre_id": centre_id, "item_type": "QUILT", "quantity": 50},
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
            headers={"Idempotency-Key": "r-crash"},
        ),
        None,
    )
    r1_resp = shelters_handler(
        _event(
            "POST /shelters/requests",
            sub="mgr-1",
            groups=["CentreManager"],
            headers={"Idempotency-Key": "sr-crash-1"},
            body={
                "shelter_name": "Shelter One",
                "zone": "CBD",
                "lat": -33.87,
                "lng": 151.21,
                "item_type": "QUILT",
                "requested_qty": 15,
                "urgency": "HIGH",
            },
        ),
        None,
    )
    req1 = json.loads(r1_resp["body"])["request"]
    sid1, rid1 = req1["shelter_id"], req1["request_id"]
    r2_resp = shelters_handler(
        _event(
            "POST /shelters/requests",
            sub="mgr-1",
            groups=["CentreManager"],
            headers={"Idempotency-Key": "sr-crash-2"},
            body={
                "shelter_name": "Shelter Two",
                "zone": "CBD",
                "lat": -33.88,
                "lng": 151.22,
                "item_type": "QUILT",
                "requested_qty": 20,
                "urgency": "MEDIUM",
            },
        ),
        None,
    )
    req2 = json.loads(r2_resp["body"])["request"]
    sid2, rid2 = req2["shelter_id"], req2["request_id"]

    original_exec = runs_mod._execute_single_allocation_step
    call_count = {"n": 0}

    def _crash_on_second_step(**kwargs: Any) -> dict[str, Any]:
        call_count["n"] += 1
        if call_count["n"] == 2:
            raise TimeoutError("Simulated Lambda timeout before step 1")
        return original_exec(**kwargs)

    monkeypatch.setattr(runs_mod, "_execute_single_allocation_step", _crash_on_second_step)

    steps_payload = [
        {
            "centre_id": centre_id,
            "shelter_id": sid1,
            "request_id": rid1,
            "item_type": "QUILT",
            "quantity": 15,
        },
        {
            "centre_id": centre_id,
            "shelter_id": sid2,
            "request_id": rid2,
            "item_type": "QUILT",
            "quantity": 20,
        },
    ]

    crash_resp = allocations_handler(
        _event(
            "POST /allocation-runs",
            sub="mgr-1",
            groups=["CentreManager"],
            headers={"Idempotency-Key": "run-crash-key"},
            body={"steps": steps_payload},
        ),
        None,
    )
    assert crash_resp["statusCode"] == 500

    # Restore normal execution
    monkeypatch.setattr(runs_mod, "_execute_single_allocation_step", original_exec)

    # Same Idempotency-Key while IN_PROGRESS -> 409 IDEMPOTENCY_IN_PROGRESS with run_id
    dup_resp = allocations_handler(
        _event(
            "POST /allocation-runs",
            sub="mgr-1",
            groups=["CentreManager"],
            headers={"Idempotency-Key": "run-crash-key"},
            body={"steps": steps_payload},
        ),
        None,
    )
    assert dup_resp["statusCode"] == 409
    dup_body = json.loads(dup_resp["body"])
    assert dup_body["error"] == "IDEMPOTENCY_IN_PROGRESS"
    run_id = dup_body["details"]["run_id"]

    # Same Idempotency-Key with DIFFERENT payload -> 409 IDEMPOTENCY_KEY_MISMATCH
    mismatch_resp = allocations_handler(
        _event(
            "POST /allocation-runs",
            sub="mgr-1",
            groups=["CentreManager"],
            headers={"Idempotency-Key": "run-crash-key"},
            body={
                "steps": [
                    {
                        "centre_id": centre_id,
                        "shelter_id": sid1,
                        "request_id": rid1,
                        "item_type": "QUILT",
                        "quantity": 10,
                    }
                ]
            },
        ),
        None,
    )
    assert mismatch_resp["statusCode"] == 409
    assert json.loads(mismatch_resp["body"])["error"] == "IDEMPOTENCY_KEY_MISMATCH"

    # Discoverable via GET /allocation-runs/{run_id}
    get_resp = allocations_handler(
        _event(
            "GET /allocation-runs/{run_id}",
            sub="mgr-1",
            groups=["CentreManager"],
            path_params={"run_id": run_id},
        ),
        None,
    )
    assert get_resp["statusCode"] == 200
    in_progress_run = json.loads(get_resp["body"])["run"]
    assert in_progress_run["status"] == "IN_PROGRESS"
    assert in_progress_run["committed_steps"] == 1
    assert in_progress_run["pending_steps"] == 1
    step0_alloc_id = in_progress_run["steps"][0]["allocation_id"]
    step0_task_id = in_progress_run["steps"][0]["task_id"]
    assert in_progress_run["steps"][1]["status"] == "PENDING"

    # Resume via POST /allocation-runs/{run_id}/retry
    retry_resp = allocations_handler(
        _event(
            "POST /allocation-runs/{run_id}/retry",
            sub="mgr-1",
            groups=["CentreManager"],
            path_params={"run_id": run_id},
            headers={"Idempotency-Key": "retry-after-crash-1"},
        ),
        None,
    )
    assert retry_resp["statusCode"] == 200
    resumed_run = json.loads(retry_resp["body"])["run"]
    assert resumed_run["status"] == "COMPLETED"
    assert resumed_run["committed_steps"] == 2
    assert resumed_run["pending_steps"] == 0
    # Step 0 was NOT re-executed
    assert resumed_run["steps"][0]["allocation_id"] == step0_alloc_id
    assert resumed_run["steps"][0]["task_id"] == step0_task_id
    # Step 1 committed cleanly
    assert resumed_run["steps"][1]["status"] == "COMMITTED"
    step1_alloc_id = resumed_run["steps"][1]["allocation_id"]
    assert step1_alloc_id != step0_alloc_id

    # Repeated retry must fail with 409 NO_RETRYABLE_STEPS and not duplicate allocations
    second_retry = allocations_handler(
        _event(
            "POST /allocation-runs/{run_id}/retry",
            sub="mgr-1",
            groups=["CentreManager"],
            path_params={"run_id": run_id},
            headers={"Idempotency-Key": "retry-after-crash-2"},
        ),
        None,
    )
    assert second_retry["statusCode"] == 409
    assert json.loads(second_retry["body"])["error"] == "NO_RETRYABLE_STEPS"

    # Verify inventory conservation across centre, shelters, and allocations
    _assert_all_invariants(centre_id, "QUILT", sid1, rid1, step0_alloc_id)
    _assert_all_invariants(centre_id, "QUILT", sid2, rid2, step1_alloc_id)

    inv = boto3.resource("dynamodb", region_name="ap-southeast-2").Table(
        "blanket-run-dev-CentreInventory"
    ).get_item(Key={"centre_id": centre_id, "item_type": "QUILT"})["Item"]
    assert int(inv["total_received_qty"]) == 50
    assert int(inv["available_qty"]) == 15
    assert int(inv["reserved_qty"]) == 35


def test_crash_after_step_commit_before_persist_progress_never_duplicates(
    ddb_env: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Critical crash window:
    1. _execute_single_allocation_step commits TransactWriteItems (available_qty -> 0).
    2. Lambda crashes BEFORE _persist_run_progress updates RUN#<run_id>.
    3. RUN#<run_id> still marks step 0 as PENDING.
    4. Retry detects deterministic ALLOC-{run_id}-S00 already exists, marks COMMITTED
       without creating duplicate ALLOC/TASK records or double-reserving inventory,
       and unblocks the original Idempotency-Key replay.
    """
    from allocations import runs as runs_mod

    c_resp = donations_handler(
        _event(
            "POST /centres",
            sub="admin-1",
            groups=["Admin"],
            headers={"Idempotency-Key": "c-win1"},
            body={
                "centre_name": "Crash Window Hub",
                "zone": "CBD",
                "address": "1 Window St",
                "lat": -33.86,
                "lng": 151.20,
                "assigned_manager_ids": ["mgr-1"],
            },
        ),
        None,
    )
    centre_id = json.loads(c_resp["body"])["centre"]["centre_id"]
    d_resp = donations_handler(
        _event(
            "POST /donations",
            sub="donor-1",
            groups=["Donor"],
            headers={"Idempotency-Key": "d-win1"},
            body={"centre_id": centre_id, "item_type": "QUILT", "quantity": 25},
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
            headers={"Idempotency-Key": "r-win1"},
        ),
        None,
    )
    req_resp = shelters_handler(
        _event(
            "POST /shelters/requests",
            sub="mgr-1",
            groups=["CentreManager"],
            headers={"Idempotency-Key": "sr-win1"},
            body={
                "shelter_name": "Window Shelter",
                "zone": "CBD",
                "lat": -33.87,
                "lng": 151.21,
                "item_type": "QUILT",
                "requested_qty": 25,
                "urgency": "HIGH",
            },
        ),
        None,
    )
    req = json.loads(req_resp["body"])["request"]
    sid, rid = req["shelter_id"], req["request_id"]

    original_persist = runs_mod._persist_run_progress

    def _crash_on_persist(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("Simulated crash before _persist_run_progress")

    monkeypatch.setattr(runs_mod, "_persist_run_progress", _crash_on_persist)

    steps_payload = [
        {
            "centre_id": centre_id,
            "shelter_id": sid,
            "request_id": rid,
            "item_type": "QUILT",
            "quantity": 25,
        }
    ]
    crash_resp = allocations_handler(
        _event(
            "POST /allocation-runs",
            sub="mgr-1",
            groups=["CentreManager"],
            headers={"Idempotency-Key": "k-persist-crash"},
            body={"steps": steps_payload},
        ),
        None,
    )
    assert crash_resp["statusCode"] == 500
    monkeypatch.setattr(runs_mod, "_persist_run_progress", original_persist)

    # Discover run_id via idempotency IN_PROGRESS response
    in_prog = allocations_handler(
        _event(
            "POST /allocation-runs",
            sub="mgr-1",
            groups=["CentreManager"],
            headers={"Idempotency-Key": "k-persist-crash"},
            body={"steps": steps_payload},
        ),
        None,
    )
    assert in_prog["statusCode"] == 409
    run_id = json.loads(in_prog["body"])["details"]["run_id"]

    # Confirm RUN#<run_id> still has step 0 PENDING even though inventory is already reserved
    pre_retry_get = json.loads(
        allocations_handler(
            _event(
                "GET /allocation-runs/{run_id}",
                sub="mgr-1",
                groups=["CentreManager"],
                path_params={"run_id": run_id},
            ),
            None,
        )["body"]
    )["run"]
    assert pre_retry_get["status"] == "IN_PROGRESS"
    assert pre_retry_get["steps"][0]["status"] == "PENDING"

    # Retry must detect deterministic ALLOC-{run_id}-S00 already committed and finalize cleanly
    retry_resp = allocations_handler(
        _event(
            "POST /allocation-runs/{run_id}/retry",
            sub="mgr-1",
            groups=["CentreManager"],
            path_params={"run_id": run_id},
            headers={"Idempotency-Key": "retry-persist-crash"},
        ),
        None,
    )
    assert retry_resp["statusCode"] == 200
    resumed_run = json.loads(retry_resp["body"])["run"]
    assert resumed_run["status"] == "COMPLETED"
    assert resumed_run["committed_steps"] == 1
    alloc_id = resumed_run["steps"][0]["allocation_id"]
    assert alloc_id == f"ALLOC-{run_id}-S00"

    # Verify conservation & no duplicate ALLOC/TASK records
    _assert_all_invariants(centre_id, "QUILT", sid, rid, alloc_id)
    alloc_table = boto3.resource("dynamodb", region_name="ap-southeast-2").Table(
        "blanket-run-dev-Allocations"
    )
    all_items = alloc_table.scan()["Items"]
    alloc_headers = [i for i in all_items if i.get("record_sk") == "ALLOC"]
    tasks = [i for i in all_items if str(i.get("record_sk", "")).startswith("TASK#")]
    assert len(alloc_headers) == 1
    assert len(tasks) == 1

    # Original POST Idempotency-Key is NOT stuck IN_PROGRESS once run is finalized
    replay_orig = allocations_handler(
        _event(
            "POST /allocation-runs",
            sub="mgr-1",
            groups=["CentreManager"],
            headers={"Idempotency-Key": "k-persist-crash"},
            body={"steps": steps_payload},
        ),
        None,
    )
    assert replay_orig["statusCode"] == 200
    assert replay_orig["headers"].get("Idempotency-Replayed") == "true"
    assert json.loads(replay_orig["body"])["run"]["status"] == "COMPLETED"


def test_crash_during_final_commit_recovered_by_retry(
    ddb_env: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """If finalization fails after all steps commit, retry finalizes the IN_PROGRESS run."""
    from allocations import runs as runs_mod

    c_resp = donations_handler(
        _event(
            "POST /centres",
            sub="admin-1",
            groups=["Admin"],
            headers={"Idempotency-Key": "c-fin"},
            body={
                "centre_name": "Final Commit Hub",
                "zone": "CBD",
                "address": "2 Window St",
                "lat": -33.86,
                "lng": 151.20,
                "assigned_manager_ids": ["mgr-1"],
            },
        ),
        None,
    )
    centre_id = json.loads(c_resp["body"])["centre"]["centre_id"]
    d_resp = donations_handler(
        _event(
            "POST /donations",
            sub="donor-1",
            groups=["Donor"],
            headers={"Idempotency-Key": "d-fin"},
            body={"centre_id": centre_id, "item_type": "QUILT", "quantity": 10},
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
            headers={"Idempotency-Key": "r-fin"},
        ),
        None,
    )
    req_resp = shelters_handler(
        _event(
            "POST /shelters/requests",
            sub="mgr-1",
            groups=["CentreManager"],
            headers={"Idempotency-Key": "sr-fin"},
            body={
                "shelter_name": "Final Shelter",
                "zone": "CBD",
                "lat": -33.87,
                "lng": 151.21,
                "item_type": "QUILT",
                "requested_qty": 10,
                "urgency": "HIGH",
            },
        ),
        None,
    )
    req = json.loads(req_resp["body"])["request"]
    sid, rid = req["shelter_id"], req["request_id"]

    original_tx = runs_mod.execute_transaction
    tx_calls = {"n": 0}

    def _fail_final_tx(*args: Any, **kwargs: Any) -> None:
        tx_calls["n"] += 1
        # 1: pre-loop IN_PROGRESS, 2: step 0 tx, 3: final commit tx
        if tx_calls["n"] == 3:
            raise RuntimeError("Simulated crash on final commit")
        return original_tx(*args, **kwargs)

    monkeypatch.setattr(runs_mod, "execute_transaction", _fail_final_tx)

    steps_payload = [
        {
            "centre_id": centre_id,
            "shelter_id": sid,
            "request_id": rid,
            "item_type": "QUILT",
            "quantity": 10,
        }
    ]
    crash_resp = allocations_handler(
        _event(
            "POST /allocation-runs",
            sub="mgr-1",
            groups=["CentreManager"],
            headers={"Idempotency-Key": "k-final-crash"},
            body={"steps": steps_payload},
        ),
        None,
    )
    assert crash_resp["statusCode"] == 500
    monkeypatch.setattr(runs_mod, "execute_transaction", original_tx)

    in_prog = allocations_handler(
        _event(
            "POST /allocation-runs",
            sub="mgr-1",
            groups=["CentreManager"],
            headers={"Idempotency-Key": "k-final-crash"},
            body={"steps": steps_payload},
        ),
        None,
    )
    run_id = json.loads(in_prog["body"])["details"]["run_id"]

    retry_resp = allocations_handler(
        _event(
            "POST /allocation-runs/{run_id}/retry",
            sub="mgr-1",
            groups=["CentreManager"],
            path_params={"run_id": run_id},
            headers={"Idempotency-Key": "retry-final-crash"},
        ),
        None,
    )
    assert retry_resp["statusCode"] == 200
    final_run = json.loads(retry_resp["body"])["run"]
    assert final_run["status"] == "COMPLETED"
    assert final_run["committed_steps"] == 1
    _assert_all_invariants(centre_id, "QUILT", sid, rid, final_run["steps"][0]["allocation_id"])
