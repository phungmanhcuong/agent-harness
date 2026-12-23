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

## Changes after review, before any model run (5 Dec 2026)

Gemini reviewed this plan (round 2). These changes were made before the first model run:

1. **10 projects, each run once**, instead of 8 projects run twice. More projects give the test more power than
   repeats do: with 10 projects the smallest possible p is 2/1,024.
2. **Every run starts from a fresh copy** of the task's starting files. Nothing is shared between runs except the
   frozen lessons file.
3. **Lessons are frozen after the learning tasks.** Test and control runs read them but cannot add any
   (`--lessons-read-only`). The learning tasks run one after the other, so the second sees what the first learned.
   Every lessons file is published as it was.
4. **The check does not reveal the trap in the test tasks.** In learning tasks the harness's check runs the task's
   own tests *and* the trap tests, so the agent fails, fixes it, and a lesson is written. In test and control tasks
   the check runs only the task's own tests; the trap tests are run only by my grader afterwards. This is the case
   lessons are for: a rule that the agent cannot discover in the moment, like a convention that only code review
   catches. Without it, both arms would simply pass by reading the test failure, and nothing could be learned.
5. **The grader takes only source changes.** It takes the agent's changes as a diff, keeps only files on the task's
   list of source files (never tests, test settings or fixtures), applies them to a fresh copy, runs any build step,
   then runs all tests. Deleted files are handled.
6. **Placebo in full:** the 2 test tasks of every project, with the frozen lessons of another project whose rule does
   not contradict this one (pairs fixed in advance in `evals/placebo.json`).
7. **Each task has its own test command**, so the failing tests of one task do not confuse another.
8. **Fixed settings, recorded:** model `claude-sonnet-5-5`, the SDK's default effort, 30 turns, 3 check rounds,
   600-second command limit. The SDK and CLI versions and the model id that answered are recorded with every run.
   The arms of a project run one right after the other, in a fixed order, on the same day.
9. **Harm is judged pair by pair:** for the control tasks, count the projects where lessons turned a pass into a
   fail, and the reverse. Harm is flagged if lessons cost 2 or more control tasks net.
10. **Judging, restated:** "lessons help" only if (1) the exact sign-flip test on the 10 project differences gives
    p < 0.05 with the average above zero, (2) no harm is flagged, and (3) same-project lessons beat placebo lessons
    in the same exact test.

New run count: learning 10 × 2 = 20; without lessons 10 × 3 = 30; with lessons 30; placebo 10 × 2 = 20. **Total
100.** About 25 more go to the live checks of the other features; the rest of the 200 is kept for reruns after
failures outside the model.

## Details settled while building the test, before any model run (5 Dec 2026)

None of these changes what is measured or how it is judged. They are written down before the first model run.

1. **The grader was tested first**, on all 50 tasks: as given fails, my fix passes, a second fix passes, a wrong fix
   fails; the learning tasks' check catches the wrong fix, the test tasks' check lets it pass (so it hides the trap).
   This is `tests/test_evals.py`.
2. **Lessons need no person in this test.** The harness only uses a lesson built on check output after a person
   approves it. Nobody approves here, so every run that may use lessons gets `--use-unapproved-lessons`: the
   learning runs (so the second sees what the first wrote) and the with-lessons and placebo runs.
3. **Placebo lessons go through the harness's normal choice**, like any lessons: a lesson that does not fit the task,
   or names files that do not exist, is not shown. How many lessons each run was shown is recorded and reported.
4. **Each run gets a fresh copy of the frozen lessons**, so counts written during one run never reach another.
5. **One project has no trap test file:** in models_gen the trap is the build step (`python3 tools/gen.py`), which
   the learning tasks' check runs first and the grader always runs.
6. **The grader runs the agent's code in the harness's sandbox** (no network, writes only inside its copy).
7. **Order:** step 1 runs the learning tasks of every project; step 2 runs, for every project, without lessons, then
   with lessons, then placebo. Up to 5 projects run at the same time; the runs of one project are always one after
   another.

## Changes after the first model run (5 Dec 2026, written before run 2 started)

Run 1 (100 runs) is published as it came out: [results/2026-12-05](results/2026-12-05/RESULTS.md), with a note on
why it says nothing about lessons. These changes come from what went wrong in it, not from its comparison (which had
no lessons to compare):

1. **No lesson was written in run 1.** The learning tasks had their trap tests inside the project. In 18 of the 20
   learning runs the agent read them first (models_gen has none), and in all 20 it passed the check at once, so nothing
   failed and nothing was learned. **Change:** the trap tests are never inside the project. A learning task's check
   runs them from a folder outside it, so the agent meets the rule only when the check fails, which is the case lessons
   are for.
2. **Even a fitting lesson would rarely have been shown.** A check without any model (one plausible lesson per project)
   found that the word-overlap choice picked it for 7 of the 20 test tasks: a short task and a short lesson share
   few words. **Change in the harness:** a project with 5 usable lessons or fewer shows them all (best first); the
   word-overlap choice applies only when there are more. The same check then gave 20 of 20. Whether showing them does
   harm is what the control tasks measure.
3. **Run 2 runs the learning, with-lessons and placebo arms again (70 runs).** The without-lessons arm of run 1 is
   reused: it never uses lessons, ran on the same model and the same harness code on the same day, and the change in
   point 2 does not touch a run with `--no-lessons`.
4. **The judgement is unchanged.** Run 1 already shows a limit worth stating now: without lessons the model passed
   the test tasks of 8 of the 10 projects every time. With only 2 projects able to improve, the exact test cannot go
   below p = 0.5, so the rule set in advance cannot say "lessons help" in run 2. As an extra look, clearly marked as
   not part of the judgement, the report also gives those 2 projects on their own.

## Changes after run 2 (5 Dec 2026, written before run 3 started)

Run 2 was stopped after 41 recorded runs: [results/2026-12-05-run2](results/2026-12-05-run2/NOTE.md).

1. **Again no lesson was written: the agent tests its own work.** The harness tells the agent its check command; the
   agent ran it itself, saw it fail, fixed the code, and only then answered. So the harness's end check passed at once
   in all 20 learning runs, and the harness, which learned only from a failed end check, never saw the mistake.
   **Change in the harness:** a `check` tool in code mode runs the same check command; a failed check that the agent
   ran itself (with that tool, or the check command in the shell) counts as evidence, like a failed end check. The
   run must still end done, with a change, without touching a test.
2. **Run 3 = the learning tasks (20 runs) and the with-lessons tasks (30 runs), no placebo, no automatic reruns.**
   The live runs approved are 200; 146 are used. The placebo arm is left out to stay within them: the rule set in
   advance cannot say "lessons help" in this test anyway (point 4 above). The without-lessons arm of run 1 is reused
   as before. If the learning runs again write no lesson, the with-lessons runs are not made.

## Changes after run 3's learning step (6 Dec 2026, written before its next step)

1. **Lessons were written in 2 projects** (changelog, sorted_ids): exactly the 2 whose rule the model breaks on its
   own. In the other 8, the agent's own check passed at once, so there was nothing to learn.
2. **Run 1's without-lessons runs cannot be reused after all:** they ran on the harness before the `check` tool, so
   a comparison with them would mix two changes. **Change:** for the 2 projects with lessons, the without-lessons and
   with-lessons tasks are both run now, on the same harness (12 runs: T1, T2 and C1, each way). The other 8 projects
   have no lesson, so both ways would be the same setup; their difference is counted as 0. Placebo is not run.
3. The judgement is computed as set in advance, with those zeros, and the 2 projects are also shown on their own.
