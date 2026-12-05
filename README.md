# agent-harness

A small agent harness in Python with three modes. Work in progress: see `docs/` for the design and the survey behind it.

```
harness explore  "Where is the retry logic?"            --dir ~/code/project
harness research "What changed in HTTP/3 flow control?" --dir .
harness code     "Make the failing test pass"           --dir ~/code/project --check "pytest -q"
```
