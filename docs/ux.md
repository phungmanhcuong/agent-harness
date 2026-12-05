# Working with the agent: the design

Status: **draft for review** (version 0.2 in progress). What is built is marked ✅; the rest is the plan.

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

## 1. The live view ✅

Every step appears as one short line while the agent works, in the terminal by default:

```text
💭 I look for the discount.
▶ search "discount"
  ✓ 10 matches (0.0 s)
✗ The harness's check failed (round 1); the agent is sent back:
    - shop/cart.py:40: the file has 11 lines
```

- `💭` is the model's own text for the step: its reasoning as it chose to say it.
- `▶` is a tool call in a few words; `✓` / `✗` is its result in a few words, and how long it took.
- `--quiet` shows only the result, `--verbose` the full tool results. Colour only in a real terminal; `NO_COLOR`
  turns it off.
- `harness watch RUN_DIR` shows the same lines from another terminal.

## 2. Stepping in while it runs

- **Type a message** and press Enter: it reaches the model before its next step. ("Use pytest, not unittest.")
- **Ctrl-C** pauses after the current step and asks: continue, send a message, or stop. Ctrl-C twice stops at once.
- **From another terminal or a script:** `harness say RUN_DIR "message"`, and `harness say RUN_DIR --stop`.
- A stopped run has the status `stopped` and can be resumed.

## 3. Approvals

In `code` mode, when a person is there (a real terminal, or the web page is open), the harness asks before each
edit, new file and command, and shows what will happen:

```text
⏸  The agent wants to edit shop/cart.py:
    -    return round(amount - discount_percent, 2)
    +    return round(amount * (1 - discount_percent / 100), 2)
   [y] yes  [n] no  [a] yes to all edits in this run  (or type a reason to say no)
```

- For a command: the command itself, and whether it has network access.
- A "no" goes back to the model as the result of that step, with the person's reason, so it can change course.
- **Against prompt fatigue:** "yes to all edits" and "yes to all commands" for the rest of the run. `--yes` asks
  nothing at all. Explore and research mode never ask: explore changes nothing, and research writes only its own
  report folder.
- Nobody there (a script, CI, output piped to a file): no questions, as before.
- Sub-agents only read, so they never ask.

## 4. The agent's plan, and its questions

- A `plan` tool: the agent keeps a short checklist (to do / doing / done) that the person sees update live. The
  prompt asks for one when the task has several steps.
- An `ask` tool, only when a person is there: the agent can ask a question and wait for the answer. When nobody is
  there the tool says so, and the agent must decide and say what it assumed.

## 5. Undo

- Before a run first changes a file with `edit` or `write`, the harness keeps a copy of the file as it was.
- `harness undo RUN_DIR` puts every such file back and removes the files the run created. It refuses a file that
  was changed again after the run, unless forced.
- Changes made by shell commands are not covered, and the summary says so.

## 6. The summary at the end

For a person, not a log:

```text
✅ Done in 42 s · 7 model calls · about $0.04
   Changed: shop/cart.py (+1 −1)
   Checked: python3 -m unittest -q → exit 0
   Lessons: used 1, learned 0
   Check yourself: nothing the harness could not see. Undo: harness undo <run>
```

## 7. The web page (option)

`--web` opens a page on this machine only, with the same steps as a timeline, the plan, the changed files, the
approval buttons, a message box and a stop button. The terminal stays the default. Security is described in
[design.md](design.md#the-web-page) once it is built; the rules are: 127.0.0.1 only, a one-time key, checked
`Host` and `Origin` on every request, no cross-site access, and agent text always shown as text, never as HTML.
