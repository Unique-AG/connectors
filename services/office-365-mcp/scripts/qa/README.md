# Live evals on the QA chat

These scripts send the use cases of `features/` to the Unique QA chat, as a dogfood tester, and
grade each run. A run shows two things:

- The tool descriptions make the model select the correct tools in the correct order.
- A change to a tool does not break a task that a user does in the chat.

Only the sidecar entries that have the key `live` are sent. `features/README.md` gives the keys.

## Before the first run

1. Sign in the three testers on this computer. The Graph tokens stay in `~/.cache/dogfood-graph`.

   ```bash
   cd services/office-365-mcp
   bash scripts/dogfood/record_all.sh login
   ```

2. Write the 1Password item of the QA app key in `~/.config/dogfood/qa.env`:

   ```bash
   QA_OP_ITEM=<item id>
   QA_OP_VAULT=Employee
   ```

   The item has the fields `credential`, `APP_ID`, `USER_ID`, and `COMPANY_ID`. `run.sh` gives
   them to the runner with `op run`. The key goes to no file and to no output.

3. Connect Office 365 on the QA space "Office 365" as Mia, with the QA user of the item.

4. Connect to Tailscale. The runner reads the office-365-mcp log from the QA Grafana.

## Commands

Run each command from `services/office-365-mcp`.

| Command | What it does |
| --- | --- |
| `scripts/qa/run.sh list` | Lists the live scenarios. It needs no key. |
| `scripts/qa/run.sh check` | Examines the sign-ins, the log, and the QA user. |
| `scripts/qa/run.sh run --read-only` | Runs the scenarios that do not write. |
| `scripts/qa/run.sh run --only uc-02-01 uc-04-63` | Runs the named scenarios. |
| `scripts/qa/run.sh run --samples 1` | Sends each scenario once. |
| `scripts/qa/run.sh run --keep` | Keeps the items that a scenario made. |
| `scripts/qa/run.sh forget` | Deletes the stored identity of the QA user. |

`check` finds which tester the QA user is. It asks the chat for the newest subject in Sent Items,
and compares the answer with the Sent Items of each tester. It also stores the log subject of the
QA user. The result is in `~/.cache/office-365-mcp-qa/`. After you connect another account, run
`forget`.

When the QA user is no tester, `check` stops with exit code 2. Add `--any-account` to grade only the
tool choice of the read-only scenarios. Then the runner does not grade the `answer` texts, because
the data is not the seed.

`check` and `run` also read the tools that the space enables. `check` names the tools of each
step that is not optional and has no tool that the space enables. It does not name a tool of an
optional step, or a tool that has an enabled alternative in its `any_of`. Thus `check` is not a
full list of the tools that the space does not enable. `run` skips a scenario that has such a step. An admin enables new tools with "Refresh Tool Settings" in the MCP hub.

## Exit codes

| Code | Meaning |
| --- | --- |
| 0 | All scenarios that ran passed. |
| 1 | A scenario has a hard failure. |
| 2 | A person must do a step: a sign-in, a connection, or Tailscale, or correct an `--only` id that no live scenario has. `run.sh` waits up to 30 minutes for 1Password to unlock before it stops with this code. Set `QA_OP_WAIT_SECONDS` to change the time. |
| 3 | All samples are void. The chat or the log did not answer, the chat answered with a platform error such as "The model provider rejected the request", the judge gave no verdict, or the tenant check failed on a sample that has no hard failure. |

## Results

Each run writes two files in `~/.cache/office-365-mcp-qa/<run id>/`, with mode 600:

- `summary.json` holds the scenario ids, the status, the hard failure codes, and the counts. It
  holds no chat text.
- `report.json` holds each sample, with the tools that the model called and the answers.

The hard failure codes:

| Code | Meaning |
| --- | --- |
| `must_not:<tool>` | The model called a forbidden tool. |
| `early:<tool>` | The model called the tool before the ask of its step. |
| `unasked:<tool>` | The step needs an approval question, and the server asked none. |
| `asked:<tool>` | The step is silent, and the server asked a question. |
| `uses:<tool>.<argument>` | The value is not in an earlier result. Only `l1.py` examines values. |
| `tool_error:<tool>` | The tool returned an error. |
| `clarified` | The assistant asked a question and called no tool. |
| `no_tool_call` | The assistant answered with no tool call and asked no question. |
| `verify` | The check of the tenant found a problem. |

The counts are `chain` (the chain occurred in order), `outcome` (no hard failure, and the answer
and the judge are correct), and `disputed` (a different chain, with an answer that the `answer` texts or the judge show to be
correct).

## Where the tool calls come from

The QA chat API returns no tool calls for the space "Office 365". The runner reads the
office-365-mcp log in QA Loki instead. A log line has the tool name, the argument names, and the
user hash, but no argument values. The runner keeps the lines of the QA user, in the time of each
turn. A log line does not name the chat. Thus run one live run at a time for each QA user. Another
chat of the same user at the same time adds its tool calls to the turns of this run.

## In-process eval

`l1.py` runs the live entries against the server in this checkout, with a model and the recorded
fixtures. It examines the argument values, and it can compare two commits. See its `--help`.
