"""Runs the learning test with a real model, exactly as PLAN.md fixed it before the first model run.

    uv run python -m evals.run --out evals/results/<date> --work <private folder> [--projects a,b] [--workers 5]

Step 1, every project: the 2 learning tasks, one after the other, with one fresh lessons store; then its lessons are
frozen. Step 2, every project, in this order: the test and control tasks without lessons, the same tasks with the
frozen lessons (read only), and the 2 test tasks with another project's frozen lessons (placebo, evals/placebo.json).

Every run starts from a fresh copy of its start files. A run is never repeated because of its result; only a run
whose model could not be reached (status model_error) is made again, up to twice, and every attempt is recorded.
--work holds the raw records (they contain local paths); --out gets copies with those paths replaced.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from agent_harness.lessons import store_for
from agent_harness.transcript import load
from evals.common import PROJECTS, agent_changes, check_command, grade, make_workspace, project, task, write_hidden

MODEL = "claude-sonnet-5-5"
MAX_TURNS = 30
RUN_TIMEOUT = 45 * 60
ARMS = {"learn": ("L1", "L2"), "without": ("T1", "T2", "C1"), "with": ("T1", "T2", "C1"), "placebo": ("T1", "T2")}
FLAGS = {"learn": ["--use-unapproved-lessons"], "without": ["--no-lessons"],
         "with": ["--lessons-read-only", "--use-unapproved-lessons"], "placebo": ["--lessons-read-only", "--use-unapproved-lessons"]}
_write = threading.Lock()


class Runner:
    def __init__(self, out: Path, work: Path, model: str, harness: Path) -> None:
        self.out, self.work, self.model, self.harness = out, work, model, harness
        self.pairs: dict[str, str] = json.loads((Path(__file__).parent / "placebo.json").read_text())["pairs"]
        self.count = 0
        self.arms = ["without", "with", "placebo"]
        self.attempts = 3

    def scrub(self, text: str) -> str:
        for real, shown in ((self.work.resolve(), "$WORK"), (self.work, "$WORK"), (Path.home().resolve(), "~"), (Path.home(), "~")):
            text = text.replace(str(real), shown)
        # A text cut short can hold only the end of the work folder's path: that part goes too.
        tail = re.escape("/".join(self.work.resolve().parts[-3:]))
        return re.sub(rf"[A-Za-z0-9/._-]*{tail}", "$WORK", text)

    def workspace(self, name: str) -> Path:
        return self.work / "projects" / name   # the same path for every run of a project: lessons are kept per path

    def frozen(self, name: str) -> Path:
        return self.work / "frozen" / f"{name}.jsonl"

    def home_for(self, name: str, arm: str, tid: str) -> Path:
        if arm == "learn":
            return self.work / "homes" / name / "learn"
        home = self.work / "homes" / name / f"{arm}-{tid}"
        if home.exists():
            shutil.rmtree(home)
        source = {"with": name, "placebo": self.pairs[name]}.get(arm)
        if source is not None and self.frozen(source).exists():
            target = store_for(self.workspace(name), base=home).path
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(self.frozen(source), target)   # a fresh copy each run: nothing one run does reaches the next
        return home

    def one(self, name: str, arm: str, tid: str) -> dict[str, Any]:
        p, t = project(name), task(project(name), tid)
        for attempt in range(1, self.attempts + 1):
            ws = self.workspace(name)
            make_workspace(ws, p, t)
            hidden = self.work / "hidden" / name / tid   # outside the project: the agent meets these only when the check fails
            if t["kind"] == "learn":
                write_hidden(hidden, t)
            home = self.home_for(name, arm, tid)
            argv = [str(self.harness), "code", t["text"], "--dir", str(ws), "--check", check_command(p, t, hidden), "--model", self.model,
                    "--max-turns", str(MAX_TURNS), "--yes", "--quiet", *FLAGS[arm]]
            started = time.time()
            try:
                done = subprocess.run(argv, env={**os.environ, "HARNESS_HOME": str(home)}, stdin=subprocess.DEVNULL,
                                      capture_output=True, text=True, timeout=RUN_TIMEOUT, check=False)
                code, output = done.returncode, done.stdout + done.stderr
            except subprocess.TimeoutExpired as e:
                code, output = -1, f"stopped by the runner after {RUN_TIMEOUT} s: {e}"
            with _write:
                self.count += 1
            row = self.record(name, arm, t, ws, attempt, code, output, time.time() - started)
            if row["status"] not in ("model_error", "no_record"):
                return row
        return row

    def record(self, name: str, arm: str, t: dict[str, Any], ws: Path, attempt: int, code: int, output: str, seconds: float) -> dict[str, Any]:
        p = project(name)
        runs = sorted((ws / ".harness" / "runs").glob("*")) if (ws / ".harness" / "runs").exists() else []
        row: dict[str, Any] = {"project": name, "arm": arm, "task": t["id"], "kind": t["kind"], "attempt": attempt, "exit": code,
                               "asked_model": self.model, "wall_seconds": round(seconds, 1)}
        if not runs:
            row.update(status="no_record", passed=False, output=self.scrub(output[-1500:]))
        else:
            run_dir = runs[-1]
            loaded = load(run_dir / "transcript.jsonl")
            events = [json.loads(line) for line in (run_dir / "transcript.jsonl").read_text().splitlines() if '"type": "event"' in line]
            names = [e.get("name") for e in events]
            usage = (loaded.end or {}).get("usage", {})
            changes = agent_changes(p, t, ws)
            g = grade(p, t, changes)
            row.update(status=str((loaded.end or {}).get("status", "no_end")), passed=g.passed,
                       grader=self.scrub(g.output[-1500:]),
                       check_rounds=names.count("check_failed"), first_answer_accepted="check_failed" not in names,
                       self_checks_failed=names.count("self_check_failed"),
                       check_tool_calls=sum(1 for e in events if e.get("name") == "tool_start" and e.get("tool") == "check"),
                       lessons_shown=next((e.get("ids") for e in events if e.get("name") == "lessons_used"), []),
                       lessons_learned=[e.get("id") for e in events if e.get("name") == "lesson_learned"],
                       models_answered=sorted({str(e.get("model")) for e in events if e.get("name") == "model_answered"}),
                       model_calls=usage.get("model_calls"), input_tokens=usage.get("input_tokens"),
                       output_tokens=usage.get("output_tokens"), cost_usd=usage.get("cost_usd"), seconds=usage.get("seconds"),
                       changed=sorted(changes))
            keep = self.out / "runs" / f"{name}-{arm}-{t['id']}-{attempt}"
            keep.mkdir(parents=True, exist_ok=True)
            (keep / "transcript.jsonl").write_text(self.scrub((run_dir / "transcript.jsonl").read_text()))
            (keep / "changes.json").write_text(self.scrub(json.dumps(changes, indent=2, ensure_ascii=False)) + "\n")
        with _write, (self.out / "runs.jsonl").open("a") as f:
            f.write(self.scrub(json.dumps(row, ensure_ascii=False)) + "\n")   # no local paths in what is published
        print(f"{name:17} {arm:8} {t['id']} attempt {attempt}: {row['status']:12} passed={row['passed']}", flush=True)
        return row

    def learn(self, name: str) -> None:
        for tid in ARMS["learn"]:
            self.one(name, "learn", tid)
        home = self.home_for(name, "learn", "")
        store = store_for(self.workspace(name), base=home).path
        self.frozen(name).parent.mkdir(parents=True, exist_ok=True)
        if store.exists():
            shutil.copyfile(store, self.frozen(name))
        else:
            self.frozen(name).write_text("")
        (self.out / "lessons").mkdir(parents=True, exist_ok=True)
        (self.out / "lessons" / f"{name}.jsonl").write_text(self.scrub(self.frozen(name).read_text()))

    def test(self, name: str) -> None:
        for arm in self.arms:
            for tid in ARMS[arm]:
                self.one(name, arm, tid)


def versions(model: str) -> dict[str, Any]:
    out: dict[str, Any] = {"model": model, "max_turns": MAX_TURNS, "check_rounds": 3, "command_limit_s": 600,
                           "python": sys.version.split()[0]}
    try:
        import claude_agent_sdk
        out["claude_agent_sdk"] = getattr(claude_agent_sdk, "__version__", "?")
    except ImportError:
        out["claude_agent_sdk"] = None
    try:
        out["claude_cli"] = subprocess.run(["claude", "--version"], capture_output=True, text=True, timeout=30).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        out["claude_cli"] = None
    return out


def main(argv: list[str]) -> int:
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("--out", required=True)
    a.add_argument("--work", required=True)
    a.add_argument("--projects", default=",".join(PROJECTS))
    a.add_argument("--workers", type=int, default=5)
    a.add_argument("--model", default=MODEL)
    a.add_argument("--arms", default="learn,without,with,placebo", help="which arms to run (run 2 reuses run 1's without arm)")
    a.add_argument("--attempts", type=int, default=3, help="tries per run when the model cannot be reached (1: never rerun)")
    args = a.parse_args(argv)
    out, work = Path(args.out), Path(args.work)
    out.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    names = [n for n in args.projects.split(",") if n]
    runner = Runner(out, work, args.model, Path(sys.executable).parent / "harness")
    runner.attempts = max(1, args.attempts)
    (out / "settings.json").write_text(json.dumps({**versions(args.model), "projects": names, "started": time.strftime("%Y-%m-%d %H:%M")},
                                                  indent=2) + "\n")
    arms = [x for x in args.arms.split(",") if x]
    runner.arms = [x for x in ("without", "with", "placebo") if x in arms]
    if "learn" in arms:
        with ThreadPoolExecutor(args.workers) as pool:
            list(pool.map(runner.learn, names))
    if runner.arms:
        with ThreadPoolExecutor(args.workers) as pool:
            list(pool.map(runner.test, names))
    print(f"harness runs made: {runner.count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
