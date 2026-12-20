"""Out-of-band secure Admin bootstrap script for Blanket Run Cognito User Pool."""

from __future__ import annotations

import argparse
import getpass
import json
import re
import sys
from typing import Any, Callable

import boto3
from botocore.exceptions import BotoCoreError, ClientError

DEFAULT_REGION = "ap-southeast-2"
DEFAULT_PROFILE = "BlanketRun"
DEFAULT_STACK_NAME = "blanket-run-dev"
ADMIN_GROUP_NAME = "Admin"
_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")


class BootstrapError(RuntimeError):
    """Raised when target pool verification or admin provisioning fails."""


def validate_email(email: str) -> str:
    """Validate and normalize an admin email address."""
    cleaned = email.strip().lower()
    if not _EMAIL_RE.match(cleaned):
        raise BootstrapError("Invalid email address format.")
    return cleaned


def resolve_user_pool_id(
    cfn_client: Any,
    *,
    user_pool_id: str | None,
    stack_name: str,
) -> str:
    """Resolve the Cognito User Pool ID explicitly or from SAM stack outputs."""
    if user_pool_id:
        return user_pool_id.strip()

    resp = cfn_client.describe_stacks(StackName=stack_name)
    stacks = resp.get("Stacks") or []
    if not stacks:
        raise BootstrapError(f"CloudFormation stack '{stack_name}' was not found.")
    for output in stacks[0].get("Outputs") or []:
        if output.get("OutputKey") == "UserPoolId" and output.get("OutputValue"):
            return str(output["OutputValue"]).strip()
    raise BootstrapError(
        f"Output 'UserPoolId' was not found on CloudFormation stack '{stack_name}'."
    )


def verify_target_user_pool(
    cognito_client: Any,
    user_pool_id: str,
    *,
    expected_region: str = DEFAULT_REGION,
) -> dict[str, Any]:
    """Verify the target Cognito User Pool and Admin group exist before mutating."""
    if not user_pool_id.startswith(f"{expected_region}_"):
        raise BootstrapError(
            f"User Pool ID '{user_pool_id}' does not match expected region '{expected_region}'."
        )

    pool_resp = cognito_client.describe_user_pool(UserPoolId=user_pool_id)
    pool = pool_resp.get("UserPool") or {}
    if pool.get("Id") != user_pool_id:
        raise BootstrapError(f"Failed to verify Cognito User Pool '{user_pool_id}'.")

    username_attrs = set(pool.get("UsernameAttributes") or [])
    if "email" not in username_attrs:
        raise BootstrapError(
            f"User Pool '{user_pool_id}' does not enforce email username attributes."
        )

    try:
        cognito_client.get_group(UserPoolId=user_pool_id, GroupName=ADMIN_GROUP_NAME)
    except cognito_client.exceptions.ResourceNotFoundException as exc:
        raise BootstrapError(
            f"Required Cognito group '{ADMIN_GROUP_NAME}' does not exist in '{user_pool_id}'."
        ) from exc

    return {
        "user_pool_id": user_pool_id,
        "pool_name": pool.get("Name", ""),
    }


def _extract_sub(attributes: list[dict[str, str]]) -> str:
    for attr in attributes:
        if attr.get("Name") == "sub" and attr.get("Value"):
            return attr["Value"]
    return ""


def prompt_temporary_password(prompt_fn: Callable[[str], str] = getpass.getpass) -> str:
    """Prompt interactively for a temporary password without echoing or CLI leakage."""
    first = prompt_fn("Enter temporary password (user must rotate on first login): ")
    second = prompt_fn("Confirm temporary password: ")
    if not first or first != second:
        raise BootstrapError("Temporary passwords were empty or did not match.")
    return first


