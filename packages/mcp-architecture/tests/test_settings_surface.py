import importlib
import json
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import cast

import pytest

from mcp_architecture.settings_surface import (
    SNAPSHOT,
    settings_surface,
    settings_surface_changes,
    settings_surface_findings,
)

SETTINGS = (
    "from typing import Literal\n\n"
    "from pydantic import AliasChoices, Field, SecretStr\n"
    "from pydantic_settings import BaseSettings, SettingsConfigDict\n\n\n"
    "class DepotSettings(BaseSettings):\n"
    "    model_config = SettingsConfigDict(env_prefix='DEPOT_')\n"
    "    url: str\n"
    "    api_key: SecretStr = SecretStr('hunter2')\n"
    "    admin_token: str = 'hunter3'\n"
    "    mode: Literal['fast', 'safe'] = 'safe'\n"
    "    retries: int | None = None\n"
    "    region: str = Field(\n"
    "        default='eu', validation_alias=AliasChoices('depot_region', 'AWS_REGION')\n"
    "    )\n"
)


def surface(**fields: dict[str, object]) -> str:
    """A recorded surface of one class whose fields are `fields`."""
    return json.dumps({"depot.Settings": fields})


def field(
    variable: str, *, type: str = "str", required: bool = False, default: object = None
) -> dict[str, object]:
    return {"variables": [variable], "type": type, "required": required, "default": default}


def recorded_fields(package: str) -> dict[str, dict[str, object]]:
    classes = cast(dict[str, dict[str, dict[str, object]]], json.loads(settings_surface(package)))
    return classes["depot.settings.DepotSettings"]


@pytest.fixture
def depot(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    package = tmp_path / "src" / "depot"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("")
    (package / "settings.py").write_text(SETTINGS)
    (package / "main.py").write_text("from depot.settings import DepotSettings\n")
    (tmp_path / "tests").mkdir()
    monkeypatch.setattr(sys, "path", [str(tmp_path / "src"), *sys.path])
    importlib.invalidate_caches()
    yield tmp_path
    for name in [name for name in sys.modules if name.partition(".")[0] == "depot"]:
        del sys.modules[name]


@pytest.mark.usefixtures("depot")
def test_records_each_variable_with_its_prefix_and_aliases() -> None:
    fields = recorded_fields("depot")

    assert fields["url"]["variables"] == ["DEPOT_URL"]
    assert fields["region"]["variables"] == ["DEPOT_REGION", "AWS_REGION"]


@pytest.mark.usefixtures("depot")
def test_records_type_requirement_and_default() -> None:
    fields = recorded_fields("depot")

    assert fields["url"] | {"variables": None} == {
        "variables": None,
        "type": "str",
        "required": True,
        "default": None,
    }
    assert fields["mode"]["type"] == "Literal['fast', 'safe']"
    assert fields["mode"]["default"] == "safe"
    assert fields["retries"]["type"] == "int | None"


@pytest.mark.usefixtures("depot")
def test_never_records_a_secret_by_value() -> None:
    recorded = settings_surface("depot")
    fields = recorded_fields("depot")

    assert fields["api_key"]["default"] == "<secret>"
    assert fields["admin_token"]["default"] == "<secret>"
    assert "hunter" not in recorded


def test_an_unchanged_surface_passes_after_recording(depot: Path) -> None:
    assert settings_surface_findings(depot, "depot", update=True) == []

    assert settings_surface_findings(depot, "depot", update=False) == []


def test_a_missing_snapshot_is_a_finding(depot: Path) -> None:
    assert settings_surface_findings(depot, "depot", update=False) == [
        f"{SNAPSHOT} is missing. Run `uv run poe surface`."
    ]


def test_a_new_required_variable_is_breaking_and_names_the_deploy_files(depot: Path) -> None:
    (depot / SNAPSHOT).write_text(surface())

    [finding] = settings_surface_findings(depot, "depot", update=False)

    assert "BREAKING" in finding
    assert "DEPOT_URL" in finding
    assert "`deploy/helm-charts`" in finding
    assert ".env.example" in finding
    assert "deploy guide" in finding


def test_a_new_optional_variable_is_not_breaking() -> None:
    changes = settings_surface_changes(surface(), surface(extra=field("DEPOT_EXTRA")))

    assert changes == ["DEPOT_EXTRA (depot.Settings) is a new optional variable"]


def test_a_removed_variable_is_breaking() -> None:
    changes = settings_surface_changes(surface(old=field("DEPOT_OLD")), surface())

    assert [change.startswith("breaking: DEPOT_OLD") for change in changes] == [True]


def test_a_renamed_variable_is_breaking() -> None:
    changes = settings_surface_changes(
        surface(old=field("DEPOT_OLD")), surface(new=field("DEPOT_NEW"))
    )

    assert changes[0].startswith("breaking: DEPOT_OLD")
    assert changes[1] == "DEPOT_NEW (depot.Settings) is a new optional variable"


def test_a_changed_type_is_breaking() -> None:
    changes = settings_surface_changes(
        surface(port=field("DEPOT_PORT", type="str")),
        surface(port=field("DEPOT_PORT", type="int")),
    )

    assert changes == ["breaking: DEPOT_PORT (depot.Settings) changed type from str to int"]


def test_an_optional_variable_that_becomes_required_is_breaking() -> None:
    changes = settings_surface_changes(
        surface(port=field("DEPOT_PORT", default=1)),
        surface(port=field("DEPOT_PORT", required=True)),
    )

    assert changes == ["breaking: DEPOT_PORT (depot.Settings) became required"]


def test_a_changed_default_is_not_breaking() -> None:
    changes = settings_surface_changes(
        surface(port=field("DEPOT_PORT", default=1)),
        surface(port=field("DEPOT_PORT", default=2)),
    )

    assert changes == ["DEPOT_PORT (depot.Settings) default changed from 1 to 2"]


def test_a_class_that_moves_is_no_change() -> None:
    moved = json.dumps(
        {"depot.other.Settings": json.loads(surface(a=field("DEPOT_A")))["depot.Settings"]}
    )

    assert settings_surface_changes(surface(a=field("DEPOT_A")), moved) == []


def test_a_default_that_depends_on_the_machine_is_recorded_the_same_everywhere(
    depot: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (depot / "src" / "depot" / "settings.py").write_text(
        "import tempfile\nfrom pathlib import Path\n\n"
        "from pydantic_settings import BaseSettings\n\n\n"
        "class DirSettings(BaseSettings):\n"
        "    download_dir: Path = Path(tempfile.gettempdir()) / 'x'\n"
        "    tools: frozenset[str] = frozenset({'b', 'a', 'c'})\n"
    )
    (depot / "src" / "depot" / "main.py").write_text("from depot.settings import DirSettings\n")
    monkeypatch.setattr("tempfile.gettempdir", lambda: "/somewhere/else")

    fields = cast(dict[str, dict[str, dict[str, object]]], json.loads(settings_surface("depot")))[
        "depot.settings.DirSettings"
    ]

    assert fields["download_dir"]["default"] == "<temp dir>/x"
    assert fields["tools"]["default"] == ["a", "b", "c"]
