# Design

This page says what the harness does, why, and which surveyed harness each choice follows or departs from.
The survey is in [survey.md](survey.md). For the options themselves, see the [reference](reference.md).
The live view, messages, approvals, undo and the web page are in [working with the agent](ux.md), lessons in
[learning](learning.md).

**Contents:** [What a harness is](#what-a-harness-is) · [How much does the harness matter?](#how-much-does-the-harness-matter) ·
[The loop](#the-loop) · [The model](#the-model) · [Tools](#tools) · [What the agent may do](#what-the-agent-may-do) ·
[Known limits](#known-limits-of-these-rules) · [Web access](#web-access) ·
[Keeping the conversation inside the window](#keeping-the-conversation-inside-the-window) · [Sub-agents](#sub-agents) ·
[The end checks](#the-end-checks) · [The record of a run, and resuming](#the-record-of-a-run-and-resuming) ·
[Not built](#not-built)

## What a harness is

A model can only produce text. A harness is the program around it that turns text into work: it shows the model
which tools exist, runs the tool calls the model asks for, feeds the results back, keeps the conversation inside
the model's window, decides what the model is allowed to do, and decides when the work is finished.

This harness is small on purpose (about 6,200 lines) and has no dependency besides the model client. It has
three modes, because the three uses need different rules:

| Mode | The task | May change | Done when |
|---|---|---|---|
| `explore` | answer a question about a code base | nothing | the answer has a `path:line`, and every one exists |
| `research` | answer a question from web sources | only its report folder | every source in the report was fetched in this run and is quoted word for word |
| `code` | change code | only the workspace, inside a sandbox | the check command exits with 0 (without `--check`: when the model stops) |

## How much does the harness matter?

Less than the model, but not nothing. ShellBench (arXiv 2611.32946, version 2, 3 Dec 2026) ran 19 models in 5
well-known harnesses on 100 everyday tasks, 84,600 attempts in all. For the 18 models run in all five harnesses:

| | Median spread across models | Median spread across harnesses |
|---|---:|---:|
| All 18 models | 47.9 points | 8.3 points |
| The 5 best models | 7.9 points | 9.6 points |

So among weak and strong models, the model decides the score. Among the best models, which harness a model runs
in matters as much as which model it is. The same paper found the three best models within 1.1 points of each
other, with one of them at about one sixth of another's cost ($0.19 against $1.10 an attempt).

What this harness does with that:
- **It reports time and cost.** The status line shows the seconds a run took and, when the model gives one, its
  estimated cost. A harness cannot raise a top model by much, but it can waste time and tokens.
- **It says what it cannot check.** Passing the end check is not the same as doing the task safely. In
  `code` mode the harness names any test file the agent changed, and any file that decides what the check does (the
  check script, a `Makefile`, `package.json`), because a check can pass when one of these is weakened instead of the
  code being fixed.
- **Test the pair, not the parts.** Results here come from one model in one harness. Before choosing, run the
  model you want in this harness and one other on your own tasks.

## The loop

```
task ──► ask the model ──► tool calls? ──yes──► run them ──► results ──┐
              ▲                 │ no                                   │
              │                 ▼                                      │
              │            end check ──fails──► findings as a message  │
              │                 │ passes                               │
              └─────────────────┼──────────────────────────────────────┘
                                ▼
                              done
```

- **Reads and writes per mode, exactly.** `explore`: reads the workspace, writes nothing. `research`: reads and
  writes its report folder (which `--out` may place outside the workspace; it must be new or empty and must not
  be or hold the workspace, because the agent can read and change everything in it), reads the workspace only
  with `--read-workspace`. `code`: reads and writes the workspace. Every mode can read its own run folder.
- **A reply without a tool call is the final answer.** 7 of the 10 surveyed coding harnesses end a run this way.
  A separate "finish" tool (cline's option, gemini-cli's sub-agents) adds a call without adding information.
- **The harness, not the model, decides that the run is done.** This is the main departure from the survey.
  None of the surveyed harnesses was found to check the finished work by default (aider lints its edits). Some can be
  set up to: goose runs shell checks named in a recipe, aider a test command, and hooks in codex and gemini-cli can
  refuse the end. Here the final answer goes through the mode's end check, and a failed check goes back to the model as a
  message with the findings, up to 3 times (`check_rounds`). After that the run ends with the status `check_failed`, never `done`.
- **Other ways a run ends:** a stop by the person, the turn limit (50), the token limit for the whole run including
  sub-agents (3,000,000), a model call that fails 3 times (with 2 and 8 seconds between the tries, in
  which a stop or a pause counts; a request that the API refuses is not repeated), and the same tool call returning the same result 5 times in
  one run, with or without other calls between (`stuck`; from the third time the model is told). After a call that changed
  a file in a way not tried before the count starts again, so a linter that passes after each of five edits is no loop; an
  edit that is made and taken back again and again still is. mini-swe-agent has no turn limit by default and codex and
  pi have none in the code read; a limit costs nothing and stops a run that will not end by itself.
- **Messages during a run.** `Agent.steer(text)` queues a user message; it is read before the next model call,
  and an answer given while a message waits does not end the run. pi and codex have the same queue.
- **Tool errors are results.** A tool that fails returns `ERROR: reason` to the model; the run goes on. Unknown
  tools, missing or unknown arguments and wrong types are errors of the same kind.
- **Calls of one turn run together when all of them only read** (read, list, search, web, sub-agents), on up to
  4 threads. A turn that contains an edit, a write or a shell command runs in the order given. codex and
  gemini-cli make the same split.

## The model

The model is one small interface: `complete(system, messages, tools) -> Reply(text, tool_calls)`.

- `FakeModel` answers from a script. All tests use it, so they cost nothing and give the same result every time.
- `ClaudeSDKModel` calls Claude through the Claude Agent SDK, which uses the Claude Code login. The SDK is a
  complete agent of its own; here it is used as a plain model call: its built-in tools are off, no settings or
  project files are loaded, and it answers once. Tool calls come back as structured output
  (`{text, tool_calls: [{name, args}]}`); in a test call this gave one clean turn with two tool calls in 7
  seconds. The model has to be told plainly that the harness's tools are not its own: in the first live research
  run it tried to call `web_fetch` directly, got "No such tool available" from the SDK, and reported that it had
  no tools. The harness did not accept that as done; the instructions now say how tools are asked for. The conversation is sent as a JSON list on every call, so text inside a tool result cannot pose as a
  turn of the conversation.
- **Cost of this choice:** the whole conversation is sent again on every call and nothing is streamed. A client
  for the Messages API with native tool calls and prompt caching would be cheaper for long runs; it fits behind
  the same interface and is not built.
- **Kept apart from the workspace.** The Claude CLI is started in an empty temp folder, with no setting sources
  and the strict MCP option with no server named, so a project's own `.claude` settings, hooks or MCP servers
  are not loaded. The prompt is sent as it is (`verbatim_prompts`): by default Claude Code replaces an `@/path` in a
  prompt by that file's content, so a web page could have had any file sent to the model. What the CLI reads for itself on this machine (its login, managed policy) is outside the
  harness's control and was not examined.
- **No second copy of the conversation.** Claude Code normally keeps a session file for every call in
  `~/.claude/projects`. The harness makes one call per step and turns this off; its own record is in the run folder.
- **A guard:** if `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `ANTHROPIC_BASE_URL` or any `CLAUDE_CODE_USE_*`
  switch (Bedrock, Vertex and the like) is set, the Claude CLI bills that key instead of the login, so the model
  refuses to start unless `--allow-api-key` is given.

## Tools

| Tool | Kind | Notes |
|---|---|---|
| `read` | read | line numbers; 2,000 lines per call, then `offset` |
| `list` | read | a folder, or a glob |
| `search` | read | Python regular expression over file contents; 200 matches |
| `edit` | write | exact text, must match once; the file must have been read in this run and not changed since |
| `write` | write | new file, or a file read in this run |
| `shell` | shell | `code` mode only; sandboxed; 120 s default, 600 s at most; output cut at 30,000 characters |
| `web_search` | web | `research` mode only; 10 results with their snippets |
| `web_fetch` | web | `research` mode only; page as text, 16,000 characters per call, or with `find` only the parts around a phrase |
| `spawn` | spawn | a sub-agent |
| `plan` | plan | a short checklist that the person sees; 20 items |
| `ask` | ask | one question to the person; only when someone is there |
| `check` | check | `code` mode with `--check` only: runs that command, 600 s at most |

- **Edit is exact text replacement**, as in 6 surveyed harnesses. A patch format (codex) needs a parser and a
  model trained on it. There is no looser matching (gemini-cli, opencode, pi, aider have it): an edit that almost
  matches is a sign that the model's picture of the file is wrong, and the error tells it to read again.
- **Read before change.** `edit` and `write` refuse a file that was not read in this run, or that changed on
  disk since. This stops the model from overwriting a file from memory.
- **Search is plain Python**, not ripgrep, so there is nothing to install. It is slower on large trees.

## What the agent may do

Rules are enforced in code at three levels. None of them depends on the model obeying its prompt.

1. **Tools per mode.** A mode's tool table is the list the model is shown and also the list the dispatcher
   accepts: a call to a tool that the mode does not have is refused even if the model invents it.
2. **Paths.** Every path goes through `os.path.realpath` before it is compared with the allowed folders, so `..`
   and symbolic links cannot leave them. Reads are limited to the mode's read folders and writes to its write
   folders (the exact list per mode is under "The loop"). `.git/` and `.harness/` are never
   written by the file tools, in any letter case (`.GIT` is `.git` on a macOS disk) and at any depth (a vendored
   repository or a submodule has hooks too, a project below this one has records): a hook written into `.git/hooks`
   would run outside every rule. The records of other runs under `.harness/` cannot be read, by the file tools
   or by shell commands; a run can read its own folder there, which holds the large tool results. `edit` and `write` put the new content beside the file
   and move it into place, so a file is never left half written and a second name for the same content (a hard
   link) keeps the old content.
   **Research mode reads only its report folder** unless the run is started with `--read-workspace`. Web pages
   are untrusted and can carry instructions; a model that can read private files and fetch any URL can be led to
   send the one through the other.
3. **The shell runs in the operating system's sandbox**: `sandbox-exec` on macOS, `bwrap` on Linux, the same two
   mechanisms codex and gemini-cli use. Writes are possible only in the workspace and a private temp folder, the
   network is off unless the run is started with `--net`, and environment variables whose names look like
   secrets (`*KEY*`, `*TOKEN*`, `AWS_*`, `GH_*` and others) or whose value is a URL with a password are not
   passed on. Neither is the harness's own Python environment: with `uv run harness ...` the project's `pytest`
   would otherwise be the harness's. On macOS the profile also forbids asking the system to start a program (`open`, launchd jobs,
   AppleEvents) and closes the keychain; without that rule a test on this project's own first profile started
   an application outside the sandbox. A command may send signals only to its own children; a test showed
   that without this rule it could stop any of the user's programs. It also forbids storing preferences through the system's preference
   service, which a second test showed to be a way to write outside the write folders. On Linux the command gets its own session and process list, so it
   cannot type into the caller's terminal or read the harness's environment from `/proc`. Without a working sandbox the
   shell tool refuses to run, and a run with `--check` does not start; `--unsafe-shell` turns that off on purpose. 8 of the 10 surveyed coding harnesses
   have no sandbox on the host and rely on asking the user or on matching the command text.

### Known limits of these rules

> [!WARNING]
> These are gaps in the rules above, not bugs waiting for a fix. Read them before running the harness on a
> project or a web question you do not trust.

- What a command prints goes to the model, and so to the model's provider, with or without `--net`.
- A tool that must write in the home folder fails, usually because its cache is there. `uv` gets an empty cache in the
  temp folder, so `uv run pytest` works in a project whose environment is up to date; point the cache of another tool to
  `$TMPDIR` in the command.
- Reading is wider than writing in the shell: a command can read most of the home folder. A list of well-known
  secret locations (`~/.ssh`, `~/.aws`, shell profiles, `~/.claude`, the login files of tools such as `git`, `cargo`,
  `terraform` and `az`, and others) is blocked; a secret stored elsewhere is not. A command that needs such a login
  does not find it, also with `--net`.
- On Linux, `bwrap` protects by mounting, so it can protect only the `.git` folders that exist when the command
  starts (at any depth), and at most 200 of them (`.harness` folders count too): a command can create a new one, in a
  workspace without one or in a new sub-folder. On
  macOS the rule is on the name, so that is not possible there. On Linux a command can also rename the folder
  above a protected `.git` and put a new one in its place. The file tools refuse `.git/` on both.
- On Linux the command gets empty `/tmp`, `/var/tmp` and `/run` folders of its own. Builds can write to `/tmp`,
  and sockets of other programs there (a container service, the desktop session) are out of reach; a build
  that needs one of those sockets will fail.
- A command that starts a background process in a session of its own can leave that process running after
  the command ends or times out. On Linux it dies with the sandbox; on macOS it stays, still inside the
  sandbox's rules. The tool itself returns in either case.
- Approvals are asked only in `code` mode, and only when a person is there (a terminal, or `--web`). In a script, in CI
  or with `--yes` nobody is asked. The command given with `--check` runs without a question, also in the `check` tool.
- Undo cannot tell who changed a file while a command of the run was working: such a change counts as the run's, is
  listed as its work, and is taken back with it.
- Undo can delete a file that git ignores when you made it while the run was going and the run then changed `.gitignore`.
- A regular expression with nested repeats, such as `(\w+\s*)+;`, can keep `search` busy for very long, although it
  looks at only 2,000 characters of a line. Nothing in the harness stops it.
- The research check compares only quotes on `>` lines with their page, not words in quotation marks elsewhere. It sees
  only sources written as `http://` or `https://` addresses: `arXiv:...`, `doi:...` and `www....` are not noticed.
- On macOS the keychain is closed for commands. Tools that check TLS certificates through the system's own
  security service (some Rust and Swift programs) therefore fail their HTTPS calls, also with `--net`.
- The macOS profile starts from "allow" and forbids what is listed above. A profile that starts from "deny" and
  allows only what a build needs would be stronger; it is not built.
- Without `--net`, macOS closes all networking for a command, `127.0.0.1` and local sockets included, so a test
  suite that opens a local port fails there. On Linux the command has a private loopback and such tests work.
- With `--net` the command shares the machine's network: it can reach services on `127.0.0.1` too. Local
  sockets of other programs stay closed on macOS (except the one for name lookups). On Linux the ones under
  `/run` and `/tmp` are hidden; sockets elsewhere, and "abstract" sockets, which belong to the network and not
  to a folder, are reachable.
- macOS closes local sockets for a command even inside its own temp folder, so a build that talks to its own
  helper process over a socket fails there.
- With `--net`, a command in `code` mode can send anything it can read anywhere: the workspace, and most of the
  home folder outside the blocked locations.

## Web access

`web_fetch` takes only `http` and `https` URLs without a user name, refuses every address that is not public
(loopback, private ranges, link-local, carrier-grade NAT), follows redirects itself so that every hop gets the
same check, ignores proxy settings, gives one page at most 60 seconds and 2 MB (of a larger page the beginning is
read, and the result says so), and connects to exactly the address it checked. Connecting to the checked address
closes DNS rebinding: a name that answers with a public address for the check and a local one for the fetch. The
TLS certificate is still checked against the host name. An IPv6 address that only wraps an IPv4 one (mapped, 6to4,
Teredo, NAT64) is judged by the address inside.

Text from outside (a page with its title, search results, the output of the check command) is returned between two marker
lines that carry a code made from the text with a secret key, so the text cannot contain a line that looks like its own end. The text of every fetched page is kept in the run folder.
In that text the cells of a table row have a bar (`|`) between them, a raised number is written `10^6`, and a
formula comes once, as TeX if the page has it.

`web_search` reads a public HTML results page (DuckDuckGo's "lite" page), because that needs no key. It is the
weakest part: the page can change, and when it answers with a human check the tool says so and does not try to
get around it. In the first live run the search page in use then returned such a check on every query, and the
model, given a 400,000-character RFC, had to guess where to read. Two changes came from that run: the other
results page, and the `find` argument of `web_fetch`, which returns the parts of a page around a phrase.

## Keeping the conversation inside the window

- **Large tool results go to a file.** A result over 20,000 characters is saved under the run folder and
  replaced by its first and last 2,000 characters and the file's path; the model can `read` or `search` the
  file. 6 surveyed harnesses do this; cutting the middle away for good (codex, mini-swe-agent) loses the part
  the model may need next.
- **At 80% of the window, old tool results are left out first.** The calls stay in the conversation, so the
  model still sees what it did, and each result is replaced by one line saying it was left out. If that brings
  the conversation under 60% of the window, nothing else happens and no model call is spent. A study on
  SWE-bench Verified found that leaving out old tool output costs about half as much as keeping everything and
  solves as many tasks as summaries written by a model (Lindenbauer, Slinko, Felder et al., "The Complexity
  Trap", https://arxiv.org/abs/2508.21433).
- **Only if that is not enough, the older part is replaced by a summary** written by the model. Kept word for
  word: the task, the newest later user messages up to 10% of the window (they are instructions, and a summary
  could soften them; of one that is too long, its two ends) and the newest part, about a quarter of the window.
  Findings of the harness's own end check are not kept word for word: once dealt with they are history. The cut never falls between a tool call
  and its results. The surveyed thresholds run from 50% (gemini-cli) to 90% (codex, cline); 80% is goose's.
- **After either step, files must be read again before they are changed**, because what the model knew of them
  may be gone.
- **No retry storm.** When a compaction cannot get under the limit (a task text larger than the window, say),
  the next one waits until the conversation has grown by a quarter, but never past 95% of the window unless
  the last attempt itself ended there.
- **The summary request has a size limit too** (60% of the window): the task, an earlier summary and the newest of the old
  messages go in, and a line says how many older ones did not fit.
- **Time and cost** are counted per run, sub-agents, summaries and failed model calls included, and continue across a resume. The
  cost comes from the Claude Agent SDK, which prices each call at API rates.

> [!NOTE]
> On a Claude Code subscription the cost shown is an estimate at API prices, not what you are billed.

- **Token counts.** The size check uses 4 characters per token, corrected by the model's own count of the last
  call. Without that correction, code and JSON (2 to 3 characters per token) would overflow the window before
  the check noticed. cline learns the same factor.

## Sub-agents

`spawn(task)` runs a child agent with a fresh conversation that holds only the task text; only its final answer
returns to the parent. This is the common design (8 of 16). The reason is context: a search that reads 30 files
to find 3 facts costs the parent the 3 facts, not the 30 files.

- A child can read, search and (in `research`) use the web. It cannot write, run commands or start children.
- Several `spawn` calls in one reply run at the same time, on up to 4 threads.
- A child's tokens count toward the run's token limit. A child has its own turn limit (20).
- A child that stops early returns what it has, marked as such, with the reason.
- Pages a child fetched count as fetched for the parent's report.

## The end checks

| Mode | Check | What it does not check |
|---|---|---|
| `explore` | Outside code blocks, the answer has at least one `path:line` or `path:line-line` (`path#L12`, and further lines after a comma, are read too), and each one points at lines that exist in a file inside the workspace. A path outside the workspace or a file that does not exist fails the check. What counts as a reference: a token whose last part looks like a file name (a known extension, a dot file, `Makefile` and the like), that names an existing file, or whose first folder exists in the workspace; `redis.prod:6379` and `library/python:3` do not count. This is a rule of thumb: a made-up path into a folder that does not exist, with an unknown ending, is not caught. | That the line says what the answer claims. A question whose answer is "there is none" still needs a reference, for example to where it was looked for. |
| `research` | (The check is on the report file. The short answer printed at the end is the model's own summary of it: every URL in it must have been fetched too, its sentences are not checked.) `report.md` exists in the report folder and cites at least one URL. Every URL in it (outside code) was fetched successfully in this run, by the agent or a sub-agent. Every quote names its source, `> "sentence" (URL)` on one or more `>` lines in a row (checked as a whole). Every source has at least one quote, and every quote has 25 characters or more and is found in the stored text of that page as whole words and numbers (letter case, spacing, typographic quotes and dashes, invisible marks such as a soft hyphen, backticks, link marks and the bars between table cells are ignored). The URL at the end of the line is the source; a link inside the quoted words counts as part of the quote only if the page has that link, otherwise it is a citation like any other. Words after the source on the same line are checked as part of the quote. A URL is read up to the first character that is not plain URL text, and without a punctuation mark at its end, so a URL with `[`, `]` or `'` in it, or one that ends in `.` or `!`, is cut there and will be reported as not fetched: fetch and write such a URL percent-encoded. | That the quote means what the report says it means, or that the other sentences about that source are supported. |
| `code` | The command given with `--check` exits with 0, run by the harness in the same sandbox. Without `--check` there is no check. | Anything the command does not test. The agent can also make the check pass by changing the tests or what the check runs. At the end the harness lists every file the run changed, by a shell command too, and names changed files that git ignores: a check that passes because of a patched package in `node_modules/` passes on this computer only. |

These checks are cheap and cannot be argued with, which is the point: they catch the invented line number, the
citation from memory, the misquoted figure and the "all tests pass" that was never run. None of the 5 surveyed
research harnesses checks a citation in code. They are not proof of a correct answer. Two measurements explain the choice:
- Of the citation URLs written by 10 models and research agents, 3 to 13% have "no record in the Wayback Machine and
  likely never existed", and 5 to 18% did not resolve (Rao, Wong, Callison-Burch, https://arxiv.org/abs/2604.03173).
  The "was fetched" check removes these.
- For the strongest models, more than 94% of cited links worked but only 39 to 77% of the cited claims were
  factually consistent with the source (Onweller, Lumer, Huber et al., https://arxiv.org/abs/2605.06635). A link
  that works says little, which is why the quote check exists. A quote that is really on the page can still be
  read wrongly, which is why its limit is stated.

## The record of a run, and resuming

Every run has a folder, `<workspace>/.harness/runs/<time>-<mode>/` (so the workspace must be writable for
the harness itself, also in `explore`, where the agent can change nothing), with `transcript.jsonl` (one JSON object per
line, written as things happen: the start, every message, each compaction with the full conversation after it,
events, the end), one `sub-N.jsonl` per sub-agent and `outputs/` for large tool results. codex, gemini-cli and
pi use the same kind of file.

`harness resume RUN_DIR` rebuilds the conversation from the transcript and continues. A run that is still going in
another terminal can be neither resumed nor undone (a lock on its record, not on Windows). The workspace, the mode, the
check command, the report folder, the limits and the `--net`, `--unsafe-shell` and `--read-workspace` choices
come from the record, and the command prints them before it starts. Resume only a run folder you trust: its
record decides which command is run as the check, whether the shell has a sandbox and a network, and which
folder the agent may write. The
model does not come from the record; without `--model` the default is used. Each result is in the record as soon as
its call and those before it in the step have ended, so what finished in a step is kept. A tool call that was cut
off is **not** run again: the harness cannot know how far a command or an edit got, so the model gets an error
result that says so. What the run had read is forgotten on purpose, so files must be read again before they are
changed. Fetched pages and their text are remembered. Token counts continue (they are written on every line,
sub-agents and summaries included), and so do the list of changed files and what was learned about the
model's token counts, so a run that stopped at its
token limit needs a higher `--max-tokens` to go on; the turn limit counts from the resume. A last line that
was cut while being written is removed first; any other damaged line is reported with its number.

## Not built

Streaming; a full-screen terminal interface; native tool calling and prompt caching; other model
providers; MCP; background commands; images; Windows (no sandbox and no shell tool there);
a search provider with an API (the built-in search reads a public HTML results page and will break when that
page changes); a symbol index or repository map for `explore` (it has list, search and read only).
