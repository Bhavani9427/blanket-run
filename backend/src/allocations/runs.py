"""AllocationRun execution, inventory reservation, and retry classification."""

from __future__ import annotations

import json
import logging
import os
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

from shared.audit import build_audit_put, record_auth_forbidden
from shared.auth import AuthContext, extract_auth_context, require_centre_scope, require_roles
from shared.ddb import (
    build_idempotency_commit_update,
    build_idempotency_progress_put,
    build_idempotency_put,
    compute_request_hash,
    deserialize_item,
    execute_transaction,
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
    extract_idempotency_key,
    parse_json_body,
    require_bounded_str,
    validate_allocation_steps,
)

logger = logging.getLogger(__name__)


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


def _get_centre_item(centre_id: str, item_type: str) -> dict[str, Any] | None:
    resp = get_dynamodb_client().get_item(
        TableName=get_table_name("CENTRE_INVENTORY_TABLE"),
        Key=serialize_item({"centre_id": centre_id, "item_type": item_type}),
        ConsistentRead=True,
    )
    raw = resp.get("Item")
    return deserialize_item(raw) if raw else None


def _get_shelter_request(shelter_id: str, request_id: str) -> dict[str, Any] | None:
    resp = get_dynamodb_client().get_item(
        TableName=get_table_name("SHELTER_REQUESTS_TABLE"),
        Key=serialize_item({"shelter_id": shelter_id, "request_id": request_id}),
        ConsistentRead=True,
    )
    raw = resp.get("Item")
    return deserialize_item(raw) if raw else None


def _get_run(run_id: str) -> dict[str, Any] | None:
    resp = get_dynamodb_client().get_item(
        TableName=get_table_name("ALLOCATIONS_TABLE"),
        Key=serialize_item({"allocation_id": f"RUN#{run_id}", "record_sk": "META"}),
        ConsistentRead=True,
    )
    raw = resp.get("Item")
    return deserialize_item(raw) if raw else None


def _publish_alert(subject: str, message: dict[str, Any]) -> None:
    topic_arn = os.environ.get("ALERTS_TOPIC_ARN", "").strip()
    if not topic_arn:
        return
    try:
        boto3.client("sns").publish(
            TopicArn=topic_arn,
            Subject=subject[:100],
            Message=_json_dumps_safe(message),
        )
    except Exception:  # noqa: BLE001
        logger.warning("Failed to publish SNS alert for %s", subject, exc_info=True)


def _step_allocation_id(run_id: str, step_index: int) -> str:
    return f"ALLOC-{run_id}-S{step_index:02d}"


def _step_task_id(run_id: str, step_index: int) -> str:
    return f"TASK-{run_id}-S{step_index:02d}"


def _get_existing_step_allocation(allocation_id: str) -> dict[str, Any] | None:
    resp = get_dynamodb_client().get_item(
        TableName=get_table_name("ALLOCATIONS_TABLE"),
        Key=serialize_item({"allocation_id": allocation_id, "record_sk": "ALLOC"}),
        ConsistentRead=True,
    )
    raw = resp.get("Item")
    return deserialize_item(raw) if raw else None


