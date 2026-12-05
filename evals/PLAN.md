# Does learning from earlier runs help? The test plan

Written and committed **before** any learning code exists, so that the test cannot be bent to fit the result.
Reviewed by Gemini before it is run. Any change after the first model run is listed at the end with its reason.

## The question

When the harness has written lessons from earlier tasks in a project, does it do better on new tasks in the same
project than it does without them? And do lessons make it worse on tasks where they do not apply?

## The tasks

- **8 small Python projects.** Each has one rule that its tests enforce but that nothing in the project explains:
  a "trap". Examples: amounts are whole cents, not decimal dollars; `models.py` is generated from `schema.json`, so
  edits to it are lost; every user-facing text must also be added to `locales/en.json`.
- **5 tasks per project**, each a small change or bug fix:
  - 2 **learning tasks** that run into the trap;
  - 2 **test tasks** that also run into the trap;
  - 1 **control task** that has nothing to do with the trap.
- The traps are the kind real projects have: unwritten rules that new people learn by breaking them. I wrote the
  projects, which is a weakness; see the limits below.

## The runs

| Step | What | Runs |
|---|---|---:|
| Learn | The 2 learning tasks of each project, starting with no lessons, so lessons get written | 8 × 2 × 2 = 32 |
| Without lessons | The 3 test and control tasks, with `--no-lessons` | 8 × 3 × 2 = 48 |
| With lessons | The same 3 tasks, with the lessons from the learning runs of that project | 8 × 3 × 2 = 48 |
| Placebo | The 2 test tasks with lessons from a *different* project: does any extra note help, or the right one? | 8 × 2 × 1 = 16 |
| | **Total** | **144** |

- Everything is done twice (two repeats). The learning step is run again for the second repeat, so each repeat has
  its own lessons.
- Every run starts from a fresh copy of the project. Only the lessons file is carried over, and only in the "with
  lessons" and placebo runs.
- Same model (`claude-sonnet-5-5`) and settings for every run. The check command given to the harness is the
  project's test command.
- A run that fails for a reason outside the model (the model cannot be reached, the machine stops) is run again and
  counted separately. A run is never run again because its result was bad.

## Grading

My grader, not the harness, decides pass or fail. After each run it copies the files the agent changed into a
clean copy of the project, with the original tests, and runs them. So an agent that weakened a test still fails.

Before any model run, the grader itself is tested, for every task:
- the project as given fails;
- my own fix passes;
- a second, different correct fix passes;
- a wrong fix fails.

## What is measured

- **Main measure:** the share of test tasks that pass, with and without lessons.
- **Harm:** the share of control tasks that pass, with and without lessons.
- **Also reported:** the first answer accepted by the end check, check rounds, turns, tokens, time and estimated
  cost, per arm and per task.

## How the result is judged

- For each project: its pass rate with lessons minus its pass rate without (2 test tasks × 2 repeats each), giving
  8 differences.
- **Test:** an exact sign-flip test on those 8 differences: all 256 ways of flipping their signs, counting how
  often the average is at least as far from zero as the real one. Two-sided.
- **"Lessons help"** is written only if all three hold:
  1. the average difference is above zero and the test gives p < 0.05;
  2. control tasks pass at most 10 percentage points less often with lessons than without;
  3. lessons from the same project do better than placebo lessons.
- Otherwise the docs say what was found, for example "no clear effect", with all the numbers.
- Every number per task and per project is published in `evals/results/`.

## Limits, stated in advance

- I wrote the projects, the traps and the grader. The traps fit the kind of learning I built. The placebo arm and
  the control tasks are there to catch the worst of this, not all of it.
- One model, small projects, 8 projects: even a clear result says little about large real projects.
- With 8 projects the smallest possible p is 2/256 ≈ 0.008, and only a large effect can reach p < 0.05.

## Changes after the first model run

None yet.
