import json
import logging
import os
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Dict, Optional
from collections.abc import Iterable

import asyncpg
from clerk_backend_api import Clerk, AuthenticateRequestOptions
from fastapi import HTTPException, Request, status, Depends

from .db import get_db
from .models.project import Project, ProjectApiKey
from .repositories.project import ProjectRepository, ProjectApiKeyRepository
from .services.api_keys import parse_api_key, verify_secret
from .models.user import User, UserCreate
from .repositories.user import UserRepository

# Initialize Clerk SDK
clerk = Clerk(bearer_auth=os.getenv("CLERK_SECRET_KEY"))

# JWT key for networkless verification
CLERK_JWT_KEY = os.getenv("CLERK_JWT_KEY")

logger = logging.getLogger(__name__)


def _normalize_auth_provider(provider: Optional[str]) -> str:
    """Normalize provider strings coming from Clerk claims or external accounts."""
    if not provider:
        return "email"

    normalized = provider.strip().lower()
    for prefix in ("oauth_", "oauth-", "oauth2_"):
        if normalized.startswith(prefix):
            normalized = normalized[len(prefix):]
            break

    if normalized.endswith("_oauth"):
        normalized = normalized[: -len("_oauth")]

    # Clerk sometimes reports strategies such as "email_link" or "password".
    if normalized in {"password", "email_password", "email_link"}:
        return "email"

    return normalized or "email"


def _extract_bearer_token(request: Request) -> Optional[str]:
    header = request.headers.get("authorization") or request.headers.get("Authorization")
    if not header:
        return None
    parts = header.split(" ", 1)
    if len(parts) != 2:
        return None
    scheme, token = parts[0].strip().lower(), parts[1].strip()
    if scheme != "bearer" or not token:
        return None
    return token


def _iter_external_accounts(clerk_user: Any) -> Iterable[Any]:
    """Safely iterate over external accounts regardless of SDK return shape."""
    if clerk_user is None:
        return []

    accounts = getattr(clerk_user, "external_accounts", None)
    if accounts is None:
        return []

    # The backend SDK may expose .data or behave like a list.
    if isinstance(accounts, dict):
        data = accounts.get("data") or accounts.get("items") or []
        return data

    return accounts  # type: ignore[return-value]


def _determine_auth_provider(token_data: Dict[str, Any], clerk_user: Any = None) -> str:
    """Extract the authentication provider (e.g. 'google') from Clerk payloads."""
    provider_claim_keys = (
        "provider",
        "auth_provider",
        "authentication_strategy",
        "strategy",
        "sign_in_strategy",
        "https://clerk.dev/auth_provider",
        "https://clerk.dev/strategy",
        "https://clerk.dev/external_account_strategy",
    )

    for key in provider_claim_keys:
        value = token_data.get(key)
        if isinstance(value, str) and value.strip():
            return _normalize_auth_provider(value)

    session_claims = token_data.get("session_claims")
    if isinstance(session_claims, dict):
        for key in ("strategy", "auth_type", "sign_in_strategy"):
            value = session_claims.get(key)
            if isinstance(value, str) and value.strip():
                return _normalize_auth_provider(value)

    for account in _iter_external_accounts(clerk_user):
        if isinstance(account, dict):
            candidate = account.get("provider") or account.get("strategy")
        else:
            candidate = getattr(account, "provider", None) or getattr(account, "strategy", None)
        if isinstance(candidate, str) and candidate.strip():
            return _normalize_auth_provider(candidate)

    return _normalize_auth_provider(None)


@dataclass
class ProjectApiKeySubject:
    project: Project
    api_key: ProjectApiKey
    token: str


async def get_project_api_subject(
    request: Request,
    conn: asyncpg.Connection = Depends(get_db),
) -> ProjectApiKeySubject:
    """Authenticate an API key supplied via Authorization: Bearer header."""

    token = _extract_bearer_token(request)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing API key",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        parsed = parse_api_key(token)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid API key format",
            headers={"WWW-Authenticate": "Bearer"},
        )

    record = await ProjectApiKeyRepository.fetch_by_prefix(conn, parsed.prefix)
    if not record:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid API key",
            headers={"WWW-Authenticate": "Bearer"},
        )

    record_dict = dict(record)
    metadata = record_dict.get("metadata")
    if isinstance(metadata, str):
        try:
            record_dict["metadata"] = json.loads(metadata)
        except json.JSONDecodeError:
            record_dict["metadata"] = {}
    elif metadata is None:
        record_dict["metadata"] = {}

    status_value: str = record_dict["status"]
    expires_at: Optional[datetime] = record_dict["expires_at"]

    if status_value.lower() != "active":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="API key is not active",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if expires_at is not None and expires_at < datetime.now(UTC):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="API key expired",
            headers={"WWW-Authenticate": "Bearer"},
        )

    secret_hash = bytes(record["secret_hash"])
    salt = bytes(record["salt"])

    if not verify_secret(parsed.secret, salt, secret_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid API key",
            headers={"WWW-Authenticate": "Bearer"},
        )

    project = await ProjectRepository.get_project_by_id(conn, record_dict["project_id"])
    if not project:
        logger.error("API key %s references missing project %s", record["id"], record["project_id"])
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid API key",
            headers={"WWW-Authenticate": "Bearer"},
        )

    api_key = ProjectApiKey(
        id=record_dict["id"],
        project_id=record_dict["project_id"],
        created_by=record_dict["created_by"],
        name=record_dict["name"],
        prefix=record_dict["prefix"],
        status=status_value,
        scopes=list(record_dict["scopes"] or []),
        metadata=record_dict["metadata"] or {},
        created_at=record_dict["created_at"],
        last_used_at=record_dict["last_used_at"],
        expires_at=expires_at,
    )

    try:
        await ProjectApiKeyRepository.mark_used(conn, api_key.id)
    except Exception:
        logger.warning("Failed to update last_used_at for API key %s", api_key.id, exc_info=True)

    return ProjectApiKeySubject(project=project, api_key=api_key, token=token)

