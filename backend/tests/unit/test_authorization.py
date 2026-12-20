"""Phase 0 unit tests for fail-closed JWT & Cognito group authorization."""

from __future__ import annotations

import pytest

from shared.auth import (
    extract_auth_context,
    require_centre_scope,
    require_owner_or_admin,
    require_roles,
)
from shared.errors import ForbiddenError, UnauthorizedError


def _make_event(claims: dict | None) -> dict:
    if claims is None:
        return {"requestContext": {}}
    return {"requestContext": {"requestId": "req-1", "authorizer": {"jwt": {"claims": claims}}}}


def test_missing_jwt_claims_fail_closed() -> None:
    with pytest.raises(UnauthorizedError):
        extract_auth_context(_make_event(None))


def test_spoofed_custom_role_attribute_is_ignored() -> None:
    event = _make_event(
        {
            "sub": "user-123",
            "email": "donor@example.com",
            "custom:role": "Admin",
            "cognito:groups": ["Donor"],
        }
    )
    auth = extract_auth_context(event)
    assert auth.groups == frozenset({"Donor"})
    with pytest.raises(ForbiddenError):
        require_roles(auth, {"Admin", "CentreManager"})


def test_volunteer_ownership_and_centre_scope_enforced() -> None:
    volunteer_auth = extract_auth_context(
        _make_event({"sub": "vol-1", "cognito:groups": "Volunteer"})
    )
    with pytest.raises(ForbiddenError):
        require_owner_or_admin(volunteer_auth, "vol-2")

    manager_auth = extract_auth_context(
        _make_event({"sub": "mgr-1", "cognito:groups": ["CentreManager"]})
    )
    require_centre_scope(manager_auth, "CTR-1", {"mgr-1"})
    with pytest.raises(ForbiddenError):
        require_centre_scope(manager_auth, "CTR-2", {"mgr-99"})


def test_access_token_is_rejected_when_token_use_is_not_id() -> None:
    with pytest.raises(UnauthorizedError):
        extract_auth_context(
            _make_event(
                {
                    "sub": "user-123",
                    "token_use": "access",
                    "cognito:groups": ["Donor"],
                }
            )
        )

    id_auth = extract_auth_context(
        _make_event(
            {
                "sub": "user-123",
                "token_use": "id",
                "email": "donor@example.com",
                "cognito:groups": ["Donor"],
            }
        )
    )
    assert id_auth.sub == "user-123"
    assert id_auth.primary_role == "Donor"


def test_forbidden_callback_invoked_on_role_denial() -> None:
    recorded: list[tuple[str, str]] = []
    auth = extract_auth_context(_make_event({"sub": "donor-1", "cognito:groups": ["Donor"]}))
    with pytest.raises(ForbiddenError):
        require_roles(
            auth,
            {"Admin"},
            on_forbidden=lambda ctx, reason: recorded.append((ctx.sub, reason)),
        )
    assert len(recorded) == 1
    assert recorded[0][0] == "donor-1"


def test_http_api_v2_stringified_cognito_groups_parsed_correctly() -> None:
    auth = extract_auth_context(
        _make_event(
            {
                "sub": "mgr-1",
                "token_use": "id",
                "cognito:groups": "[CentreManager Admin]",
            }
        )
    )
    assert auth.groups == frozenset({"CentreManager", "Admin"})
    assert auth.primary_role == "Admin"
