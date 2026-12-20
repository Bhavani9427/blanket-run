"""Unit tests for PostConfirmation trigger and bootstrap_admin.py using moto."""

from __future__ import annotations

import sys
from pathlib import Path

import boto3
import pytest
from moto import mock_aws

from post_confirmation.handler import lambda_handler as post_confirmation_handler

SCRIPTS_DIR = Path(__file__).resolve().parents[2] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from bootstrap_admin import BootstrapError, bootstrap_admin_user  # noqa: E402


def _create_pool_with_groups(cognito: object) -> str:
    pool = cognito.create_user_pool(
        PoolName="blanket-run-dev-users",
        UsernameAttributes=["email"],
        AutoVerifiedAttributes=["email"],
    )
    pool_id = pool["UserPool"]["Id"]
    for group_name, precedence in (
        ("Admin", 10),
        ("CentreManager", 20),
        ("Volunteer", 30),
        ("Requester", 35),
        ("Donor", 40),
    ):
        cognito.create_group(
            UserPoolId=pool_id,
            GroupName=group_name,
            Precedence=precedence,
        )
    return pool_id


@mock_aws
def test_post_confirmation_assigns_donor_group_only() -> None:
    cognito = boto3.client("cognito-idp", region_name="ap-southeast-2")
    pool_id = _create_pool_with_groups(cognito)
    cognito.admin_create_user(
        UserPoolId=pool_id,
        Username="donor@example.com",
        UserAttributes=[{"Name": "email", "Value": "donor@example.com"}],
    )

    event = {
        "triggerSource": "PostConfirmation_ConfirmSignUp",
        "userPoolId": pool_id,
        "userName": "donor@example.com",
    }
    returned = post_confirmation_handler(event, None)
    assert returned == event

    groups = [
        g["GroupName"]
        for g in cognito.admin_list_groups_for_user(
            UserPoolId=pool_id, Username="donor@example.com"
        )["Groups"]
    ]
    assert groups == ["Donor"]


@mock_aws
def test_post_confirmation_ignores_non_signup_triggers() -> None:
    cognito = boto3.client("cognito-idp", region_name="ap-southeast-2")
    pool_id = _create_pool_with_groups(cognito)
    cognito.admin_create_user(
        UserPoolId=pool_id,
        Username="user@example.com",
        UserAttributes=[{"Name": "email", "Value": "user@example.com"}],
    )

    event = {
        "triggerSource": "PostConfirmation_ConfirmForgotPassword",
        "userPoolId": pool_id,
        "userName": "user@example.com",
    }
    post_confirmation_handler(event, None)
    groups = cognito.admin_list_groups_for_user(
        UserPoolId=pool_id, Username="user@example.com"
    )["Groups"]
    assert groups == []


@mock_aws
def test_bootstrap_admin_verifies_pool_and_is_idempotent() -> None:
    cognito = boto3.client("cognito-idp", region_name="ap-southeast-2")
    pool_id = _create_pool_with_groups(cognito)

    first = bootstrap_admin_user(
        cognito,
        user_pool_id=pool_id,
        email="Admin@Example.org",
        expected_region="ap-southeast-2",
        prompt_password=True,
        password_prompt_fn=lambda _msg: "Str0ng!TempPass99",
    )
    assert first["user_created"] is True
    assert first["group_added"] is True
    assert first["group"] == "Admin"
    assert "Str0ng!TempPass99" not in str(first)

    # Second run is idempotent and does not re-create or fail.
    second = bootstrap_admin_user(
        cognito,
        user_pool_id=pool_id,
        email="admin@example.org",
        expected_region="ap-southeast-2",
    )
    assert second["user_created"] is False
    assert second["group_added"] is False

    groups = [
        g["GroupName"]
        for g in cognito.admin_list_groups_for_user(
            UserPoolId=pool_id, Username="admin@example.org"
        )["Groups"]
    ]
    assert groups == ["Admin"]


@mock_aws
def test_bootstrap_admin_rejects_wrong_region_or_missing_admin_group() -> None:
    cognito_us = boto3.client("cognito-idp", region_name="us-east-1")
    us_pool = cognito_us.create_user_pool(
        PoolName="wrong-region",
        UsernameAttributes=["email"],
    )
    with pytest.raises(BootstrapError):
        bootstrap_admin_user(
            cognito_us,
            user_pool_id=us_pool["UserPool"]["Id"],
            email="admin@example.org",
            expected_region="ap-southeast-2",
        )

    cognito_ap = boto3.client("cognito-idp", region_name="ap-southeast-2")
    ap_pool = cognito_ap.create_user_pool(
        PoolName="no-admin-group",
        UsernameAttributes=["email"],
    )
    with pytest.raises(BootstrapError):
        bootstrap_admin_user(
            cognito_ap,
            user_pool_id=ap_pool["UserPool"]["Id"],
            email="admin@example.org",
            expected_region="ap-southeast-2",
        )


@mock_aws
def test_post_confirmation_assigns_requester_when_explicitly_selected() -> None:
    cognito = boto3.client("cognito-idp", region_name="ap-southeast-2")
    pool_id = _create_pool_with_groups(cognito)
    cognito.admin_create_user(
        UserPoolId=pool_id,
        Username="requester@example.com",
        UserAttributes=[{"Name": "email", "Value": "requester@example.com"}],
    )

    event = {
        "triggerSource": "PostConfirmation_ConfirmSignUp",
        "userPoolId": pool_id,
        "userName": "requester@example.com",
        "request": {"userAttributes": {"custom:account_type": "Requester"}},
    }
    post_confirmation_handler(event, None)

    groups = [
        g["GroupName"]
        for g in cognito.admin_list_groups_for_user(
            UserPoolId=pool_id, Username="requester@example.com"
        )["Groups"]
    ]
    assert groups == ["Requester"]


@mock_aws
@pytest.mark.parametrize("attempted_role", ["Admin", "CentreManager", "Volunteer", "SuperUser"])
def test_post_confirmation_rejects_privileged_role_and_defaults_to_donor(
    attempted_role: str,
) -> None:
    cognito = boto3.client("cognito-idp", region_name="ap-southeast-2")
    pool_id = _create_pool_with_groups(cognito)
    username = f"escalate-{attempted_role.lower()}@example.com"
    cognito.admin_create_user(
        UserPoolId=pool_id,
        Username=username,
        UserAttributes=[{"Name": "email", "Value": username}],
    )

    event = {
        "triggerSource": "PostConfirmation_ConfirmSignUp",
        "userPoolId": pool_id,
        "userName": username,
        "request": {"userAttributes": {"custom:account_type": attempted_role}},
    }
    post_confirmation_handler(event, None)

    groups = [
        g["GroupName"]
        for g in cognito.admin_list_groups_for_user(
            UserPoolId=pool_id, Username=username
        )["Groups"]
    ]
    assert groups == ["Donor"]