def _execute_single_allocation_step(
    *,
    run_id: str,
    step_index: int = 0,
    step: dict[str, Any],
    actor_sub: str,
    actor_role: str,
    request_id_corr: str,
) -> dict[str, Any]:
    """
    Execute one allocation step atomically with deterministic (run_id, step_index)
    identifiers so crashes between step commit and run progress persistence
    can never create duplicate ALLOC/TASK records or double-reserve inventory.
    """
    centre_id = step["centre_id"]
    shelter_id = step["shelter_id"]
    req_id = step["request_id"]
    item_type = step["item_type"]
    qty = int(step["quantity"])

    allocation_id = _step_allocation_id(run_id, step_index)
    task_id = _step_task_id(run_id, step_index)

    existing_alloc = _get_existing_step_allocation(allocation_id)
    if existing_alloc is not None and existing_alloc.get("run_id") == run_id:
        return {
            **step,
            "step_index": step_index,
            "status": "COMMITTED",
            "allocation_id": allocation_id,
            "task_id": task_id,
            "retryable": False,
        }

    meta = _get_centre_item(centre_id, "METADATA")
    if meta is None:
        return {**step, "status": "FAILED", "error_code": "CENTRE_NOT_FOUND", "retryable": False}
    if meta.get("status") != "ACTIVE":
        return {**step, "status": "FAILED", "error_code": "CENTRE_INACTIVE", "retryable": False}

    inv = _get_centre_item(centre_id, item_type)
    if inv is None or int(inv.get("available_qty", 0)) < qty:
        return {**step, "status": "FAILED", "error_code": "INSUFFICIENT_STOCK", "retryable": False}

    req = _get_shelter_request(shelter_id, req_id)
    if req is None:
        return {**step, "status": "FAILED", "error_code": "REQUEST_NOT_FOUND", "retryable": False}
    if req.get("item_type") != item_type:
        return {**step, "status": "FAILED", "error_code": "ITEM_TYPE_MISMATCH", "retryable": False}

    expected_rem = int(req["remaining_qty"])
    if expected_rem < qty:
        return {**step, "status": "FAILED", "error_code": "REQUEST_OVER_ALLOCATED", "retryable": False}

    new_rem = expected_rem - qty
    new_open_status = "FULFILLED" if new_rem == 0 else "OPEN"
    now_iso = _utc_now_iso()

    alloc_item = {
        "allocation_id": allocation_id,
        "record_sk": "ALLOC",
        "run_id": run_id,
        "centre_id": centre_id,
        "shelter_id": shelter_id,
        "request_id": req_id,
        "item_type": item_type,
        "allocated_qty": qty,
        "open_task_qty": qty,
        "claimed_task_qty": 0,
        "in_transit_qty": 0,
        "delivered_qty": 0,
        "released_qty": 0,
        "cancelled_qty": 0,
        "status": "ACTIVE",
        "created_by": actor_sub,
        "created_at": now_iso,
        "updated_at": now_iso,
    }
    task_item = {
        "allocation_id": allocation_id,
        "record_sk": f"TASK#{task_id}",
        "task_id": task_id,
        "run_id": run_id,
        "centre_id": centre_id,
        "shelter_id": shelter_id,
        "request_id": req_id,
        "item_type": item_type,
        "quantity": qty,
        "task_status": "OPEN_FOR_CLAIM",
        "child_task_ids": [],
        "created_at": now_iso,
        "updated_at": now_iso,
    }

    transact_items = [
        {
            "ConditionCheck": {
                "TableName": get_table_name("CENTRE_INVENTORY_TABLE"),
                "Key": serialize_item({"centre_id": centre_id, "item_type": "METADATA"}),
                "ConditionExpression": "attribute_exists(centre_id) AND #st = :active",
                "ExpressionAttributeNames": {"#st": "status"},
                "ExpressionAttributeValues": {":active": serialize_value("ACTIVE")},
            }
        },
        {
            "Update": {
                "TableName": get_table_name("CENTRE_INVENTORY_TABLE"),
                "Key": serialize_item({"centre_id": centre_id, "item_type": item_type}),
                "UpdateExpression": (
                    "SET available_qty = available_qty - :qty, "
                    "reserved_qty = if_not_exists(reserved_qty, :zero) + :qty, "
                    "updated_at = :now"
                ),
                "ConditionExpression": (
                    "attribute_exists(centre_id) AND attribute_exists(item_type) "
                    "AND available_qty >= :qty"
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
                "Key": serialize_item({"shelter_id": shelter_id, "request_id": req_id}),
                "UpdateExpression": (
                    "SET remaining_qty = remaining_qty - :qty, "
                    "allocated_qty = allocated_qty + :qty, "
                    "open_status = :os, updated_at = :now"
                ),
                "ConditionExpression": (
                    "attribute_exists(shelter_id) AND attribute_exists(request_id) "
                    "AND remaining_qty = :expected_rem AND remaining_qty >= :qty"
                ),
                "ExpressionAttributeValues": {
                    ":qty": serialize_value(qty),
                    ":expected_rem": serialize_value(expected_rem),
                    ":os": serialize_value(new_open_status),
                    ":now": serialize_value(now_iso),
                },
            }
        },
        {
            "Put": {
                "TableName": get_table_name("ALLOCATIONS_TABLE"),
                "Item": serialize_item(alloc_item),
                "ConditionExpression": "attribute_not_exists(allocation_id)",
            }
        },
        {
            "Put": {
                "TableName": get_table_name("ALLOCATIONS_TABLE"),
                "Item": serialize_item(task_item),
                "ConditionExpression": "attribute_not_exists(allocation_id)",
            }
        },
        build_audit_put(
            entity_key=f"ALLOC#{allocation_id}",
            event_type="ALLOCATION_CREATED",
            actor_id=actor_sub,
            actor_role=actor_role,
            correlation_id=request_id_corr,
            after_state={
                "allocation_id": allocation_id,
                "task_id": task_id,
                "centre_id": centre_id,
                "shelter_id": shelter_id,
                "request_id": req_id,
                "item_type": item_type,
                "quantity": qty,
            },
        ),
    ]

    try:
        execute_transaction(transact_items)
        return {
            **step,
            "status": "COMMITTED",
            "allocation_id": allocation_id,
            "task_id": task_id,
            "retryable": False,
        }
    except ConflictError as exc:
        existing_after_conflict = _get_existing_step_allocation(allocation_id)
        if existing_after_conflict is not None and existing_after_conflict.get("run_id") == run_id:
            return {
                **step,
                "step_index": step_index,
                "status": "COMMITTED",
                "allocation_id": allocation_id,
                "task_id": task_id,
                "retryable": False,
            }
        reasons = exc.details.get("cancellation_reasons") or []
        is_transient = bool(reasons) and "ConditionalCheckFailed" not in reasons
        # Re-read to classify permanent business rule failure vs transient contention
        if is_transient:
            return {
                **step,
                "status": "FAILED",
                "error_code": "TRANSIENT_TX_CONFLICT",
                "retryable": True,
            }
        latest_inv = _get_centre_item(centre_id, item_type)
        if latest_inv is None or int(latest_inv.get("available_qty", 0)) < qty:
            return {
                **step,
                "status": "FAILED",
                "error_code": "INSUFFICIENT_STOCK",
                "retryable": False,
            }
        latest_req = _get_shelter_request(shelter_id, req_id)
        if latest_req is None or int(latest_req.get("remaining_qty", 0)) < qty:
            return {
                **step,
                "status": "FAILED",
                "error_code": "REQUEST_OVER_ALLOCATED",
                "retryable": False,
            }
        return {
            **step,
            "status": "FAILED",
            "error_code": "CONCURRENT_STATE_CHANGE",
            "retryable": True,
        }
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code", "AWS_ERROR")
        retryable = code in {
            "ProvisionedThroughputExceededException",
            "ThrottlingException",
            "RequestLimitExceeded",
            "InternalServerError",
            "ServiceUnavailable",
        }
        return {
            **step,
            "status": "FAILED",
            "error_code": code,
            "retryable": retryable,
        }


def _summarize_run_status(steps: list[dict[str, Any]]) -> str:
    committed = sum(1 for s in steps if s.get("status") == "COMMITTED")
    if committed == len(steps):
        return "COMPLETED"
    if committed > 0:
        return "PARTIAL"
    return "FAILED"


def _run_dto(run_item: dict[str, Any]) -> dict[str, Any]:
    steps = run_item.get("steps") or []
    return {
        "run_id": run_item["run_id"],
        "status": run_item["status"],
        "total_steps": len(steps),
        "committed_steps": sum(1 for s in steps if s.get("status") == "COMMITTED"),
        "pending_steps": sum(1 for s in steps if s.get("status") == "PENDING"),
        "failed_steps": sum(1 for s in steps if s.get("status") == "FAILED"),
        "steps": [
            {
                **s,
                "quantity": int(s["quantity"]),
            }
            for s in steps
        ],
        "created_by": run_item["created_by"],
        "created_at": run_item["created_at"],
        "updated_at": run_item["updated_at"],
    }


def _enforce_run_centre_scope(
    auth: AuthContext,
    steps: list[dict[str, Any]],
) -> None:
    """Enforce CentreManager scope for every centre referenced by an allocation run."""
    if "Admin" in auth.groups:
        return
    for cid in sorted({str(s["centre_id"]) for s in steps if s.get("centre_id")}):
        meta = _get_centre_item(cid, "METADATA")
        if meta is None:
            raise NotFoundError(f"Collection centre '{cid}' not found.")
        require_centre_scope(
            auth,
            cid,
            set(meta.get("assigned_manager_ids") or []),
            on_forbidden=record_auth_forbidden,
        )


def _persist_run_progress(
    run_id: str,
    steps: list[dict[str, Any]],
    expected_version: int,
) -> tuple[str, int]:
    """
    Persist incremental step progress on RUN#<run_id> using optimistic locking
    so a stalled execution can never overwrite newer run progress.
    """
    now_iso = _utc_now_iso()
    next_version = expected_version + 1
    try:
        get_dynamodb_client().update_item(
            TableName=get_table_name("ALLOCATIONS_TABLE"),
            Key=serialize_item({"allocation_id": f"RUN#{run_id}", "record_sk": "META"}),
            UpdateExpression="SET steps = :steps, updated_at = :now, run_version = :next_ver",
            ConditionExpression="attribute_exists(allocation_id) AND run_version = :expected_ver",
            ExpressionAttributeValues={
                ":steps": serialize_value(steps),
                ":now": serialize_value(now_iso),
                ":next_ver": serialize_value(next_version),
                ":expected_ver": serialize_value(expected_version),
            },
        )
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
            raise ConflictError(
                "Allocation run was concurrently modified by another request.",
                error_code="CONCURRENT_RUN_MODIFICATION",
            ) from exc
        raise
    return now_iso, next_version


def handle_create_allocation_run(event: dict[str, Any]) -> dict[str, Any]:
    """POST /allocation-runs — Execute up to 25 atomic allocation steps."""
    auth = extract_auth_context(event)
    require_roles(auth, {"CentreManager", "Admin"}, on_forbidden=record_auth_forbidden)

    idempotency_key = extract_idempotency_key(event, required=True)
    assert idempotency_key is not None

    body = parse_json_body(event)
    steps = validate_allocation_steps(body.get("steps"))

    scoped_key = scope_idempotency_key(auth.sub, "POST /allocation-runs", idempotency_key)
    request_hash = compute_request_hash("POST", "/allocation-runs", {"steps": steps})
    replay = resolve_idempotent_replay(scoped_key, request_hash)
    if replay is not None:
        return replay

    _enforce_run_centre_scope(auth, steps)

    run_id = f"RUN-{uuid.uuid4().hex[:10].upper()}"
    start_iso = _utc_now_iso()
    run_version = 1
    current_steps: list[dict[str, Any]] = [
        {
            **step,
            "step_index": idx,
            "status": "PENDING",
            "retryable": True,
        }
        for idx, step in enumerate(steps)
    ]
    initial_run_item = {
        "allocation_id": f"RUN#{run_id}",
        "record_sk": "META",
        "run_id": run_id,
        "status": "IN_PROGRESS",
        "run_version": run_version,
        "steps": current_steps,
        "created_by": auth.sub,
        "created_at": start_iso,
        "updated_at": start_iso,
    }

    execute_transaction(
        [
            {
                "Put": {
                    "TableName": get_table_name("ALLOCATIONS_TABLE"),
                    "Item": serialize_item(initial_run_item),
                    "ConditionExpression": "attribute_not_exists(allocation_id)",
                }
            },
            build_idempotency_progress_put(
                idempotency_key=scoped_key,
                request_hash=request_hash,
                run_id=run_id,
            ),
            build_audit_put(
                entity_key=f"RUN#{run_id}",
                event_type="ALLOCATION_RUN_STARTED",
                actor_id=auth.sub,
                actor_role=auth.primary_role,
                correlation_id=auth.request_id,
                after_state={"run_id": run_id, "status": "IN_PROGRESS", "steps": len(current_steps)},
            ),
        ],
        conflict_message="Request with this Idempotency-Key is already in progress.",
        conflict_code="IDEMPOTENCY_IN_PROGRESS",
    )

    for idx, step in enumerate(steps):
        outcome = _execute_single_allocation_step(
            run_id=run_id,
            step_index=idx,
            step=step,
            actor_sub=auth.sub,
            actor_role=auth.primary_role,
            request_id_corr=auth.request_id,
        )
        outcome["step_index"] = idx
        current_steps[idx] = outcome
        _, run_version = _persist_run_progress(run_id, current_steps, run_version)

    now_iso = _utc_now_iso()
    final_version = run_version + 1
    run_status = _summarize_run_status(current_steps)
    run_item = {
        **initial_run_item,
        "status": run_status,
        "run_version": final_version,
        "steps": current_steps,
        "updated_at": now_iso,
    }

    response_payload = {"run": _run_dto(run_item)}
    response_body = _json_dumps_safe(response_payload)

    execute_transaction(
        [
            {
                "Update": {
                    "TableName": get_table_name("ALLOCATIONS_TABLE"),
                    "Key": serialize_item({"allocation_id": f"RUN#{run_id}", "record_sk": "META"}),
                    "UpdateExpression": "SET #st = :st, steps = :steps, updated_at = :now, run_version = :next_ver",
                    "ConditionExpression": "attribute_exists(allocation_id) AND run_version = :expected_ver",
                    "ExpressionAttributeNames": {"#st": "status"},
                    "ExpressionAttributeValues": {
                        ":st": serialize_value(run_status),
                        ":steps": serialize_value(current_steps),
                        ":now": serialize_value(now_iso),
                        ":next_ver": serialize_value(final_version),
                        ":expected_ver": serialize_value(run_version),
                    },
                }
            },
            build_idempotency_commit_update(
                idempotency_key=scoped_key,
                response_code=201,
                response_body=response_body,
            ),
            build_audit_put(
                entity_key=f"RUN#{run_id}",
                event_type="ALLOCATION_RUN_COMPLETED",
                actor_id=auth.sub,
                actor_role=auth.primary_role,
                correlation_id=auth.request_id,
                after_state={"run_id": run_id, "status": run_status, "steps": len(current_steps)},
            ),
        ],
        conflict_message="Allocation run was concurrently modified by another request.",
        conflict_code="CONCURRENT_RUN_MODIFICATION",
    )

    _publish_alert("AllocationRun Created", {"run_id": run_id, "status": run_status})
    return json_response(201, response_payload)


def handle_get_allocation_run(event: dict[str, Any]) -> dict[str, Any]:
    """GET /allocation-runs/{run_id} — Inspect an allocation run and step outcomes."""
    auth = extract_auth_context(event)
    require_roles(auth, {"CentreManager", "Admin"}, on_forbidden=record_auth_forbidden)

    run_id = require_bounded_str(
        (event.get("pathParameters") or {}).get("run_id"),
        "run_id",
        max_len=64,
        disallow_hash=True,
    )
    run_item = _get_run(run_id)
    if run_item is None:
        raise NotFoundError(f"Allocation run '{run_id}' not found.")

    _enforce_run_centre_scope(auth, list(run_item.get("steps") or []))

    return json_response(200, {"run": _run_dto(run_item)})


def handle_retry_allocation_run(event: dict[str, Any]) -> dict[str, Any]:
    """POST /allocation-runs/{run_id}/retry — Resume PENDING or retryable FAILED steps."""
    auth = extract_auth_context(event)
    require_roles(auth, {"CentreManager", "Admin"}, on_forbidden=record_auth_forbidden)

    idempotency_key = extract_idempotency_key(event, required=True)
    assert idempotency_key is not None

    run_id = require_bounded_str(
        (event.get("pathParameters") or {}).get("run_id"),
        "run_id",
        max_len=64,
        disallow_hash=True,
    )
    scoped_key = scope_idempotency_key(
        auth.sub, f"POST /allocation-runs/{run_id}/retry", idempotency_key
    )
    request_hash = compute_request_hash(
        "POST", f"/allocation-runs/{run_id}/retry", {"run_id": run_id}
    )
    replay = resolve_idempotent_replay(scoped_key, request_hash)
    if replay is not None:
        return replay

    run_item = _get_run(run_id)
    if run_item is None:
        raise NotFoundError(f"Allocation run '{run_id}' not found.")

    steps = list(run_item.get("steps") or [])
    _enforce_run_centre_scope(auth, steps)
    resumable_indices = [
        idx
        for idx, s in enumerate(steps)
        if s.get("status") == "PENDING"
        or (s.get("status") == "FAILED" and bool(s.get("retryable")))
    ]
    if not resumable_indices and run_item.get("status") != "IN_PROGRESS":
        raise ConflictError(
            "No retryable failed steps remain in this allocation run.",
            error_code="NO_RETRYABLE_STEPS",
        )

    has_version = "run_version" in run_item
    current_version = int(run_item.get("run_version", 0))
    next_version = current_version + 1
    retry_start_iso = _utc_now_iso()

    if has_version:
        pre_condition = "attribute_exists(allocation_id) AND run_version = :expected_ver"
        pre_values = {
            ":st": serialize_value("IN_PROGRESS"),
            ":now": serialize_value(retry_start_iso),
            ":next_ver": serialize_value(next_version),
            ":expected_ver": serialize_value(current_version),
        }
    else:
        pre_condition = "attribute_exists(allocation_id) AND updated_at = :expected_updated"
        pre_values = {
            ":st": serialize_value("IN_PROGRESS"),
            ":now": serialize_value(retry_start_iso),
            ":next_ver": serialize_value(next_version),
            ":expected_updated": serialize_value(run_item["updated_at"]),
        }

    execute_transaction(
        [
            {
                "Update": {
                    "TableName": get_table_name("ALLOCATIONS_TABLE"),
                    "Key": serialize_item({"allocation_id": f"RUN#{run_id}", "record_sk": "META"}),
                    "UpdateExpression": "SET #st = :st, updated_at = :now, run_version = :next_ver",
                    "ConditionExpression": pre_condition,
                    "ExpressionAttributeNames": {"#st": "status"},
                    "ExpressionAttributeValues": pre_values,
                }
            },
            build_idempotency_progress_put(
                idempotency_key=scoped_key,
                request_hash=request_hash,
                run_id=run_id,
            ),
            build_audit_put(
                entity_key=f"RUN#{run_id}",
                event_type="ALLOCATION_RUN_RETRY_STARTED",
                actor_id=auth.sub,
                actor_role=auth.primary_role,
                correlation_id=auth.request_id,
                before_state={"status": run_item["status"]},
                after_state={"status": "IN_PROGRESS", "resumable_indices": resumable_indices},
            ),
        ],
        conflict_message="Allocation run retry is already in progress or state changed.",
        conflict_code="CONFLICT",
    )
    run_version = next_version

    for idx in resumable_indices:
        step_idx = int(steps[idx].get("step_index", idx))
        base_step = {
            "centre_id": steps[idx]["centre_id"],
            "shelter_id": steps[idx]["shelter_id"],
            "request_id": steps[idx]["request_id"],
            "item_type": steps[idx]["item_type"],
            "quantity": int(steps[idx]["quantity"]),
        }
        outcome = _execute_single_allocation_step(
            run_id=run_id,
            step_index=step_idx,
            step=base_step,
            actor_sub=auth.sub,
            actor_role=auth.primary_role,
            request_id_corr=auth.request_id,
        )
        outcome["step_index"] = step_idx
        steps[idx] = outcome
        _, run_version = _persist_run_progress(run_id, steps, run_version)

    now_iso = _utc_now_iso()
    final_version = run_version + 1
    new_status = _summarize_run_status(steps)
    updated_run = {
        **run_item,
        "status": new_status,
        "run_version": final_version,
        "steps": steps,
        "updated_at": now_iso,
    }
    response_payload = {"run": _run_dto(updated_run)}
    response_body = _json_dumps_safe(response_payload)

    execute_transaction(
        [
            {
                "Update": {
                    "TableName": get_table_name("ALLOCATIONS_TABLE"),
                    "Key": serialize_item({"allocation_id": f"RUN#{run_id}", "record_sk": "META"}),
                    "UpdateExpression": "SET #st = :st, steps = :steps, updated_at = :now, run_version = :next_ver",
                    "ConditionExpression": "attribute_exists(allocation_id) AND run_version = :expected_ver",
                    "ExpressionAttributeNames": {"#st": "status"},
                    "ExpressionAttributeValues": {
                        ":st": serialize_value(new_status),
                        ":steps": serialize_value(steps),
                        ":now": serialize_value(now_iso),
                        ":next_ver": serialize_value(final_version),
                        ":expected_ver": serialize_value(run_version),
                    },
                }
            },
            build_idempotency_commit_update(
                idempotency_key=scoped_key,
                response_code=200,
                response_body=response_body,
            ),
            build_audit_put(
                entity_key=f"RUN#{run_id}",
                event_type="ALLOCATION_RUN_RETRIED",
                actor_id=auth.sub,
                actor_role=auth.primary_role,
                correlation_id=auth.request_id,
                before_state={"status": run_item["status"]},
                after_state={"status": new_status, "retried_indices": resumable_indices},
            ),
        ],
        conflict_message="Allocation run was concurrently modified by another request.",
        conflict_code="CONCURRENT_RUN_MODIFICATION",
    )

    return json_response(200, response_payload)


def handle_get_allocation(event: dict[str, Any]) -> dict[str, Any]:
    """GET /allocations/{aid} — Fetch allocation header and all 1:N delivery tasks."""
    auth = extract_auth_context(event)
    require_roles(
        auth,
        {"Volunteer", "CentreManager", "Admin"},
        on_forbidden=record_auth_forbidden,
    )

    aid = require_bounded_str(
        (event.get("pathParameters") or {}).get("aid"),
        "aid",
        max_len=64,
        disallow_hash=True,
    )
    table = get_dynamodb_resource().Table(get_table_name("ALLOCATIONS_TABLE"))
    resp = table.query(
        KeyConditionExpression=Key("allocation_id").eq(aid),
        ConsistentRead=True,
    )
    items = resp.get("Items", [])
    if not items:
        raise NotFoundError(f"Allocation '{aid}' not found.")

    header = next((i for i in items if i.get("record_sk") == "ALLOC"), None)
    tasks = [i for i in items if str(i.get("record_sk", "")).startswith("TASK#")]
    if header is None:
        raise NotFoundError(f"Allocation '{aid}' not found.")

    if "Admin" not in auth.groups:
        if "CentreManager" in auth.groups:
            meta = _get_centre_item(header["centre_id"], "METADATA")
            require_centre_scope(
                auth,
                header["centre_id"],
                set((meta or {}).get("assigned_manager_ids") or []),
                on_forbidden=record_auth_forbidden,
            )
        else:
            is_assigned_volunteer = any(
                t.get("volunteer_id") == auth.sub for t in tasks
            )
            if not is_assigned_volunteer:
                record_auth_forbidden(
                    auth,
                    f"Volunteer {auth.sub} is not assigned to any task in {aid}",
                )
                from shared.errors import ForbiddenError

                raise ForbiddenError("Not authorized to view this allocation.")

    return json_response(
        200,
        {
            "allocation": {
                **header,
                "allocated_qty": int(header["allocated_qty"]),
                "open_task_qty": int(header["open_task_qty"]),
                "claimed_task_qty": int(header["claimed_task_qty"]),
                "in_transit_qty": int(header["in_transit_qty"]),
                "delivered_qty": int(header["delivered_qty"]),
                "released_qty": int(header["released_qty"]),
                "cancelled_qty": int(header["cancelled_qty"]),
            },
            "tasks": sorted(
                [{**t, "quantity": int(t["quantity"])} for t in tasks],
                key=lambda x: x["created_at"],
            ),
        },
    )
