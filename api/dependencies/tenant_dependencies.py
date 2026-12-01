from fastapi import Depends, HTTPException, status

from api.dependencies.user_dependencies import get_authenticated_user
from api.models.user_context import UserContext


async def get_tenant_context(
    user_context: UserContext = Depends(get_authenticated_user),
) -> UserContext:
    """
    Require a resolved tenant_id from local login JWT or token-status-org.
    Use on all multi-tenant UI API routes.
    """
    if not user_context.tenant_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Tenant context is required for this operation.",
        )
    return user_context


def tenant_id_from_context(user_context: UserContext) -> str:
    tenant_id = user_context.tenant_id
    if not tenant_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Tenant context is required for this operation.",
        )
    return str(tenant_id)


async def require_tenant_id(
    user_context: UserContext = Depends(get_tenant_context),
) -> str:
    """FastAPI dependency that returns tenant_id string for repository filters."""
    return tenant_id_from_context(user_context)
