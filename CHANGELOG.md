# Changelog

## Unreleased

- **Safety:** text in a web page or a file could make Claude Code read a local file and send it to the model; this is
  closed. Commands can no longer read the logins of more tools (git, cargo, terraform, az, Codex and others) or the run
  records of a project inside this one. Run records and snapshots are readable by you only, and git ignores `.harness/`.
- **Results you can trust:** a quote counts only as whole words and with its source, and a URL in the printed answer must
  have been fetched too. The end of a code run shows the last lines of the check, and names changed files that decide
  what the check does or that git ignores.
- **Undo and resume:** undo leaves alone what someone else changed between two steps, and files that git ignored before
  the run. A run that is still going can be neither resumed nor undone. What finished in a step is kept when a later call
  of it is cut off, and after an undo the resumed agent is told that its changes are gone.
- **Web pages:** tables, formulas, powers and more encodings read right; a page that was cut says so; `find` sees a
  phrase across line breaks and links. The local page shows the whole answer, never cuts a message, and says when the
  harness is gone.
- **Long runs:** a failed model call is tried again after 2 and 8 seconds, and its cost is counted. The same call counts
  as stuck only while no new change to a file came in between. Summaries lose less, and searching a large project is faster.
- **Lessons:** a correction is kept, more forms of passwords are removed, and you are told when a run switches lessons
  off. No lesson comes from a fix that changed the check script or the settings of the test tool.
- **First use:** a missing Claude client or check command, or no sandbox for the check, is named before the run
  starts. Text pasted at once is one message, so it cannot approve an edit. `--yes` asks nothing at all, and in a script
  one Ctrl-C stops the run. A run that is not done names the command to go on, and after a second pause Enter works again.
- **Documents:** they say when approvals are asked, and name more limits.

## 0.2.0 (2026-12-05)

Watch and guide the agent, undo its changes, and let it learn from evidence.

- **Live view:** every step as one short line while the agent works (`--quiet`, `--verbose`); `harness watch RUN_DIR`
  from another terminal. Control characters are written out, never obeyed.
- **Step in:** type a message, Ctrl-C to pause, `/stop`; `harness say RUN_DIR "..."` and `--stop` from anywhere.
  Messages are kept across a crash and a resume.
- **Approvals in code mode** when a person is there: a diff before each edit, the command before each run; yes, no
  with a reason, yes to all edits, yes to this command; `--yes` to ask nothing.
- **The agent's plan and questions:** a `plan` tool you see update live, and an `ask` tool when someone is there.
- **Undo:** snapshots of the project, kept outside it, list every change (shell commands too); `harness undo`.
- **Web page (option):** `--web` or `harness web RUN_DIR`, on 127.0.0.1 only, with a key; checked in a real browser.
- **Lessons from evidence:** a short lesson after a failed check that was then fixed (also a check the agent ran
  itself, with the new `check` tool), or after your correction; outside the project; approval for lessons built on
  outside text; `harness lessons list|show|approve|retire|delete`; `--no-lessons`, `--lessons-read-only`.
- **Measured, not assumed:** `evals/` holds a learning test set up before any model run, its grader (tested on all
  50 tasks), and every run's record. What it found is in `docs/learning.md`.
- **Records:** the run record names the model that answered.

Checked by about 640 tests on Linux and macOS, review rounds 3 to 7 with Gemini (each review had a planted mistake;
every review that came back caught it), every accepted finding fixed with a failing test first, the web page tried in a real browser,
and live checks with the real model in a real terminal: approve, refuse with a reason, send a correction and stop,
resume.

The learning test (173 recorded live runs, 3 runs of the test): lessons were written only where the model really made
a mistake, and in one of those two projects a lesson turned 0 of 2 test tasks into 2 of 2, with no harm to control
tasks. By the rule set in advance the verdict is "no clear effect": the test set was too easy for the model to show
more. Details: `docs/learning.md`.

## 0.1.2 (2026-12-05)

Documents rebuilt after the model of mockkit. No change to how the harness works.

- Licence: Apache-2.0 (LICENSE, NOTICE). Logo in a light and a dark version.
- README: description, badges, highlights, a 30-second example that needs no login, a diagram of the loop, a table
  of all guides.
- New: `docs/getting-started.md` (all three modes on the example), `docs/reference.md` (every option, setting, tool
  and status), `CONTRIBUTING.md`, `SECURITY.md`, and `examples/quickstart` with a scripted model.
- `tests/test_docs.py` keeps the documents true: links work, shown files equal the real ones, the README example
  prints what the README shows, and every option and setting has a row in the reference.

## 0.1.1 (2026-12-05)

Lessons from the ShellBench paper (arXiv 2611.32946): among the best models, the harness moves the score about as
much as the model does, and harnesses differ about 2x in time and tokens.

- Each run reports its time in seconds and, when the model gives one, its estimated cost. Both continue across a
  resume, also after a crash.
- In `code` mode the harness names any test file the agent changed.
- `docs/design.md` has a short section on how much the harness matters, with the paper's numbers.

## 0.1.0 (2026-12-05)

First version.

- The loop: model call, tool calls, end check; turn, token and repeat limits; messages during a run.
- Three modes with their own tools, read and write rules and end checks:
  - `explore`: every `path:line` in the answer must exist;
  - `research`: every source in the report must have been fetched in the run and be quoted word for word;
  - `code`: the user's check command must exit with 0.
- Tools: read, list, search, edit, write, shell, web_search, web_fetch, spawn (sub-agents).
- The shell runs in the operating system's sandbox (macOS `sandbox-exec`, Linux `bwrap`).
- Web fetches go only to public addresses, to exactly the address that was checked, with a time limit.
- Large tool results are saved to files; at 80% of the window old results are left out, then summarised.
- A record of every run, and `harness resume`.
- Models: `ClaudeSDKModel` (Claude Agent SDK, Claude Code login) and `FakeModel` (scripted, for tests).
- `docs/survey.md`: how 16 open-source harnesses do these things, from their source code.
- `docs/design.md`: each choice, its source, and its known limits.

Checked by 311 tests on Linux and macOS (Python 3.10 and 3.13), 10 review rounds, and 10 live checks with the
real model. Known limits are listed in `docs/design.md`.
