"""DynamoDB client/resource helpers, serialization, idempotency, and transactions."""

from __future__ import annotations

import hashlib
import json
import os
import random
import time
from decimal import Decimal
from functools import lru_cache
from typing import Any

import boto3
from boto3.dynamodb.types import TypeDeserializer, TypeSerializer
from botocore.exceptions import ClientError

from shared.errors import ConflictError, _DecimalEncoder
from shared.validation import validate_ttl_seconds

_SERIALIZER = TypeSerializer()
_DESERIALIZER = TypeDeserializer()

IDEMPOTENCY_TTL_SECONDS = 86400
MAX_TX_CONFLICT_RETRIES = 2


@lru_cache(maxsize=1)
def get_dynamodb_client() -> Any:
    """Return a shared boto3 DynamoDB low-level client."""
    return boto3.client("dynamodb")


@lru_cache(maxsize=1)
def get_dynamodb_resource() -> Any:
    """Return a shared boto3 DynamoDB high-level resource."""
    return boto3.resource("dynamodb")


def get_table_name(env_var: str) -> str:
    """Read a required DynamoDB table name from Lambda environment variables."""
    value = os.environ.get(env_var, "").strip()
    if not value:
        raise RuntimeError(f"Missing required environment variable: {env_var}")
    return value


def _to_dynamodb_safe(value: Any) -> Any:
    """Convert Python floats recursively to Decimal before DynamoDB serialization."""
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, list):
        return [_to_dynamodb_safe(v) for v in value]
    if isinstance(value, dict):
        return {k: _to_dynamodb_safe(v) for k, v in value.items() if v is not None}
    return value


