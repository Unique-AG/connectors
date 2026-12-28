#!/usr/bin/env python3
"""Turns a debug plan into breakpoints, a VS Code launch config, and the before/after code swap.
usage:
  plan.py check <plan.json>                 validate the plan and resolve every stop on both sides
  plan.py launch <plan.json>                add or replace the plan's config in .vscode/launch.json
  plan.py breakpoints <plan.json> <side>    print the resolved breakpoints for side before|after as JSON
  plan.py swap <plan.json> <side>           put the compare files at side before|after in the working tree
"""

import json
import os
import pathlib
import subprocess
import sys

SIDES = ("before", "after")


def git(*args: str, cwd: pathlib.Path) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout


def repo_root() -> pathlib.Path:
    return pathlib.Path(
        git("rev-parse", "--show-toplevel", cwd=pathlib.Path.cwd()).strip()
    )


def load(plan_path: str) -> dict:
    plan = json.loads(pathlib.Path(plan_path).read_text())
    for key in ("id", "workspace", "test", "compare", "stops"):
        if key not in plan:
            sys.exit(f"plan is missing '{key}'")
    for stop in plan["stops"]:
        if stop.get("when", "both") not in (*SIDES, "both"):
            sys.exit(f"stop {stop.get('id')}: 'when' must be before, after or both")
    return plan


def verify_revisions(plan: dict, root: pathlib.Path) -> None:
    for rev in (plan["compare"]["before"], plan["compare"].get("after", "HEAD")):
        found = subprocess.run(
            ["git", "rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}"],
            check=False,
            cwd=root,
            capture_output=True,
        )
        if found.returncode != 0:
            sys.exit(f"revision {rev!r} does not exist")


def side_text(plan: dict, root: pathlib.Path, rel: str, side: str) -> str | None:
    """A compare file at that side's revision, any other file at 'after'; None if absent there."""
    compare = plan["compare"]
    rev = (
        compare["before"]
        if side == "before" and rel in compare["files"]
        else compare.get("after", "HEAD")
    )
    shown = subprocess.run(
        ["git", "show", f"{rev}:{plan['workspace']}/{rel}"],
        check=False,
        cwd=root,
        capture_output=True,
        text=True,
    )
    return shown.stdout if shown.returncode == 0 else None


def tree_text(plan: dict, root: pathlib.Path, rel: str) -> str | None:
    path = root / plan["workspace"] / rel
    return path.read_text() if path.exists() else None


def verify_tree(plan: dict, root: pathlib.Path, side: str | None) -> None:
    """Breakpoint lines come from git, so the working tree must hold exactly those files."""
    compare_files = plan["compare"]["files"]
    for rel in sorted({stop["file"] for stop in plan["stops"]} - set(compare_files)):
        if tree_text(plan, root, rel) != side_text(plan, root, rel, "after"):
            raise ValueError(
                f"{rel} differs from compare.after in the working tree: "
                "check out compare.after and commit or set aside local edits"
            )
    if side is None:
        return
    for rel in compare_files:
        if tree_text(plan, root, rel) != side_text(plan, root, rel, side):
            raise ValueError(
                f"{rel} is not at {side}: run 'plan.py swap <plan> {side}' first"
            )


def resolve(stop: dict, text: str | None) -> int:
    if text is None:
        raise ValueError(
            f"stop {stop['id']}: {stop['file']} does not exist on this side"
        )
    lines = text.splitlines()
    start = 0
    if "in" in stop:
        scope = [i for i, line in enumerate(lines) if stop["in"] in line]
        if len(scope) != 1:
            raise ValueError(
                f"'in' text {stop['in']!r} matches {len(scope)} lines, it must match exactly one"
            )
        start = scope[0]
    hits = [i for i, line in enumerate(lines) if i >= start and stop["anchor"] in line]
    occurrence = stop.get("occurrence", 1)
    if len(hits) < occurrence:
        raise ValueError(
            f"anchor {stop['anchor']!r} has {len(hits)} matches, occurrence {occurrence} was asked for"
        )
    if len(hits) > 1 and "in" not in stop and "occurrence" not in stop:
        raise ValueError(
            f"anchor {stop['anchor']!r} matches {len(hits)} lines; narrow it, add 'in' or 'occurrence'"
        )
    return hits[occurrence - 1] + 1 + stop.get("offset", 0)


def breakpoints(plan: dict, root: pathlib.Path, side: str) -> list[dict]:
    result = []
    for stop in plan["stops"]:
        if stop.get("when", "both") not in (side, "both"):
            continue
        line = resolve(stop, side_text(plan, root, stop["file"], side))
        bp = {
            "id": stop["id"],
            "fileFullPath": str(root / plan["workspace"] / stop["file"]),
            "line": line,
        }
        if "condition" in stop:
            bp["condition"] = stop["condition"]
        result.append(bp)
    return result


