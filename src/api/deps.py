"""Mock RBAC.

The role arrives in an `X-Role` header and is trivially spoofable — that is the
point of a mock. To make this a real authorisation boundary, read the role from
a verified JWT claim inside `get_role` and nothing else has to change.
"""

from typing import Annotated

from fastapi import Depends, Header, HTTPException, status

from models import Role


def get_role(x_role: Annotated[str | None, Header()] = None) -> Role:
    # TODO(logic): read the role from a verified JWT claim instead of a header.
    if x_role in ("admin", "customer"):
        return x_role  # type: ignore[return-value]
    return "customer"


CurrentRole = Annotated[Role, Depends(get_role)]


def require_role(*allowed: Role):
    """Guard factory. `Depends(require_role("admin"))` on a route is the whole
    contract; swapping the header read above makes every guard real."""

    def guard(role: CurrentRole) -> Role:
        if role not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"requires role: {' or '.join(allowed)}",
            )
        return role

    return guard


RequireAdmin = Annotated[Role, Depends(require_role("admin"))]
