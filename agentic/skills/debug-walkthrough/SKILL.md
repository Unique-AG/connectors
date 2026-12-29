---
name: debug-walkthrough
description: Proves a fix in the debugger and records it. Sets breakpoints at the decisive lines of a change, runs one test on the code before and after the fix in VS Code, captures real screenshots at each stop, and turns them into a narrated HyperFrames video posted on the PR. Use when asked to show, walk through, step through, prove or explain a fix or bug in the debugger, to set up breakpoints for reviewing agent-written code, or to make a debugger walkthrough video for a PR.
metadata:
  internal: true
---

# Debug walkthrough

An agent wrote or fixed code, and a person has to trust it. This skill gives that person evidence instead of a summary. The agent stops the debugger on the lines that decide the outcome, once on the old code and once on the fix. It shows the same values at each stop and records what the debugger really showed.

The result is three things a reviewer can check:

1. A **debug plan** (`debug-plan.json`). Anyone can rerun it in VS Code and get the same breakpoints.
2. **Screenshots** of the real debugger at each stop, before and after.
3. A **video** of those screenshots with captions and narration, posted on the PR.

The scripts are in `scripts/` next to this file. `references/example-plan.json` and `references/example-storyboard.json` are the worked example from UN-32118: a refresh token revoked without `token_type_hint` stayed usable.

## Hard rules

- Every frame of the video that shows code or values is an unedited screenshot. Zoom, boxes, captions and narration only point at what the screenshot already shows. Never draw a value, never retype code into a slide, never cut a screenshot together from two stops.
- Every number or value in a caption or in narration was read in the debugger at that stop. If you did not see it, do not say it.
- The video and the PR comment say what was added afterwards: zoom, boxes, captions and the narration voice.
- Never use bare `git stash`. `plan.py swap` changes only the plan's compare files. It checks all of them before it writes any, and it refuses to touch a file with uncommitted work.
- Run the walkthrough in its own worktree, and do not edit files there while it runs. A save between a check and a capture can make a screenshot show code that is not what its label says.
- `plan.py breakpoints <side>` refuses to print breakpoints unless the working tree holds exactly that side. This is what ties each screenshot to its revision. Do not work around it.
- Look at every screenshot for secrets and private data before you build the video: tokens, keys, cookies, email addresses, customer names. Check the Variables view and the terminal too, not only the watch values. Retake any screenshot that shows one, with that view collapsed.
- Narration uses macOS `say`, which runs on the machine. Do not send the script to a cloud voice service unless the user asks for one.
- Posting the video on a PR publishes it. Ask before you post, unless the user already asked for it.

## Prerequisites

| Need | Check |
|------|-------|
| Orca, with its browser | `orca status --json`, or `$ORCA_CLI_COMMAND` |
| VS Code `code` CLI | `code --version` |
| DebugMCP MCP server (`ozzafar.debugmcpextension`) registered with your agent at `http://localhost:3001` | the `mcp__debugmcp__*` tools are listed |
| `ffmpeg`, `npx`, `python3` 3.11+, macOS `say` | `ffmpeg -version` |

`scripts/vscode-web.sh` installs DebugMCP, Vitest and debugpy into the browser VS Code. DebugMCP only listens while a VS Code window is open on the repository.

## Workflow

Keep all output in a directory outside the repository that survives a reboot, such as `~/debug-walkthroughs/<ticket>/`. `S` stands for `agentic/skills/debug-walkthrough/scripts`.

### 1. Find the test that decides it

Pick one test that fails on the old code and passes on the fix. If no such test exists, write it first and commit it with the fix. Without it there is nothing to compare.

Commit the fix. The "after" side is a git revision, `HEAD` by default.

### 2. Write the debug plan

Read the diff and choose 3 to 5 stops. Choose these:

