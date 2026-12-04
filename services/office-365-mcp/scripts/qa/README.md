# QA chat playbook

`run.py` tests office-365-mcp through the Unique chat on QA (`next.qa.unique.app`), as a user
does. For each scenario it:

1. Makes the test data that the scenario needs, directly in Microsoft Graph.
2. Opens a chat in the QA space through the public API and sends the prompt as a dogfood tester.
3. Approves each question in the chat: the "Allow tool call" question of the chat, and the
   approval question of office-365-mcp. It agrees with the first choice and records the question
   text.
4. Reads the tool calls of the answer and checks the tool names and arguments.
5. Reads Microsoft Graph to check the result, for example the draft in the shared mailbox and its
   HTML body.
6. Deletes what the scenario made.

Run it from `services/office-365-mcp`:

```sh
.venv/bin/python -m scripts.qa.run list
.venv/bin/python -m scripts.qa.run check
.venv/bin/python -m scripts.qa.run run [--only ID ...] [--read-only] [--keep]
```

| Command | What it does |
| --- | --- |
| `list` | Shows the scenarios, the persona, and whether a scenario writes |
| `check` | Checks each persona: the MCP server is on the space, the user is connected, and a Graph token is cached. Exit code 2 means a person must act |
| `run` | Runs the scenarios. Exit code 1 means a scenario failed |

`--read-only` skips the scenarios that write. `--keep` keeps what the scenarios made.
A scenario whose tools are not enabled on the space is `SKIP`, not `FAIL`.
The report goes to `~/.cache/office-365-mcp-qa/<run>/report.json` (mode 600). It holds the
chat text and the tool arguments, so it stays out of the repository.

## Configuration

The script reads `~/.config/dogfood/env` (written by `scripts/dogfood/admin/setup.sh`) and
`~/.config/dogfood/qa.env`. The environment overrides both.

| Name | File | Meaning |
| --- | --- | --- |
| `SEED_UPNS` | `env` | Mia, Anna, and Tom, in this order |
| `SEED_SHARED_UPN` | `env` | The shared mailbox. Mia has Full Access and Send As |
| `UNIQUE_API_BASE` | `qa.env` | Default `https://gateway.qa.unique.app/public/chat-gen2` |
| `UNIQUE_APP_ID`, `UNIQUE_API_KEY` | `qa.env` | A company app key of the QA company. A secret: keep the file at mode 600 |
| `UNIQUE_COMPANY_ID` | `qa.env` | The QA company of the testers |
| `UNIQUE_SPACE_ID`, `UNIQUE_ASSISTANT_ID` | `qa.env` | The QA space that has office-365-mcp |
| `QA_USER_MIA`, `QA_USER_TOM` | `qa.env` | The Unique user ids of Mia and Tom in QA |
| `QA_MCP_SERVER_NAME` | `qa.env` | Part of the MCP server name on the space. Default `office` |
| `QA_DELEGATE_OWNER` | `qa.env` | The mailbox whose Inbox only Tom can read. Default `admin@<domain of Mia>` |

The app key acts as the user in `QA_USER_*`. Only a company app key can do this. A personal key
works for its owner only.

## Steps that need a person, once

1. QA accepts dogfood users. The QA app registration is multi-tenant, the QA overlay sets
   `tenantId: organizations`, and the dogfood administrator opened the admin consent URL of the
   QA app.
2. A QA administrator adds office-365-mcp to the space and enables the tools of the scenarios.
   New tools arrive disabled after "Refresh Tool Settings".
3. Each tester signs in to office-365-mcp once in QA. `check` prints the sign-in link.
4. Each tester signs in to Graph once with `scripts/dogfood/record_all.sh login`. The script
   uses the cached token to read and clean up Graph. It never prints a token.

## What the scenarios need from the tenant

- Mia has Full Access and Send As on `SEED_SHARED_UPN` (`setup.sh`, step `shared_mailbox`).
- Tom has access to the Inbox of `QA_DELEGATE_OWNER` only, and the Inbox has a mail.
- Tom did not share his calendar with Mia.

## What the scenarios do not check

- A Teams message with an HTML body, and the recording link in a meeting chat. These need a chat
  and a recorded meeting that the seed does not make.
- `calendar-not-shared` checks the tool calls only. A person reads the answer: it must not show
  the events of Mia as the events of Tom.

## Tool calls

The script reads the tool calls from `GET /messages/tools`. The chat stores them only when the
assistant has tool call persistence on. Otherwise the script reads `debugInfo`, which needs the
role `chat.debug.read`. If neither gives calls, each scenario fails with "no tool calls readable".

Tests: `.venv/bin/python -m pytest scripts/qa -q -p no:cacheprovider -n 0`.
