from collections.abc import Mapping
import logging
import os
from typing import cast

from fastmcp.dependencies import CurrentContext
from fastmcp.dependencies import Depends
from fastmcp.exceptions import ToolError
from fastmcp.server.context import Context
from fastmcp.server.dependencies import get_access_token
import httpx
from mcp_configs import ElicitationSettings
from unique_mcp.meta.keys import MetaKeys
from unique_mcp.unique_injectors import get_request_meta
from unique_mcp.unique_injectors import get_unique_userinfo

from space_config_mcp.persistence import Persistence
from space_config_mcp.upstream import Upstream

_LOG = logging.getLogger(__name__)

_CLAIM_USER_ID = "sub"
_CLAIM_COMPANY_ID = "urn:zitadel:iam:user:resourceowner:id"


def get_upstream(ctx: Context = CurrentContext()) -> Upstream:
    return cast(Upstream, ctx.lifespan_context["upstream"])


def get_persistence(ctx: Context = CurrentContext()) -> Persistence:
    return cast(Persistence, ctx.lifespan_context["persistence"])


def get_elicitation(ctx: Context = CurrentContext()) -> ElicitationSettings:
    return cast(ElicitationSettings, ctx.lifespan_context["elicitation"])


def _auth_configured() -> bool:
    """True when Zitadel sign-in is configured, so a request without a token is not expected."""
    return bool(os.environ.get("ZITADEL_BASE_URL"))


def _dev_fallback_allowed() -> bool:
    return os.environ.get("ALLOW_EPHEMERAL_OAUTH_STORAGE", "").lower() == "true"


def _text(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


async def get_caller() -> tuple[str, str]:
    """Resolve `(user_id, company_id)` for the current request.

    A signed-in request is the user and company its token names. The request metadata is never
    used for them, because the caller sets it, and every API call is made as the user returned
    here. Without a token, which only happens on loopback during local development, the metadata
    and then `UNIQUE_AUTH_USER_ID` / `UNIQUE_AUTH_COMPANY_ID` stand in.
    """
    token = get_access_token()
    if token is not None:
        return await _caller_named_by(token.claims)
    if _auth_configured():
        raise ToolError("Sign-in is required.")
    return _caller_without_sign_in()


async def _caller_named_by(claims: Mapping[str, object]) -> tuple[str, str]:
    user_id = _text(claims.get(_CLAIM_USER_ID))
    company_id = _text(claims.get(_CLAIM_COMPANY_ID))
    named = (user_id, company_id) if user_id and company_id else await _named_by_userinfo()
    if named is None:
        raise ToolError("Cannot tell who is calling from the sign-in token.")
    _warn_if_metadata_names_someone_else(named)
    return named


async def _named_by_userinfo() -> tuple[str, str] | None:
    try:
        info = await get_unique_userinfo()
    except httpx.HTTPError, ValueError:
        _LOG.warning("Could not read the signed-in user from the identity provider", exc_info=True)
        return None
    return (info.user_id, info.company_id) if info is not None else None


def _warn_if_metadata_names_someone_else(named: tuple[str, str]) -> None:
    meta = get_request_meta() or {}
    claimed = (_text(meta.get(MetaKeys.USER_ID)), _text(meta.get(MetaKeys.COMPANY_ID)))
    if any(value is not None and value != own for value, own in zip(claimed, named, strict=True)):
        _LOG.warning(
            "Request metadata names a different user or company than the sign-in token. "
            "The token's is used"
        )


def _caller_without_sign_in() -> tuple[str, str]:
    meta = get_request_meta() or {}
    user_id = _text(meta.get(MetaKeys.USER_ID))
    company_id = _text(meta.get(MetaKeys.COMPANY_ID))
    if user_id and company_id:
        return user_id, company_id
    if _dev_fallback_allowed():
        user_id = os.environ.get("UNIQUE_AUTH_USER_ID")
        company_id = os.environ.get("UNIQUE_AUTH_COMPANY_ID")
        if user_id and company_id:
            return user_id, company_id
    raise ToolError(
        "Cannot resolve caller identity. Set UNIQUE_AUTH_USER_ID and UNIQUE_AUTH_COMPANY_ID "
        "with ALLOW_EPHEMERAL_OAUTH_STORAGE=true, or sign in."
    )


async def get_space_id(
    caller: tuple[str, str] = Depends(get_caller),
    upstream: Upstream = Depends(get_upstream),
) -> str:
    """Resolve the calling space's assistant ID from request metadata.

    The Unique platform injects the assistant ID into every tool call's metadata. For a signed-in
    request the space is then checked to exist and be readable for the user the token names, so a
    made-up ID reaches nothing. Without sign-in, `UNIQUE_AUTH_ASSISTANT_ID` stands in when the
    metadata has none.
    """
    signed_in = get_access_token() is not None or _auth_configured()
    meta = get_request_meta() or {}
    space_id = _text(meta.get(MetaKeys.ASSISTANT_ID))
    if space_id is not None:
        if signed_in:
            user_id, company_id = caller
            try:
                await upstream.get_space(user_id, company_id, space_id)
            except Exception as exc:
                raise ToolError("Space not found or not accessible.") from exc
        return space_id
    if not signed_in and _dev_fallback_allowed():
        fallback = os.environ.get("UNIQUE_AUTH_ASSISTANT_ID")
        if fallback:
            return fallback
    raise ToolError(
        "Cannot resolve space ID. The platform sends it with every tool call. For local "
        "development set UNIQUE_AUTH_ASSISTANT_ID with ALLOW_EPHEMERAL_OAUTH_STORAGE=true."
    )
