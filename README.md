<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/logo-dark.svg">
    <img alt="agent-harness" src="docs/assets/logo-light.svg" width="360">
  </picture>
</p>

<p align="center"><em>A small agent harness for exploring code, researching questions and changing code, where a check in code, not the model, decides when the work is done.</em></p>

<p align="center">
  <a href="https://github.com/phungmanhcuong/agent-harness/actions/workflows/test.yml"><img src="https://github.com/phungmanhcuong/agent-harness/actions/workflows/test.yml/badge.svg" alt="tests"></a>
  <img src="https://img.shields.io/badge/python-3.10%20%7C%203.13-3776AB?logo=python&logoColor=white" alt="Python 3.10 | 3.13">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache--2.0-blue" alt="License: Apache-2.0"></a>
  <a href="https://github.com/astral-sh/ruff"><img src="https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json" alt="Ruff"></a>
  <img src="https://img.shields.io/badge/types-mypy%20strict-2A6DB2" alt="mypy strict">
</p>

---

A harness is the program around a language model: it shows the model its tools, runs the tool calls the model asks
for, keeps the conversation inside the model's memory, and decides what the model may do. This one is about 6,200
lines of Python with no dependency besides the model client, and it runs Claude through your Claude Code login.
You can watch every step, guide the agent while it works, approve its changes, and undo them.

## Highlights

