# mcp-scaffold-commit: f85551d102fc, timestamp: 2026-12-02T09:36:28+00:00

import hashlib
import hmac
from typing import ClassVar
import uuid

from cryptography.fernet import Fernet
from cryptography.fernet import InvalidToken
from mcp_configs import shared_config
from pydantic import BaseModel
from pydantic import Field
from pydantic import SecretStr
from pydantic import ValidationError
from pydantic_settings import BaseSettings
from pydantic_settings import SettingsConfigDict
from sqlalchemy import and_
from sqlalchemy import ColumnElement
from sqlalchemy import delete
from sqlalchemy import func
from sqlalchemy import or_
from sqlalchemy import select
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased
from sqlalchemy.orm.exc import StaleDataError

from morningstar_mcp.persistence.auth.tables import AuthorizationCodeRow
from morningstar_mcp.persistence.auth.tables import ClientRow
from morningstar_mcp.persistence.auth.tables import CredentialRow
from morningstar_mcp.persistence.auth.tables import FailedSignInRow
from morningstar_mcp.persistence.auth.tables import PendingSignInRow
from morningstar_mcp.persistence.auth.tables import TokenRow
from morningstar_mcp.persistence.database import Database
from morningstar_mcp.shared import IssuedCode
from morningstar_mcp.shared import IssuedToken
from morningstar_mcp.shared import KeyedLocks
from morningstar_mcp.shared import PendingSignIn
from morningstar_mcp.shared import RegisteredClient
from morningstar_mcp.shared import UpstreamToken
from morningstar_mcp.shared import UserSignIn


class AuthStoreSettings(BaseSettings):
    model_config: ClassVar[SettingsConfigDict] = shared_config("MCP_AUTH_")

    # A Fernet key, as `cryptography.fernet.Fernet.generate_key()` makes. A new key makes every
    # stored sign-in unreadable, so every user signs in again.
    encryption_key: SecretStr = Field(min_length=1)


class _Sealed(BaseModel):
    """What `CredentialRow.sealed` encrypts. Plain strings, since a `SecretStr` dumps as stars."""

    username: str
    password: str | None
    token: str
    token_expires_at: float