def launch_config(plan: dict) -> dict:
    test = plan["test"]
    cwd = f"${{workspaceFolder}}/{plan['workspace']}"
    name = f"debug-walkthrough: {plan['id']}"
    if test["runner"] == "vitest":
        args = ["run"]
        if "config" in test:
            args += ["--config", test["config"]]
        args += [
            test["file"],
            "-t",
            test["name"],
            "--pool=forks",
            "--no-file-parallelism",
            "--test-timeout=0",
            "--hook-timeout=0",
        ]
        return {
            "type": "node",
            "request": "launch",
            "name": name,
            "cwd": cwd,
            "program": f"{cwd}/node_modules/vitest/vitest.mjs",
            "args": args,
            "autoAttachChildProcesses": True,
            "smartStep": True,
            "skipFiles": ["<node_internals>/**", "**/node_modules/**"],
            "console": "integratedTerminal",
        }
    if test["runner"] == "pytest":
        return {
            "type": "debugpy",
            "request": "launch",
            "name": name,
            "cwd": cwd,
            "python": f"{cwd}/.venv/bin/python",
            "module": "pytest",
            "args": [
                test["file"],
                "-k",
                test["name"],
                "-p",
                "no:cacheprovider",
                "--no-header",
            ],
            "justMyCode": False,
            "console": "integratedTerminal",
        }
    sys.exit(f"unknown runner {test['runner']!r}: use vitest or pytest")


def strip_jsonc(text: str) -> str:
    """Drops the comments and trailing commas VS Code allows in launch.json."""
    out: list[str] = []
    i, in_string = 0, False
    while i < len(text):
        c = text[i]
        if in_string:
            out.append(text[i : i + 2] if c == "\\" else c)
            i += 2 if c == "\\" else 1
            in_string = c != '"'
            continue
        if text.startswith("//", i):
            end = text.find("\n", i)
            i = len(text) if end < 0 else end
            continue
        if text.startswith("/*", i):
            end = text.find("*/", i + 2)
            i = len(text) if end < 0 else end + 2
            continue
        if c in "}]":
            last = len(out) - 1
            while last >= 0 and out[last].isspace():
                last -= 1
            if last >= 0 and out[last] == ",":
                del out[last]
        in_string = c == '"'
        out.append(c)
        i += 1
    return "".join(out)


def write_launch(plan: dict, root: pathlib.Path) -> str:
    path = root / ".vscode" / "launch.json"
    path.parent.mkdir(exist_ok=True)
    data = {"version": "0.2.0", "configurations": []}
    if path.exists():
        original = path.read_text()
        plain = strip_jsonc(original)
        data = json.loads(plain)
        if plain != original:
            backup = path.with_name("launch.json.bak")
            backup.write_text(original)
            print(
                f"launch.json had comments, which JSON cannot keep; the original is in {backup}"
            )
    config = launch_config(plan)
    data["configurations"] = [
        c for c in data["configurations"] if c.get("name") != config["name"]
    ] + [config]
    path.write_text(json.dumps(data, indent=2) + "\n")
    return config["name"]


def swap(plan: dict, root: pathlib.Path, side: str) -> None:
    """Checks every file before it writes any, and never overwrites one that holds neither side."""
    verify_tree(plan, root, None)
    targets = []
    for rel in plan["compare"]["files"]:
        sides = [side_text(plan, root, rel, s) for s in SIDES]
        if tree_text(plan, root, rel) not in sides:
            raise ValueError(
                f"refusing to overwrite {rel}: it matches neither side, so it holds uncommitted work"
            )
        targets.append((root / plan["workspace"] / rel, sides[SIDES.index(side)]))
    for path, text in targets:
        if text is None:
            path.unlink(missing_ok=True)
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.debug-walkthrough")
        tmp.write_text(text)
        os.replace(tmp, path)


def main() -> None:
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    command, plan = sys.argv[1], load(sys.argv[2])
    side = sys.argv[3] if len(sys.argv) > 3 else None
    if command in ("breakpoints", "swap") and side not in SIDES:
        sys.exit(f"{command} needs a side: before or after")
    root = repo_root()
    verify_revisions(plan, root)
    try:
        if command == "check":
            verify_tree(plan, root, None)
            for s in SIDES:
                for bp in breakpoints(plan, root, s):
                    print(
                        f"{s:6} {bp['id']:16} {bp['fileFullPath']}:{bp['line']}  {bp.get('condition', '')}"
                    )
        elif command == "launch":
            print(write_launch(plan, root))
        elif command == "breakpoints":
            verify_tree(plan, root, side)
            print(json.dumps(breakpoints(plan, root, side), indent=2))
        elif command == "swap":
            swap(plan, root, side)
            print(f"compare files are now at {side}")
        else:
            sys.exit(__doc__)
    except ValueError as error:
        sys.exit(str(error))


if __name__ == "__main__":
    main()
