from datetime import datetime
from datetime import UTC
import hashlib
import re

from pydantic import BaseModel
from pydantic import Field
from pydantic import TypeAdapter

from unique_workspace_mcp.contexts.memory.switch import memory_switch
from unique_workspace_mcp.contexts.memory.switch import MemorySwitch
from unique_workspace_mcp.upstream import ContextMemory
from unique_workspace_mcp.upstream import Upstream

_MEMORY = TypeAdapter(ContextMemory)
_FRONTMATTER = re.compile(r"^---\n(?:---|.*?\n---)[ \t]*(?:\n|\Z)", re.DOTALL)
_TURN_COUNT = re.compile(r"^turn_count:\s*(\d+)\s*$", re.MULTILINE)
_REFUSALS = {
    MemorySwitch.OFF_FOR_COMPANY: "Memory is switched off for the user's company.",
    MemorySwitch.OFF_BY_USER: "The user has switched memory off in their Unique settings.",
    MemorySwitch.UNAVAILABLE: "This server cannot tell whether memory is switched on.",
}


class UserMemoryError(Exception):
    """Why the memory was neither read nor changed."""


async def read_memory(upstream: Upstream) -> MemoryProfile:
    await _require_switched_on(upstream)
    return _profile(await _stored(upstream))


async def write_memory(upstream: Upstream, text: str, *, expected_version: str) -> MemoryProfile:
    """Replaces the whole profile, unless it changed since `expected_version` was read."""
    body = _body(text)
    if not body.startswith("## "):
        raise UserMemoryError("The profile must start with its first `## ` heading. Nothing saved.")
    await _require_switched_on(upstream)
    stored = await _stored(upstream)
    current = _profile(stored)
    if current.version != expected_version:
        raise UserMemoryError(
            "The memory changed since it was read. Read it again and repeat the change on the new "
            "text. Nothing saved."
        )
    if current.text == body:
        return current
    saved = await upstream.request(
        "PATCH",
        "/context-memory",
        _MEMORY,
        json={"document": _document(body, previous=stored, user_id=upstream.user.user_id)},
    )
    return _profile(saved.document)


async def _require_switched_on(upstream: Upstream) -> None:
    switch = await memory_switch(upstream)
    if switch is not MemorySwitch.ON:
        raise UserMemoryError(f"{_REFUSALS[switch]} Nothing was read or saved.")


async def _stored(upstream: Upstream) -> str:
    return (await upstream.request("GET", "/context-memory", _MEMORY)).document


def _profile(document: str) -> MemoryProfile:
    digest = hashlib.sha256(document.encode()).hexdigest()
    return MemoryProfile(text=_body(document), version=f"sha256:{digest[:16]}")


def _body(document: str) -> str:
    return _FRONTMATTER.sub("", document.replace("\r\n", "\n"), count=1).strip()


def _document(body: str, *, previous: str, user_id: str) -> str:
    """With the header Unique's own chat keeps on the profile."""
    header = _FRONTMATTER.match(previous.replace("\r\n", "\n"))
    turns = _TURN_COUNT.search(header.group()) if header else None
    return (
        "---\n"
        f"user_id: {user_id}\n"
        "schema_version: 1\n"
        f"last_updated: {datetime.now(UTC).isoformat(timespec='seconds')}\n"
        f"turn_count: {turns.group(1) if turns else 0}\n"
        "---\n\n"
        f"{body}\n"
    )


class MemoryProfile(BaseModel):
    """What Unique remembers about the user."""

    text: str = Field(description="The whole profile, as Markdown.")
    version: str = Field(description="For write_memory.")
