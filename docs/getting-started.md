# Getting started

This guide takes about ten minutes. You run each of the three modes once, on the small example project that comes
with the repository.

## 1. Install

```bash
git clone https://github.com/phungmanhcuong/agent-harness && cd agent-harness
uv sync --extra claude
```

You need Python 3.10 or newer and [uv](https://docs.astral.sh/uv/).

## 2. Try it without a model

`examples/quickstart` is a tiny shop. Its `total()` function takes a 10% discount off as 10 dollars, so one of its
three tests fails. `script.json` plays the model, so this step needs no login and no internet:

```bash
uv run harness explore "Where is the discount applied?" --dir examples/quickstart --model fake:examples/quickstart/script.json
```

The scripted model first cites a line that does not exist. The harness checks every `path:line` in an answer, sends
the answer back with the problem, and accepts the corrected one. That is the whole idea of the harness: the model
says it is done, the harness checks.

## 3. Connect a real model

The harness calls Claude through the Claude Agent SDK, which uses your Claude Code login. Install Claude Code and
log in once (`claude`, then follow the prompts). There is no key to set.

> [!NOTE]
> If `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `ANTHROPIC_BASE_URL` or a `CLAUDE_CODE_USE_*` setting is set in
> your shell, the harness stops: the calls would then be billed to that key or cloud account, not your login.
> Unset it, or pass `--allow-api-key` if that is what you want.

## 4. Explore: ask about code

```bash
uv run harness explore "In which function, and on which line, is the discount applied?" --dir examples/quickstart
```

The answer is printed. It points at files and lines, such as `shop/cart.py:7`, and the harness has checked that each
one exists. Explore mode cannot change any file.

## 5. Code: fix the bug

Copy the example first, so the repository stays as it is:

```bash
cp -r examples/quickstart /tmp/shop
uv run harness code "One test fails. Find the bug and fix it." --dir /tmp/shop --check "python3 -m unittest -q"
```

The agent reads the code, edits it and runs the tests in a sandbox. In a terminal it asks before each edit and command:
type `y`, or `n` and your reason (`--yes` turns the questions off). The run counts as done only when your
`--check` command exits with 0; the harness runs that command itself and does not take the model's word for it.

> [!IMPORTANT]
> Read the list of changed files at the end. If a test file is among them, the harness says so: a check can pass
> because a test was weakened instead of the code being fixed. The lines there also name the command that takes the
> changes back (`harness undo ...`).

Shell commands need the operating system's sandbox: macOS has one built in; on Linux install `bwrap` (package
`bubblewrap`). Windows has none, so `code` mode's shell does not run there.

## 6. Research: answer from the web

```bash
mkdir -p /tmp/research
uv run harness research "What does RFC 9110 say about the 418 status code?" --dir /tmp/research
```

The agent searches, fetches pages and writes `reports/<run>/report.md`. Done means every source in the report was
fetched during this run and is quoted word for word from the page, like this:

```text
> "Therefore, the 418 status code is reserved in the IANA HTTP Status Code Registry." (https://www.rfc-editor.org/rfc/rfc9110.html)
```

The harness checks that the quoted sentence really is on that page. It cannot check that the model read it
correctly, so read the report.

## 7. Read the result

After the answer comes a status line:

```text
[done] 14 s, 3 model calls, 2 tool calls, 15543 tokens, about $0.02 at API prices, 0 compactions. Run folder: .../.harness/runs/20261205-183015-explore
```

- `[done]` is the status. Anything else means the work is not finished: `check_failed`, `turn_limit`,
  `token_limit`, `stuck`, `model_error` or `stopped` (see the [reference](reference.md#statuses-and-exit-codes)).
- The cost is the SDK's estimate at API prices. On a Claude Code subscription you are not billed it.
- The run folder holds the full record of the run.

## 8. The run folder

Each run gets a folder in `<dir>/.harness/runs/`. `transcript.jsonl` has one line per step: every message, tool
call and result, in order. Large tool results are in `outputs/`, fetched pages in `pages/`, and each sub-agent has
its own `sub-N.jsonl`.

Only you can read the run folders, and git ignores `.harness/` by itself. Research reports are in `reports/`; add
`reports/` to the project's `.gitignore` if you do not want them in it.

## 9. Continue a stopped run

A run that hit a limit or was interrupted can go on where it stopped:

```bash
uv run harness resume examples/quickstart/.harness/runs/<run> --max-turns 20
```

Settings come from the run's record and are printed before anything runs. Resume only run folders you trust: the
record decides which check command is run.

## Next

- [Reference](reference.md): every option and setting.
- [Design](design.md): why it works this way, and its known limits.
