"""The documents must stay true: links work, shown files equal the real ones, shown output is real, and the
reference names every option. Modelled on mockkit's tests/test_docs.py."""

from __future__ import annotations

import contextlib
import io
import json
import re
import shlex
import shutil
import subprocess
from dataclasses import fields
from pathlib import Path

import pytest

from agent_harness import Agent, Config, FakeModel
from agent_harness.cli import main, parser
from agent_harness.modes import MODES
from agent_harness.ui.input import choices

ROOT = Path(__file__).resolve().parent.parent
PAGES = sorted(p.relative_to(ROOT).as_posix() for p in ROOT.rglob("*.md")
               if not {".venv", ".harness", "node_modules", ".pytest_cache"} & set(p.relative_to(ROOT).parts))


def block_after(text: str, marker: str) -> str:
    """The fenced code block that follows an HTML comment marker such as <!-- output: quickstart -->."""
    m = re.search(re.escape(f"<!-- {marker} -->") + r"\s*```[^\n]*\n(.*?)\n```", text, re.S)
    assert m, f"no code block after <!-- {marker} -->"
    return m.group(1)


def test_the_page_list_is_complete() -> None:
    assert {"README.md", "docs/design.md", "docs/getting-started.md", "docs/reference.md", "CONTRIBUTING.md", "SECURITY.md"} <= set(PAGES)


@pytest.mark.parametrize("page", PAGES)
def test_links_and_images_resolve(page: str) -> None:
    text = (ROOT / page).read_text(encoding="utf-8")
    text = re.sub(r"```.*?```", "", text, flags=re.S)   # code shows links as examples; they are not links
    text = re.sub(r"`[^`\n]*`", "", text)
    targets = re.findall(r"\]\(([^)\s]+)\)", text) + re.findall(r'(?:src|srcset|href)="([^"]+)"', text)
    for target in targets:
        if target.startswith(("http://", "https://", "mailto:")):
            continue
        path, _, anchor = target.partition("#")
        full = (ROOT / page).parent / path if path else ROOT / page
        assert full.exists(), f"{page}: link to {target} leads nowhere"
        if anchor and full.suffix == ".md":
            heads = [re.sub(r"[^\w\- ]", "", h).strip().lower().replace(" ", "-") for h in re.findall(r"^#+ (.+)$", full.read_text(), re.M)]
            assert anchor in heads, f"{page}: no heading for #{anchor} in {path or page}"


def test_files_shown_in_the_documents_equal_the_real_files() -> None:
    for page in PAGES:
        text = (ROOT / page).read_text(encoding="utf-8")
        for path, body in re.findall(r"<!-- file: ([^ ]+) -->\s*```[^\n]*\n(.*?)\n```", text, re.S):
            assert (ROOT / path).read_text(encoding="utf-8").rstrip("\n") == body, f"{page}: the copy of {path} is out of date"


def mask(text: str) -> str:
    text = re.sub(r"\[(\w+)\] \d+ s,", r"[\1] N s,", text)
    text = re.sub(r"\(\d+\.\d s\)", "(N s)", text)   # how long a step takes depends on the machine
    return re.sub(r"Run folder: .*$", "Run folder: <run folder>", text, flags=re.M)


def test_the_30_second_example_runs_as_shown(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    command = block_after(readme, "run: quickstart").strip()
    shown = block_after(readme, "output: quickstart")
    shutil.copytree(ROOT / "examples" / "quickstart", tmp_path / "examples" / "quickstart", ignore=shutil.ignore_patterns(".harness"))
    monkeypatch.chdir(tmp_path)
    argv = shlex.split(command)
    assert argv[:3] == ["uv", "run", "harness"]
    # What a person sees: the live steps (standard error) and the answer (standard output), in the order they come.
    screen = io.StringIO()
    with contextlib.redirect_stdout(screen), contextlib.redirect_stderr(screen):
        assert main(argv[3:]) == 0
    assert mask(screen.getvalue()).strip() == mask(shown).strip()
    # what the text around the example says happened, did happen
    record = next((tmp_path / "examples" / "quickstart" / ".harness" / "runs").glob("*/transcript.jsonl"))
    events = [json.loads(line) for line in record.read_text().splitlines()]
    failed = [e for e in events if e.get("name") == "check_failed"]
    assert len(failed) == 1 and "shop/cart.py:40: the file has 11 lines" in failed[0]["problems"][0]
    assert "shop/cart.py:40: the file has 11 lines" in readme


def test_the_example_project_really_has_one_failing_test(tmp_path: Path) -> None:
    shutil.copytree(ROOT / "examples" / "quickstart", tmp_path / "q")
    run = subprocess.run(["python3", "-m", "unittest", "-q"], cwd=tmp_path / "q", capture_output=True, text=True)
    assert run.returncode == 1 and "Ran 3 tests" in run.stderr and "failures=1" in run.stderr


def test_the_reference_names_the_time_limit_of_the_check() -> None:
    from agent_harness.tools.shell import CHECK_TIMEOUT
    row = next(line for line in (ROOT / "docs" / "reference.md").read_text(encoding="utf-8").splitlines() if line.startswith("| `--check CMD` |"))
    assert f"({CHECK_TIMEOUT} s)" in row


def test_the_reference_names_every_option_and_setting() -> None:
    ref = (ROOT / "docs" / "reference.md").read_text(encoding="utf-8")
    sub = next(a for a in parser()._actions if a.dest == "command")
    for name, command in sub.choices.items():  # type: ignore[union-attr]
        assert f"`harness {name}" in ref, f"command {name} is missing from the reference"
        for action in command._actions:
            for option in action.option_strings:
                if option not in ("-h", "--help"):   # a row of its own in a table, not just a mention
                    assert re.search(rf"^\| `{re.escape(option)}[ `]", ref, re.M), f"{name} {option} has no row in the reference"
    for f in fields(Config):
        assert re.search(rf"^\| `{f.name}` \|", ref, re.M), f"Config.{f.name} has no row in the reference"



def test_the_approval_line_in_the_documents_is_the_real_one() -> None:
    for page in ("README.md", "docs/ux.md"):
        assert choices("edit").strip() in (ROOT / page).read_text(encoding="utf-8"), page


def test_every_tool_has_a_row_in_both_tool_tables(tmp_path: Path) -> None:
    tools = {name for mode in MODES for name in Agent(FakeModel([]), tmp_path, Config(mode=mode, check="true", interactive=True)).tools}
    for page in ("docs/design.md", "docs/reference.md"):
        text = (ROOT / page).read_text(encoding="utf-8")
        assert [t for t in sorted(tools) if f"| `{t}` |" not in text] == [], page
