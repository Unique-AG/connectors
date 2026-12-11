"""The scenarios that a live run sends: every sidecar entry with a `live` key."""

import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import yaml

from scripts.qa.grade import Json, asks_of, steps_of, tools_of

SERVICE = Path(__file__).resolve().parents[2]
FEATURES = SERVICE / "features"
TOOLS = SERVICE / "src" / "office_365_mcp" / "tools"
LIVE_KEYS = frozenset({"ask", "asks", "answer", "verify", "judge", "persona", "samples"})
ANSWER_KEYS = frozenset({"has", "never"})
RUN_TAG = "{run}"
SHARED_TAG = "{shared}"
DEFAULT_PERSONA = "mia"
DEFAULT_SAMPLES = 3
_TITLE = re.compile(r"^\s*Scenario(?: Outline)?:\s*(?P<title>.+)$")
_TAGS = re.compile(r"@(uc-\d\d-\d\d)")


@dataclass(frozen=True)
class Scenario:
    id: str
    title: str
    entry: Json
    then: tuple[str, ...]

    @property
    def live(self) -> Json:
        value = self.entry.get("live")
        return value if isinstance(value, Mapping) else {}

    @property
    def asks(self) -> list[str]:
        return asks_of(self.entry)

    @property
    def persona(self) -> str:
        return str(self.live.get("persona", DEFAULT_PERSONA))

    @property
    def samples(self) -> int:
        value = self.live.get("samples", DEFAULT_SAMPLES)
        return value if isinstance(value, int) else DEFAULT_SAMPLES

    @property
    def tools(self) -> frozenset[str]:
        return frozenset(name for step in steps_of(self.entry) for name in tools_of(step))

    @property
    def writes(self) -> bool:
        return not self.tools <= read_only_tools()

    @property
    def needs_shared(self) -> bool:
        return any(SHARED_TAG in ask for ask in self.asks)

    def asks_for(self, run: str, shared: str = "") -> list[str]:
        return [ask.replace(RUN_TAG, run).replace(SHARED_TAG, shared) for ask in self.asks]


@cache
def read_only_tools() -> frozenset[str]:
    return frozenset(
        path.stem for path in TOOLS.glob("*.py") if "annotations=READ_ONLY" in path.read_text()
    )


def scenarios(features: Path = FEATURES) -> Iterator[Scenario]:
    for sidecar in sorted(features.glob("*.calls.yaml")):
        entries = yaml.safe_load(sidecar.read_text(encoding="utf-8")) or {}
        feature = sidecar.with_name(sidecar.name.removesuffix(".calls.yaml") + ".feature")
        titles, thens = _gherkin(feature)
        for scenario_id, entry in entries.items():
            if isinstance(entry, Mapping) and "live" in entry:
                yield Scenario(
                    scenario_id, titles.get(scenario_id, ""), entry, thens.get(scenario_id, ())
                )


def _gherkin(feature: Path) -> tuple[dict[str, str], dict[str, tuple[str, ...]]]:
    titles: dict[str, str] = {}
    thens: dict[str, list[str]] = {}
    tags: list[str] = []
    current: str | None = None
    in_then = False
    for line in feature.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped.startswith("@"):
            tags = _TAGS.findall(stripped) or tags
            continue
        if match := _TITLE.match(line):
            current = tags[0] if tags else None
            tags = []
            if current:
                titles[current] = match.group("title").strip()
                thens[current] = []
            in_then = False
            continue
        if current is None:
            continue
        word = stripped.split(" ", 1)[0]
        if word == "Then":
            in_then = True
        elif word in {"Given", "When"}:
            in_then = False
        if in_then and word in {"Then", "And", "But"}:
            thens[current].append(stripped)
    return titles, {key: tuple(value) for key, value in thens.items()}
