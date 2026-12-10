import json

from pr_risk.github import set_risk_label, upsert_comment


class FakeGh:
    def __init__(self, answers: dict[str, str]) -> None:
        self.answers: dict[str, str] = answers
        self.calls: list[tuple[list[str], str | None]] = []

    def __call__(self, args: list[str], stdin: str | None) -> str:
        self.calls.append((args, stdin))
        return next((v for k, v in self.answers.items() if k in " ".join(args)), "")


def test_a_first_run_creates_the_comment() -> None:
    gh = FakeGh({})
    assert upsert_comment(gh, "o/r", 7, "body") == "created"
    args, stdin = gh.calls[-1]
    assert args[:4] == ["api", "--method", "POST", "repos/o/r/issues/7/comments"]
    assert stdin is not None
    assert json.loads(stdin) == {"body": "body"}


def test_a_later_run_updates_the_comment_it_found() -> None:
    gh = FakeGh({"--paginate": "55\n"})
    assert upsert_comment(gh, "o/r", 7, "body") == "updated"
    assert gh.calls[-1][0][:4] == ["api", "--method", "PATCH", "repos/o/r/issues/comments/55"]


def test_the_search_for_the_comment_is_limited_to_the_bot() -> None:
    gh = FakeGh({})
    upsert_comment(gh, "o/r", 7, "body")
    assert 'select(.user.login == "github-actions[bot]"' in " ".join(gh.calls[0][0])


def test_the_label_replaces_the_other_risk_labels() -> None:
    gh = FakeGh({"/labels --jq": "bug\nrisk:low\nrisk:high\n"})
    set_risk_label(gh, "o/r", 7, "medium")
    joined = [" ".join(args) for args, _ in gh.calls]
    assert any(c.startswith("label create risk:medium") and "--force" in c for c in joined)
    assert any("POST repos/o/r/issues/7/labels" in c for c in joined)
    assert any("DELETE repos/o/r/issues/7/labels/risk%3Alow" in c for c in joined)
    assert any("DELETE repos/o/r/issues/7/labels/risk%3Ahigh" in c for c in joined)
    assert not any("labels/bug" in c for c in joined)


def test_the_label_is_left_alone_when_it_is_already_the_only_one() -> None:
    gh = FakeGh({"/labels --jq": "risk:low\n"})
    set_risk_label(gh, "o/r", 7, "low")
    assert not any(
        "POST" in args or "DELETE" in args for args, _ in gh.calls for args in [" ".join(args)]
    )
