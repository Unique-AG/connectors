#!/usr/bin/env bash
set -euo pipefail

force=false
if [ "${1:-}" = --force ]; then
  force=true
  shift
fi
: "${3:?usage: signed-commit.sh [--force] <branch> <parent> <message>, commits the staged changes on top of <parent>}"
branch=$1
parent=$(git rev-parse "$2^{commit}")
message=$3
repo=${GITHUB_REPOSITORY:-$(gh repo view --json nameWithOwner --jq .nameWithOwner)}
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

# GitHub signs a commit only when the API creates it and the request names no author or committer.
: > "$tmp/entries"
while IFS= read -r -d '' status && IFS= read -r -d '' path; do
  if [ "$status" = D ]; then
    mode=$(git ls-tree "$parent" -- "$path" | cut -d' ' -f1)
    jq -cn --arg path "$path" --arg mode "$mode" '{path: $path, mode: $mode, type: "blob", sha: null}' >> "$tmp/entries"
    continue
  fi
  mode=$(git ls-files --stage -- "$path" | cut -d' ' -f1)
  git cat-file blob ":$path" | base64 -w0 > "$tmp/content"
  sha=$(jq -n --rawfile content "$tmp/content" '{content: $content, encoding: "base64"}' \
    | gh api "repos/$repo/git/blobs" --input - --jq .sha)
  jq -cn --arg path "$path" --arg mode "$mode" --arg sha "$sha" '{path: $path, mode: $mode, type: "blob", sha: $sha}' >> "$tmp/entries"
done < <(git diff --cached --no-renames --name-status -z "$parent")

tree=$(jq -n --arg base "$(git rev-parse "$parent^{tree}")" --slurpfile entries "$tmp/entries" '{base_tree: $base, tree: $entries}' \
  | gh api "repos/$repo/git/trees" --input - --jq .sha)
staged=$(git write-tree)
if [ "$tree" != "$staged" ]; then
  echo "::error::GitHub built the tree $tree, but the staged tree is $staged."
  exit 1
fi
commit=$(jq -n --arg message "$message" --arg tree "$tree" --arg parent "$parent" '{message: $message, tree: $tree, parents: [$parent]}' \
  | gh api "repos/$repo/git/commits" --input - --jq .sha)

if gh api "repos/$repo/git/ref/heads/$branch" --silent 2> /dev/null; then
  gh api --method PATCH "repos/$repo/git/refs/heads/$branch" -f sha="$commit" -F force="$force" --silent
else
  gh api "repos/$repo/git/refs" -f ref="refs/heads/$branch" -f sha="$commit" --silent
fi
