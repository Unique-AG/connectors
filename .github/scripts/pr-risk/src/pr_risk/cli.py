import argparse
import sys
from collections.abc import Sequence
from typing import final

from pr_risk.analysis import analyze_range
from pr_risk.config import load_config
from pr_risk.github import run_gh, set_risk_label, upsert_comment
from pr_risk.report import render


@final
class Arguments(argparse.Namespace):
    base: str = ""
    head: str = ""
    repo: str | None = None
    pr: int | None = None


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Print the risk comment for a range, or post it and the risk label with --pr."
    )
    parser.add_argument("--base", required=True, help="the commit the pull request targets")
    parser.add_argument("--head", required=True, help="the pull request's head commit")
    parser.add_argument("--repo", help="owner/name, which --pr needs and links use")
    parser.add_argument("--pr", type=int, help="the pull request number: post instead of print")
    args = parser.parse_args(argv, namespace=Arguments())

    config = load_config()
    analysis = analyze_range(args.base, args.head, config)
    body = render(analysis, config, repo=args.repo, head=args.head)
    if args.pr is None:
        sys.stdout.write(body)
        return 0
    if not args.repo:
        parser.error("--pr needs --repo")
    outcome = upsert_comment(run_gh, args.repo, args.pr, body)
    set_risk_label(run_gh, args.repo, args.pr, analysis.tier)
    sys.stdout.write(f"Comment {outcome}, label risk:{analysis.tier}\n")
    return 0
