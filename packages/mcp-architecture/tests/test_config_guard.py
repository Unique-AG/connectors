from pathlib import Path

import pytest

from mcp_architecture.config_guard import PYRIGHT_EXTENDS, RUFF_EXTEND, config_findings
from tests.kept_config import kept_pyproject

PACKAGE = "kiosk"
VENDOR_IGNORE = (
    '[tool.ruff.lint.per-file-ignores]\n"src/kiosk/upstream/generated/models.py" = ["N815"]\n'
)
ALLOW_VENDOR_IGNORE = (
    "[[tool.mcp-architecture.allow]]\n"
    'setting = "tool.ruff.lint.per-file-ignores"\n'
    'value = "src/kiosk/upstream/generated/models.py: N815"\n'
    'reason = "{reason}"\n'
)


def findings(root: Path, pyproject: str) -> list[str]:
    (root / "pyproject.toml").write_text(pyproject)
    return config_findings(root, PACKAGE)


def test_the_configuration_the_scaffold_writes_passes(tmp_path: Path) -> None:
    assert findings(tmp_path, kept_pyproject(PACKAGE)) == []


def test_a_pyright_environment_for_tests_may_use_private_names_only(tmp_path: Path) -> None:
    pyproject = kept_pyproject(PACKAGE).replace('root = "tests"', 'root = "src"')

    assert len(findings(tmp_path, pyproject)) == 1


def test_a_contract_order_is_not_a_difference(tmp_path: Path) -> None:
    marker = "[[tool.importlinter.contracts]]"
    header, *contracts = kept_pyproject(PACKAGE).split(marker)
    reordered = header + "".join(marker + contract for contract in reversed(contracts))

    assert findings(tmp_path, reordered) == []


@pytest.mark.parametrize(
    ("old", "new", "named"),
    [
        (f'extend = "{RUFF_EXTEND}"', 'extend = "other.toml"', "tool.ruff.extend"),
        (f'extends = "{PYRIGHT_EXTENDS}"', 'extends = "other.json"', "tool.basedpyright.extends"),
        ('include = ["src", "tests"]', 'include = ["src"]', "tool.basedpyright.include"),
        (
            'extends = "../../packages/mcp-architecture/src/mcp_architecture/type_check.json"\n',
            'extends = "../../packages/mcp-architecture/src/mcp_architecture/type_check.json"\n'
            'typeCheckingMode = "standard"\n',
            "tool.basedpyright.typeCheckingMode",
        ),
    ],
)
def test_a_changed_extension_or_mode_is_a_finding(
    tmp_path: Path, old: str, new: str, named: str
) -> None:
    result = findings(tmp_path, kept_pyproject(PACKAGE).replace(old, new))

    assert len(result) == 1
    assert result[0].startswith(named)


@pytest.mark.parametrize(
    ("extra", "named"),
    [
        ('ignore = ["D100"]\n', "tool.ruff.ignore"),
        ('extend-ignore = ["D100"]\n', "tool.ruff.extend-ignore"),
        ('select = ["E"]\n', "tool.ruff.select"),
        ('exclude = ["src/kiosk/legacy"]\n', "tool.ruff.exclude"),
        ("line-length = 120\n", "tool.ruff.line-length"),
        ('[tool.ruff.lint]\nignore = ["D100"]\n', "tool.ruff.lint.ignore"),
        ('[tool.ruff.lint]\nextend-ignore = ["D100"]\n', "tool.ruff.lint.extend-ignore"),
        ('[tool.ruff.lint]\nselect = ["E"]\n', "tool.ruff.lint.select"),
        (VENDOR_IGNORE, "tool.ruff.lint.per-file-ignores"),
        (
            '[tool.ruff.lint.extend-per-file-ignores]\n"tests/*" = ["ANN"]\n',
            "tool.ruff.lint.extend-per-file-ignores",
        ),
    ],
)
def test_a_ruff_table_that_loosens_the_style_is_a_finding(
    tmp_path: Path, extra: str, named: str
) -> None:
    pyproject = kept_pyproject(PACKAGE)
    head, tail = pyproject.split("\n[tool.basedpyright]", 1)
    if extra.startswith("["):
        result = findings(tmp_path, f"{head}\n{extra}\n[tool.basedpyright]{tail}")
    else:
        result = findings(tmp_path, f"{head}{extra}\n[tool.basedpyright]{tail}")

    assert len(result) == 1
    assert result[0].startswith(named)


@pytest.mark.parametrize(
    ("line", "named"),
    [
        ("reportAny = false", "tool.basedpyright.reportAny"),
        ('reportUnknownMemberType = "none"', "tool.basedpyright.reportUnknownMemberType"),
        ('reportMissingImports = "warning"', "tool.basedpyright.reportMissingImports"),
        ('ignore = ["src/kiosk/legacy"]', "tool.basedpyright.ignore"),
        ('exclude = ["src/kiosk/legacy"]', "tool.basedpyright.exclude"),
    ],
)
def test_a_basedpyright_table_that_loosens_the_check_is_a_finding(
    tmp_path: Path, line: str, named: str
) -> None:
    result = findings(tmp_path, kept_pyproject(PACKAGE).replace("include =", f"{line}\ninclude ="))

    assert len(result) == 1
    assert result[0].startswith(named)


def test_a_report_the_shared_check_turns_off_may_stay_off_or_be_raised(tmp_path: Path) -> None:
    pyproject = kept_pyproject(PACKAGE).replace(
        "include =",
        'reportUnusedCallResult = false\nreportImplicitStringConcatenation = "warning"\ninclude =',
    )

    assert findings(tmp_path, pyproject) == []


