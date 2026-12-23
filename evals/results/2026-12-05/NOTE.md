# Run 1: why this run says nothing about lessons

- **No lesson was written.** In all 20 learning runs the end check passed on the first try (0 failed checks), so the
  harness had nothing to learn from, and every frozen lessons file is empty. The with-lessons and placebo runs were
  shown 0 lessons in 50 runs. The verdict "no clear effect" is therefore not a result about lessons.
- **The cause is the test design, not the model.** In the learning tasks the trap tests were inside the project. In
  18 of the 20 learning runs (models_gen has no trap test) the agent read `tests/test_L1_extra.py` (or L2) before its
  first edit, followed the rule, and ran the tests itself before answering. Example (changelog L1): read app/text.py,
  list tests, read tests/test_L1.py, read tests/test_L1_extra.py, read CHANGES.md, edit app/text.py, edit CHANGES.md,
  run the tests.
- **What it does show:** without any lessons, the model followed 8 of the 10 unwritten rules from the code alone
  (test tasks passed 100%). Only two traps caught it: the changelog line (0%) and the sort order by id (0%).
- What changed for run 2 is written in [../../PLAN.md](../../PLAN.md), under "Changes after the first model run",
  before run 2 started.
