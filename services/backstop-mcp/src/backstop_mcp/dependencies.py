"""The cached providers tools and `create_app` resolve their collaborators from.

Releasing them is `teardown.close_singletons()`, which lives in its own module so it can import
the feature-owned providers without this one importing `features/` back.
"""

from functools import lru_cache

from fastmcp.dependencies import Depends
from key_value.aio.stores.memory import MemoryStore
from mcp_configs import ElicitationSettings, LoggingSettings
from mcp_elicitation import Elicitation
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from backstop_mcp.backstop_client import (
    BackstopClient,
    BackstopClientFactory,
    BackstopTransportSettings,
    RetrySettings,
)
from backstop_mcp.config import (
    ActivityHistoryConfig,
    AppConfig,
    AuthConfig,
    BackstopConfig,
    DatabaseConfig,
    EncryptionConfig,
    ProductInvestorsConfig,
    SearchConfig,
    TenantGuidanceConfig,
)
from backstop_mcp.db import create_engine, create_session_factory
from backstop_mcp.features.auth import (
    BackstopAuthContext,
    BackstopOAuthProvider,
    LoginThrottleConfig,
    load_key,
)


@lru_cache(maxsize=1)
def get_app_config() -> AppConfig:
    return AppConfig()


@lru_cache(maxsize=1)
def get_logging_settings() -> LoggingSettings:
    return LoggingSettings()


@lru_cache(maxsize=1)
def get_backstop_config() -> BackstopConfig:
    return BackstopConfig()


@lru_cache(maxsize=1)
def get_database_config() -> DatabaseConfig:
    return DatabaseConfig()


@lru_cache(maxsize=1)
def get_encryption_config() -> EncryptionConfig:
    return EncryptionConfig()


@lru_cache(maxsize=1)
def get_auth_config() -> AuthConfig:
    return AuthConfig()


@lru_cache(maxsize=1)
def get_activity_history_config() -> ActivityHistoryConfig:
    return ActivityHistoryConfig()


@lru_cache(maxsize=1)
def get_elicitation_settings() -> ElicitationSettings:
    return ElicitationSettings()


@lru_cache(maxsize=1)
def get_elicitation() -> Elicitation:
    # In memory: one replica, and without ELICITATION_REQUEST_STATE_KEYS only the process that
    # asked can take a 2026-07-28 answer anyway.
    return Elicitation(get_elicitation_settings(), store=MemoryStore())


@lru_cache(maxsize=1)
def get_product_investors_config() -> ProductInvestorsConfig:
    return ProductInvestorsConfig()


@lru_cache(maxsize=1)
def get_search_config() -> SearchConfig:
    return SearchConfig()


@lru_cache(maxsize=1)
def get_tenant_guidance_config() -> TenantGuidanceConfig:
    return TenantGuidanceConfig()


@lru_cache(maxsize=1)
def get_engine() -> AsyncEngine:
    return create_engine(get_database_config())


@lru_cache(maxsize=1)
def get_session_factory() -> async_sessionmaker[AsyncSession]:
    return create_session_factory(get_engine())


@lru_cache(maxsize=1)
def get_encryption_key() -> bytes:
    return load_key(get_encryption_config())


@lru_cache(maxsize=1)
def get_backstop_client_factory() -> BackstopClientFactory:
    factory = BackstopClientFactory(
        transport_settings(get_backstop_config()), retry_settings(get_backstop_config())
    )
    factory.attach_auth(
        BackstopAuthContext(
            session_factory=get_session_factory(),
            encryption_key=get_encryption_key(),
            # Deferred: get_auth_provider() needs this factory, so the hook looks the
            # provider up only when a mid-session 401 fires, after both caches are warm.
            revoke_tokens_for_subject=_revoke_subject_tokens,
        )
    )
    return factory


async def _revoke_subject_tokens(subject: str) -> None:
    await get_auth_provider().revoke_all_tokens_for_subject(subject)


@lru_cache(maxsize=1)
def get_auth_provider() -> BackstopOAuthProvider:
    config = get_app_config()
    auth_config = get_auth_config()
    return BackstopOAuthProvider(
        base_url=config.issuer,
        secure_cookies=config.public_base_url.scheme == "https",
        session_factory=get_session_factory(),
        encryption_key=get_encryption_key(),
        backstop_clients=get_backstop_client_factory(),
        throttle=LoginThrottleConfig(
            max_attempts=auth_config.login_max_attempts,
            window=auth_config.login_attempt_window,
        ),
        allowed_redirect_hosts=auth_config.allowed_redirect_hosts,
        allowed_redirect_schemes=auth_config.allowed_redirect_schemes,
    )


def get_backstop_client_for_current_caller(
    factory: BackstopClientFactory = Depends(get_backstop_client_factory),
) -> BackstopClient:
    """The shared client that authenticates as whoever the in-flight request belongs to.

    Hands back the factory's singleton rather than building one per call — the credential
    lookup happens inside the client, when a tool actually issues a request.
    """
    return factory.for_current_caller()


async def get_current_caller_username(
    factory: BackstopClientFactory = Depends(get_backstop_client_factory),
) -> str:
    """The in-flight caller's Backstop username.

    Uncached: username is per-caller, not a process singleton.
    """
    return await factory.current_caller_username()


def get_current_caller_subject(
    factory: BackstopClientFactory = Depends(get_backstop_client_factory),
) -> str | None:
    """The in-flight caller's MCP subject — our `backstop_credentials.user_id`.

    Already on the access token (`AccessToken.subject`). The opaque bearer string stays a
    random secret; this id is the claim `load_access_token` attaches after the hash lookup.
    """
    return factory.current_caller_subject()


def transport_settings(config: BackstopConfig) -> BackstopTransportSettings:
    """Translate the env-parsed Backstop config into the transport's own settings type.

    Field-for-field, and deliberately explicit rather than derived by reflection: adding a knob
    to `BackstopConfig` that the transport should see is then a visible edit here, and one it
    should *not* see (schema TTL) simply never appears.
    """
    return BackstopTransportSettings(
        base_url=config.base_url,
        default_timeout_seconds=config.default_timeout_seconds,
        reports_timeout_seconds=config.reports_timeout_seconds,
        max_concurrent_requests_per_user=config.max_concurrent_requests_per_user,
        default_page_size=config.default_page_size,
        report_page_size=config.report_page_size,
        page_limit_param=config.page_limit_param,
        page_offset_param=config.page_offset_param,
    )


def retry_settings(config: BackstopConfig) -> RetrySettings:
    return RetrySettings(
        max_attempts=config.max_retry_attempts, max_wait_ms=config.max_retry_wait_ms
    )
