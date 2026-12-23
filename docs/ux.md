# Working with the agent

The goal: a person can follow what the agent does, understand why, step in at any moment, and undo what it did.
Each choice below names the evidence behind it. Sources that were read and checked are listed in
[research.md](research.md); a claim not checked there is not used here.

## What the evidence says

- **Show what is happening.** Nielsen's first usability heuristic is "visibility of system status"; the third is
  "user control and freedom".
- **People stop reading prompts they see too often.** In Claude Code, the share of sessions with everything
  auto-approved rises from about 20% for new users to over 40% for experienced users. The same users interrupt
  more often: they watch, and step in when something looks wrong (Anthropic, "Measuring agent autonomy", 2026).
- **The agent asking is useful.** In the same study, Claude Code stops to ask for clarification more often than
  people interrupt it.
- **Show the thing, not a story about it.** A diff, the exact command, a quote that was checked on its page: these
  can be checked by the person. An explanation written by the model cannot.

## 1. The live view

Every step appears as one short line while the agent works, in the terminal by default:

```text
🧭 Task: Where is the discount applied?  (explore mode)
💭 I look for the discount.
▶ search "discount"
  ✓ 10 matches (0.0 s)
📋 Plan: ✓ find the code · ▶ read it · ○ answer
✗ The harness's check failed (round 1); the agent is sent back:
    - shop/cart.py:40: the file has 11 lines
```

- `💭` is the model's own text for the step: its reasoning as it chose to say it.
- `▶` is a tool call in a few words; `✓` / `✗` is its result in a few words, and how long it took.
- `📋` is the agent's plan (the `plan` tool), updated as it works.
- `--quiet` shows only the result and what needs you, `--verbose` also the tool results (the first
  2,000 characters of each). Colour only in a real terminal; `NO_COLOR` turns it off.
- Control characters in what the model writes (cursor moves, bidirectional overrides) are written out, never obeyed,
  so a line on screen cannot hide what really runs. A file or a pipe gets the answer exactly as the model wrote it.
- `harness watch RUN_DIR` shows the same lines from another terminal, also for a run that was resumed.

## 2. Stepping in while it runs

- **Type a message** and press Enter: it reaches the model before its next step. ("Use pytest, not unittest.") A
  message sent while the model writes its final answer is read too: the run goes on instead of ending.
- **Ctrl-C** stops the command that is running, and pauses. The other calls of that step are not run; the agent
  can ask for them again. Then: press Enter to continue, type a message (it is sent, and the run continues), or type
  `/stop`. Ctrl-C twice stops after the step in progress, three times quits at once. In a script nobody can
  press Enter, so there the first Ctrl-C stops the run.
  A check stopped by Ctrl-C does not count as failed: it runs again after the agent's next answer.
- **`/stop`** works at any moment, also while a question waits. A stop beats an answer that came with it.
- **From another terminal or a script:** `harness say RUN_DIR "message"`, and `harness say RUN_DIR --stop`.
- A stopped run has the status `stopped` and can be resumed (`harness resume RUN_DIR`). Messages that were read but
  not yet given to the model are given after the resume, also if the run was killed.

## 3. Approvals

In `code` mode, when a person is there (a real terminal, or `--web`), the harness asks before each
edit, new file and command, and shows what will happen (the `check` tool runs your own command, so it does not ask):

```text
⏸  The agent wants to make this edit:
    --- shop/cart.py (now)
    +++ shop/cart.py (after)
    -    return round(amount - discount_percent, 2)
    +    return round(amount * (1 - discount_percent / 100), 2)
   y yes · n no (or: n <your reason>) · a yes to all file changes in this run (edits and new files)
```

- For a command: the command itself, whether it has network access, and whether the sandbox is on.
- The diff splits lines at newlines only, so a changed line ending, a missing last newline and hidden characters show.
- A "no" goes back to the model with your reason: "the person said no to this edit. Their reason: ... Do not make the
  same change another way." `no need to touch docs` keeps the whole sentence as the reason.
- A line typed in the 0.8 seconds after a question appears is not taken as its answer: it was meant for something
  else. You are told: a bare `y` or `n` is not used, and a sentence is sent as a message. A question is shown
  before it can be answered.