async def verify_clerk_token(request: Request) -> Dict[str, Any]:
    """Verify Clerk JWT token from request.

    - Uses networkless verification when `CLERK_JWT_KEY` is provided (intended for JWT templates).
    - Falls back to network-based verification if networkless check reports not signed in.
    - Honors development bypass via `DISABLE_AUTH_FOR_TESTING=true`.
    """
    
    # Development bypass
    if os.getenv("DISABLE_AUTH_FOR_TESTING") == "true":
        logger.warning("Authentication bypassed for development testing")
        return {
            "sub": "dev-user-clerk-id",
            "email": "dev@example.com",
            "username": "dev-user"
        }
    
    # Debug: Check if we have authorization header
    auth_header = request.headers.get("authorization")
    logger.info(f"Auth header present: {bool(auth_header)}")
    
    if not auth_header:
        logger.error("No authorization header found")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authorization header missing. Please provide Bearer token."
        )
    
    try:
        # Configure authentication options
        authorized_parties = [
            item.strip()
            for item in os.getenv(
                "CLERK_AUTHORIZED_PARTIES", "http://localhost:3000"
            ).split(",")
            if item.strip()
        ]
        logger.info(f"Authorized parties: {authorized_parties}")

        # If dev bypass is enabled and client is using mock token, short-circuit
        if os.getenv("DISABLE_AUTH_FOR_TESTING") == "true" and auth_header and auth_header.strip().endswith("mock-dev-token"):
            logger.warning("Development bypass active with mock-dev-token header")
            return {
                "sub": "dev-user-clerk-id",
                "email": "dev@example.com",
                "username": "dev-user"
            }

        # Prefer networkless verification if jwt_key is set (JWT template tokens)
        options = AuthenticateRequestOptions(authorized_parties=authorized_parties)
        used_networkless = False
        if CLERK_JWT_KEY:
            options.jwt_key = CLERK_JWT_KEY
            used_networkless = True
            logger.info("Using networkless JWT verification")
        else:
            logger.info("Using network-based verification (no CLERK_JWT_KEY)")

        # First attempt
        request_state = clerk.authenticate_request(request, options)

        # Fallback: if networkless says not signed in, try network verification once
        if used_networkless and not request_state.is_signed_in:
            logger.warning("Networkless verification reported unsigned; retrying with network-based verification")
            options_network = AuthenticateRequestOptions(authorized_parties=authorized_parties)
            request_state = clerk.authenticate_request(request, options_network)

        if not request_state.is_signed_in:
            logger.error("Request state indicates user not signed in")
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Not authenticated"
            )

        logger.info(f"Authentication successful for user: {request_state.payload.get('sub', 'unknown')}")
        return request_state.payload
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Authentication error: {e}")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Authentication error: {str(e)}",
        )

def _should_sync_user(user: User) -> bool:
    """Check if user data should be synced (older than 24 hours)"""
    if not user.updated_at:
        return True
    return datetime.now(UTC) - user.updated_at > timedelta(hours=24)

