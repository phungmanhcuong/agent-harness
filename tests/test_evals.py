"""The learning test's grader and judgement, checked without any model (PLAN.md: before the first model run)."""

from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from evals.analyse import judge, sign_flip_p
from evals.common import PROJECTS, validate

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "evals" / "results"


def test_every_task_of_every_project_is_graded_as_designed() -> None:
    """As given: fail. My fix and a second fix: pass. A wrong fix: fail. The check shows the trap in learning tasks
    only. (About 50 seconds of test runs; done in parallel.)"""
    with ThreadPoolExecutor(5) as pool:
        problems = [p for found in pool.map(validate, PROJECTS) for p in found]
    assert problems == []


def test_the_placebo_pairs_are_a_fixed_round() -> None:
    pairs = json.loads((ROOT / "evals" / "placebo.json").read_text())["pairs"]
    assert sorted(pairs) == sorted(PROJECTS) and sorted(pairs.values()) == sorted(PROJECTS)
    assert all(a != b for a, b in pairs.items())


@pytest.mark.parametrize("diffs, p", [
    ([1.0] * 10, 2 / 1024),                      # the smallest p with 10 projects
    ([0.0] * 10, 1.0),
    ([1.0, -1.0], 1.0),
    ([0.5, 0.5, 0.5] + [0.0] * 7, 2 / 8),        # zeros do not move the average under a flip
    ([], 1.0),
])
def test_the_exact_sign_flip_test(diffs: list[float], p: float) -> None:
    assert sign_flip_p(diffs) == pytest.approx(p)


def _row(project: str, arm: str, task: str, passed: bool, attempt: int = 1) -> dict[str, object]:
    return {"project": project, "arm": arm, "task": task, "passed": passed, "attempt": attempt}


def test_the_verdict_follows_the_rule_set_in_advance() -> None:
    rows = []
    for p in PROJECTS:
        rows += [_row(p, "without", "T1", False), _row(p, "without", "T2", False), _row(p, "with", "T1", True),
                 _row(p, "with", "T2", True), _row(p, "placebo", "T1", False), _row(p, "placebo", "T2", False),
                 _row(p, "without", "C1", True), _row(p, "with", "C1", True)]
    assert judge(rows)["verdict"] == "lessons help"
    hurt = rows + [_row(p, "with", "C1", False, 2) for p in PROJECTS[:2]]          # 2 control tasks lost: harm
    assert judge(hurt)["verdict"] == "lessons do harm on control tasks"
    same = [r if r["arm"] != "placebo" else {**r, "passed": True} for r in rows]     # placebo as good: no claim
    assert judge(same)["verdict"] == "no clear effect"


def test_only_the_last_attempt_of_a_run_counts() -> None:
    rows = [_row("shop_cents", "with", "T1", False, 1), _row("shop_cents", "with", "T1", True, 2)]
    result = judge(rows)
    assert result["runs_counted"] == 1 and result["reruns"] == 1


def test_the_documents_state_what_the_records_show() -> None:
    runs = [[json.loads(x) for x in (RESULTS / d / "runs.jsonl").read_text().splitlines()] for d in ("2026-12-05", "2026-12-05-run2", "2026-12-05-run3")]
    page = " ".join((ROOT / "docs" / "learning.md").read_text(encoding="utf-8").split())
    assert [int(n) for n in re.findall(r"\*\*Run \d \((?:stopped after )?(\d+) runs\)", page)] == [len(r) for r in runs]
    assert f"({sum(len(r) for r in runs)} recorded live runs" in (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    failed_without = {r["project"] for r in runs[2] if r["arm"] == "without" and not r["passed"]}
    assert len(failed_without) == 2 and "With only two projects able to move" in page
