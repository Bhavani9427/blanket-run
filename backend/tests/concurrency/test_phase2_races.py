"""Concurrency race tests for Phase 2 Step 3 using ThreadPoolExecutor + moto."""

from __future__ import annotations

import json
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import boto3
import pytest
from moto import mock_aws

from allocations.handler import lambda_handler as allocations_handler
from donations.handler import lambda_handler as donations_handler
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
    headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    evt: dict[str, Any] = {
        "routeKey": route_key,
        "requestContext": {
            "requestId": f"req-{sub}-{route_key}",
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
    return evt


@pytest.fixture
def ddb_env():
    with mock_aws():
        ddb.get_dynamodb_client.cache_clear()
        ddb.get_dynamodb_resource.cache_clear()
        client = boto3.client("dynamodb", region_name="ap-southeast-2")
        _create_tables(client)

        # Emulate real DynamoDB ACID serialization for moto's in-memory transact_write_items
        shared_client = ddb.get_dynamodb_client()
        tx_lock = threading.Lock()
        orig_transact = shared_client.transact_write_items

        def _serialized_transact(**kwargs: Any) -> Any:
            with tx_lock:
                return orig_transact(**kwargs)

        shared_client.transact_write_items = _serialized_transact  # type: ignore[method-assign]
        yield client
        ddb.get_dynamodb_client.cache_clear()
        ddb.get_dynamodb_resource.cache_clear()


def _seed_stock_and_request(qty: int = 50, req_qty: int = 50) -> tuple[str, str, str]:
    c_resp = donations_handler(
        _event(
            "POST /centres",
            sub="admin-1",
            groups=["Admin"],
            headers={"Idempotency-Key": f"c-{qty}-{req_qty}"},
            body={
                "centre_name": "Race Hub",
                "zone": "CBD",
                "address": "1 Race St",
                "lat": -33.8688,
                "lng": 151.2093,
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
            headers={"Idempotency-Key": f"d-{qty}-{req_qty}"},
            body={"centre_id": cid, "item_type": "HEAVY_WOOL", "quantity": qty},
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
            headers={"Idempotency-Key": f"r-{qty}-{req_qty}"},
        ),
        None,
    )
    s_resp = shelters_handler(
        _event(
            "POST /shelters/requests",
            sub="mgr-1",
            groups=["CentreManager"],
            headers={"Idempotency-Key": f"sr-{qty}-{req_qty}"},
            body={
                "shelter_name": "Race Shelter",
                "zone": "CBD",
                "lat": -33.87,
                "lng": 151.21,
                "item_type": "HEAVY_WOOL",
                "requested_qty": req_qty,
                "urgency": "CRITICAL",
            },
        ),
        None,
    )
    req = json.loads(s_resp["body"])["request"]
    return cid, req["shelter_id"], req["request_id"]


def test_concurrent_double_claim_allows_only_one_volunteer(ddb_env: Any) -> None:
    cid, sid, rid = _seed_stock_and_request(qty=30, req_qty=30)
    run_resp = allocations_handler(
        _event(
            "POST /allocation-runs",
            sub="mgr-1",
            groups=["CentreManager"],
            headers={"Idempotency-Key": "run-claim-race"},
            body={
                "steps": [
                    {
                        "centre_id": cid,
                        "shelter_id": sid,
                        "request_id": rid,
                        "item_type": "HEAVY_WOOL",
                        "quantity": 30,
                    }
                ]
            },
        ),
        None,
    )
    step = json.loads(run_resp["body"])["run"]["steps"][0]
    aid, tid = step["allocation_id"], step["task_id"]

    def _claim(vol: str) -> int:
        resp = allocations_handler(
            _event(
                "POST /allocations/{aid}/tasks/{tid}/claim",
                sub=vol,
                groups=["Volunteer"],
                path_params={"aid": aid, "tid": tid},
                headers={"Idempotency-Key": f"claim-{vol}"},
            ),
            None,
        )
        return int(resp["statusCode"])

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_claim, "vol-1")
        f2 = pool.submit(_claim, "vol-2")
        codes = sorted([f1.result(), f2.result()])

    assert codes == [200, 409]
    alloc = boto3.resource("dynamodb", region_name="ap-southeast-2").Table(
        "blanket-run-dev-Allocations"
    ).get_item(Key={"allocation_id": aid, "record_sk": "ALLOC"})["Item"]
    assert int(alloc["open_task_qty"]) == 0
    assert int(alloc["claimed_task_qty"]) == 30


def test_concurrent_allocations_against_same_inventory_prevent_negative_stock(ddb_env: Any) -> None:
    cid, sid, rid = _seed_stock_and_request(qty=50, req_qty=100)

    def _allocate(idx: int) -> str:
        resp = allocations_handler(
            _event(
                "POST /allocation-runs",
                sub="mgr-1",
                groups=["CentreManager"],
                headers={"Idempotency-Key": f"race-alloc-{idx}"},
                body={
                    "steps": [
                        {
                            "centre_id": cid,
                            "shelter_id": sid,
                            "request_id": rid,
                            "item_type": "HEAVY_WOOL",
                            "quantity": 40,
                        }
                    ]
                },
            ),
            None,
        )
        return json.loads(resp["body"])["run"]["status"]

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_allocate, 1)
        f2 = pool.submit(_allocate, 2)
        statuses = sorted([f1.result(), f2.result()])

    assert statuses == ["COMPLETED", "FAILED"]
    inv = boto3.resource("dynamodb", region_name="ap-southeast-2").Table(
        "blanket-run-dev-CentreInventory"
    ).get_item(Key={"centre_id": cid, "item_type": "HEAVY_WOOL"})["Item"]
    assert int(inv["available_qty"]) == 10
    assert int(inv["reserved_qty"]) == 40
    assert int(inv["total_received_qty"]) == 50


def test_requirement_reduction_racing_with_volunteer_claim(ddb_env: Any) -> None:
    cid, sid, rid = _seed_stock_and_request(qty=25, req_qty=25)
    run_resp = allocations_handler(
        _event(
            "POST /allocation-runs",
            sub="mgr-1",
            groups=["CentreManager"],
            headers={"Idempotency-Key": "run-red-race"},
            body={
                "steps": [
                    {
                        "centre_id": cid,
                        "shelter_id": sid,
                        "request_id": rid,
                        "item_type": "HEAVY_WOOL",
                        "quantity": 25,
                    }
                ]
            },
        ),
        None,
    )
    step = json.loads(run_resp["body"])["run"]["steps"][0]
    aid, tid = step["allocation_id"], step["task_id"]

    def _claim() -> int:
        return int(
            allocations_handler(
                _event(
                    "POST /allocations/{aid}/tasks/{tid}/claim",
                    sub="vol-1",
                    groups=["Volunteer"],
                    path_params={"aid": aid, "tid": tid},
                    headers={"Idempotency-Key": "claim-race"},
                ),
                None,
            )["statusCode"]
        )

    def _reduce() -> int:
        return int(
            shelters_handler(
                _event(
                    "POST /shelters/{sid}/requests/{rid}/reduce",
                    sub="mgr-1",
                    groups=["CentreManager"],
                    path_params={"sid": sid, "rid": rid},
                    headers={"Idempotency-Key": "reduce-race"},
                    body={"new_requested_qty": 0},
                ),
                None,
            )["statusCode"]
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        f_claim = pool.submit(_claim)
        f_reduce = pool.submit(_reduce)
        codes = sorted([f_claim.result(), f_reduce.result()])

    # Exactly one wins; the other fails with 409 (never both 200)
    assert codes == [200, 409]


def test_pickup_racing_with_admin_cancellation(ddb_env: Any) -> None:
    cid, sid, rid = _seed_stock_and_request(qty=20, req_qty=20)
    run_resp = allocations_handler(
        _event(
            "POST /allocation-runs",
            sub="mgr-1",
            groups=["CentreManager"],
            headers={"Idempotency-Key": "run-pc-race"},
            body={
                "steps": [
                    {
                        "centre_id": cid,
                        "shelter_id": sid,
                        "request_id": rid,
                        "item_type": "HEAVY_WOOL",
                        "quantity": 20,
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
            headers={"Idempotency-Key": "claim-pc"},
        ),
        None,
    )

    def _pickup() -> int:
        return int(
            allocations_handler(
                _event(
                    "POST /allocations/{aid}/tasks/{tid}/pickup",
                    sub="vol-1",
                    groups=["Volunteer"],
                    path_params={"aid": aid, "tid": tid},
                    headers={"Idempotency-Key": "pickup-pc"},
                ),
                None,
            )["statusCode"]
        )

    def _cancel() -> int:
        return int(
            allocations_handler(
                _event(
                    "POST /allocations/{aid}/tasks/{tid}/cancel",
                    sub="admin-1",
                    groups=["Admin"],
                    path_params={"aid": aid, "tid": tid},
                    headers={"Idempotency-Key": "cancel-pc"},
                ),
                None,
            )["statusCode"]
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        f_p = pool.submit(_pickup)
        f_c = pool.submit(_cancel)
        codes = sorted([f_p.result(), f_c.result()])

    assert codes == [200, 409]


def test_concurrent_allocation_runs_same_idempotency_key_prevent_duplicate_execution(
    ddb_env: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from allocations import runs as runs_mod

    cid, sid, rid = _seed_stock_and_request(qty=30, req_qty=30)
    original_exec = runs_mod._execute_single_allocation_step

    def _slow_step(**kwargs: Any) -> dict[str, Any]:
        import time

        time.sleep(0.05)
        return original_exec(**kwargs)

    monkeypatch.setattr(runs_mod, "_execute_single_allocation_step", _slow_step)

    def _submit() -> dict[str, Any]:
        return allocations_handler(
            _event(
                "POST /allocation-runs",
                sub="mgr-1",
                groups=["CentreManager"],
                headers={"Idempotency-Key": "same-concurrent-run-key"},
                body={
                    "steps": [
                        {
                            "centre_id": cid,
                            "shelter_id": sid,
                            "request_id": rid,
                            "item_type": "HEAVY_WOOL",
                            "quantity": 10,
                        }
                    ]
                },
            ),
            None,
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_submit)
        f2 = pool.submit(_submit)
        responses = [f1.result(), f2.result()]

    codes = sorted(int(r["statusCode"]) for r in responses)
    # One wins (201); the concurrent duplicate gets 409 IDEMPOTENCY_IN_PROGRESS
    # (or 201 replay if it arrived after finalization). Either way, inventory is reserved only once.
    assert codes in ([201, 409], [201, 201])

    inv = boto3.resource("dynamodb", region_name="ap-southeast-2").Table(
        "blanket-run-dev-CentreInventory"
    ).get_item(Key={"centre_id": cid, "item_type": "HEAVY_WOOL"})["Item"]
    assert int(inv["available_qty"]) == 20
    assert int(inv["reserved_qty"]) == 10
    assert int(inv["total_received_qty"]) == 30


def test_concurrent_retries_prevent_overwrite_and_duplicate_allocation(
    ddb_env: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from allocations import runs as runs_mod

    cid, sid, rid = _seed_stock_and_request(qty=30, req_qty=30)
    run_id = "RUN-CONCURRENT-RETRY"
    boto3.resource("dynamodb", region_name="ap-southeast-2").Table(
        "blanket-run-dev-Allocations"
    ).put_item(
        Item={
            "allocation_id": f"RUN#{run_id}",
            "record_sk": "META",
            "run_id": run_id,
            "status": "IN_PROGRESS",
            "run_version": 1,
            "steps": [
                {
                    "step_index": 0,
                    "centre_id": cid,
                    "shelter_id": sid,
                    "request_id": rid,
                    "item_type": "HEAVY_WOOL",
                    "quantity": 10,
                    "status": "PENDING",
                    "retryable": True,
                }
            ],
            "created_by": "mgr-1",
            "created_at": "2026-12-18T10:00:00Z",
            "updated_at": "2026-12-18T10:00:00Z",
        }
    )

    original_exec = runs_mod._execute_single_allocation_step

    def _slow_step(**kwargs: Any) -> dict[str, Any]:
        import time

        time.sleep(0.05)
        return original_exec(**kwargs)

    monkeypatch.setattr(runs_mod, "_execute_single_allocation_step", _slow_step)

    def _retry(idx: int) -> int:
        return int(
            allocations_handler(
                _event(
                    "POST /allocation-runs/{run_id}/retry",
                    sub="mgr-1",
                    groups=["CentreManager"],
                    path_params={"run_id": run_id},
                    headers={"Idempotency-Key": f"concurrent-retry-{idx}"},
                ),
                None,
            )["statusCode"]
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_retry, 1)
        f2 = pool.submit(_retry, 2)
        codes = sorted([f1.result(), f2.result()])

    assert codes == [200, 409]
    inv = boto3.resource("dynamodb", region_name="ap-southeast-2").Table(
        "blanket-run-dev-CentreInventory"
    ).get_item(Key={"centre_id": cid, "item_type": "HEAVY_WOOL"})["Item"]
    assert int(inv["available_qty"]) == 20
    assert int(inv["reserved_qty"]) == 10
    assert int(inv["total_received_qty"]) == 30
