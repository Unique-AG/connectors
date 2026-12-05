# mcp-scaffold-commit: f85551d102fc, timestamp: 2026-12-02T09:36:28+00:00

import asyncio

from cryptography.fernet import Fernet
from pydantic import SecretStr
from sqlalchemy import text

from morningstar_mcp.persistence import AuthStoreSettings
from morningstar_mcp.persistence import Persistence
from morningstar_mcp.persistence import SqlAuthStore
from morningstar_mcp.shared import AuthStore
from morningstar_mcp.shared import IssuedToken
from morningstar_mcp.shared import PendingSignIn
from morningstar_mcp.shared import UpstreamToken
from morningstar_mcp.shared import UserSignIn


def sign_in(username: str, *, password: str | None, token: str = "token") -> UserSignIn:
    return UserSignIn(
        username=username,
        password=None if password is None else SecretStr(password),
        token=UpstreamToken(value=SecretStr(token), expires_at=3600),
    )


def pending(request_id: str, *, expires_at: float) -> PendingSignIn:
    return PendingSignIn(
        request_id=request_id,
        client_id="client",
        scopes="",
        code_challenge="challenge",
        redirect_uri="http://localhost:6274/callback",
        redirect_uri_provided_explicitly=True,
        state=None,
        resource=None,
        expires_at=expires_at,
    )


async def purge(
    store: AuthStore,
    *,
    now: float,
    keep_passwords: bool = True,
    unused_clients_before: float = 0,
    idle_clients_before: float = 0,
) -> None:
    await store.purge_expired(
        now=now,
        failed_sign_ins_before=5,
        sign_ins_before=5,
        unused_clients_before=unused_clients_before,
        idle_clients_before=idle_clients_before,
        keep_passwords=keep_passwords,
    )


def with_new_key(persistence: Persistence) -> SqlAuthStore:
    return SqlAuthStore(
        persistence.database,
        AuthStoreSettings(encryption_key=SecretStr(Fernet.generate_key().decode())),
    )


async def save_tokens(
    store: AuthStore, token: IssuedToken, *, access_hash: str, refresh_hash: str, now: float
) -> None:
    """Issues `token` the one way a family starts: as the exchange of a code of its own, which
    expires at `now`.
    """
    request_id, code = f"request-{access_hash}", f"code-{access_hash}"
    await store.save_pending_sign_in(
        pending(request_id, expires_at=now).model_copy(update={"client_id": token.client_id})
    )
    await store.complete_sign_in(
        request_id, code=code, subject=token.subject, code_expires_at=now, now=now
    )
    assert await store.exchange_authorization_code(
        code, token, access_hash=access_hash, refresh_hash=refresh_hash, now=now
    )


async def raw_rows(persistence: Persistence) -> str:
    async with persistence.database() as session:
        credentials = (await session.execute(text("SELECT * FROM mcp_auth_credentials"))).all()
        failed = (await session.execute(text("SELECT * FROM mcp_auth_failed_sign_ins"))).all()
    return repr([*credentials, *failed])


async def test_the_username_token_and_password_are_kept_encrypted_and_read_back(
    persistence: Persistence,
) -> None:
    subject = await persistence.auth.save_sign_in(
        sign_in("ada@example.com", password="s3cret", token="token-of-ada"), now=0
    )
    await persistence.auth.reserve_sign_in_attempt("ada@example.com", now=0, since=0, limit=10)

    kept = await persistence.auth.get_sign_in(subject)
    stored = await raw_rows(persistence)

    assert kept is not None
    assert kept.username == "ada@example.com"
    assert kept.password is not None
    assert kept.password.get_secret_value() == "s3cret"
    assert (kept.token.value.get_secret_value(), kept.token.expires_at) == ("token-of-ada", 3600)
    for secret in ["ada@example.com", "s3cret", "token-of-ada"]:
        assert secret not in stored


async def test_a_sign_in_without_a_password_keeps_none(persistence: Persistence) -> None:
    subject = await persistence.auth.save_sign_in(sign_in("ada", password=None), now=0)

    kept = await persistence.auth.get_sign_in(subject)

    assert kept is not None
    assert kept.password is None


