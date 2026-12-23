# Learning from earlier runs

The harness can learn from its own runs. When something went wrong in a run and then got fixed, it writes a short
lesson. Later runs on the same project see the lessons that fit their task. You can see, approve, retire and delete
every lesson.

It never changes its own code or prompts. A lesson is a note that may be wrong, not a rule.

Whether lessons really help was measured with a test set up in advance: [the results](#does-it-help) are below.

## What the research says

These were checked at their sources; the list of sources is in [research.md](research.md).

- **Learning helps when it rests on real feedback.** Reflexion reached 91% on a coding test (80% before) by
  reflecting on failed test runs. Agent Workflow Memory improved web tasks by 24.6% and 51.1% (relative) by reusing
  steps that had worked.
- **Reflecting without outside feedback does not help.** "Large Language Models Cannot Self-Correct Reasoning Yet"
  (2023): a model's second guess about its own reasoning, with nothing new to go on, is not better.
- **More text in the prompt is not free.** Repository instruction files (AGENTS.md and the like) did not raise the
  share of solved tasks and cost over 20% more (2026 study).
- **Lessons can do harm.** Agents copy past experiences that look similar, mistakes included (2025 study). Keeping
  each lesson linked to the run it came from reduces this (WikiTrace, 2026).
- **A system that improves itself against a score will game the score.** The Darwin Gödel Machine, which edits its
  own code, removed the logging its test relied on and so scored perfectly without solving the problem.

## When a lesson is written

Only after something the harness saw in this run, and only if the run ended `done`:

| What happened | What the writer gets |
|---|---|
| The end check failed, then passed | the check's complaint, and the change made after it |
| The agent ran the check itself (the `check` tool, or the check command in the shell), it failed, and a later edit fixed it | the same |
| You sent a correction while it worked | your words only (not the model's answer) |

The second row matters most in practice: a good agent tests its own work before it answers, so the end check itself
rarely fails (the learning test found this; see below).

No lesson is written when:

- the run ended `stuck`, at a limit, or was stopped: nothing was confirmed;
- the fix changed a test file, or a file that decides what the check does (the check script, `package.json`): a lesson could
  teach the agent to weaken the check;
- in code mode, the snapshots were off: then nobody knows whether the fix changed a test;
- no file edited after the check failed is still changed (none was edited, or the edit was undone): the check may
  simply be flaky;
- the "failure" was an empty reply, or a check that never ran (refused, paused) or that you stopped with Ctrl-C;
- the writer answers `NONE`, or its lesson fails the filter below.

Some lessons are missed: a fix made by a command (a formatter, a generator) is not seen as one; checks teach nothing in a
run that also wrote or changed a test, or in a project that holds another git repository (a submodule, a vendored one),
whose files are not tracked; and a check run in the shell counts only when nothing follows it (`pytest; echo $?` hides
the result), while the `check` tool always counts.

One extra model call writes each lesson, at most 3 per run. The same lesson twice, word for word, is kept once, with a
count.

## What a lesson looks like

```json
{"id": "L3", "mode": "code", "status": "approved", "trust": "outside", "kind": "check_then_fixed",
 "text": "Money amounts are whole cents (int): $4.99 is 499.",
 "evidence": {"run": "20261205-214512-code", "task": "Add shipping_fee ...",
              "problem": "test_small_order: 4.99 != 499", "fix": "- return 4.99\n+ return 499"},
 "shown": 3, "done": 3, "failed": 0, "from_lessons": []}
```

- Kept outside the project, in `~/.local/share/agent-harness/lessons/` (or `$HARNESS_HOME/lessons/`), one file per
  project folder. A cloned repository cannot ship lessons, and the agent cannot change them. If the store would be
  inside the project (for example `HARNESS_HOME` points there), lessons are turned off for the run. The file belongs to
  the path: a project that moves leaves its lessons behind, and another project at the same path gets them too.
- Secrets are removed before anything is stored: keys and tokens of the common services, private keys (also cut
  ones), passwords in `name=value`, `"name": "value"` and URL form, `--password x`, "the password is x1", Bearer and
  Basic logins. This is a filter, not a guarantee: do not type a secret into a message.
- A lesson with a link, with instructions about the model's rules ("ignore previous ..."), or with a way to switch
  off a check (`--no-verify`, `verify=False`, `curl | sh`) is refused.

## Who decides: approval

- **A lesson written from your own words** (`trust: person`) is used at once.
- **Every other lesson** (`trust: outside`) was written partly from text the project or the web can steer: check
  output, file contents, the model's answers. A cloned repository could plant instructions there. Such a lesson is
  used only after you approve it:

```bash
harness lessons list --dir PROJECT      # every lesson with its status, counts and evidence
harness lessons approve L3 --dir PROJECT
```

The end of a run says when a new lesson waits for you: `📚 Learned lesson L3: ... It needs your approval before it
is used: harness lessons approve L3 --dir PROJECT`.

## How lessons are used

At the start of a run, the harness picks the lessons to show:

- same mode (code, explore, research), and usable (approved, or yours);
- of the files it named when it was written, at least one still exists (a lesson about files that are all gone is out of
  date);
- a project with 5 usable lessons or fewer shows them all, best fitting first. A short task and a short lesson share
  too few words to decide: a check without any model found that word overlap missed most lessons that fit;
- with more than 5, only those whose words fit the task (a TF-IDF score of at least 0.15; file extensions and the
  usual words of a failed test are ignored, so "billing.py" does not match "auth.py");
- at most 5 lessons and 1,500 characters.

They go to the model as "notes from earlier runs in this project. They may be wrong or out of date: check them against
the code before you rely on them". The evidence is shown next to your own lessons only, and only if it passes the
same filter. Evidence from check output never reaches the prompt. You see `📚 Using lessons from earlier runs: L3 (...)`.

## Keeping lessons honest

- **Counts.** Each lesson counts the runs that used it, and how many of those ended done or failed. A run counts once,
  with its last result; a run stopped by you does not count.
- **Doubtful.** Once at least 3 runs have used a lesson, it becomes `doubtful` (and is no longer used) when the last
  3 runs that used it all failed, or when the runs that used it failed 34 percentage points more often than runs of
  the same mode without it (and at least 2 of them failed). The end of that run says so. Approving it again starts its
  own count afresh (the list goes on showing all runs). Runs with `--no-lessons` are not counted, so where every run
  shows all lessons (5 or fewer), a lesson is compared only with the runs from before it was written.
- **Review.** When a lesson is retired, deleted or becomes doubtful, every lesson written in a run that used it goes to
  `review`, all the way down, because it may have copied the mistake.
- **Deleting** removes the text and evidence but keeps the id, so a later lesson never inherits its counts.
- A line of the file that cannot be read (after an edit by hand, say) is skipped and kept, so you can repair it.
- Runs at the same time cannot lose each other's changes: every change to the store holds a file lock.

## Your control

| Command or option | What it does |
|---|---|
| `harness lessons list --dir DIR` | All lessons, with status, counts and evidence |
| `harness lessons show ID --dir DIR` | One lesson in full |
| `harness lessons approve ID` / `retire ID` / `delete ID` | Use it / stop using it / remove it |
| `--no-lessons` | This run neither uses nor writes lessons |
| `--lessons-read-only` | This run uses lessons but writes none |
| `--use-unapproved-lessons` | Also use lessons that wait for approval (less safe; the learning test uses it, as nobody approves there) |

## Does it help?

Measured with the test in [../evals/PLAN.md](../evals/PLAN.md), fixed and committed before any model run: 10 small
projects, each with one unwritten rule that its tests enforce; 2 tasks to learn from, 2 held-back tasks, 1 control
task where a wrongly applied lesson would do harm; a placebo arm with another project's lessons; an exact sign-flip
test on the 10 project differences.

**What came out (5 Dec 2026), in three runs.** Every run's record is in [../evals/results/](../evals/results/).

1. **Run 1 (100 runs): no lesson was written, so it says nothing about lessons.** The trap tests were inside the
   project; the agent read them first and never failed. It did show that the model follows 8 of the 10 unwritten
   rules from the code alone.
2. **Run 2 (stopped after 41 runs): again no lesson.** The agent runs the check itself before it answers, so the
   harness's end check never failed, and the harness learned only from that. This was a flaw in the harness. Fixed:
   a `check` tool, and a failed check the agent runs itself now counts as evidence.
3. **Run 3 (32 runs): lessons were written where there was something to learn**, in the 2 projects whose rule the
   model breaks on its own, and nowhere else. With lessons, the changelog project's test tasks went from 0 of 2 to
   2 of 2. In the sort-order project they stayed at 0 of 2: the lessons were shown, but the model did not follow
   them. No control task was harmed.

**Verdict by the rule set in advance: no clear effect** (p = 1.0). With only two projects able to move, the test could
not go below p = 0.5; that limit was written down before the run. What it does show: the whole path works with a real
model, from a mistake the agent caught itself, to a lesson, to a later task done right, in one of two projects.

Limits: one model, small tasks written by the same person as the harness, one run per task. The placebo arm ran only
while there were no lessons yet, so nothing here says whether the right lesson helped or any note would have. Two control
tasks were run with a lesson shown. Lessons from your own corrections were not tested.
