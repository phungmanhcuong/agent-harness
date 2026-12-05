# Changelog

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