| | |
|---|---|
| 🧭 **Three modes** | `explore` a code base, `research` a question on the web, change `code`. Each has its own tools and rules |
| ✅ **Done means checked** | A run counts as done only when a check in code passes: the cited lines exist, the quotes are on the fetched pages, or (with `--check`) your test command passes |
| 🔒 **Real sandbox** | Shell commands run inside the operating system's sandbox (macOS `sandbox-exec`, Linux `bwrap`): no writes outside the project, no network unless you allow it |
| 🌐 **Careful web access** | Only public addresses, checked again after every redirect; page text is clearly marked as data, not instructions |
| 🧠 **Long runs fit** | Big tool outputs go to files; old results are dropped first and summarised only when needed; sub-agents start with a clean slate |
| ⏯️ **Resume** | Every run is recorded line by line; an interrupted run continues where it stopped |
| ⏱️ **Time and cost** | Each run reports how long it took and its estimated cost |
| 👀 **Watch it work** | Every step as one short line while it works; `harness watch` from another terminal; a local web page as an option |
| ✋ **Step in** | Type a message, pause with Ctrl-C, stop with `/stop`; in code mode it asks before each edit and command when you are there |
| ↩️ **Undo** | Snapshots of the project (kept outside it) list every change, shell commands included (not files that git ignores); `harness undo` puts them back |
| 📚 **Learns from evidence** | After a failed check that was then fixed, or your correction, it writes a short lesson; you approve, retire or delete them. [Measured, not assumed](docs/learning.md#does-it-help) |
| 🔎 **Built on a survey** | Designed after reading the source of [16 open-source harnesses](docs/survey.md) |

## Installation

```bash
git clone https://github.com/phungmanhcuong/agent-harness && cd agent-harness
uv sync --extra claude
```

You need Python 3.10 or newer and [uv](https://docs.astral.sh/uv/). To use a real model you also need Claude Code,
installed and logged in. The example below needs neither a login nor the internet.

- Run it as `uv run harness ...` from this folder, or put a `harness` command on your path with
  `uv tool install ".[claude]"` (the docs write plain `harness`).
- `code` mode runs shell commands in the operating system's sandbox: macOS has one built in; on Linux install
  `bwrap` (package `bubblewrap`). Windows has none, so `code` mode's shell does not run there.

## A 30-second example

`examples/quickstart` is a tiny shop with one bug. Its `script.json` plays the model, so you can watch the harness
work with no login. The script's first answer cites `shop/cart.py:40`, a line that does not exist; the harness
checks every reference, sends the answer back (`shop/cart.py:40: the file has 11 lines`), and accepts the corrected
one:

<!-- run: quickstart -->
```bash
uv run harness explore "Where is the discount applied?" --dir examples/quickstart --model fake:examples/quickstart/script.json
```

<!-- output: quickstart -->
```text
🧭 Task: Where is the discount applied?  (explore mode)
💭 I look for the discount.
▶ search "discount"
  ✓ 10 matches (0.0 s)
📝 Answer given, now checked by the harness: The discount is applied in total(), at shop/cart.py:40.
✗ The harness's check failed (round 1); the agent is sent back:
    - shop/cart.py:40: the file has 11 lines
💭 Line 40 does not exist. I read the file.
▶ read shop/cart.py
  ✓ 11 lines (0.0 s)
📝 Answer given, now checked by the harness: The discount is applied in total(), at shop/cart.py:7. It takes discount_percent off as a flat amount, not a percentage, which is why the test at tests/test_ca…
The discount is applied in total(), at shop/cart.py:7. It takes discount_percent off as a flat amount, not a percentage, which is why the test at tests/test_cart.py:12 fails.

[done] 0 s, 4 model calls, 2 tool calls, 1234 tokens, 0 compactions. Run folder: <run folder>
```

The lines with 💭, ▶ and ✓ are the live view: they appear while the agent works. The last two lines are the
accepted answer and a summary.

With a real model, drop `--model` and ask anything. The [getting started guide](docs/getting-started.md) walks
through all three modes on this example.

## Watch and guide a run

In a terminal, the agent's steps appear as it works, and in `code` mode it asks before each change:

```text
💭 The discount is subtracted as an amount. I make it a percentage.
▶ edit shop/cart.py
⏸  The agent wants to make this edit:
    -    return round(amount - discount_percent, 2)
    +    return round(amount * (1 - discount_percent / 100), 2)
   y yes · n no (or: n <your reason>) · a yes to all file changes in this run (edits and new files)
```

- Type any line and press Enter: the agent reads it before its next step. While a question is open, a line that is
  an answer (`y`, `n`, `n` with a reason, `a`, `s`) answers it instead.
- Ctrl-C pauses (Enter continues), `/stop` stops, and a stopped run can be resumed.
- `--web` also shows the run on a page on this computer (it prints the address), with buttons; `--yes` asks nothing.
- At the end: what changed, how to undo it, and any lesson it learned.

More: [working with the agent](docs/ux.md).

## The three modes

| Mode | You ask | The agent may change | The run is done when |
|---|---|---|---|
| `explore` | a question about a code base | nothing | the answer cites at least one `path:line`, and every one exists |
| `research` | a question to answer from web sources | only its report folder | the report cites at least one source, and every source was fetched in this run and is quoted word for word |
| `code` | a change to make | only the project folder, inside a sandbox | your check command (`--check`) exits with 0 |

```bash
uv run harness explore  "How does a run end?"                       --dir .
uv run harness research "What does RFC 9110 say about status 418?"  --dir .
uv run harness code     "Make the failing test pass"                --dir ~/code/project --check "pytest -q"
```

## How it works

```mermaid
flowchart TB
    T["your task"] --> M["model"]
    M -->|"asks for tools"| R["harness runs them<br/>(rules of the mode, sandbox)"]
    R -->|"results"| M
    M -->|"gives an answer"| C{{"end check in code"}}
    C -->|"fails: the problems go back"| M
    C -->|"passes"| D(["done"])
```

The model never runs anything itself; it can only ask. Every request goes through the rules of the mode. Details,
with the harness each choice was taken from: [design](docs/design.md).

## What the agent can and cannot do

- **explore:** read, list and search files in the project. Nothing that changes a file exists in this mode.
- **research:** search and fetch web pages, and read and write in its own report folder. It cannot read your other
  files unless you pass `--read-workspace`, because a web page can carry instructions.
- **code:** read and edit files in the project and run shell commands in the sandbox. Commands cannot write outside
  the project, have no network unless you pass `--net`, and get no environment variables that look like secrets.
- In every mode, `.git/` and the harness's own `.harness/` folder are never written by a tool; the sandbox also stops
  shell commands from changing the ones that are there (unless you pass `--unsafe-shell`).

> [!WARNING]
> A shell command can still *read* most of your home folder (well-known secret locations such as `~/.ssh` are
> blocked), and whatever it prints goes to the model. Approvals are asked only when you are at the terminal or the
> web page; in scripts, CI or with `--yes` the agent acts on its own. Do not point `code` mode at a project you do not
> trust, and never with `--unsafe-shell` or `--net`. All known limits: [design](docs/design.md#known-limits-of-these-rules).

## Documentation

| Guide | What is in it |
|---|---|
| [Getting started](docs/getting-started.md) | Install, first run of each mode, reading the result, the run folder, resuming |
| [Reference](docs/reference.md) | Every command and option, the tools, the settings, exit codes, the run record |
| [Design](docs/design.md) | Each choice, why, and where it came from; the known limits |
| [Working with the agent](docs/ux.md) | The live view, messages, pause and stop, approvals, plan and questions, undo, the web page |
| [Learning](docs/learning.md) | How lessons are written, chosen, approved and retired, and whether they help (measured) |
| [Research](docs/research.md) | The sources behind these designs, each checked |
| [Survey](docs/survey.md) | How 16 open-source harnesses do these things, from their source code |
| [Security](SECURITY.md) | Safe use, and how to report a problem |

## Contributing

Issues and pull requests are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md) for the setup and the checks. Changes
are listed in [CHANGELOG.md](CHANGELOG.md).

## License

[Apache-2.0](LICENSE). Not affiliated with Anthropic or any project in the survey; see [NOTICE](NOTICE).
