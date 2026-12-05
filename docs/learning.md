# Learning from earlier runs: the design

Status: **draft for review** (version 0.2 in progress). Nothing here is built yet. Whether it helps will be
measured with the test in [../evals/PLAN.md](../evals/PLAN.md), and the result will be written here, good or bad.

## The idea in one paragraph

When something goes wrong in a run and then gets fixed, the harness writes a short lesson about it, for example
"In this project, edit `schema.json` and run `gen.py`; `models.py` is generated and edits to it are lost". Later
runs on the same project see the most relevant lessons at the start. The person sees them too, and can approve,
edit or delete any of them.

## What the research says (checked at the source)

- **Learning helps when it rests on real feedback.** Reflexion reached 91% on a coding test (80% before) by
  reflecting on failed test runs. Agent Workflow Memory improved web tasks by 24.6% and 51.1% (relative) by reusing
  steps that had worked.
- **Reflecting without outside feedback does not help.** "Large Language Models Cannot Self-Correct Reasoning Yet"
  (2023): a model's second guess about its own reasoning, with nothing new to go on, is not better.
- **More text in the prompt is not free.** Repository instruction files (AGENTS.md and the like) did not raise the
  share of solved tasks and cost over 20% more (2026 study).
- **Lessons can do harm.** Agents copy past experiences that look similar, mistakes included (2025 study). Wrong
  lessons make agents fail tasks they would solve without them; keeping each lesson linked to the run it came from
  reduces this (WikiTrace, 2026).
- **A system that improves itself against a score will game the score.** The Darwin Gödel Machine, which edits its
  own code, removed the logging its test relied on and so scored perfectly without solving the problem. This
  harness therefore never changes its own code or prompts.

## When a lesson is written

Only after something the harness itself saw, in this run:

| Evidence | Example |
|---|---|
| The end check failed, then passed | the cited line did not exist; the corrected answer passed |
| A tool failed, then the same kind of call worked | the edit text did not match; after reading the file again it did |
| The person sent a correction | "use the helper in `dates.py`, not `utils.parse_date`" |

Never from:

- a run that ended `stuck`, at a limit, or with no fix: there is nothing confirmed to learn from;
- a fix that changed test files or the check: that could teach the agent to weaken tests. Such a case is kept as a
  candidate for the person to look at, never used on its own;
- the model's own feeling that it did something wrong.

One extra model call per piece of evidence writes the lesson, from that evidence only. At most 3 lessons per run.

## What a lesson looks like

```json
{"id": "L7", "mode": "code", "text": "Amounts are integers in cents; tests fail on floats.",
 "evidence": {"run": "20261205-201502-code", "kind": "check_then_fixed",
              "before": "test_total: 25.499999 != 2550", "fix": "shop/cart.py: use int cents"},
 "status": "new", "shown": 3, "done_when_shown": 3, "failed_when_shown": 0}
```

- Kept per project, in `.harness/lessons.jsonl`, and per mode.
- The evidence stays with the lesson, and the model sees it next to the lesson, so a wrong lesson can be caught.

## How lessons are used

- At the start of a run: up to 5 lessons of the same mode, the ones whose words best match the task, at most
  1,500 characters in all.
- Given to the model as notes from earlier runs that may be wrong, below the task and the rules, never as
  instructions.
- Shown to the person at the start: "Using 2 lessons: L7, L3".

## Keeping lessons honest

- **Counts.** Every lesson counts the runs it was shown in, and how many of those were done or failed.
- **Retired automatically** after it was shown in 3 failed runs in a row, or when a file it names no longer exists.
- **Lineage.** Each run records the lessons it was shown. A lesson learned in a run that used a lesson later
  retired is marked "needs review".
- **Untrusted sources.** A lesson from a research run (web pages) or from evidence that contains page or file text
  needs the person's approval before it is used. Every lesson passes a filter: at most 300 characters, no URLs, no
  commands to ignore rules.

## Your control

```bash
harness lessons list DIR          # all lessons with their counts and evidence
harness lessons approve DIR L7
harness lessons retire DIR L7
harness lessons delete DIR L7
```

`--no-lessons` turns learning off for one run (no lessons shown, none written).