def serialize_item(item: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Serialize a Python dict into DynamoDB AttributeValue format."""
    return {k: _SERIALIZER.serialize(_to_dynamodb_safe(v)) for k, v in item.items() if v is not None}


def serialize_value(value: Any) -> dict[str, Any]:
    """Serialize a single Python value into a DynamoDB AttributeValue."""
    return _SERIALIZER.serialize(_to_dynamodb_safe(value))


def deserialize_item(raw_item: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Deserialize a DynamoDB AttributeValue item into plain Python types."""
    return {k: _DESERIALIZER.deserialize(v) for k, v in raw_item.items()}


def compute_request_hash(method: str, path: str, payload: dict[str, Any]) -> str:
    """Compute a deterministic SHA-256 hash of a mutating request for idempotency checks."""
    canonical = json.dumps(
        {
            "method": method.upper(),
            "path": path,
            "payload": payload,
        },
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def scope_idempotency_key(actor_sub: str, route_key: str, client_key: str) -> str:
    """Isolate idempotency keys per caller subject and route to prevent cross-user IDOR."""
    return f"{actor_sub}#{route_key}#{client_key}"


def get_idempotency_record(
    scoped_key: str,
    now_epoch: int | None = None,
) -> dict[str, Any] | None:
    """Fetch a committed idempotency record if present and unexpired."""
    response = get_dynamodb_client().get_item(
        TableName=get_table_name("IDEMPOTENCY_TABLE"),
        Key=serialize_item({"idempotency_key": scoped_key}),
        ConsistentRead=True,
    )
    raw = response.get("Item")
    if not raw:
        return None
    record = deserialize_item(raw)
    now = int(time.time()) if now_epoch is None else now_epoch
    ttl = record.get("ttl")
    if isinstance(ttl, (int, Decimal)) and int(ttl) <= now:
        return None
    return record


def resolve_idempotent_replay(
    scoped_key: str,
    request_hash: str,
    now_epoch: int | None = None,
) -> dict[str, Any] | None:
    """
    Return the original API Gateway proxy response on identical retry,
    raise 409 Conflict if the same key was reused with a different payload,
    or return None if no record exists.
    """
    record = get_idempotency_record(scoped_key, now_epoch=now_epoch)
    if record is None:
        return None
    stored_hash = record.get("request_hash")
    if stored_hash is not None and stored_hash != request_hash:
        raise ConflictError(
            "Idempotency-Key was already used with a different request payload.",
            error_code="IDEMPOTENCY_KEY_MISMATCH",
        )
    if record.get("status") == "IN_PROGRESS":
        run_id = record.get("run_id")
        if run_id:
            run_resp = get_dynamodb_client().get_item(
                TableName=get_table_name("ALLOCATIONS_TABLE"),
                Key=serialize_item({"allocation_id": f"RUN#{run_id}", "record_sk": "META"}),
                ConsistentRead=True,
            )
            raw_run = run_resp.get("Item")
            if raw_run:
                run_item = deserialize_item(raw_run)
                if run_item.get("status") in {"COMPLETED", "PARTIAL", "FAILED"}:
                    steps = run_item.get("steps") or []
                    run_dto = {
                        "run_id": run_item["run_id"],
                        "status": run_item["status"],
                        "total_steps": len(steps),
                        "committed_steps": sum(
                            1 for s in steps if s.get("status") == "COMMITTED"
                        ),
                        "pending_steps": sum(
                            1 for s in steps if s.get("status") == "PENDING"
                        ),
                        "failed_steps": sum(
                            1 for s in steps if s.get("status") == "FAILED"
                        ),
                        "steps": [
                            {**s, "quantity": int(s["quantity"])} for s in steps
                        ],
                        "created_by": run_item["created_by"],
                        "created_at": run_item["created_at"],
                        "updated_at": run_item["updated_at"],
                    }
                    return {
                        "statusCode": 200,
                        "headers": {
                            "Content-Type": "application/json",
                            "Cache-Control": "no-store",
                            "Idempotency-Replayed": "true",
                        },
                        "body": json.dumps({"run": run_dto}, cls=_DecimalEncoder),
                    }
        details = {"run_id": run_id} if run_id else None
        raise ConflictError(
            "Request with this Idempotency-Key is already in progress.",
            error_code="IDEMPOTENCY_IN_PROGRESS",
            details=details,
        )
    return {
        "statusCode": int(record.get("response_code", 200)),
        "headers": {
            "Content-Type": "application/json",
            "Cache-Control": "no-store",
            "Idempotency-Replayed": "true",
        },
        "body": str(record.get("response_body", "{}")),
    }


def build_idempotency_progress_put(
    idempotency_key: str,
    request_hash: str,
    run_id: str | None = None,
    now_epoch: int | None = None,
) -> dict[str, Any]:
    """Build a TransactWriteItems Put leg marking an idempotency key IN_PROGRESS."""
    now = int(time.time()) if now_epoch is None else now_epoch
    ttl = validate_ttl_seconds(now + IDEMPOTENCY_TTL_SECONDS, now_epoch=now)
    item: dict[str, Any] = {
        "idempotency_key": idempotency_key,
        "status": "IN_PROGRESS",
        "request_hash": request_hash,
        "ttl": ttl,
    }
    if run_id is not None:
        item["run_id"] = run_id
    return {
        "Put": {
            "TableName": get_table_name("IDEMPOTENCY_TABLE"),
            "Item": serialize_item(item),
            "ConditionExpression": "attribute_not_exists(idempotency_key)",
        }
    }


def build_idempotency_commit_update(
    idempotency_key: str,
    response_code: int = 200,
    response_body: str = "{}",
    now_epoch: int | None = None,
) -> dict[str, Any]:
    """Build a TransactWriteItems Update leg finalizing an IN_PROGRESS idempotency key."""
    now = int(time.time()) if now_epoch is None else now_epoch
    ttl = validate_ttl_seconds(now + IDEMPOTENCY_TTL_SECONDS, now_epoch=now)
    return {
        "Update": {
            "TableName": get_table_name("IDEMPOTENCY_TABLE"),
            "Key": serialize_item({"idempotency_key": idempotency_key}),
            "UpdateExpression": "SET #st = :st, response_code = :rc, response_body = :rb, #ttl = :ttl",
            "ConditionExpression": "attribute_exists(idempotency_key)",
            "ExpressionAttributeNames": {
                "#st": "status",
                "#ttl": "ttl",
            },
            "ExpressionAttributeValues": {
                ":st": serialize_value("COMMITTED"),
                ":rc": serialize_value(response_code),
                ":rb": serialize_value(response_body),
                ":ttl": serialize_value(ttl),
            },
        }
    }


def build_idempotency_put(
    idempotency_key: str,
    response_code: int = 200,
    response_body: str = "{}",
    now_epoch: int | None = None,
    request_hash: str | None = None,
) -> dict[str, Any]:
    """Build a TransactWriteItems Put leg for BlanketRun-IdempotencyKeys."""
    now = int(time.time()) if now_epoch is None else now_epoch
    ttl = validate_ttl_seconds(now + IDEMPOTENCY_TTL_SECONDS, now_epoch=now)
    item: dict[str, Any] = {
        "idempotency_key": idempotency_key,
        "status": "COMMITTED",
        "response_code": response_code,
        "response_body": response_body,
        "ttl": ttl,
    }
    if request_hash is not None:
        item["request_hash"] = request_hash
    return {
        "Put": {
            "TableName": get_table_name("IDEMPOTENCY_TABLE"),
            "Item": serialize_item(item),
            "ConditionExpression": "attribute_not_exists(idempotency_key)",
        }
    }


def execute_transaction(
    transact_items: list[dict[str, Any]],
    conflict_message: str = "Concurrent update conflict; please retry.",
    conflict_code: str = "CONFLICT",
) -> None:
    """
    Execute DynamoDB TransactWriteItems with bounded retry ONLY on transient
    TransactionConflict errors. ConditionalCheckFailed never retries.
    """
    if len(transact_items) > 100:
        raise ValueError("TransactWriteItems cannot exceed 100 items.")

    client = get_dynamodb_client()
    for attempt in range(MAX_TX_CONFLICT_RETRIES + 1):
        try:
            client.transact_write_items(TransactItems=transact_items)
            return
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code", "")
            if code != "TransactionCanceledException":
                raise
            reasons = exc.response.get("CancellationReasons") or []
            reason_codes = [r.get("Code", "") for r in reasons]
            has_only_transient_conflict = (
                bool(reason_codes)
                and any(rc == "TransactionConflict" for rc in reason_codes)
                and "ConditionalCheckFailed" not in reason_codes
            )
            if has_only_transient_conflict and attempt < MAX_TX_CONFLICT_RETRIES:
                time.sleep(0.02 * (2**attempt) + random.uniform(0.0, 0.02))
                continue
            raise ConflictError(
                conflict_message,
                error_code=conflict_code,
                details={"cancellation_reasons": reason_codes},
            ) from exc


def execute_idempotent_transaction(
    transact_items: list[dict[str, Any]],
    scoped_key: str,
    request_hash: str,
    conflict_message: str = "Concurrent update conflict; please retry.",
    conflict_code: str = "CONFLICT",
) -> dict[str, Any] | None:
    """
    Execute a TransactWriteItems call containing an idempotency Put leg.
    If a concurrent duplicate request wins the race, resolve and return the
    committed response (or raise 409 IDEMPOTENCY_KEY_MISMATCH on payload mismatch).
    """
    try:
        execute_transaction(
            transact_items,
            conflict_message=conflict_message,
            conflict_code=conflict_code,
        )
        return None
    except ConflictError:
        replay = resolve_idempotent_replay(scoped_key, request_hash)
        if replay is not None:
            return replay
        raise