- While a question is open, a line that is an answer answers it: `y`, `yes`, `n`, `no`, `a`, `s`, or `n` / `no`
  followed by a reason (so "no rush, also check the tests" is a no, with that sentence as the reason). Any other line
  is sent as a message, and the question stays open. Several lines pasted at once are one message: a `y` among them
  answers nothing.
- **Against prompt fatigue:** "yes to all file changes" (edits and new files) for the rest of the run, and "yes to
  this same command". `--yes` asks nothing at all. Explore and research mode never ask: explore changes nothing, and research writes only its report.
- Nobody there: no questions. "Someone is there" means the harness's input is a terminal (or the run was
  started with `--web`). In a script or CI the input is not a terminal. Sending only the output to a file
  (`| tee run.log`) does not change this: you are still asked, and you answer in the terminal.
- If both the terminal and the web page are open, the first answer counts. An answer posted before its question was
  asked never counts.

## 4. The agent's plan, and its questions

- A `plan` tool: the agent keeps a short checklist (to do / doing / done) that you see update live. The prompt asks
  for one when the task has several steps.
- An `ask` tool, only when a person is there: the agent can ask one clear question and wait. When nobody is there, or
  with `--yes`, the tool is not offered, and the agent decides and says what it assumed.

## 5. Undo

- A code run takes snapshots of the project before it starts, and before and after every step that could change files,
  in a hidden git repository kept outside the project. They see changes made by shell commands too. What changed between
  two steps (you saved a file, another run worked) is not the run's: it is neither listed nor undone. What changes while
  a command of the run is working counts as the run's.
- The end of the run lists every change: `Changed: shop/cart.py (+1 −1), made.txt (new, +1)`.
- `harness undo RUN_DIR` puts everything back. It refuses (unless `--force`) when someone else changed one of the run's
  files too, between its steps or after it, when the run was cut off during a step, when putting a file back would delete something that is not the run's, or when snapshots stopped during the
  run. It never follows a link out of the project, and never runs if the snapshot store would be inside the project.
- Not covered, and said so at the end of the run: files that git ignores (the first 8 by name), such as `.env` or a
  package in `node_modules/`, also when a command changed them, and another repository in the project (by its folder).
  Not said at the end: an ignored file that was deleted.

## 6. The summary at the end

For a person, not a log:

```text
📚 Learned lesson L3: Money amounts are whole cents (int). It needs your approval before it is used: harness lessons approve L3 --dir /work/shop

[done] 42 s, 7 model calls, 5 tool calls, 31200 tokens, about $0.04 at API prices, 0 compactions. Run folder: /work/shop/.harness/runs/20261205-201502-code
  Changed: shop/cart.py (+1 −1)
  Undo all changes of this run: harness undo /work/shop/.harness/runs/20261205-201502-code
  The check `pytest -q` ended with exit code 0. Its last lines:
    3 passed in 0.02s
```

The lines of the check are there because an exit code can hide something: a check that ran no test at all, or
`pytest | tail`, which ends with the code of `tail`. The summary also says when no check command was given (so nothing
was verified), when tests or files that decide what the check does were changed (the check script, `package.json`),
what undo does not cover, and, if the run is not done, the command to go on with it. `harness watch` and the web page end
with the same warnings about the check.
A research run ends with the path of its report, and says that the check was on that file; of the printed answer
only the URLs are checked.

## 7. The web page (option)

`--web` (or `harness web RUN_DIR` for a run already going) prints the address of a page on this computer with the
same steps, the plan, the approval card with its diff, a question card, a message box, and Pause, Continue
and Stop. The terminal stays the default.

- **Safety:** 127.0.0.1 only; a random key in the part of the address after `#` (which browsers never send), sent in
  a header; the `Host` must be exactly `127.0.0.1:PORT` (against DNS rebinding); every action must come from the page
  itself (`Origin`), as JSON; a strict Content-Security-Policy; agent text is always shown as text. Every reply,
  errors included, goes through the same checks.
- **Behaviour, checked in a real browser:** the page keeps still (only the steps scroll); "Sent" shows at once, and a
  text that is too long is refused, never cut; Pause and Stop show at once that they were received, and take effect
  after the step in progress; a new approval card waits 0.8 seconds before its buttons work; a failed send gives the
  buttons back; a sub-agent's rows never change the page's state; the whole answer is shown when the run ends; the
  talk box closes then, and opens again when the run is resumed; if the harness is gone, the page says so.
