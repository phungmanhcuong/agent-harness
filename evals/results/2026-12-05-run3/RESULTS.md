# Run 3: results

Run 3 used the harness with the `check` tool (a failed check the agent runs itself can teach a lesson), and the trap
tests outside the project. Both ways (with and without lessons) ran on this same harness. Plan and changes:
[../../PLAN.md](../../PLAN.md).

## Step 1: learning tasks (20 runs)

| Project | Lessons written | Why |
|---|---|---|
| changelog | 1 | the agent's own check failed once (no CHANGES.md line), it fixed it, a lesson was written |
| sorted_ids | 2 (nearly the same) | the own check failed in both learning tasks (not sorted by id) |
| the other 8 | 0 | the own check passed at once: the model followed the rule from the code alone |

In the second changelog learning task, the lesson from the first was shown, and the own check passed at once.

## Step 2: with and without lessons (12 runs, changelog and sorted_ids)

| Project | Test tasks without lessons | Test tasks with lessons | Control task without | Control task with |
|---|---:|---:|---:|---:|
| changelog | 0 of 2 | **2 of 2** | passed | passed |
| sorted_ids | 0 of 2 | 0 of 2 | passed | passed |

- **changelog:** the lesson ("also add a bullet under ## Unreleased in CHANGES.md ...") was shown, and both test
  tasks passed. Without it, both failed.
- **sorted_ids:** both lessons were shown, and the model still returned unsorted lists. In its second learning task
  it had also been shown the first lesson and still made the mistake first. A possible reason, not tested: the notes
  are given "as notes that may be wrong: check them against the code", and nothing in this code shows sorting.
- **No harm seen:** both control tasks passed with lessons, including "newest first", which a wrongly applied
  "sort by id" lesson would break.

## The judgement set in advance

The other 8 projects had no lesson, so with and without would be the same setup; their difference is 0. The 10
differences are 1, 0, 0, 0, 0, 0, 0, 0, 0, 0: average +0.10, exact sign-flip p = 1.0. **Verdict: no clear effect.**
With only one project able to move, this test cannot reach p < 0.05; that limit was written down before the run.

## What this shows, and what it does not

- It shows the whole path working with a real model: a mistake the agent caught itself became a lesson, the lesson
  was chosen for a later task, and in one project it changed the result from fail to pass, without harm elsewhere.
- It does not show that lessons help in general: one project of two, small tasks written by the same person, one
  model, one run per task.
