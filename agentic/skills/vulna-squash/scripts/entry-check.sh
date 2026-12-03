#!/usr/bin/env bash
set -euo pipefail

number=${1:?usage: entry-check.sh <pr-number> [--by-hand]}
by_hand=false
[ "${2:-}" = --by-hand ] && by_hand=true
reason=$(gh pr view "$number" --json state,labels,isCrossRepository,headRefName | jq -r --argjson by_hand "$by_hand" '
  (.labels | map(.name)) as $labels
  | [ (select(.state != "OPEN") | "The PR is not open."),
      (select(.isCrossRepository) | "The PR comes from a fork."),
      (select($labels | index("dependencies") | not) | "The PR lacks the label dependencies."),
      (select($labels | index("rebuild")) | "The PR has the label rebuild."),
      (select(($by_hand | not) and (.headRefName | startswith("vulna-squash/"))) | "A findings run opened the PR and handles it.") ]
  | first // empty')
if [ -n "$reason" ]; then echo "$reason"; exit 1; fi
