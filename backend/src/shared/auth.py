"""Fail-closed JWT claim extraction and Cognito group authorization helpers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from shared.errors import ForbiddenError, UnauthorizedError

VALID_ROLES = frozenset({"Donor", "Requester", "Volunteer", "CentreManager", "Admin"})


@dataclass(frozen=True)
class AuthContext:
    """Verified caller identity extracted from API Gateway HTTP API JWT claims."""

    sub: str
    email: str
    groups: frozenset[str]
    request_id: str

    @property
    def primary_role(self) -> str:
        for role in ("Admin", "CentreManager", "Volunteer", "Requester", "Donor"):
            if role in self.groups:
                return role
        return "Unassigned"


def _parse_cognito_groups(raw_groups: Any) -> frozenset[str]:
    if raw_groups is None:
        return frozenset()
    if isinstance(raw_groups, (list, tuple, set)):
        return frozenset(str(g).strip() for g in raw_groups if str(g).strip() in VALID_ROLES)
    if isinstance(raw_groups, str):
        cleaned = raw_groups.strip().strip("[]")
        if not cleaned:
            return frozenset()
        parts = [p.strip().strip("\"'") for p in cleaned.replace(",", " ").split()]
        return frozenset(p for p in parts if p in VALID_ROLES)
    return frozenset()


def extract_auth_context(event: dict[str, Any]) -> AuthContext:
    """Extract and validate Cognito JWT claims; fail closed if absent or malformed."""
    request_context = event.get("requestContext") or {}
    authorizer = request_context.get("authorizer") or {}
    jwt_data = authorizer.get("jwt") or {}
    claims = jwt_data.get("claims")

    if not isinstance(claims, dict) or not claims:
        raise UnauthorizedError("Missing verified JWT claims.")

    token_use = claims.get("token_use")
    if token_use is not None and str(token_use).strip() != "id":
        raise UnauthorizedError("Invalid token_use; Cognito ID token is required.")

    sub = str(claims.get("sub") or "").strip()
    if not sub:
        raise UnauthorizedError("JWT token is missing required 'sub' claim.")

    # Never trust client-supplied custom:role claims; read cognito:groups exclusively.
    groups = _parse_cognito_groups(claims.get("cognito:groups"))
    email = str(claims.get("email") or "").strip()
    request_id = str(request_context.get("requestId") or "unknown")

    return AuthContext(
        sub=sub,
        email=email,
        groups=groups,
        request_id=request_id,
    )


def require_roles(
    auth: AuthContext,
    allowed_roles: set[str] | frozenset[str],
    on_forbidden: Callable[[AuthContext, str], None] | None = None,
) -> None:
    """Ensure caller holds at least one allowed Cognito group; fail closed on mismatch."""
    if not (auth.groups & frozenset(allowed_roles)):
        reason = (
            f"Caller groups {sorted(auth.groups)} do not intersect "
            f"allowed roles {sorted(allowed_roles)}"
        )
        if on_forbidden is not None:
            on_forbidden(auth, reason)
        raise ForbiddenError("Insufficient role permissions for this operation.")


def require_owner_or_admin(
    auth: AuthContext,
    owner_sub: str,
    on_forbidden: Callable[[AuthContext, str], None] | None = None,
) -> None:
    """Enforce resource ownership (IDOR guard) unless caller is an Admin."""
    if "Admin" in auth.groups:
        return
    if not owner_sub or auth.sub != owner_sub:
        reason = f"Ownership check failed for subject {auth.sub} against owner {owner_sub}"
        if on_forbidden is not None:
            on_forbidden(auth, reason)
        raise ForbiddenError("You are not authorized to access or modify this resource.")


def require_centre_scope(
    auth: AuthContext,
    centre_id: str,
    assigned_manager_ids: set[str] | frozenset[str],
    on_forbidden: Callable[[AuthContext, str], None] | None = None,
) -> None:
    """Ensure CentreManager is explicitly assigned to the target collection centre."""
    if "Admin" in auth.groups:
        return
    if "CentreManager" not in auth.groups or auth.sub not in assigned_manager_ids:
        reason = f"Caller {auth.sub} is not an assigned manager for centre {centre_id}"
        if on_forbidden is not None:
            on_forbidden(auth, reason)
        raise ForbiddenError("Not authorized for the target collection centre.")
