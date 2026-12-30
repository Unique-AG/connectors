import hashlib
import re
import time
from typing import ClassVar
import unicodedata

from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import TypeAdapter

from unique_workspace_mcp.contexts.spaces.settings import SpaceSettings
from unique_workspace_mcp.upstream import SpaceInfo
from unique_workspace_mcp.upstream import SpacePage
from unique_workspace_mcp.upstream import UniqueUser
from unique_workspace_mcp.upstream import Upstream

TOOL_PREFIX = "ask_"
_PAGE = TypeAdapter(SpacePage)
_PAGE_SIZE = 1000
# Tool names may be 64 characters, and clients put a prefix of their own before them.
_LONGEST_SLUG = 32
_LONGEST_DESCRIPTION = 1000
_MOST_CACHED_USERS = 2000


class SpaceDirectory:
    """The spaces each user can open, kept for a short while: a client lists the tools often."""

    def __init__(self, settings: SpaceSettings) -> None:
        self._settings: SpaceSettings = settings
        self._kept: dict[tuple[str, str], _Kept] = {}

    async def spaces(self, upstream: Upstream, user: UniqueUser) -> list[Space]:
        """The user's spaces without the drafts, pinned ones first, then the last used."""
        kept = self._kept.get(_key(user))
        now = time.monotonic()
        if kept is not None and now - kept.at < self._settings.cache_seconds:
            return kept.spaces
        spaces = await _read_spaces(upstream)
        if len(self._kept) >= _MOST_CACHED_USERS:
            self._kept.clear()
        self._kept[_key(user)] = _Kept(at=now, spaces=spaces)
        return spaces

    async def offered(self, upstream: Upstream, user: UniqueUser) -> list[Space]:
        """The spaces that get a tool of their own."""
        return (await self.spaces(upstream, user))[: self._settings.max_tools]

    async def named(self, upstream: Upstream, user: UniqueUser, *, tool_name: str) -> Space | None:
        """The space behind a tool name. Any space the user can open, offered as a tool or not."""
        for _ in range(2):
            for space in await self.spaces(upstream, user):
                if space.tool_name == tool_name:
                    return space
            # Another replica can have listed a space this one has not read yet.
            _ = self._kept.pop(_key(user), None)
        return None


def _key(user: UniqueUser) -> tuple[str, str]:
    """Without the access token, which changes while the user stays the same."""
    return user.company_id, user.user_id


async def _read_spaces(upstream: Upstream) -> list[Space]:
    found: dict[str, SpaceInfo] = {}
    while True:
        page = await upstream.request(
            "GET", "/space", _PAGE, params={"take": _PAGE_SIZE, "skip": len(found)}
        )
        before = len(found)
        found |= {info.id: info for info in page.data}
        if len(page.data) < _PAGE_SIZE or len(found) == before:
            break
    ready = [info for info in found.values() if not info.is_draft]
    ready.sort(key=_rank)
    return [_space(info) for info in ready]


def _rank(info: SpaceInfo) -> tuple[bool, float, str]:
    used = info.last_used_at.timestamp() if info.last_used_at is not None else 0
    return not info.is_pinned, -used, info.name.casefold()


def _space(info: SpaceInfo) -> Space:
    name = info.title or info.name
    described = info.explanation or info.subtitle or ""
    return Space(
        id=info.id,
        name=name,
        description=" ".join(described.split())[:_LONGEST_DESCRIPTION],
        tool_name=_tool_name(info.id, name),
    )


def _tool_name(space_id: str, name: str) -> str:
    """Readable, and unique through the end, since two spaces can share a name. It changes when
    the space is renamed, never when others are.
    """
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    slug = re.sub(r"[^a-z0-9]+", "_", plain).strip("_")[:_LONGEST_SLUG].strip("_") or "space"
    return f"{TOOL_PREFIX}{slug}_{hashlib.sha256(space_id.encode()).hexdigest()[:8]}"


class Space(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True)

    id: str
    name: str
    description: str
    tool_name: str


class _Kept(BaseModel):
    at: float
    spaces: list[Space]
