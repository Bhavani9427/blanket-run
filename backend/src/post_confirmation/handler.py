"""Cognito PostConfirmation trigger assigning self-registered users to Donor or Requester only."""

from __future__ import annotations

import logging
from typing import Any

import boto3
from botocore.exceptions import ClientError

logger = logging.getLogger(__name__)

_ALLOWED_SELF_REGISTER_GROUPS = frozenset({"Donor", "Requester"})


def get_cognito_client() -> Any:
    """Create a Cognito IDP client lazily for testability and runtime reuse."""
    return boto3.client("cognito-idp")


def _resolve_self_registered_group(event: dict[str, Any]) -> str:
    """Allowlist only Donor or Requester; safely default any other value to Donor."""
    request = event.get("request") or {}
    user_attributes = request.get("userAttributes") or {}
    raw_account_type = str(user_attributes.get("custom:account_type") or "").strip()

    if raw_account_type == "Requester":
        return "Requester"
    if raw_account_type and raw_account_type not in _ALLOWED_SELF_REGISTER_GROUPS:
        logger.warning(
            "Ignoring disallowed self-registration account_type=%s; defaulting to Donor",
            raw_account_type,
        )
    return "Donor"


def lambda_handler(event: dict[str, Any], _context: Any) -> dict[str, Any]:
    """Assign newly confirmed users exclusively to Donor or Requester."""
    trigger_source = event.get("triggerSource", "")
    user_pool_id = event.get("userPoolId", "")
    username = event.get("userName", "")

    if trigger_source != "PostConfirmation_ConfirmSignUp":
        logger.info("Ignoring PostConfirmation triggerSource=%s", trigger_source)
        return event

    if not user_pool_id or not username:
        raise ValueError("PostConfirmation event missing userPoolId or userName.")

    target_group = _resolve_self_registered_group(event)

    try:
        get_cognito_client().admin_add_user_to_group(
            UserPoolId=user_pool_id,
            Username=username,
            GroupName=target_group,
        )
        logger.info(
            "Assigned newly confirmed user to %s group in pool %s",
            target_group,
            user_pool_id,
        )
    except ClientError:
        logger.exception(
            "Failed to assign newly confirmed user to %s group in pool %s",
            target_group,
            user_pool_id,
        )
        raise

    return event
