---
name: office-365-mcp-evals
description: Runs the office-365-mcp use cases as model evals, live on the Unique QA chat as a dogfood tester or in-process against two commits, and reads the result. Use when a change to a tool or a tool description of office-365-mcp needs proof that the model still selects the correct tools, after a dev build reaches QA, or when asked to run the evals, the live use cases, or the QA playbook of office-365-mcp.
metadata:
  internal: true
---

# office-365-mcp evals

Work in `services/office-365-mcp`. `scripts/qa/README.md` has every command and code. Read it before
the first run in a session.

## Live run on QA

1. Run `scripts/qa/run.sh check`.
   - Exit 0: continue.
   - Exit 2: give the user the lines that start with `needs a person`, word for word, and stop. A
     sign-in, a connection on the QA space, and Tailscale are steps of the user. Never sign in as a
     tester, and never read a tester secret.
2. Pick the scope:
   - No write is allowed, or the user did not say: `scripts/qa/run.sh run --read-only`.
   - The user allows writes in the dogfood tenant: `scripts/qa/run.sh run`.
   - A change touches some tools: `--only` with the ids from `scripts/qa/run.sh list` whose chain
     uses those tools.
3. Read only the `summary.json` that the last output line names. Never print `report.json`. It
   holds chat text. Open it only to explain one failed sample, and quote no more than the tool names.
4. Report a table: scenario id, status, hard codes, `chain`, `outcome`, `disputed`.
   - A hard code is a failure. Name the step or the description that the code points to.
   - `disputed` is not a failure. Say that a person must decide if the chain or the description is
     wrong.
   - Exit code 3 means that the platform did not answer. Run again once before you report it.

## In-process run

Use `scripts/qa/l1.py` when the change is not on QA yet. It needs `L1_MODEL_URL`, `L1_MODEL`, and
`L1_API_KEY` for an OpenAI-compatible endpoint. If one is not set, ask the user for the
1Password item, and pass the key with `op run`, never on the command line.

```bash
.venv/bin/python -m scripts.qa.l1 --base origin/main --samples 5
```

It runs only the live entries that have a fixture.

## Adding a scenario

Edit the feature file and its sidecar, as `features/README.md` says in "Live evals". Each name in an
ask and each `answer` text must be in `scripts/dogfood/seed/corpus/`. Then run:

```bash
.venv/bin/python -m pytest tests/test_use_cases.py tests/test_scenario_traceability.py scripts/qa -n 0 -p no:cacheprovider -q
.venv/bin/python scripts/render-use-cases.py
```
