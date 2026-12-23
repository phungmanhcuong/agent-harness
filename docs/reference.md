# Reference

Everything you can set or see, in one place. For a walk-through, start with [getting started](getting-started.md).
A test (`tests/test_docs.py`) fails if a command-line option, a setting or a tool is missing from this page.

## Commands

| Command | What it does |
|---|---|
| `harness explore "task"` | Answer a question about the code in `--dir`. Changes nothing. |
| `harness research "task"` | Answer a question from web sources; writes a report. |
| `harness code "task"` | Change the code in `--dir`, with a sandboxed shell. |
| `harness resume RUN_DIR` | Continue a run that stopped or was interrupted. |
| `harness watch RUN_DIR` | Follow a run from another terminal, from its start until it ends. |
| `harness say RUN_DIR "text"` | Send a message to a running agent; it reads it before its next step. |
| `harness lessons list` | See the lessons learned in a project, with their status and counts (`--dir` for the project). |
| `harness web RUN_DIR` | Show any run on a web page on this computer, until you press Ctrl-C. |
| `harness undo RUN_DIR` | Put back every file a code run changed, as it was before the run. |

Run them as `uv run harness ...` from the repository, or as `harness ...` once the package is installed.

### Options of every mode

| Option | Default | Meaning |
|---|---|---|
| `--dir PATH` | current folder | The project the agent works on. It must be writable, also for `explore`: the run record goes into it. |
| `--model NAME` | `claude` | `claude` uses the Claude Code default model; a model id such as `claude-sonnet-5-5` picks one; `fake:script.json` uses a scripted model (see [below](#scripted-model)). |
| `--allow-api-key` | off | Run although `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `ANTHROPIC_BASE_URL` or a `CLAUDE_CODE_USE_*` setting is set. Calls then do not go through your Claude Code login and may be billed. |
| `--max-turns N` | 50 | Model calls of the main agent before the run stops. Each sub-agent has its own limit of 20. |
| `--max-tokens N` | 3,000,000 | Tokens for the whole run, sub-agents and summaries included. |
| `--no-lessons` | off | Neither use nor write lessons from earlier runs. |
| `--lessons-read-only` | off | Use lessons from earlier runs, but write no new ones. |
| `--use-unapproved-lessons` | off | Also use lessons built on outside text (command output, web pages) that nobody has approved yet. Less safe: such text can carry instructions meant to mislead the model. |
| `--web` | off | Also show the run on a web page on this computer: the steps, the plan, approve or deny, send a message, pause, stop. The address, with its key, is printed when the run starts. |
| `--quiet` | off | Do not show the steps while the agent works; show only the result and what needs you (an approval, a question, a pause, a new lesson). |
| `--verbose` | off | Show the steps and the result of every tool call (its first 2,000 characters). |

### Options of `research`

| Option | Default | Meaning |
|---|---|---|
| `--out DIR` | `<dir>/reports/<run>` | The folder that gets `report.md`. It must be new or empty, and must not be the project or hold it: the agent can read and change everything in it. |
| `--read-workspace` | off | Let the agent read the files of `--dir`. Off because a web page can carry instructions, and an agent that can read your files and fetch any address can be led to send one to the other. |

### Options of `code`

| Option | Default | Meaning |
|---|---|---|
| `--check CMD` | none | A command the harness runs with `/bin/sh` when the model says it is done, in the same sandbox and for at most 10 minutes (600 s). The run is done only if it exits with 0; the end of the run shows its last lines, because `pytest \| tail`, say, exits with the code of `tail`. Without it nothing is checked, and the end of the run says so. |
| `--net` | off | Let shell commands use the network. |
| `--unsafe-shell` | off | Run shell commands without a sandbox. |
| `--yes` | off | Do not ask before edits, new files and commands; the agent cannot ask questions either. Without it, code mode asks whenever it runs in a terminal or with `--web` (someone can answer); otherwise (a script, CI) it never asks. |

> [!WARNING]
> Without `--net`, macOS closes all networking for a command, `127.0.0.1` included, so tests that open a local
> port fail there. With `--unsafe-shell` none of the shell rules hold: use it only on a project you fully trust.

### Options of `resume`

`resume` takes `--model`, `--allow-api-key`, `--max-turns`, `--max-tokens`, `--quiet` and `--verbose`. Everything else (project, mode,
check command, report folder, network and sandbox choices) comes from the run's record and is printed first.
`--model` is not remembered: give it again if it was not the default. Token counts continue from the earlier part;
the turn count starts again. In a terminal a code run asks before each change again, also one started with `--yes`.

### Options of `say`

`say` writes to the run's inbox (`inbox.jsonl` in the run folder), which the agent reads before each step. If the run has
already ended, it says so.

| Option | Default | Meaning |
|---|---|---|
| `--stop` | off | Ask the run to stop after the step in progress. It ends with the status `stopped` and can be resumed. |

### Options of `undo`

A code run takes snapshots of the project (in a hidden git repository kept outside the project, under `~/.local/share/agent-harness/snapshots/`) before it starts
and before and after every step that could change files, so undo also covers changes made by shell commands. It needs git.

| Option | Default | Meaning |
|---|---|---|
| `--force` | off | Undo although someone else changed the run's files too (those changes are lost), the run was cut off during a step, its snapshots stopped, or something that is not the run's would be deleted. |

### Options of `lessons`

`harness lessons ACTION [ID] [--dir DIR]`. The actions are `list`, `show ID`, `approve ID`, `retire ID` and `delete ID`.
Lessons are kept outside the project, in `~/.local/share/agent-harness/lessons/` (or `$HARNESS_HOME/lessons/`).
How they are written and used: [learning](learning.md).

| Option | Default | Meaning |
|---|---|---|
| `--dir DIR` | current folder | The project whose lessons to show or change. |

### Options of `watch`

`watch` shows the record of a run as it is written, with the same lines as the live view, and stops when the run
ends. It changes nothing and can be used on a finished run to see its history.

| Option | Default | Meaning |
|---|---|---|
| `--verbose` | off | Also show the result of every tool call (its first 2,000 characters). |

## Statuses and exit codes

| Status | Meaning | Exit code |
|---|---|---:|
| `done` | The model gave an answer and the end check passed | 0 |
| `check_failed` | The end check still failed after 3 rounds of feedback | 1 |
| `turn_limit` | `--max-turns` was reached | 1 |
| `token_limit` | `--max-tokens` was reached | 1 |
| `stuck` | The same tool call returned the same result 5 times, with no new change to a file in between | 1 |
| `model_error` | The model could not be reached, 3 times in a row, or refused the request | 1 |
| `stopped` | A person asked it to stop (`harness say --stop`, or from the terminal) | 1 |
| | The run could not start: a wrong option, a missing folder, a damaged record, a missing Claude client, a blocked login, a `--check` that cannot start (its command is not found, or no sandbox works) | 2 |
| | You quit with a third Ctrl-C (in a script, the second). The run can be resumed | 130 |

## End checks

| Mode | The run is done when |
|---|---|
| `explore` | The answer cites at least one `path:line` or `path:line-line` (outside code blocks), and each one is a line that exists in a file inside the project. |
| `research` | `report.md` exists and cites at least one URL; every URL in it and in the printed answer was fetched in this run; every quote (`>` lines) names its source, `> "sentence" (URL)`, has at least 25 characters and is found on that page as whole words; every source has a quote. |
| `code` | The `--check` command exits with 0. |

## Tools

| Tool | Modes | What it does | Limits |
|---|---|---|---|
| `read` | all | Reads a text file with line numbers | 2,000 lines per call (then `offset`); 2,000 characters of a line, and a note says how many more there are; 5 MB per file |
| `list` | all | Lists a folder, or the paths that match a glob such as `**/*.py` | 500 entries |
| `search` | all | Searches file contents with a regular expression | 200 matches; with `*`, `+`, `?` or `{` in the pattern, only the first 2,000 characters of a line |
| `edit` | code, research | Replaces exact text in a file that was read in this run | The text must match exactly once (or `replace_all`) |
| `write` | code, research | Creates a file, or replaces one that was read in this run | Only in the folders the mode may write |
| `shell` | code | Runs a command in the sandbox | 120 s by default, 600 s at most; 30,000 characters of output |
| `web_search` | research | Searches the web | 10 results |
| `web_fetch` | research | Fetches a page as text; `find` returns only the parts around a phrase | 16,000 characters, or 8 matches of `find`, per call (then `start`); 2 MB and 60 s per page; 5 redirects |
| `plan` | all (main agent) | Keeps a short checklist (to do, doing, done) that the person sees update live | 20 items, 200 characters each |
| `ask` | all, when a person is there | Asks the person one question and waits for the answer | 500 characters |
| `check` | code, when `--check` is given | Runs the check command, the same one the harness runs at the end; a failed check here can teach a lesson | 600 s, as at the end |
| `spawn` | all (main agent) | Gives one part of the task to a sub-agent with a fresh conversation | The sub-agent can only read (and use the web in research); 20 turns |

A tool result longer than 20,000 characters is saved in the run folder and replaced by its first and last 2,000
characters and the file's name.

## Settings for use from Python

`Config` holds the settings of a run. The command line sets some of them; from Python you can set all of them.

| Setting | Default | Meaning |
|---|---|---|
| `mode` | `"explore"` | `"explore"`, `"research"` or `"code"` |
| `max_turns` | 50 | As `--max-turns` |
| `max_tokens` | 3,000,000 | As `--max-tokens` |
| `window` | 150,000 | Tokens the conversation may use. At 80% of it, old tool results are left out; if that is not enough, older turns are summarised. |
| `check_rounds` | 3 | How often a failed end check sends the model back |
| `model_retries` | 2 | Extra tries after a failed model call, 2, 8, 32 and then 60 seconds after the one before |
| `parallel` | 4 | Tool calls of one turn run at the same time when all of them only read |
| `sub_turns` | 20 | Turn limit of each sub-agent |
| `same_call_limit` | 5 | The same call with the same result this many times, with no new change to a file in between, ends the run as `stuck` |
| `check` | `""` | As `--check` |
| `report_dir` | `""` | As `--out`; empty means `<dir>/reports/<run>` |
| `read_workspace` | `False` | As `--read-workspace` |
| `net` | `False` | As `--net` |
| `unsafe_shell` | `False` | As `--unsafe-shell` |
| `ask` | `False` | Code mode: ask a person before each edit, new file and command; the command line sets it when run in a terminal or with `--web`, without `--yes` |
| `lessons` | `"on"` | `"on"`: use and write lessons; `"read-only"`: use them only; `"off"`: neither |
| `use_unapproved_lessons` | `False` | As `--use-unapproved-lessons` |
| `interactive` | `False` | A person can answer now: the agent gets the `ask` tool. The command line sets it when run in a terminal or with `--web`, without `--yes` |
| `options` | `{}` | Extra settings for the tools, mainly for tests |

```python
from agent_harness import Agent, Config
from agent_harness.claude_sdk import ClaudeSDKModel

agent = Agent(ClaudeSDKModel(), "path/to/project", Config(mode="code", check="pytest -q"))
result = agent.run("Make the failing test pass")
print(result.status, result.answer, result.usage.seconds, result.usage.cost_usd, result.changed)
```

`result.usage` holds `model_calls`, `tool_calls`, `input_tokens`, `output_tokens`, `compactions`, `seconds` and
`cost_usd`. `agent.steer("...")` adds a message to a run in progress. `Agent.resume(model, run_dir).resume_run()`
continues a stopped run.

Any object with a `complete(system, messages, tools)` method that returns a `Reply` is a model.

## Scripted model

`--model fake:script.json` answers from a JSON list, one entry per model call, in order. An entry is a text (a final
answer) or an object with tool calls:

<!-- file: examples/quickstart/script.json -->
```json
[
  {"text": "I look for the discount.", "tool_calls": [{"name": "search", "args": {"pattern": "discount"}}]},
  "The discount is applied in total(), at shop/cart.py:40.",
  {"text": "Line 40 does not exist. I read the file.", "tool_calls": [{"name": "read", "args": {"path": "shop/cart.py"}}]},
  "The discount is applied in total(), at shop/cart.py:7. It takes discount_percent off as a flat amount, not a percentage, which is why the test at tests/test_cart.py:12 fails."
]
```

## The run folder

```text
<dir>/.harness/runs/<date>-<time>-<mode>/
├── transcript.jsonl    one line per step of the main agent
├── sub-1.jsonl         one per sub-agent
├── inbox.jsonl         what you sent: messages, answers, pause and stop
├── shadow.index*       code mode: what the snapshots hold and leave out (for undo)
├── outputs/            tool results too large for the conversation
└── pages/              the text of every fetched page (for the quote check)
```

Each line of `transcript.jsonl` is one JSON object with a `type`:

| `type` | When | What it holds |
|---|---|---|
| `start` | first line | the mode, the task, the settings |
| `message` | every message | the message, and the run's usage so far |
| `compaction` | the conversation was shortened | the whole new conversation |
| `event` | `fetched`, `changed`, `check_failed`, `compacted`, `resumed`, `finished`, ... | details of the event |
| `end` | the run stopped | the status, the answer, this agent's usage |

`harness resume` rebuilds the conversation from this file. A last line cut by a crash is removed first; any other
damaged line stops the resume with its line number.
