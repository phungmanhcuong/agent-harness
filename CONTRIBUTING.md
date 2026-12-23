# Contributing

Thanks for helping. The most useful thing you can send is a bug report with a test that fails.

## Set up

```bash
git clone https://github.com/phungmanhcuong/agent-harness && cd agent-harness
uv sync --extra claude
```

## Check your change

```bash
uv run pytest -q          # all tests; no model login and no internet needed
uv run ruff check .       # style
uv run mypy src tests     # types (strict)
```

The tests run online on Linux and macOS, Python 3.10 and 3.13. Some tests use the operating system's sandbox, so
they are skipped on a system without one.

## Rules for changes

- **Test first.** A fix or a feature comes with a test that fails without it. Say in the pull request what the test
  showed before your change.
- **No real model and no internet in tests.** Use `FakeModel` (a scripted model) and the local test web server in
  `tests/conftest.py`.
- **Safety rules need proof.** A change to the sandbox, the path rules or the web checks needs a test that tries to
  break the rule and must fail to.
- **Keep it small.** Prefer the standard library to a new dependency.

## Docs

`tests/test_docs.py` checks the documents:

- every link and image inside the repository works;
- a file shown in a page (marked `<!-- file: path -->`) equals the real file;
- the README's 30-second example really prints what the README shows;
- every command-line option, setting and tool appears in [docs/reference.md](docs/reference.md).

So when you add one, add it to the reference too, or the tests fail.
