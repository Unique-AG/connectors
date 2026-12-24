# pr-risk

Computes, from a pull request's diff alone, what a reviewer should read and what is risky, then
keeps one sticky comment and one `risk:high`, `risk:medium` or `risk:low` label up to date. The
[CI] PR risk workflow runs it. Nothing comes from the author's description.

```bash
uv run pr-risk --base origin/main --head HEAD        # print the comment for your branch
uv run poe ci                                        # format, lint, type check, test
```

One data file, `src/pr_risk/tiers.toml`, says which paths are "read",
"skim" or "trust CI", how much each kind of risk raises the tier, and when to warn about a split.
Change the tiers there, not in code.

## What the comment holds

1. The tier, and the files to read, then the ones to skim, then the ones CI carries.
2. A warning when the pull request changes "read" files and also more than 400 changed lines of
   "trust CI" code. Lock files and generated files do not count.
3. Each risk with its file and line, linked to the head commit.
4. A word-level diff of every changed description in a surface snapshot.

The tier is `low` with no "read" file, `medium` with one, and a risk raises it to what
`tiers.toml` says for its kind. A reader marks a file critical with `# review: critical` among its
first 20 lines (see `packages/mcp-architecture/ARCHITECTURE.md`).

Risks are found in the lines a pull request adds, with `ast` and `tokenize`, in Python services
(a folder of `services/` with a `pyproject.toml`). A raw SQL string is recognised by an upper-case
keyword, so `select` in lower case slips past; the SQL import check does not.

## Fork safety

The workflow runs on `pull_request_target`, so its token can write to a pull request a fork opened.
It checks out the default branch, only fetches the pull request's commits, and reads them as text
with `git diff` and `git show`. Nothing from the pull request is run or installed, and no secret
but the workflow's own token is present. A change to this script takes effect once it merges.