async def test_signing_in_again_keeps_the_subject_and_the_new_token(
    persistence: Persistence,
) -> None:
    first = await persistence.auth.save_sign_in(sign_in("ada", password=None, token="old"), now=0)
    again = await persistence.auth.save_sign_in(sign_in("ada", password=None, token="new"), now=0)
    other = await persistence.auth.save_sign_in(sign_in("grace", password=None), now=0)

    kept = await persistence.auth.get_sign_in(again)

    assert again == first
    assert other != first
    assert kept is not None
    assert kept.token.value.get_secret_value() == "new"


async def test_a_new_encryption_key_makes_the_old_sign_ins_unreadable(
    persistence: Persistence,
) -> None:
    subject = await persistence.auth.save_sign_in(sign_in("ada", password="s3cret"), now=0)
    rotated = with_new_key(persistence)

    assert await rotated.get_sign_in(subject) is None


async def test_a_pending_sign_in_completes_once(persistence: Persistence) -> None:
    ada = await persistence.auth.save_sign_in(sign_in("ada", password=None), now=0)
    await persistence.auth.save_client(client_id="client", registration="{}", now=0)
    await persistence.auth.save_pending_sign_in(pending("request", expires_at=100))

    first = await persistence.auth.complete_sign_in(
        "request", code="code", subject=ada, code_expires_at=100, now=10
    )
    second = await persistence.auth.complete_sign_in(
        "request", code="other", subject=ada, code_expires_at=100, now=10
    )

    exchanged = await persistence.auth.exchange_authorization_code(
        "code",
        issued(ada, refresh_token_expires_at=100),
        access_hash="a",
        refresh_hash="r",
        now=10,
    )
    again = await persistence.auth.exchange_authorization_code(
        "code",
        issued(ada, refresh_token_expires_at=100).model_copy(update={"id": "again"}),
        access_hash="a2",
        refresh_hash="r2",
        now=10,
    )

    assert first is not None
    assert second is None
    assert (exchanged, again) == (True, False)
    assert await persistence.auth.get_token_by_access_hash("a2") is None


async def test_a_replayed_code_revokes_the_tokens_its_first_exchange_issued(
    persistence: Persistence,
) -> None:
    store = persistence.auth
    ada = await store.save_sign_in(sign_in("ada", password=None), now=0)
    await store.save_client(client_id="client", registration="{}", now=0)
    await store.save_pending_sign_in(pending("request", expires_at=100))
    await store.complete_sign_in("request", code="code", subject=ada, code_expires_at=100, now=0)
    first_tokens = issued(ada, refresh_token_expires_at=100)
    assert await store.exchange_authorization_code(
        "code", first_tokens, access_hash="a", refresh_hash="r", now=10
    )

    replayed = await store.exchange_authorization_code(
        "code",
        first_tokens.model_copy(update={"id": "replay", "family_id": "family-of-replay"}),
        access_hash="a-replay",
        refresh_hash="r-replay",
        now=20,
    )

    token = await store.get_token_by_access_hash("a")
    assert not replayed
    assert token is not None
    assert token.revoked_at == 20


async def test_purging_drops_what_expired_and_keeps_the_rest(persistence: Persistence) -> None:
    await persistence.auth.save_client(client_id="client", registration="{}", now=0)
    await persistence.auth.save_pending_sign_in(pending("stale", expires_at=5))
    await persistence.auth.save_pending_sign_in(pending("live", expires_at=100))
    await persistence.auth.reserve_sign_in_attempt("ada", now=1, since=0, limit=1)

    await purge(persistence.auth, now=10)

    assert await persistence.auth.get_pending_sign_in("stale", now=0) is None
    assert await persistence.auth.get_pending_sign_in("live", now=10) is not None
    assert await persistence.auth.reserve_sign_in_attempt("ada", now=10, since=0, limit=1)


