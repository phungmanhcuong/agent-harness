"""The judgement of the learning test, exactly as PLAN.md fixed it before the first model run.

    python -m evals.analyse evals/results/<date>

For each project: the share of its 2 test tasks that pass with lessons, minus the share without lessons. An exact
sign-flip test on those 10 differences gives the p value. "Lessons help" only if (1) the average difference is above
zero with p < 0.05, (2) lessons do not cost 2 or more control tasks net, and (3) the same-project lessons beat
another project's lessons (placebo) in the same exact test.
"""

from __future__ import annotations

import itertools
import json
import sys
from pathlib import Path
from typing import Any

from evals.common import PROJECTS

ALPHA = 0.05


def sign_flip_p(diffs: list[float]) -> float:
    """Two-sided exact p value: the share of all 2^n sign flips whose average is at least as far from zero."""
    n = len(diffs)
    if n == 0:
        return 1.0
    real = abs(sum(diffs)) / n
    hits = 0
    for signs in itertools.product((1, -1), repeat=n):
        if abs(sum(s * d for s, d in zip(signs, diffs, strict=True))) / n >= real - 1e-12:
            hits += 1
    return hits / (1 << n)


def last_attempts(rows: list[dict[str, Any]]) -> dict[tuple[str, str, str], dict[str, Any]]:
    """The run that counts for each project, arm and task: its last attempt (earlier ones failed outside the model)."""
    out: dict[tuple[str, str, str], dict[str, Any]] = {}
    for r in rows:
        out[(r["project"], r["arm"], r["task"])] = r
    return out


def share(runs: dict[tuple[str, str, str], dict[str, Any]], project: str, arm: str, tasks: tuple[str, ...]) -> float | None:
    found = [runs[(project, arm, t)]["passed"] for t in tasks if (project, arm, t) in runs]
    return sum(found) / len(found) if len(found) == len(tasks) else None


def judge(rows: list[dict[str, Any]]) -> dict[str, Any]:
    runs = last_attempts(rows)
    projects = [p for p in PROJECTS if any(k[0] == p for k in runs)]
    table, helps, versus_placebo = [], [], []
    hurt = helped = 0
    for p in projects:
        without, with_, placebo = (share(runs, p, arm, ("T1", "T2")) for arm in ("without", "with", "placebo"))
        c_without, c_with = (share(runs, p, arm, ("C1",)) for arm in ("without", "with"))
        table.append({"project": p, "test_without": without, "test_with": with_, "test_placebo": placebo,
                      "control_without": c_without, "control_with": c_with})
        if without is not None and with_ is not None:
            helps.append(with_ - without)
        if with_ is not None and placebo is not None:
            versus_placebo.append(with_ - placebo)
        if c_without is not None and c_with is not None:
            hurt += c_without > c_with
            helped += c_with > c_without
    mean_help = sum(helps) / len(helps) if helps else 0.0
    mean_placebo = sum(versus_placebo) / len(versus_placebo) if versus_placebo else 0.0
    p_help, p_placebo = sign_flip_p(helps), sign_flip_p(versus_placebo)
    harm = hurt - helped >= 2
    verdict = "lessons help" if (mean_help > 0 and p_help < ALPHA and not harm and mean_placebo > 0 and p_placebo < ALPHA) else \
        "no clear effect" if not harm else "lessons do harm on control tasks"
    return {"projects": table, "differences": helps, "mean_difference": mean_help, "p": p_help,
            "versus_placebo": versus_placebo, "mean_versus_placebo": mean_placebo, "p_placebo": p_placebo,
            "control_hurt": hurt, "control_helped": helped, "harm": harm, "verdict": verdict,
            "runs_counted": len(runs), "attempts": len(rows),
            "reruns": len(rows) - len(runs)}


def _pct(x: float | None) -> str:
    return "–" if x is None else f"{round(100 * x)}%"


def report(result: dict[str, Any], rows: list[dict[str, Any]]) -> str:
    lines = ["# Learning test: results", "",
             f"**Verdict: {result['verdict']}.** Rule fixed in advance: see [../../PLAN.md](../../PLAN.md).", "",
             "| Project | Test tasks without lessons | with lessons | with another project's lessons | Control without | Control with |",
             "|---|---:|---:|---:|---:|---:|"]
    for t in result["projects"]:
        lines.append(f"| {t['project']} | {_pct(t['test_without'])} | {_pct(t['test_with'])} | {_pct(t['test_placebo'])} | "
                     f"{_pct(t['control_without'])} | {_pct(t['control_with'])} |")
    shown = [len(r.get("lessons_shown") or []) for r in rows if r["arm"] in ("with", "placebo")]
    lines += ["",
              f"- With minus without, per project: average {result['mean_difference']:+.2f}, exact sign-flip p = {result['p']:.4f}.",
              f"- With minus placebo, per project: average {result['mean_versus_placebo']:+.2f}, p = {result['p_placebo']:.4f}.",
              f"- Control tasks: lessons turned a pass into a fail in {result['control_hurt']} projects and a fail into a pass in "
              f"{result['control_helped']}. Harm is flagged at 2 or more net: {'yes' if result['harm'] else 'no'}.",
              f"- Runs counted: {result['runs_counted']}; runs made: {result['attempts']} "
              f"({result['reruns']} rerun because the model could not be reached).",
              f"- Lessons shown per run in the with-lessons and placebo runs: {sum(shown)} in {len(shown)} runs.",
              ""]
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    out = Path(argv[0])
    rows = [json.loads(line) for line in (out / "runs.jsonl").read_text().splitlines() if line.strip()]
    result = judge(rows)
    (out / "summary.json").write_text(json.dumps(result, indent=2) + "\n")
    (out / "RESULTS.md").write_text(report(result, rows))
    print(report(result, rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