def bootstrap_admin_user(
    cognito_client: Any,
    *,
    user_pool_id: str,
    email: str,
    expected_region: str = DEFAULT_REGION,
    prompt_password: bool = False,
    password_prompt_fn: Callable[[str], str] = getpass.getpass,
) -> dict[str, Any]:
    """Verify pool, idempotently create/locate user, and assign Admin group."""
    normalized_email = validate_email(email)
    pool_info = verify_target_user_pool(
        cognito_client, user_pool_id, expected_region=expected_region
    )

    created = False
    user_sub = ""
    user_status = ""
    resolved_username = normalized_email

    try:
        existing = cognito_client.admin_get_user(
            UserPoolId=user_pool_id,
            Username=normalized_email,
        )
        resolved_username = existing.get("Username", normalized_email)
        user_status = existing.get("UserStatus", "")
        user_sub = _extract_sub(existing.get("UserAttributes") or [])
    except cognito_client.exceptions.UserNotFoundException:
        temp_password: str | None = None
        create_kwargs: dict[str, Any] = {
            "UserPoolId": user_pool_id,
            "Username": normalized_email,
            "UserAttributes": [
                {"Name": "email", "Value": normalized_email},
                {"Name": "email_verified", "Value": "true"},
            ],
        }
        if prompt_password:
            temp_password = prompt_temporary_password(password_prompt_fn)
            create_kwargs["MessageAction"] = "SUPPRESS"
        else:
            create_kwargs["DesiredDeliveryMediums"] = ["EMAIL"]

        created_resp = cognito_client.admin_create_user(**create_kwargs)
        created_user = created_resp.get("User") or {}
        resolved_username = created_user.get("Username", normalized_email)
        user_status = created_user.get("UserStatus", "FORCE_CHANGE_PASSWORD")
        user_sub = _extract_sub(created_user.get("Attributes") or [])
        created = True

        if temp_password is not None:
            cognito_client.admin_set_user_password(
                UserPoolId=user_pool_id,
                Username=resolved_username,
                Password=temp_password,
                Permanent=False,
            )

    groups_resp = cognito_client.admin_list_groups_for_user(
        UserPoolId=user_pool_id,
        Username=resolved_username,
    )
    existing_groups = {
        g.get("GroupName") for g in (groups_resp.get("Groups") or []) if g.get("GroupName")
    }
    group_added = False
    if ADMIN_GROUP_NAME not in existing_groups:
        cognito_client.admin_add_user_to_group(
            UserPoolId=user_pool_id,
            Username=resolved_username,
            GroupName=ADMIN_GROUP_NAME,
        )
        group_added = True

    return {
        "user_pool_id": pool_info["user_pool_id"],
        "pool_name": pool_info["pool_name"],
        "user_sub": user_sub,
        "group": ADMIN_GROUP_NAME,
        "user_created": created,
        "group_added": group_added,
        "user_status": user_status,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Idempotently provision an Admin user in the Blanket Run Cognito User Pool."
    )
    parser.add_argument(
        "--email",
        required=True,
        help="Email address of the administrator account to create or promote.",
    )
    parser.add_argument(
        "--user-pool-id",
        default=None,
        help="Cognito User Pool ID (defaults to UserPoolId output of --stack-name).",
    )
    parser.add_argument(
        "--stack-name",
        default=DEFAULT_STACK_NAME,
        help=f"CloudFormation stack name for UserPoolId lookup (default: {DEFAULT_STACK_NAME}).",
    )
    parser.add_argument(
        "--region",
        default=DEFAULT_REGION,
        help=f"AWS region (default: {DEFAULT_REGION}).",
    )
    parser.add_argument(
        "--profile",
        default=DEFAULT_PROFILE,
        help=f"AWS CLI profile name (default: {DEFAULT_PROFILE}).",
    )
    parser.add_argument(
        "--prompt-password",
        action="store_true",
        help="Prompt interactively via stdin for an initial temporary password (Permanent=False).",
    )
    args = parser.parse_args(argv)

    if args.region != DEFAULT_REGION:
        print(
            f"Error: Blanket Run resources must reside strictly in {DEFAULT_REGION}.",
            file=sys.stderr,
        )
        return 1

    try:
        session = boto3.Session(profile_name=args.profile, region_name=args.region)
        cfn_client = session.client("cloudformation")
        cognito_client = session.client("cognito-idp")
        pool_id = resolve_user_pool_id(
            cfn_client,
            user_pool_id=args.user_pool_id,
            stack_name=args.stack_name,
        )
        result = bootstrap_admin_user(
            cognito_client,
            user_pool_id=pool_id,
            email=args.email,
            expected_region=args.region,
            prompt_password=args.prompt_password,
        )
        print(json.dumps(result, indent=2))
        return 0
    except (BootstrapError, ClientError, BotoCoreError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