def issued(subject: str, *, refresh_token_expires_at: float) -> IssuedToken:
    """Ids short enough for Postgres's `String(36)`, whatever the subject."""
    return IssuedToken(
        id=f"token-{subject[:24]}",
        family_id=f"family-{subject[:24]}",
        client_id="client",
        scopes="",
        resource=None,
        subject=subject,
        access_token_expires_at=refresh_token_expires_at,
        refresh_token_expires_at=refresh_token_expires_at,
    )


async def test_purging_deletes_the_sign_ins_no_live_token_or_code_acts_for(
    persistence: Persistence,
) -> None:
    store = persistence.auth
    await store.save_client(client_id="client", registration="{}", now=0)
    unused = await store.save_sign_in(sign_in("unused", password="s3cret"), now=0)
    expired = await store.save_sign_in(sign_in("expired", password="s3cret"), now=0)
    with_token = await store.save_sign_in(sign_in("with-token", password="s3cret"), now=0)
    with_code = await store.save_sign_in(sign_in("with-code", password="s3cret"), now=0)
    just_saved = await store.save_sign_in(sign_in("just-saved", password="s3cret"), now=8)
    await save_tokens(
        store,
        issued(expired, refresh_token_expires_at=9),
        access_hash="a1",
        refresh_hash="r1",
        now=0,
    )
    await save_tokens(
        store,
        issued(with_token, refresh_token_expires_at=100),
        access_hash="a2",
        refresh_hash="r2",
        now=0,
    )
    await store.save_pending_sign_in(pending("request", expires_at=100))
    await store.complete_sign_in(
        "request", code="code", subject=with_code, code_expires_at=100, now=0
    )

    await purge(store, now=10)

    assert await store.get_sign_in(unused) is None
    assert await store.get_sign_in(expired) is None
    assert await store.get_sign_in(with_token) is not None
    assert await store.get_sign_in(with_code) is not None
    assert await store.get_sign_in(just_saved) is not None


async def test_revoking_a_subject_revokes_its_tokens_and_deletes_its_sign_in(
    persistence: Persistence,
) -> None:
    store = persistence.auth
    await store.save_client(client_id="client", registration="{}", now=0)
    subject = await store.save_sign_in(sign_in("ada", password="s3cret"), now=0)
    await save_tokens(
        store,
        issued(subject, refresh_token_expires_at=100),
        access_hash="a",
        refresh_hash="r",
        now=0,
    )

    await store.revoke_subject(subject, now=10)

    token = await store.get_token_by_access_hash("a")
    assert token is not None
    assert token.revoked_at == 10
    assert await store.get_sign_in(subject) is None


async def test_purging_signs_out_the_users_another_key_sealed(persistence: Persistence) -> None:
    store = persistence.auth
    await store.save_client(client_id="client", registration="{}", now=0)
    old = await store.save_sign_in(sign_in("ada", password=None), now=0)
    await save_tokens(
        store, issued(old, refresh_token_expires_at=100), access_hash="a", refresh_hash="r", now=0
    )
    rotated = with_new_key(persistence)
    new = await rotated.save_sign_in(sign_in("ada", password=None), now=8)

    await purge(rotated, now=10)

    assert await store.get_token_by_access_hash("a") is None
    assert await store.get_sign_in(old) is None
    assert await rotated.get_sign_in(new) is not None


async def test_purging_without_kept_passwords_signs_out_the_users_with_one(
    persistence: Persistence,
) -> None:
    store = persistence.auth
    await store.save_client(client_id="client", registration="{}", now=0)
    with_password = await store.save_sign_in(sign_in("ada", password="s3cret"), now=0)
    without = await store.save_sign_in(sign_in("grace", password=None), now=0)
    for subject in (with_password, without):
        await save_tokens(
            store,
            issued(subject, refresh_token_expires_at=100),
            access_hash=f"a-{subject}",
            refresh_hash=f"r-{subject}",
            now=0,
        )

    await purge(store, now=10, keep_passwords=False)

    kept = await store.get_token_by_access_hash(f"a-{without}")
    assert await store.get_token_by_access_hash(f"a-{with_password}") is None
    assert kept is not None
    assert kept.revoked_at is None
    assert await store.get_sign_in(with_password) is None
    assert await store.get_sign_in(without) is not None