- **The decision on the old code:** the branch, early return or missing call that causes the bug.
- **The decision on the fix:** the same point, now going the other way.
- **The effect:** a line where state changes, such as a write, a delete or a call. Plan to step over it so the value changes on screen.
- **The outcome in the test:** the assertion line, where the result is visible. Use `"when": "both"`.

Copy `references/example-plan.json` and edit it. `plan.py` refuses a plan that lacks a required field. Fields marked *required* must be present:

| Field | Meaning |
|-------|---------|
| `id` | *required.* A short name, such as the ticket. The launch config is named `debug-walkthrough: <id>`. |
| `workspace` | *required.* The package or service directory, relative to the repository root |
| `test` | *required:* `runner` (`vitest` or `pytest`), `file`, `name`. Optional: `config`, for vitest only. |
| `compare.before` / `compare.after` | the git revisions to compare. `before` is *required*; `after` defaults to `HEAD`. |
| `compare.files` | *required.* Files that differ between the sides. Only these are swapped. The test file stays at `after`. A file may exist on one side only. |
| `watch` | the expressions for the Watch view. `plan.py` does not use them. `vscode-ui.sh watch <page> --plan debug-plan.json` adds them in step 3. |
| `stops[].id`, `stops[].file` | *required.* A unique name for the stop, and its file relative to `workspace` |
| `stops[].anchor` | *required.* Text on the line to stop on. Line numbers shift between the sides, but anchors do not. |
| `stops[].in` | text on an earlier line, such as the method signature. The search starts there. |
| `stops[].offset`, `stops[].occurrence` | move to a later line, or pick the nth match |
| `stops[].when` | `before`, `after` or `both` (the default) |
| `stops[].condition` | the breakpoint condition. Use it when the test is an `it.each` or the code runs more than once. |
| `stops[].why` | one sentence: what the stop proves. It becomes the caption. |

Then resolve it:

```bash
python3 $S/plan.py check debug-plan.json    # every stop on both sides, with file:line
python3 $S/plan.py launch debug-plan.json   # writes "debug-walkthrough: <id>" into .vscode/launch.json
```

Fix every anchor that `check` rejects before you go on.

**Watch expressions.** DebugMCP's `evaluate_expression` cannot `await`. It also redacts any result that looks like a secret, and a string with a token in it does. So watch synchronous expressions that return a boolean, a number or a short status:

- `this.store.refreshTokens.has(token)`
- `response.status`
- `found`

Do not watch `token` or `await store.get(token)`.

### 3. Open VS Code where both of you can see it

```bash
bash $S/vscode-web.sh ~/debug-walkthroughs/<ticket>/state   # run in the background; prints the URL
```

1. Open the URL in a new Orca browser tab, putting the contents of the token file after `?tkn=`, and note the page id.
2. Ask the user to trust the workspace. Restricted Mode blocks the debugger and DebugMCP.
3. Reload the tab once after the extensions are installed.
4. Then run:

```bash
bash $S/vscode-ui.sh layout <page>
bash $S/vscode-ui.sh watch <page> --plan debug-plan.json   # or list expressions: watch <page> 'expr1' 'expr2
```

If the user would rather watch in desktop VS Code, DebugMCP works there too. The screenshots then have to come from the user or from a screen capture.

### 4. Run the "before" side

```bash
python3 $S/plan.py swap debug-plan.json before
python3 $S/plan.py breakpoints debug-plan.json before
```

`breakpoints` prints JSON. Then, in DebugMCP:

1. `clear_all_breakpoints`.
2. `add_breakpoint` for each entry. Pass `fileFullPath`, `line` and `condition`.
3. `start_debugging` with `configurationName: "debug-walkthrough: <id>"`, the test file as `fileFullPath`, and `workingDirectory` set to the workspace.

Do not pass `testName`. It cannot find `it.each` cases or tests under a custom vitest config.

At each stop:

1. Read the values with `evaluate_expression`, using the watch expressions.
2. Write down what you saw.
3. Take the screenshot:

