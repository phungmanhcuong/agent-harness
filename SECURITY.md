# Security

The harness lets a language model run tools on your computer. Read this before you point it at a project or a
question you do not trust.

## Using it safely

- **`code` mode runs shell commands.** They run in the operating system's sandbox: they cannot write outside the
  project and a private temp folder, and they have no network unless you pass `--net`. But they can *read* most of
  your home folder (well-known secret locations such as `~/.ssh` and `~/.aws` are blocked), and what they print
  goes to the model.
- **Never use `--unsafe-shell` on a project you do not fully trust.** It turns the sandbox off.
- **Be careful with `--net`.** With it, a command can send anything it can read to any address.
- **Web pages are untrusted.** A page can contain instructions aimed at the model. That is why `research` mode
  cannot read your project's files unless you pass `--read-workspace`.
- **Resume only run folders you trust.** A run's record decides which check command is run and whether the sandbox
  is on.
- **Approvals help only when you are there.** At a terminal, or with `--web`, `code` mode asks before each edit, new
  file and command. In a script, in CI or with `--yes` it asks nothing: then the rules of the mode are the only limit.

The full list of known gaps is in [docs/design.md](docs/design.md#known-limits-of-these-rules).

## Reporting a problem

Please do not put the details of a security problem in a public issue. Open an issue titled "Security contact"
with no details, and the maintainer will reply with a private way to send them. Then send the version or commit,
what you saw, and how to make it happen again.