async def test_attempts_stop_counting_at_the_limit_until_one_is_discarded(
    persistence: Persistence,
) -> None:
    store = persistence.auth
    first = await store.reserve_sign_in_attempt("ada", now=1, since=0, limit=2)
    second = await store.reserve_sign_in_attempt("ada", now=2, since=0, limit=2)
    refused = await store.reserve_sign_in_attempt("ada", now=3, since=0, limit=2)
    assert first is not None
    assert second is not None
    await store.discard_sign_in_attempt(second)

    assert refused is None
    assert await store.reserve_sign_in_attempt("ada", now=4, since=0, limit=2) is not None
    assert await store.reserve_sign_in_attempt("grace", now=4, since=0, limit=2) is not None


async def test_a_burst_of_attempts_lets_the_limit_through(persistence: Persistence) -> None:
    attempts = await asyncio.gather(
        *(
            persistence.auth.reserve_sign_in_attempt("ada", now=1, since=0, limit=3)
            for _ in range(8)
        )
    )

    assert sum(attempt is not None for attempt in attempts) == 3


async def test_rotating_replaces_the_pair_once(persistence: Persistence) -> None:
    store = persistence.auth
    ada = await store.save_sign_in(sign_in("ada", password=None), now=0)
    await store.save_client(client_id="client", registration="{}", now=0)
    replaced = issued(ada, refresh_token_expires_at=100)
    await save_tokens(store, replaced, access_hash="a1", refresh_hash="r1", now=0)
    first = issued(ada, refresh_token_expires_at=200).model_copy(update={"id": "next"})
    second = issued(ada, refresh_token_expires_at=200).model_copy(update={"id": "racer"})

    rotated = await store.rotate_tokens(
        replaced.id, first, access_hash="a2", refresh_hash="r2", now=10
    )
    raced = await store.rotate_tokens(
        replaced.id, second, access_hash="a3", refresh_hash="r3", now=11
    )

    old = await store.get_token_by_access_hash("a1")
    assert (rotated, raced) == (True, False)
    assert old is not None
    assert old.revoked_at == 10
    assert await store.get_token_by_access_hash("a2") is not None
    assert await store.get_token_by_access_hash("a3") is None


async def test_renewing_a_sign_in_that_was_signed_out_keeps_nothing(
    persistence: Persistence,
) -> None:
    store = persistence.auth
    subject = await store.save_sign_in(sign_in("ada", password="s3cret", token="old"), now=0)
    renewed = await store.renew_sign_in(
        subject,
        sign_in("ada", password="s3cret", token="new"),
        replacing=sign_in("ada", password=None, token="old").token,
        now=5,
    )
    kept = await store.get_sign_in(subject)
    await store.revoke_subject(subject, now=6)

    after_sign_out = await store.renew_sign_in(
        subject,
        sign_in("ada", password="s3cret", token="newer"),
        replacing=sign_in("ada", password=None, token="new").token,
        now=7,
    )

    assert renewed
    assert kept is not None
    assert kept.token.value.get_secret_value() == "new"
    assert not after_sign_out
    assert await store.get_sign_in(subject) is None


