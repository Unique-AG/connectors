import json
import subprocess
from collections.abc import Callable
from urllib.parse import quote

from pr_risk.config import LEVELS
from pr_risk.report import MARKER

COMMENT_AUTHOR = "github-actions[bot]"
LABEL_COLORS = {"low": "0e8a16", "medium": "fbca04", "high": "d93f0b"}
Gh = Callable[[list[str], str | None], str]


def run_gh(args: list[str], stdin: str | None) -> str:
    return subprocess.run(
        ["gh", *args], input=stdin, capture_output=True, text=True, check=True
    ).stdout


def _label(tier: str) -> str:
    return f"risk:{tier}"


def upsert_comment(gh: Gh, repo: str, pr: int, body: str) -> str:
    """Keeps one comment: the bot's own that holds the marker, whoever else quotes it."""
    existing = gh(
        [
            "api",
            "--paginate",
            f"repos/{repo}/issues/{pr}/comments",
            "--jq",
            f'.[] | select(.user.login == "{COMMENT_AUTHOR}" '
            f'and (.body | contains("{MARKER}"))) | .id',
        ],
        None,
    ).split()
    payload = json.dumps({"body": body})
    if existing:
        gh(
            [
                "api",
                "--method",
                "PATCH",
                f"repos/{repo}/issues/comments/{existing[0]}",
                "--input",
                "-",
            ],
            payload,
        )
        return "updated"
    gh(["api", "--method", "POST", f"repos/{repo}/issues/{pr}/comments", "--input", "-"], payload)
    return "created"


def set_risk_label(gh: Gh, repo: str, pr: int, tier: str) -> None:
    wanted = _label(tier)
    current = gh(["api", f"repos/{repo}/issues/{pr}/labels", "--jq", ".[].name"], None).split()
    gh(
        [
            "label",
            "create",
            wanted,
            "--repo",
            repo,
            "--color",
            LABEL_COLORS[tier],
            "--description",
            "Review risk computed from the diff",
            "--force",
        ],
        None,
    )
    if wanted not in current:
        gh(
            ["api", "--method", "POST", f"repos/{repo}/issues/{pr}/labels", "--input", "-"],
            json.dumps({"labels": [wanted]}),
        )
    for level in LEVELS:
        if _label(level) != wanted and _label(level) in current:
            gh(
                [
                    "api",
                    "--method",
                    "DELETE",
                    f"repos/{repo}/issues/{pr}/labels/{quote(_label(level))}",
                ],
                None,
            )
