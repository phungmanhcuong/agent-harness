# Run 2: stopped early, again no lesson written

- **Stopped after 41 recorded runs** (all 20 learning runs, 15 with-lessons and 6 placebo runs; up to 5 more were cut
  off). With no lessons written, the with-lessons and placebo runs could only repeat run 1, so the rest was not run.
- **No lesson was written, for a new reason: the agent checks its own work.** The trap tests were now outside the
  project, as planned. But the harness tells the agent its check command, and the agent ran it itself before
  answering. Example (changelog L1): it added `word_count`, ran the check (`...run_checks.py; echo exit=$?` printed
  `exit=1`), read CHANGES.md, added the line, ran the check again (`exit=0`), and only then answered. So the
  harness's own end check passed at once (0 failed checks in all 20 learning runs), and the harness, which learned
  only from a failed end check, never saw the mistake.
- **This is a flaw in the harness, not in the test:** a good agent always tests its own work, so the trigger
  "the end check failed" misses the most common way a lesson shows up. The change made before run 3 is written in
  [../../PLAN.md](../../PLAN.md).