async def test_purging_deletes_the_clients_nobody_uses(persistence: Persistence) -> None:
    store = persistence.auth
    ada = await store.save_sign_in(sign_in("ada", password=None), now=0)
    grace = await store.save_sign_in(sign_in("grace", password=None), now=0)
    for client_id in ["never-used", "idle", "in-use", "pending"]:
        await store.save_client(client_id=client_id, registration="{}", now=0)
    await save_tokens(
        store,
        issued(ada, refresh_token_expires_at=1).model_copy(update={"client_id": "idle"}),
        access_hash="a-idle",
        refresh_hash="r-idle",
        now=1,
    )
    await save_tokens(
        store,
        issued(grace, refresh_token_expires_at=100).model_copy(update={"client_id": "in-use"}),
        access_hash="a-in-use",
        refresh_hash="r-in-use",
        now=1,
    )
    await store.save_pending_sign_in(
        pending("request", expires_at=100).model_copy(update={"client_id": "pending"})
    )
    await store.save_client(client_id="too-new", registration="{}", now=9)

    await purge(store, now=10, unused_clients_before=5, idle_clients_before=5)

    kept = [
        client_id
        for client_id in ["never-used", "too-new", "idle", "in-use", "pending"]
        if await store.get_client(client_id) is not None
    ]
    assert kept == ["too-new", "in-use", "pending"]


async def test_a_renewal_leaves_a_sign_in_saved_since_it_started(persistence: Persistence) -> None:
    store = persistence.auth
    subject = await store.save_sign_in(sign_in("ada", password="old-password", token="old"), now=0)
    again = await store.save_sign_in(sign_in("ada", password="new-password", token="again"), now=1)

    renewed = await store.renew_sign_in(
        subject,
        sign_in("ada", password="old-password", token="renewed"),
        replacing=sign_in("ada", password=None, token="old").token,
        now=2,
    )

    kept = await store.get_sign_in(again)
    assert not renewed
    assert kept is not None
    assert kept.token.value.get_secret_value() == "again"
    assert kept.password is not None
    assert kept.password.get_secret_value() == "new-password"


async def test_a_sign_out_for_a_refused_token_leaves_a_sign_in_made_since(
    persistence: Persistence,
) -> None:
    store = persistence.auth
    await store.save_client(client_id="client", registration="{}", now=0)
    subject = await store.save_sign_in(sign_in("ada", password=None, token="refused"), now=0)
    await save_tokens(
        store,
        issued(subject, refresh_token_expires_at=100),
        access_hash="a",
        refresh_hash="r",
        now=0,
    )
    await store.save_sign_in(sign_in("ada", password=None, token="new"), now=1)

    stale = await store.revoke_subject(
        subject, now=2, holding=sign_in("ada", password=None, token="refused").token
    )
    current = await store.revoke_subject(
        subject, now=3, holding=sign_in("ada", password=None, token="new").token
    )

    assert (stale, current) == (False, True)
    token = await store.get_token_by_access_hash("a")
    assert token is not None
    assert token.revoked_at == 3


async def test_a_code_exchanged_after_its_user_signed_out_issues_nothing(
    persistence: Persistence,
) -> None:
    store = persistence.auth
    await store.save_client(client_id="client", registration="{}", now=0)
    subject = await store.save_sign_in(sign_in("ada", password=None), now=0)
    await save_tokens(
        store,
        issued(subject, refresh_token_expires_at=100),
        access_hash="a1",
        refresh_hash="r1",
        now=0,
    )
    await store.save_pending_sign_in(pending("request", expires_at=100))
    await store.complete_sign_in(
        "request", code="code", subject=subject, code_expires_at=100, now=0
    )
    await store.revoke_subject(subject, now=1)

    exchanged = await store.exchange_authorization_code(
        "code",
        issued(subject, refresh_token_expires_at=100).model_copy(update={"id": "from-code"}),
        access_hash="a2",
        refresh_hash="r2",
        now=2,
    )

    assert not exchanged
    assert await store.get_token_by_access_hash("a2") is None


async def test_a_sign_out_for_an_ended_token_leaves_a_sign_in_that_lasts(
    persistence: Persistence,
) -> None:
    store = persistence.auth
    lasting = await store.save_sign_in(sign_in("ada", password=None), now=0)
    ended = await store.save_sign_in(sign_in("grace", password=None), now=0)

    kept = await store.revoke_subject(lasting, now=1, unless_lasting_past=3000)
    signed_out = await store.revoke_subject(ended, now=1, unless_lasting_past=4000)

    assert (kept, signed_out) == (False, True)
    assert await store.get_sign_in(lasting) is not None
    assert await store.get_sign_in(ended) is None