def test_an_environment_that_turns_a_report_down_is_a_finding(tmp_path: Path) -> None:
    pyproject = kept_pyproject(PACKAGE).replace(
        "reportPrivateUsage = false }", 'reportPrivateUsage = false, reportAny = "none" }'
    )

    result = findings(tmp_path, pyproject)

    assert len(result) == 1
    assert result[0].startswith("tool.basedpyright.executionEnvironments[tests].reportAny")


def test_a_dropped_contract_is_a_finding(tmp_path: Path) -> None:
    pyproject = kept_pyproject(PACKAGE).replace(
        "No package imports its siblings in a cycle", "Renamed"
    )

    result = findings(tmp_path, pyproject)

    assert len(result) == 2
    assert all(finding.startswith("tool.importlinter") for finding in result)


def test_an_ignored_import_is_a_finding(tmp_path: Path) -> None:
    pyproject = kept_pyproject(PACKAGE).replace(
        "[[tool.importlinter.contracts]]",
        '[[tool.importlinter.contracts]]\nignore_imports = ["kiosk.mcp -> kiosk.shared"]',
        1,
    )

    assert [finding.split(" ")[0] for finding in findings(tmp_path, pyproject)] == [
        "tool.importlinter"
    ]


def test_a_contract_of_the_mcps_own_is_a_finding(tmp_path: Path) -> None:
    own = (
        '\n[[tool.importlinter.contracts]]\nname = "Mine"\ntype = "forbidden"\n'
        'source_modules = ["kiosk.mcp"]\nforbidden_modules = ["requests"]\n'
    )

    result = findings(tmp_path, kept_pyproject(PACKAGE, own))

    assert len(result) == 1
    assert 'contract "Mine" is not one of the contracts every MCP keeps' in result[0]


def test_a_changed_root_package_is_a_finding(tmp_path: Path) -> None:
    pyproject = kept_pyproject(PACKAGE).replace(
        'root_package = "kiosk"', 'root_package = "kiosk.mcp"'
    )

    assert len(findings(tmp_path, pyproject)) == 1


def test_a_missing_importlinter_table_lists_every_contract(tmp_path: Path) -> None:
    pyproject = kept_pyproject(PACKAGE).split("[tool.importlinter]")[0]

    assert len(findings(tmp_path, pyproject)) > 1


@pytest.mark.parametrize("name", ["ruff.toml", ".ruff.toml", "pyrightconfig.json", ".importlinter"])
def test_a_config_file_beside_the_pyproject_is_a_finding(tmp_path: Path, name: str) -> None:
    (tmp_path / name).write_text("")

    result = findings(tmp_path, kept_pyproject(PACKAGE))

    assert len(result) == 1
    assert result[0].startswith("config file")


def test_a_nested_ruff_file_is_a_finding_but_not_one_in_the_venv(tmp_path: Path) -> None:
    (tmp_path / "src" / "kiosk").mkdir(parents=True)
    (tmp_path / "src" / "kiosk" / "ruff.toml").write_text("")
    (tmp_path / ".venv" / "lib").mkdir(parents=True)
    (tmp_path / ".venv" / "lib" / "ruff.toml").write_text("")

    result = findings(tmp_path, kept_pyproject(PACKAGE))

    assert len(result) == 1
    assert "src/kiosk/ruff.toml" in result[0]


def test_a_basedpyright_baseline_is_a_finding(tmp_path: Path) -> None:
    (tmp_path / ".basedpyright").mkdir()
    (tmp_path / ".basedpyright" / "baseline.json").write_text("{}")

    assert len(findings(tmp_path, kept_pyproject(PACKAGE))) == 1


def test_a_difference_with_an_allow_entry_and_a_reason_passes(tmp_path: Path) -> None:
    extra = "\n" + ALLOW_VENDOR_IGNORE.format(reason="Generated from the vendor's spec.")
    pyproject = kept_pyproject(PACKAGE, extra).replace(
        "\n[tool.basedpyright]", f"\n{VENDOR_IGNORE}\n[tool.basedpyright]", 1
    )

    assert findings(tmp_path, pyproject) == []


def test_an_allow_entry_without_a_reason_is_a_finding(tmp_path: Path) -> None:
    extra = "\n" + ALLOW_VENDOR_IGNORE.format(reason="  ")
    pyproject = kept_pyproject(PACKAGE, extra).replace(
        "\n[tool.basedpyright]", f"\n{VENDOR_IGNORE}\n[tool.basedpyright]", 1
    )

    result = findings(tmp_path, pyproject)

    assert len(result) == 2
    assert "needs a `setting`, a `value` and a non-empty `reason`" in result[0]


def test_an_allow_entry_for_another_value_does_not_cover_a_new_difference(tmp_path: Path) -> None:
    extra = "\n" + ALLOW_VENDOR_IGNORE.format(reason="Generated from the vendor's spec.")
    other = VENDOR_IGNORE.replace('["N815"]', '["N815", "ANN"]')
    pyproject = kept_pyproject(PACKAGE, extra).replace(
        "\n[tool.basedpyright]", f"\n{other}\n[tool.basedpyright]", 1
    )

    result = findings(tmp_path, pyproject)

    assert len(result) == 1
    assert "turns off ANN" in result[0]


def test_an_allow_entry_nothing_needs_is_a_finding(tmp_path: Path) -> None:
    extra = "\n" + ALLOW_VENDOR_IGNORE.format(reason="Generated from the vendor's spec.")

    result = findings(tmp_path, kept_pyproject(PACKAGE, extra))

    assert len(result) == 1
    assert "no longer has. Remove the entry." in result[0]