class SqlAuthStore:
    """The `AuthStore` contract of `shared`, over the MCP's database. A user's username, upstream
    token and any password are encrypted with the settings' key, and found by a keyed hash of the
    username. Our own tokens are kept as hashes by the caller.
    """

    def __init__(self, database: Database, settings: AuthStoreSettings) -> None:
        key = settings.encryption_key.get_secret_value().encode()
        self._database: Database = database
        self._fernet: Fernet = Fernet(key)
        self._digest_key: bytes = hashlib.sha256(b"username-digest:" + key).digest()
        self._key_id: str = hashlib.sha256(b"key-id:" + key).hexdigest()[:16]
        self._attempts: KeyedLocks = KeyedLocks()

    async def save_client(self, *, client_id: str, registration: str, now: float) -> None:
        async with self._database.begin() as session:
            session.add(ClientRow(client_id=client_id, registration=registration, created_at=now))

    async def get_client(self, client_id: str) -> RegisteredClient | None:
        async with self._database() as session:
            row = await session.get(ClientRow, client_id)
        return None if row is None else RegisteredClient.model_validate(row)

    async def save_pending_sign_in(self, pending: PendingSignIn) -> None:
        async with self._database.begin() as session:
            session.add(
                PendingSignInRow(
                    request_id=pending.request_id,
                    client_id=pending.client_id,
                    scopes=pending.scopes,
                    code_challenge=pending.code_challenge,
                    redirect_uri=pending.redirect_uri,
                    redirect_uri_provided_explicitly=pending.redirect_uri_provided_explicitly,
                    state=pending.state,
                    resource=pending.resource,
                    expires_at=pending.expires_at,
                )
            )

    async def get_pending_sign_in(self, request_id: str, *, now: float) -> PendingSignIn | None:
        async with self._database() as session:
            row = await session.get(PendingSignInRow, request_id)
        if row is None or row.expires_at < now:
            return None
        return PendingSignIn.model_validate(row)

    async def complete_sign_in(
        self, request_id: str, *, code: str, subject: str, code_expires_at: float, now: float
    ) -> PendingSignIn | None:
        async with self._database.begin() as session:
            pending = await session.scalar(
                delete(PendingSignInRow)
                .where(
                    PendingSignInRow.request_id == request_id, PendingSignInRow.expires_at >= now
                )
                .returning(PendingSignInRow)
            )
            if pending is None:
                return None
            session.add(
                AuthorizationCodeRow(
                    code=code,
                    client_id=pending.client_id,
                    scopes=pending.scopes,
                    code_challenge=pending.code_challenge,
                    redirect_uri=pending.redirect_uri,
                    redirect_uri_provided_explicitly=pending.redirect_uri_provided_explicitly,
                    resource=pending.resource,
                    subject=subject,
                    expires_at=code_expires_at,
                )
            )
            return PendingSignIn.model_validate(pending)

    async def get_authorization_code(
        self, code: str, *, client_id: str, now: float
    ) -> IssuedCode | None:
        async with self._database() as session:
            row = await session.get(AuthorizationCodeRow, code)
        if row is None or row.client_id != client_id or row.expires_at < now:
            return None
        return IssuedCode.model_validate(row)

    async def exchange_authorization_code(
        self, code: str, token: IssuedToken, *, access_hash: str, refresh_hash: str, now: float
    ) -> bool:
        async with self._database.begin() as session:
            taken = await session.scalar(
                update(AuthorizationCodeRow)
                .where(
                    AuthorizationCodeRow.code == code,
                    AuthorizationCodeRow.client_id == token.client_id,
                    AuthorizationCodeRow.expires_at >= now,
                    AuthorizationCodeRow.family_id.is_(None),
                )
                .values(family_id=token.family_id)
                .returning(AuthorizationCodeRow.code)
            )
            if taken is not None:
                if await self._locked_sign_in(session, token.subject) is None:
                    # Signed out since the exchange began: the code is spent, and nothing issued.
                    return False
                await _add_tokens(
                    session, token, access_hash=access_hash, refresh_hash=refresh_hash, now=now
                )
                return True
            replayed = await session.scalar(
                select(AuthorizationCodeRow.family_id).where(
                    AuthorizationCodeRow.code == code,
                    AuthorizationCodeRow.client_id == token.client_id,
                )
            )
            if replayed is not None:
                await _revoke(session, TokenRow.family_id == replayed, now=now)
        return False

    async def rotate_tokens(
        self,
        replaced_id: str,
        token: IssuedToken,
        *,
        access_hash: str,
        refresh_hash: str,
        now: float,
    ) -> bool:
        async with self._database.begin() as session:
            revoked = await session.scalar(
                update(TokenRow)
                .where(TokenRow.id == replaced_id, TokenRow.revoked_at.is_(None))
                .values(revoked_at=now)
                .returning(TokenRow.id)
            )
            if revoked is None or await self._locked_sign_in(session, token.subject) is None:
                return False
            await _add_tokens(
                session, token, access_hash=access_hash, refresh_hash=refresh_hash, now=now
            )
        return True

    async def get_token_by_access_hash(self, access_hash: str) -> IssuedToken | None:
        async with self._database() as session:
            row = await session.scalar(
                select(TokenRow).where(TokenRow.access_token_hash == access_hash)
            )
        return None if row is None else IssuedToken.model_validate(row)

    async def get_token_by_refresh_hash(self, refresh_hash: str) -> IssuedToken | None:
        async with self._database() as session:
            row = await session.scalar(
                select(TokenRow).where(TokenRow.refresh_token_hash == refresh_hash)
            )
        return None if row is None else IssuedToken.model_validate(row)

    async def revoke_family(self, family_id: str, *, now: float) -> None:
        async with self._database.begin() as session:
            await _revoke(session, TokenRow.family_id == family_id, now=now)

    async def revoke_subject(
        self,
        subject: str,
        *,
        now: float,
        holding: UpstreamToken | None = None,
        unless_lasting_past: float | None = None,
    ) -> bool:
        async with self._database.begin() as session:
            # Tokens, then the sign-in, as a refresh locks them. With the sign-in locked, no
            # exchange or refresh adds a token that the revocation below misses.
            live = and_(TokenRow.subject == subject, TokenRow.revoked_at.is_(None))
            await session.execute(select(TokenRow.id).where(live).with_for_update())
            kept = await self._locked_sign_in(session, subject)
            if kept is not None and (
                (holding is not None and kept.token != holding)
                or (unless_lasting_past is not None and kept.token.expires_at > unless_lasting_past)
            ):
                return False
            await _revoke(session, TokenRow.subject == subject, now=now)
            await session.execute(delete(CredentialRow).where(CredentialRow.id == subject))
        return True

    async def save_sign_in(self, sign_in: UserSignIn, *, now: float) -> str:
        encrypted = self._seal(sign_in)
        digest = self._digest(sign_in.username)
        has_password = sign_in.password is not None
        try:
            return await self._upsert_sign_in(digest, encrypted, has_password=has_password, now=now)
        except IntegrityError, StaleDataError:
            # Another first sign-in of the same username inserted the row in between, or the
            # purge deleted it.
            return await self._upsert_sign_in(digest, encrypted, has_password=has_password, now=now)

    async def _upsert_sign_in(
        self, digest: str, encrypted: str, *, has_password: bool, now: float
    ) -> str:
        async with self._database.begin() as session:
            row = await session.scalar(
                select(CredentialRow).where(CredentialRow.username_digest == digest)
            )
            if row is None:
                row = CredentialRow(id=str(uuid.uuid4()), username_digest=digest)
                session.add(row)
            row.sealed = encrypted
            row.key_id = self._key_id
            row.has_password = has_password
            row.updated_at = now
            return row.id

    async def renew_sign_in(
        self, subject: str, sign_in: UserSignIn, *, replacing: UpstreamToken, now: float
    ) -> bool:
        async with self._database.begin() as session:
            row = await session.scalar(
                select(CredentialRow).where(CredentialRow.id == subject).with_for_update()
            )
            kept = None if row is None else self._unsealed(row)
            if row is None or kept is None or kept.token != replacing:
                return False
            row.sealed = self._seal(sign_in)
            row.key_id = self._key_id
            row.has_password = sign_in.password is not None
            row.updated_at = now
        return True

    async def get_sign_in(self, subject: str) -> UserSignIn | None:
        async with self._database() as session:
            row = await session.get(CredentialRow, subject)
        return None if row is None else self._unsealed(row)

    async def _locked_sign_in(self, session: AsyncSession, subject: str) -> UserSignIn | None:
        """What is kept for `subject`, locked until `session` ends, so no sign-out or sign-in
        changes it meanwhile.
        """
        row = await session.scalar(
            select(CredentialRow).where(CredentialRow.id == subject).with_for_update()
        )
        return None if row is None else self._unsealed(row)

    def _unsealed(self, row: CredentialRow) -> UserSignIn | None:
        try:
            sealed = _Sealed.model_validate_json(self._fernet.decrypt(row.sealed.encode()))
        except InvalidToken, ValidationError:
            return None
        return UserSignIn(
            username=sealed.username,
            password=None if sealed.password is None else SecretStr(sealed.password),
            token=UpstreamToken(value=SecretStr(sealed.token), expires_at=sealed.token_expires_at),
        )

    def _seal(self, sign_in: UserSignIn) -> str:
        sealed = _Sealed(
            username=sign_in.username,
            password=None if sign_in.password is None else sign_in.password.get_secret_value(),
            token=sign_in.token.value.get_secret_value(),
            token_expires_at=sign_in.token.expires_at,
        )
        return self._fernet.encrypt(sealed.model_dump_json().encode()).decode()

    def _digest(self, username: str) -> str:
        return hmac.new(self._digest_key, username.encode(), hashlib.sha256).hexdigest()

    async def reserve_sign_in_attempt(
        self, username: str, *, now: float, since: float, limit: int
    ) -> str | None:
        # Committed before counting: of attempts made at once, the last to commit counts every
        # other one, so no more than `limit` of them pass. The lock takes this process's
        # attempts one at a time, so a burst of them is not refused whole.
        attempt_id = str(uuid.uuid4())
        digest = self._digest(username)
        async with self._attempts(digest):
            async with self._database.begin() as session:
                session.add(FailedSignInRow(id=attempt_id, username_digest=digest, at=now))
            async with self._database() as session:
                count = await session.scalar(
                    select(func.count())
                    .select_from(FailedSignInRow)
                    .where(FailedSignInRow.username_digest == digest, FailedSignInRow.at >= since)
                )
            if (count or 0) > limit:
                await self.discard_sign_in_attempt(attempt_id)
                return None
        return attempt_id

    async def discard_sign_in_attempt(self, attempt_id: str) -> None:
        async with self._database.begin() as session:
            await session.execute(delete(FailedSignInRow).where(FailedSignInRow.id == attempt_id))

    async def clear_failed_sign_ins(self, username: str) -> None:
        async with self._database.begin() as session:
            await session.execute(
                delete(FailedSignInRow).where(
                    FailedSignInRow.username_digest == self._digest(username)
                )
            )

    async def purge_expired(
        self,
        *,
        now: float,
        failed_sign_ins_before: float,
        sign_ins_before: float,
        unused_clients_before: float,
        idle_clients_before: float,
        keep_passwords: bool,
    ) -> None:
        unusable_when: list[ColumnElement[bool]] = [CredentialRow.key_id != self._key_id]
        if not keep_passwords:
            unusable_when.append(CredentialRow.has_password.is_(True))
        unusable = select(CredentialRow.id).where(or_(*unusable_when))
        live = aliased(TokenRow)
        family_is_live = (
            select(live.id)
            .where(
                live.family_id == TokenRow.family_id,
                live.revoked_at.is_(None),
                live.refresh_token_expires_at >= now,
            )
            .exists()
        )
        has_live_token = (
            select(TokenRow.id)
            .where(
                TokenRow.subject == CredentialRow.id,
                TokenRow.revoked_at.is_(None),
                TokenRow.refresh_token_expires_at >= now,
            )
            .exists()
        )
        has_live_code = (
            select(AuthorizationCodeRow.code)
            .where(
                AuthorizationCodeRow.subject == CredentialRow.id,
                AuthorizationCodeRow.expires_at >= now,
            )
            .exists()
        )
        client_in_use = or_(
            select(TokenRow.id).where(TokenRow.client_id == ClientRow.client_id).exists(),
            select(AuthorizationCodeRow.code)
            .where(AuthorizationCodeRow.client_id == ClientRow.client_id)
            .exists(),
            select(PendingSignInRow.request_id)
            .where(PendingSignInRow.client_id == ClientRow.client_id)
            .exists(),
        )
        client_unused = or_(
            and_(ClientRow.last_used_at.is_(None), ClientRow.created_at < unused_clients_before),
            ClientRow.last_used_at < idle_clients_before,
        )
        signed_out = and_(TokenRow.subject.in_(unusable), TokenRow.revoked_at.is_(None))
        async with self._database.begin() as session:
            # As in `revoke_subject`: tokens, then the sign-ins, so no exchange or refresh adds a
            # token for a user this purge signs out that the update below misses.
            await session.execute(select(TokenRow.id).where(signed_out).with_for_update())
            await session.execute(
                select(CredentialRow.id).where(or_(*unusable_when)).with_for_update()
            )
            await session.execute(update(TokenRow).where(signed_out).values(revoked_at=now))
            await session.execute(delete(CredentialRow).where(CredentialRow.id.in_(unusable)))
            await session.execute(delete(PendingSignInRow).where(PendingSignInRow.expires_at < now))
            await session.execute(
                delete(AuthorizationCodeRow).where(AuthorizationCodeRow.expires_at < now)
            )
            await session.execute(delete(TokenRow).where(~family_is_live))
            await session.execute(
                delete(FailedSignInRow).where(FailedSignInRow.at < failed_sign_ins_before)
            )
            await session.execute(
                delete(CredentialRow).where(
                    CredentialRow.updated_at < sign_ins_before, ~has_live_token, ~has_live_code
                )
            )
            await session.execute(delete(ClientRow).where(client_unused, ~client_in_use))


async def _revoke(session: AsyncSession, tokens: ColumnElement[bool], *, now: float) -> None:
    """Revokes the live `tokens`, the successor of a refresh that commits meanwhile too. Locking
    them first waits for that refresh, which holds the pair it replaces, and the update after
    the lock then sees its successor: a single update reads the tokens from before it began.
    """
    live = and_(tokens, TokenRow.revoked_at.is_(None))
    await session.execute(select(TokenRow.id).where(live).with_for_update())
    await session.execute(update(TokenRow).where(live).values(revoked_at=now))


async def _add_tokens(
    session: AsyncSession, token: IssuedToken, *, access_hash: str, refresh_hash: str, now: float
) -> None:
    session.add(
        TokenRow(
            id=token.id,
            family_id=token.family_id,
            access_token_hash=access_hash,
            refresh_token_hash=refresh_hash,
            client_id=token.client_id,
            scopes=token.scopes,
            resource=token.resource,
            subject=token.subject,
            access_token_expires_at=token.access_token_expires_at,
            refresh_token_expires_at=token.refresh_token_expires_at,
            revoked_at=token.revoked_at,
        )
    )
    await session.execute(
        update(ClientRow).where(ClientRow.client_id == token.client_id).values(last_used_at=now)
    )
