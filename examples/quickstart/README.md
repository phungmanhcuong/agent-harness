# Quickstart example

A tiny shop with one bug: `total()` takes the discount off as a flat amount instead of a percentage, so one of its
three tests fails.

- `script.json` is a scripted model: it lets you try the harness with no login and no network. Its second answer
  names a line that does not exist; the harness's end check sends it back, and the fourth answer is accepted.
- Run it from the repository root:

```bash
uv run harness explore "Where is the discount applied?" --dir examples/quickstart --model fake:examples/quickstart/script.json
```

- To let a real model fix the bug, copy the folder first, so the repository stays as it is:

```bash
cp -r examples/quickstart /tmp/shop
uv run harness code "One test fails. Find the bug and fix it." --dir /tmp/shop --check "python3 -m unittest -q"
```
