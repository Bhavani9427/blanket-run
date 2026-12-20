"""S3 presigned delivery proof upload URL handler (MediaFunction)."""

from __future__ import annotations

import os
import uuid
from typing import Any

import boto3

from shared.audit import record_auth_forbidden
from shared.auth import extract_auth_context, require_owner_or_admin, require_roles
from shared.ddb import deserialize_item, get_dynamodb_client, get_table_name, serialize_item
from shared.errors import ConflictError, NotFoundError, ValidationError, json_response
from shared.validation import parse_json_body, require_bounded_str

ALLOWED_PROOF_CONTENT_TYPES: dict[str, str] = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
}
MAX_PROOF_SIZE_BYTES = 5 * 1024 * 1024
PRESIGNED_URL_TTL_SECONDS = 300


def get_s3_client() -> Any:
    """Return an S3 client (separated for clean mocking in tests)."""
    return boto3.client("s3")


def handle_create_proof_upload_url(event: dict[str, Any]) -> dict[str, Any]:
    """POST /allocations/{aid}/tasks/{tid}/proof-url — Issue S3 presigned PUT URL."""
    auth = extract_auth_context(event)
    require_roles(auth, {"Volunteer", "Admin"}, on_forbidden=record_auth_forbidden)

    path_params = event.get("pathParameters") or {}
    aid = require_bounded_str(
        path_params.get("aid"), "aid", max_len=64, disallow_hash=True
    )
    tid = require_bounded_str(
        path_params.get("tid"), "tid", max_len=64, disallow_hash=True
    )

    body = parse_json_body(event)
    raw_content_type = require_bounded_str(
        body.get("content_type"), "content_type", max_len=64
    ).lower()
    ext = ALLOWED_PROOF_CONTENT_TYPES.get(raw_content_type)
    if ext is None:
        raise ValidationError(
            "Unsupported proof image content_type. Allowed: image/jpeg, image/png, image/webp."
        )

    if "file_size_bytes" in body and body["file_size_bytes"] is not None:
        raw_size = body["file_size_bytes"]
        if isinstance(raw_size, bool) or not isinstance(raw_size, int):
            raise ValidationError("file_size_bytes must be a positive integer.")
        if raw_size <= 0 or raw_size > MAX_PROOF_SIZE_BYTES:
            raise ValidationError(
                f"file_size_bytes must be between 1 and {MAX_PROOF_SIZE_BYTES} bytes."
            )

    resp = get_dynamodb_client().get_item(
        TableName=get_table_name("ALLOCATIONS_TABLE"),
        Key=serialize_item({"allocation_id": aid, "record_sk": f"TASK#{tid}"}),
        ConsistentRead=True,
    )
    raw_task = resp.get("Item")
    if not raw_task:
        raise NotFoundError(f"Task '{aid}/{tid}' not found.")

    task = deserialize_item(raw_task)
    require_owner_or_admin(
        auth, str(task.get("volunteer_id") or ""), on_forbidden=record_auth_forbidden
    )
    if task.get("task_status") != "IN_TRANSIT":
        raise ConflictError(
            f"Proof upload is only allowed for IN_TRANSIT tasks (current: {task.get('task_status')}).",
            error_code="INVALID_TASK_STATUS",
        )

    bucket = os.environ.get("PROOFS_BUCKET", "").strip()
    if not bucket:
        raise RuntimeError("Missing required environment variable: PROOFS_BUCKET")

    proof_s3_key = f"proofs/{aid}/{tid}/{uuid.uuid4().hex}.{ext}"
    upload_url = get_s3_client().generate_presigned_url(
        "put_object",
        Params={
            "Bucket": bucket,
            "Key": proof_s3_key,
            "ContentType": raw_content_type,
        },
        ExpiresIn=PRESIGNED_URL_TTL_SECONDS,
    )

    return json_response(
        200,
        {
            "upload_url": upload_url,
            "proof_s3_key": proof_s3_key,
            "expires_in": PRESIGNED_URL_TTL_SECONDS,
            "content_type": raw_content_type,
        },
    )
