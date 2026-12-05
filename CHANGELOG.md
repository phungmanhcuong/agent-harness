# Changelog

## 0.1.0 (unreleased)

First version.

- The loop: model call, tool calls, end check; turn, token and repeat limits; messages during a run.
- Three modes with their own tools, write rules and end checks: `explore`, `research`, `code`.
- Tools: read, list, search, edit, write, shell (sandboxed), web_search, web_fetch, spawn (sub-agents).
- Large tool results saved to files; compaction at 80% of the window.
- A transcript of every run, and `harness resume`.
- Models: `ClaudeSDKModel` (Claude Agent SDK) and `FakeModel` (scripted, for tests).
- `docs/survey.md`: how 16 open-source harnesses do these things, from their source code.
