from dataclasses import dataclass
from pathlib import Path

from pr_risk.jsonish import as_dict, as_list, as_str_list, parse_toml

TIERS_FILE = Path(__file__).with_name("tiers.toml")
LEVELS = ("low", "medium", "high")


@dataclass(frozen=True, slots=True)
class PathRule:
    tier: str
    patterns: list[str]
    python_service_only: bool


@dataclass(frozen=True, slots=True)
class Config:
    read_floor: str
    path_rules: list[PathRule]
    marker_line: str
    marker_header_lines: int
    pyproject_read_tables: list[str]
    surface_patterns: list[str]
    code_patterns: list[str]
    all_python_patterns: list[str]
    generated_patterns: list[str]
    http_client_modules: list[str]
    http_client_home: str
    sql_home: str
    sql_modules: list[str]
    risk_levels: dict[str, str]
    max_trust_ci_lines: int
    uncounted_patterns: list[str]


def load_config(path: Path = TIERS_FILE) -> Config:
    data = parse_toml(path.read_text())
    detectors = as_dict(data["detectors"])
    marker = as_dict(data["critical_marker"])
    split = as_dict(data["split_warning"])
    risk_levels = {kind: str(level) for kind, level in as_dict(data["risks"]).items()}
    assert all(level in LEVELS for level in risk_levels.values()), "a risk level is not a tier"
    rules = [
        PathRule(
            tier=str(as_dict(rule)["tier"]),
            patterns=as_str_list(as_dict(rule)["patterns"]),
            python_service_only=as_dict(rule).get("python_service_only") is True,
        )
        for rule in as_list(data["paths"])
    ]
    return Config(
        read_floor=str(as_dict(data["tiers"])["read_floor"]),
        path_rules=rules,
        marker_line=str(marker["line"]),
        marker_header_lines=int(str(marker["header_lines"])),
        pyproject_read_tables=as_str_list(as_dict(data["pyproject"])["read_tables"]),
        surface_patterns=as_str_list(as_dict(data["surface"])["patterns"]),
        code_patterns=as_str_list(detectors["code"]),
        all_python_patterns=as_str_list(detectors["all_python"]),
        generated_patterns=as_str_list(detectors["generated"]),
        http_client_modules=as_str_list(detectors["http_client_modules"]),
        http_client_home=str(detectors["http_client_home"]),
        sql_home=str(detectors["sql_home"]),
        sql_modules=as_str_list(detectors["sql_modules"]),
        risk_levels=risk_levels,
        max_trust_ci_lines=int(str(split["max_trust_ci_lines"])),
        uncounted_patterns=as_str_list(split["uncounted"]),
    )
