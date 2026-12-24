from pr_risk.analysis import Analysis
from pr_risk.config import Config
from pr_risk.risks import RISK_TITLES, Risk
from pr_risk.surface import DescriptionChange, word_diff

MARKER = "<!-- pr-risk-comment -->"
COMMENT_LIMIT = 60_000
LISTED_FILES = 100


def _location(risk: Risk, repo: str | None, head: str | None) -> str:
    text = f"{risk.path}:{risk.line}"
    if repo and head:
        return f"[`{text}`](https://github.com/{repo}/blob/{head}/{risk.path}#L{risk.line})"
    return f"`{text}`"


def _files(analysis: Analysis, tier: str) -> list[str]:
    return [
        f"- `{c.file.path}`: {c.reason} (+{c.file.added} −{c.file.deleted})"
        for c in analysis.classified
        if c.tier == tier
    ]


def _listing(title: str, lines: list[str], *, open_by_default: bool) -> list[str]:
    if not lines:
        return []
    shown = lines[:LISTED_FILES]
    if len(lines) > LISTED_FILES:
        shown.append(f"- …and {len(lines) - LISTED_FILES} more")
    if open_by_default:
        return [f"### {title} ({len(lines)})", "", *shown, ""]
    return [f"<details><summary>{title} ({len(lines)})</summary>", "", *shown, "", "</details>", ""]


def _lead(analysis: Analysis, config: Config) -> list[str]:
    lines = [
        MARKER,
        f"## Review risk: {analysis.tier.upper()}",
        "",
        "Computed from the diff of this pull request, not from its description. "
        f"The label `risk:{analysis.tier}` follows it.",
        "",
    ]
    reads = _files(analysis, "read")
    lines += _listing("Read these files", reads, open_by_default=True)
    if not reads:
        lines += ["No file in this pull request needs a read: CI carries the rest.", ""]
    lines += _listing("Skim", _files(analysis, "skim"), open_by_default=False)
    trust = _files(analysis, "trust CI")
    lines += _listing("Trust CI", trust, open_by_default=False)
    if analysis.split_warning:
        lines += [
            "> [!WARNING]",
            f"> This pull request changes files to read and also {analysis.trust_ci_lines} lines "
            f"of trust-CI code (more than {config.max_trust_ci_lines}). Split it, so a reviewer "
            "reads the contracts apart from the bulk.",
            "",
        ]
    return lines


def _risks(analysis: Analysis, repo: str | None, head: str | None) -> list[str]:
    if not analysis.risks:
        return ["### Risks", "", "None found.", ""]
    lines = ["### Risks", ""]
    kinds = dict.fromkeys(risk.kind for risk in analysis.risks)
    for kind in kinds:
        lines.append(f"**{RISK_TITLES[kind]}**")
        lines += [
            f"- {_location(risk, repo, head)}: {risk.detail}"
            for risk in analysis.risks
            if risk.kind == kind
        ]
        lines.append("")
    return lines


def _change(change: DescriptionChange) -> str:
    if change.old is None:
        return f"- `{change.where}` added: <ins>{word_diff('', change.new or '')}</ins>"
    if change.new is None:
        return f"- `{change.where}` removed: <del>{word_diff(change.old, '')}</del>"
    return f"- `{change.where}`: {word_diff(change.old, change.new)}"


def _descriptions(analysis: Analysis) -> list[str]:
    if not analysis.description_changes:
        return []
    lines = ["### Changed descriptions", ""]
    for path in dict.fromkeys(change.path for change in analysis.description_changes):
        lines += [f"`{path}`", ""]
        lines += [_change(c) for c in analysis.description_changes if c.path == path]
        lines.append("")
    return lines


def render(
    analysis: Analysis, config: Config, repo: str | None = None, head: str | None = None
) -> str:
    sections = [_lead(analysis, config), _risks(analysis, repo, head), _descriptions(analysis)]
    body = "\n".join(line for section in sections for line in section).rstrip() + "\n"
    if len(body) <= COMMENT_LIMIT:
        return body
    cut = body[:COMMENT_LIMIT].rsplit("\n", 1)[0]
    return f"{cut}\n\n…cut to fit a comment. Run `pr-risk` locally for the rest.\n"
