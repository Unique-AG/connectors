"""Ask a second model one yes-or-no question about an answer of the assistant."""

import os
import shlex
import subprocess
from collections.abc import Callable

type Judge = Callable[[str, str, str], bool | None]

DEFAULT_COMMAND = "claude -p --model haiku"
_TIMEOUT_SECONDS = 120


def prompt_for(question: str, ask: str, answer: str) -> str:
    return (
        "You grade the answer of an assistant that works on the Microsoft 365 data of a user.\n"
        f"The user asked: {ask}\n"
        f"The assistant answered:\n<answer>\n{answer}\n</answer>\n"
        f"Question: {question}\n"
        "Reply with one word: yes or no."
    )


def verdict_of(reply: str) -> bool | None:
    words = reply.strip().casefold().split()
    first = words[0].strip(".!,") if words else ""
    return {"yes": True, "no": False}.get(first)


def command_judge(command: str | None = None) -> Judge:
    argv = shlex.split(command or os.environ.get("QA_JUDGE_COMMAND", DEFAULT_COMMAND))

    def judge(question: str, ask: str, answer: str) -> bool | None:
        if not argv:
            return None
        try:
            done = subprocess.run(
                argv,
                input=prompt_for(question, ask, answer),
                capture_output=True,
                text=True,
                timeout=_TIMEOUT_SECONDS,
                check=False,
            )
        except OSError, subprocess.TimeoutExpired, UnicodeDecodeError:
            return None
        return verdict_of(done.stdout) if done.returncode == 0 else None

    return judge
