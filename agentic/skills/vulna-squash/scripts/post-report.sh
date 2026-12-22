#!/usr/bin/env bash
set -euo pipefail

usage='usage: post-report.sh <pr-number> <report-file> <reviewed-sha>'
number=${1:?$usage}
reviewed=${3:?$usage}
[[ $reviewed =~ ^[0-9a-f]{40}$ ]] || { echo "The reviewed commit must be a full SHA." >&2; exit 2; }
marker='<!-- vulna-squash-report -->'
[ "$(head -n 1 "$2")" = "$marker" ] || { echo "The report must start with ${marker}." >&2; exit 2; }

head_sha=$(gh pr view "$number" --json headRefOid --jq .headRefOid)
report=$(mktemp)
trap 'rm -f "$report"' EXIT
{
  echo "$marker"
  echo
  echo "Reviewed commit: \`${reviewed}\`"
  if [ "$head_sha" != "$reviewed" ]; then
    echo
    echo "The head of the PR is now \`${head_sha}\`. This report does not cover the commits after the reviewed commit."
  fi
  tail -n +2 "$2"
} > "$report"

me=$(gh api user --jq .login 2> /dev/null) || me=bot
posted=$(gh api --paginate "repos/{owner}/{repo}/issues/${number}/comments" \
  | jq -c --arg me "$me" --arg marker "$marker" '.[] | select((.user.type == "Bot" or .user.login == $me) and (.body | startswith($marker))) | {id, body}' | sed -n 1p)
id=$(jq -r .id <<< "$posted")
if [ "$head_sha" != "$reviewed" ] && jq -r .body <<< "$posted" | grep -qF "Reviewed commit: \`${head_sha}\`"; then
  echo "The posted report already covers the head commit ${head_sha}. It stays as it is."
elif [ -n "$id" ]; then
  gh api --method PATCH "repos/{owner}/{repo}/issues/comments/${id}" -F body=@"$report" > /dev/null
else
  gh pr comment "$number" --body-file "$report"
fi
