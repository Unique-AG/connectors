# mcp-scaffold-commit: f85551d102fc, timestamp: 2026-12-02T09:36:28+00:00

"""What the sign-in's layers agree on. `persistence` implements `AuthStore`, `upstream` swaps
`UpstreamCredentials` for an `UpstreamToken`, and `mcp/auth` connects the two without either
knowing the other.

Every time is seconds since the epoch, and scopes are one space-separated string, so a store can
keep them in plain columns.
"""

from collections.abc import Awaitable, Callable
from typing import ClassVar, Protocol, runtime_checkable

from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import SecretStr


class UpstreamCredentials(BaseModel):
    """What a user types on the sign-in page, which the upstream swaps for a token."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True)

    username: str
    password: SecretStr


class UpstreamToken(BaseModel):
    """A bearer token the upstream issued, and when it stops working."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True)

    value: SecretStr
    expires_at: float


class UserSignIn(BaseModel):
    """What the store keeps for one user: their latest upstream token, and their password only
    where the MCP is set to keep it, so it can fetch the next token without them.
    """

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True)

    username: str
    password: SecretStr | None
    token: UpstreamToken


# Called with a token the upstream refused: the token to retry with, or None when there is none.
type RenewToken = Callable[[UpstreamToken], Awaitable[UpstreamToken | None]]
# Called with a token the upstream refused though it was renewed for the request: signs out the
# user the request acts for, unless they signed in again since.
type SignOut = Callable[[UpstreamToken], Awaitable[None]]


class RegisteredClient(BaseModel):
    """A client that registered itself, its registration kept as the JSON it sent."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, from_attributes=True)

    client_id: str
    registration: str


class PendingSignIn(BaseModel):
    """An authorization request waiting for its user to sign in on the login page."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, from_attributes=True)

    request_id: str
    client_id: str
    scopes: str
    code_challenge: str
    redirect_uri: str
    redirect_uri_provided_explicitly: bool
    state: str | None
    resource: str | None
    expires_at: float


class IssuedCode(BaseModel):
    """A one-time code the client exchanges for its first tokens, issued to `subject`."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, from_attributes=True)

    code: str
    client_id: str
    scopes: str
    code_challenge: str
    redirect_uri: str
    redirect_uri_provided_explicitly: bool
    resource: str | None
    subject: str
    expires_at: float


class IssuedToken(BaseModel):
    """An access and refresh token pair, kept as hashes. Refreshing revokes the pair and issues
    the next one in the same family, so a reused refresh token can revoke them all.
    """

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, from_attributes=True)

    id: str
    family_id: str
    client_id: str
    scopes: str
    resource: str | None
    subject: str
    access_token_expires_at: float
    refresh_token_expires_at: float
    revoked_at: float | None = None


@runtime_checkable
class AuthStore(Protocol):
    """Everything the sign-in keeps. Each method is one transaction."""

    async def save_client(self, *, client_id: str, registration: str, now: float) -> None: ...

    async def get_client(self, client_id: str) -> RegisteredClient | None: ...

    async def save_pending_sign_in(self, pending: PendingSignIn) -> None: ...

    async def get_pending_sign_in(self, request_id: str, *, now: float) -> PendingSignIn | None:
        """None once it expired or a sign-in completed it."""
        ...

    async def complete_sign_in(
        self, request_id: str, *, code: str, subject: str, code_expires_at: float, now: float
    ) -> PendingSignIn | None:
        """Turns the pending sign-in into an authorization code for `subject`. None when it
        expired or another sign-in completed it first.
        """
        ...

    async def get_authorization_code(
        self, code: str, *, client_id: str, now: float
    ) -> IssuedCode | None: ...

    async def exchange_authorization_code(
        self, code: str, token: IssuedToken, *, access_hash: str, refresh_hash: str, now: float
    ) -> bool:
        """Takes the code of `token`'s client and saves `token`, the first pair of the family the
        exchange starts, in one transaction, so a replay that comes at once still finds the
        pair to revoke. False, saving nothing, when the code is gone, expired or was exchanged
        already, and then the family its first exchange started is revoked; or when the user
        was signed out meanwhile.
        """
        ...

    async def rotate_tokens(
        self,
        replaced_id: str,
        token: IssuedToken,
        *,
        access_hash: str,
        refresh_hash: str,
        now: float,
    ) -> bool:
        """Revokes the pair `replaced_id` and saves its successor in one transaction, so its family
        always holds a live pair. False, saving no successor, when it was revoked already, such
        as by a refresh that won a race, or the user was signed out meanwhile.
        """
        ...

    async def get_token_by_access_hash(self, access_hash: str) -> IssuedToken | None: ...

    async def get_token_by_refresh_hash(self, refresh_hash: str) -> IssuedToken | None: ...

    async def revoke_family(self, family_id: str, *, now: float) -> None: ...

    async def revoke_subject(
        self,
        subject: str,
        *,
        now: float,
        holding: UpstreamToken | None = None,
        unless_lasting_past: float | None = None,
    ) -> bool:
        """Revokes every token of `subject` and deletes what `save_sign_in` kept for them. False,
        changing nothing, when what is kept no longer holds `holding`, or holds a token that
        lasts past `unless_lasting_past`: they signed in again since.
        """
        ...

    async def save_sign_in(self, sign_in: UserSignIn, *, now: float) -> str:
        """Keeps what the user's calls need and returns their subject, the same each time the
        same username signs in.
        """
        ...

    async def renew_sign_in(
        self, subject: str, sign_in: UserSignIn, *, replacing: UpstreamToken, now: float
    ) -> bool:
        """Replaces what is kept for `subject`, if it still holds the token `replacing`. False,
        changing nothing, when they were signed out or signed in again meanwhile.
        """
        ...

    async def get_sign_in(self, subject: str) -> UserSignIn | None:
        """None when the user never signed in, or what was kept can no longer be read."""
        ...

    async def reserve_sign_in_attempt(
        self, username: str, *, now: float, since: float, limit: int
    ) -> str | None:
        """Counts an attempt to sign in as `username` before it is checked, so attempts made at
        once cannot all pass. Its id, or None when `limit` attempts since `since` count already.
        It counts as failed until `clear_failed_sign_ins` or `discard_sign_in_attempt`. Of the
        attempts one process makes at once, the first `limit` pass.
        """
        ...

    async def discard_sign_in_attempt(self, attempt_id: str) -> None:
        """Stops counting an attempt that said nothing about the password."""
        ...

    async def clear_failed_sign_ins(self, username: str) -> None: ...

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
        """Deletes the pending sign-ins, codes and token families that can no longer be used,
        the failed sign-ins too old to count, and each sign-in saved before `sign_ins_before`
        that no live token or code still acts for. Deletes each client with no token, code or
        pending sign-in that registered before `unused_clients_before` and never got a token,
        or last got one before `idle_clients_before`. Signs out each user whose sign-in another
        encryption key sealed, or that holds a password when `keep_passwords` is off.
        """
        ...