```bash
bash $S/vscode-ui.sh shot <page> ~/debug-walkthroughs/<ticket>/captures/before-<n>-<stop-id>.png
```

Look at each screenshot before you go on. The stopped line, the Variables view and the Watch values must all be readable, and nothing secret may be visible.

For an "effect" stop:
1. Capture the screenshot.
2. Call `step_over`.
3. Capture again.

At the end, let the test finish. Capture the terminal with its failure, then `stop_debugging`.

### 5. Run the "after" side

```bash
python3 $S/plan.py swap debug-plan.json after
python3 $S/plan.py breakpoints debug-plan.json after
```

Run the same steps. Name the files `after-<n>-<stop-id>.png`. Run `git status` afterwards: the compare files must be clean.

Stop here if the user only wanted to step through the fix live. The plan and the screenshots are already useful in a PR comment.

### 6. Build the video

Copy `references/example-storyboard.json`. `references/storyboard.md` describes its format. Write:

- an intro;
- one scene per screenshot;
- a short "now the fix" scene;
- an outro that puts the two outcomes side by side. The builder adds the disclosure line to it.

Box coordinates are pixels in the screenshot. Measure them on the image; do not guess them.

```bash
python3 $S/build_video.py storyboard.json captures/ video/
bash $S/render.sh video/ <ticket>-walkthrough.mp4 "<snapshot_at>"
```

`build_video.py` prints one line of JSON, for example `{"seconds": 123.0, "snapshot_at": "3.5,21.5,..."}`. Pass its `snapshot_at` value as the third argument to `render.sh`.

`render.sh` does four things:
1. lints the project;
2. writes one PNG per scene to `snapshots/`;
3. renders the video;
4. compresses it with H.264 at CRF 30, and warns if the file is still 10 MB or more, the most GitHub accepts. A long video can stay over the limit: shorten scenes, or raise the CRF in `render.sh`.

Open the snapshots and check four things:
- each box sits on the value it names;
- the captions fit;
- no caption covers the code;
- no secret or private value is visible anywhere in the frame.

Fix the storyboard, then rebuild. `dead_stretch` warnings on still screenshots are expected.

### 7. Post it

Ask first. Then:

```bash
gh pr comment <pr> --body-file comment.md --attach <ticket>-walkthrough.mp4
```

In `comment.md`, reference the video as `![<title>](./<ticket>-walkthrough.mp4)`. `gh` uploads the file and rewrites that reference to the uploaded URL. The comment says:

- which test ran;
- the revisions on each side;
- one bullet per side with the values seen;
- that the VS Code pixels are unedited, and which overlays were added.

### 8. Clean up

1. `clear_all_breakpoints`.
2. Remove the plan's config from `.vscode/launch.json`, or keep it if the user wants to rerun.
3. Stop `vscode-web.sh`.
4. Close the extra Orca tabs.
5. Keep the plan, the captures and the video in the output directory.

## Pitfalls

- **Vitest under the debugger.** The launch config uses `--pool=forks --no-file-parallelism`, timeouts of 0 and `autoAttachChildProcesses`. Without them, breakpoints in worker threads never bind, and a paused test times out.
- **Line numbers.** Lines move between the sides. Use anchors, and resolve them again after any edit.
- **The side bar.** Watch values are cut off at the default width. `vscode-ui.sh shot` widens the side bar first. If it reports that the side bar is still narrow, drag the edge once by hand.
- **Restricted Mode.** In an untrusted workspace, `start_debugging` fails or hangs. The user must trust the workspace in the VS Code tab.
- **Python services.** `plan.py launch` writes a `debugpy` config for `"runner": "pytest"`. It needs the service's `.venv` synced: see `DEVELOP.md`. This path has not been run end to end yet. Check the first stop binds before you capture.
- **Voices.** Only compact `say` voices may be installed. A Premium or Enhanced voice from System Settings → Accessibility → Spoken Content sounds better: pass it with `--voice`.
