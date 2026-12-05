from hashlib import sha256
from secrets import compare_digest

from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import DEFAULT_TENANT, Settings

bearer_auth = HTTPBearer(auto_error=False, scheme_name="TenantApiKey")


def authenticated_tenant(
    settings: Settings, credentials: HTTPAuthorizationCredentials | None
) -> str:
    if not settings.tenant_api_keys:
        if settings.app_env == "production":
            raise HTTPException(status_code=503, detail="Tenant authentication is not configured")
        if credentials is None:
            return DEFAULT_TENANT

    if credentials is not None:
        digest = sha256(credentials.credentials.encode()).digest()
        matched_tenant = None
        for tenant, key in settings.tenant_api_keys.items():
            if compare_digest(digest, sha256(key.get_secret_value().encode()).digest()):
                matched_tenant = tenant
        if matched_tenant is not None:
            return matched_tenant

    raise HTTPException(
        status_code=401,
        detail="A valid tenant API key is required",
        headers={"WWW-Authenticate": "Bearer"},
    )
