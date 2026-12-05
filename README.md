# agent-harness

A small agent harness in Python with three modes: **explore** a code base, **research** a question from web
sources, and change **code** in a sandbox. In each mode the harness, not the model, decides when the work is
done, with a check in code instead of the model's word.

| Mode | You ask | The agent may change | The run is done when |
|---|---|---|---|
| `explore` | a question about a code base | nothing | the answer has at least one `path:line`, and every one exists |
| `research` | a question to answer from sources | only its report folder | the report cites at least one source, and every source was fetched in this run and is quoted word for word |
| `code` | a change to make | only the workspace, in a sandbox | your check command exits with 0 (no `--check`, no check) |

It is about 1,900 statements with no dependency besides the model client. It was built after reading the source
of 16 open-source harnesses; what each one does is in [docs/survey.md](docs/survey.md), and the choices made here
are in [docs/design.md](docs/design.md).

## Start in 5 minutes

You need Python 3.10 or newer, [uv](https://docs.astral.sh/uv/), and Claude Code installed and logged in (the
harness calls Claude through the Claude Agent SDK, which uses that login). `code` mode also needs a sandbox for
its shell: macOS has one built in (`sandbox-exec`); on Linux install `bwrap` (package `bubblewrap`). Some Linux
systems block `bwrap` for normal users by default (Ubuntu 24.04 is reported to); the harness tries it once and
says "no sandbox on this system" if it does not work. Windows is
not supported: there is no sandbox and the shell tool does not run there.

If you use an API key instead of the Claude Code login (`ANTHROPIC_API_KEY` is set), the harness stops with a
message; pass `--allow-api-key` to run on the key. `--model fake:script.json` needs no login at all.

The harness keeps a record of each run in `<dir>/.harness/runs/`, so `--dir` must be writable, also for
`explore`. Add `.harness/` and `reports/` to your `.gitignore`.

```sh
git clone https://github.com/phungmanhcuong/agent-harness && cd agent-harness
uv sync --extra claude

# 1. Ask about a code base (read-only)
uv run harness explore "How does a run end, and what happens when the end check fails?" --dir .

# 2. Research a question; the report goes to ./reports/<run>/report.md
uv run harness research "What does RFC 9110 say about the 418 status code?" --dir .

# 3. Change code; done only when the check passes
uv run harness code "Make the failing test pass" --dir ~/code/project --check "pytest -q"
```

The answer is printed to standard output. In `research` mode the checked result is the report file; the
printed answer is the model's own short summary of it. A status line goes to standard error:

```
[done] 19 s, 3 model calls, 4 tool calls, 86638 tokens, about $0.05 at API prices, 0 compactions. Run folder: .../.harness/runs/20261205-150504-explore
```

The cost is the Claude Agent SDK's estimate at API prices; on a Claude Code subscription you are not billed it.
In `code` mode the status lines also name the files the agent changed, and any test file among them, because a
check can pass when a test is weakened instead of the code being fixed.

The exit code is 0 for `done`, 1 for any other end of a run (`check_failed`, `turn_limit`, `token_limit`,
`stuck`, `model_error`) and 2 when the run could not start or be recorded (a wrong option, a folder that does
not exist, no model login, a disk error).

## Options

| Option | Modes | Meaning |
|---|---|---|
| `--dir PATH` | all | the workspace; default is the current folder |
| `--model NAME` | all | `claude` (the Claude Code default), a model id, or `fake:script.json` for an offline run (see below) |
| `--max-turns N` | all | model calls of the main agent before the run stops; default 50. Each sub-agent has its own limit of 20, and a summary is an extra call |
| `--max-tokens N` | all | tokens for the whole run, sub-agents included; default 3,000,000 |
| `--out DIR` | research | the folder that gets `report.md`; default `<dir>/reports/<run>`. It must be new or empty, and neither the workspace nor a folder that holds it: the agent can read and change everything in it |
| `--read-workspace` | research | let the agent read the files in `--dir`; off by default |
| `--check CMD` | code | a command that must exit with 0. Optional: without it nothing verifies the run, and the status line says so |
| `--net` | code | let shell commands use the network. Without it, on macOS even `127.0.0.1` is closed, so tests that open a local port fail; on Linux commands get a private loopback |
| `--unsafe-shell` | code | run shell commands without a sandbox |
| `--allow-api-key` | all | run although `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `ANTHROPIC_BASE_URL` or a cloud switch such as `CLAUDE_CODE_USE_BEDROCK` is set (calls then do not go through the Claude Code login) |

An offline script for `--model fake:script.json` is a JSON list of the model's turns, used in order. A turn is a
text (a final answer) or an object with tool calls:

```json
[{"tool_calls": [{"name": "search", "args": {"pattern": "def main"}}]}, "main is defined in src/app.py:10"]
```

`uv run harness resume RUN_DIR` continues a run that was interrupted or hit a limit. It takes `--model`
(not remembered: give it again if it was not the default), `--allow-api-key`, `--max-turns` and `--max-tokens`;
everything else, the check command and the report folder included, comes from the run's record and is printed
first. Token counts continue from the earlier part, so a run that stopped at its token limit needs a higher
`--max-tokens`. Resume only a
run folder you trust.

## What the agent can and cannot do

- **explore:** read, list and search files inside the workspace. No tool that changes anything exists in this mode.
- **research:** web search and fetch, and reading and writing inside its report folder. No shell, and no access to
  the other files of the workspace unless you pass `--read-workspace`: a web page can carry instructions, and a
  model that can read your files and fetch any URL can be led to send one through the other.
- **code:** read, list and search as in explore, plus edit and write inside the workspace and a shell. The shell runs in the
  operating system's sandbox (macOS `sandbox-exec`, Linux `bwrap`): it cannot write outside the workspace and a
  private temp folder, has no
  network unless you pass `--net`, and does not get environment variables that look like secrets.
- In every mode the file tools (`edit`, `write`) never write into `.git/` or `.harness/`, and sub-agents can only
  read. Shell commands cannot write into either, and cannot read the records of other runs, which the sandbox
  enforces, `.git` folders of sub-projects included, with one
  gap on Linux: a `.git/` folder that does not exist yet can be created. With `--unsafe-shell` there is no sandbox and none of this holds for commands.

Limits you should know: the shell can still *read* most of your home folder (well-known secret locations are
blocked, others are not), and with `--net` it can send what it reads anywhere; nothing asks for your approval during a run; and web pages are untrusted input that a
model can be misled by. See [docs/design.md](docs/design.md#what-the-agent-may-do).

## Use it from Python

```python
from agent_harness import Agent, Config
from agent_harness.claude_sdk import ClaudeSDKModel

agent = Agent(ClaudeSDKModel(), "path/to/project", Config(mode="code", check="pytest -q"))
result = agent.run("Make the failing test pass")
print(result.status, result.answer, result.usage.tokens, result.run_dir)
```

Any object with `complete(system, messages, tools) -> Reply` is a model. `FakeModel` answers from a script; the
tests use it, so they need no model and no network.

## Develop

```sh
uv sync --extra claude
uv run pytest -q          # the tests; no model, no internet
uv run ruff check . && uv run mypy src tests
```

## Status

Version 0.1: the main flow of each mode works and is tested. It is not a rival of the harnesses in the survey;
the list of what is not built is at the end of [docs/design.md](docs/design.md#not-built).