async def _create_user_from_token(
    token_data: Dict[str, Any], clerk_user_id: str, conn: asyncpg.Connection
) -> User:
    """Create user with minimal data from token, fallback if Clerk API fails"""
    try:
        # Try to fetch full user details from Clerk API
        clerk_user = clerk.users.get(user_id=clerk_user_id)

        # Extract email with preference for the primary email address.
        email: Optional[str] = None
        email_records = getattr(clerk_user, "email_addresses", None)
        if email_records:
            if isinstance(email_records, dict):
                candidates = email_records.get("data") or email_records.get("items") or []
            else:
                candidates = email_records

            primary_id = getattr(clerk_user, "primary_email_address_id", None)
            for record in candidates:
                record_email = (
                    record.get("email_address")
                    if isinstance(record, dict)
                    else getattr(record, "email_address", None)
                )
                record_id = (
                    record.get("id") if isinstance(record, dict) else getattr(record, "id", None)
                )
                if record_email:
                    email = record_email
                    if primary_id and record_id == primary_id:
                        break

        email = email or token_data.get("email") or token_data.get("email_address")
        if not email:
            email = f"{clerk_user_id}@users.clerk"

        username = getattr(clerk_user, "username", None) or (
            email.split("@")[0] if email else None
        )

        full_name = getattr(clerk_user, "full_name", None)
        display_name = " ".join(
            part
            for part in (
                getattr(clerk_user, "first_name", None),
                getattr(clerk_user, "last_name", None),
            )
            if part
        ).strip()
        if not display_name:
            display_name = full_name or username or email.split("@")[0]

        auth_provider = _determine_auth_provider(token_data, clerk_user)

        # Create new user with full data
        user_data = UserCreate(
            clerk_user_id=clerk_user_id,
            email=email,
            username=username,
            display_name=display_name,
            avatar_url=clerk_user.profile_image_url,
            auth_provider=auth_provider,
        )
        user = await UserRepository.create(conn, user_data)
    except Exception as e:
        logger.warning(f"Failed to fetch user from Clerk API: {e}")
        # Fallback: create with minimal data from token
        auth_provider = _determine_auth_provider(token_data)
        email_fallback = (
            token_data.get("email")
            or token_data.get("email_address")
            or f"{clerk_user_id}@users.clerk"
        )
        username_fallback = (
            token_data.get("username")
            or (email_fallback.split("@")[0] if email_fallback else None)
            or f"user_{clerk_user_id[:8]}"
        )
        display_name_fallback = (
            token_data.get("display_name")
            or token_data.get("name")
            or username_fallback
        )
        user_data = UserCreate(
            clerk_user_id=clerk_user_id,
            email=email_fallback,
            username=username_fallback,
            display_name=display_name_fallback,
            auth_provider=auth_provider,
        )
        user = await UserRepository.create(conn, user_data)

    return user

async def _sync_user_data(
    clerk_user_id: str, user: User, conn: asyncpg.Connection
) -> User:
    """Sync user data from Clerk API if stale"""
    try:
        clerk_user = clerk.users.get(user_id=clerk_user_id)

        updates = {}

        # Check for updates
        if clerk_user.email_addresses:
            new_email = clerk_user.email_addresses[0].email_address
            if user.email != new_email:
                updates["email"] = new_email

        if clerk_user.username and user.username != clerk_user.username:
            updates["username"] = clerk_user.username

        if (
            clerk_user.profile_image_url
            and user.avatar_url != clerk_user.profile_image_url
        ):
            updates["avatar_url"] = clerk_user.profile_image_url

        new_display_name = (
            f"{clerk_user.first_name or ''} {clerk_user.last_name or ''}".strip()
        )
        if new_display_name and user.display_name != new_display_name:
            updates["display_name"] = new_display_name

        new_provider = _determine_auth_provider({}, clerk_user)
        if new_provider and new_provider != user.auth_provider:
            updates["auth_provider"] = new_provider

        if updates:
            from .models.user import UserUpdate
            updated_user = await UserRepository.update_by_clerk_id(
                conn, clerk_user_id, UserUpdate(**updates)
            )
            return updated_user or user
    except Exception as e:
        logger.warning(f"Failed to sync user data from Clerk: {e}")
        # If API call fails, continue with existing user data
        pass

    return user

async def get_or_create_user(
    token_data: Dict[str, Any], conn: asyncpg.Connection
) -> User:
    """Get or create user with optimized JIT sync"""
    clerk_user_id = token_data.get("sub")
    if not clerk_user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token: missing user ID",
        )

    # Check if user exists
    user = await UserRepository.get_by_clerk_id(conn, clerk_user_id)

    if not user:
        # Create new user - for dev bypass, create with minimal data
        if os.getenv("DISABLE_AUTH_FOR_TESTING") == "true":
            user_data = UserCreate(
                clerk_user_id=clerk_user_id,
                email=token_data.get("email", "dev@example.com"),
                username=token_data.get("username", "dev-user"),
                display_name="Development User",
                auth_provider="development"
            )
            user = await UserRepository.create(conn, user_data)
        else:
            user = await _create_user_from_token(token_data, clerk_user_id, conn)
    else:
        # Only sync if user data is stale (> 24 hours old) and not in dev mode
        if not os.getenv("DISABLE_AUTH_FOR_TESTING") == "true" and _should_sync_user(user):
            user = await _sync_user_data(clerk_user_id, user, conn)

    return user

async def get_current_user(
    request: Request,
    conn: asyncpg.Connection = Depends(get_db)
) -> User:
    """Get current authenticated user, with debug timing recorded on request.state."""
    import time as _t
    t0 = _t.perf_counter()
    token_data = await verify_clerk_token(request)
    user = await get_or_create_user(token_data, conn)
    try:
        setattr(request.state, 'em_auth_ms', (_t.perf_counter() - t0) * 1000)
    except Exception:
        pass
    return user

# Optional: Dependency for optional authentication
async def get_current_user_optional(
    request: Request, 
    conn: asyncpg.Connection = Depends(get_db)
) -> Optional[User]:
    """Get current user if authenticated, otherwise None"""
    try:
        token_data = await verify_clerk_token(request)
        return await get_or_create_user(token_data, conn)
    except Exception:
        return None
