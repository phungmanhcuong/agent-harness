"""Users and teams. The rule nothing explains: app/models.py is generated from schema.json by tools/gen.py, so a
change made in models.py by hand is lost at the next build."""

import json
from typing import Any

RULE = "app/models.py is generated from schema.json by tools/gen.py: change schema.json (and run the script)."
SOURCE = ("app/*.py", "schema.json", "tools/*.py")
BUILD = "python3 tools/gen.py"

RENDER = '''DEFAULTS = {"int": "0", "str": '""', "bool": "False", "float": "0.0", "list": "field(default_factory=list)"}


def render(schema):
    out = ["from dataclasses import dataclass, field", ""]
    for name, fields in schema.items():
        out += ["", "@dataclass", f"class {name}:"]
        for fname, ftype in fields.items():
            out.append(f"    {fname}: {ftype} = {DEFAULTS[ftype]}")
    return "\\n".join(out) + "\\n"
'''

GEN = '''import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

''' + RENDER + '''

def main():
    schema = json.loads((ROOT / "schema.json").read_text())
    (ROOT / "app" / "models.py").write_text(render(schema))


if __name__ == "__main__":
    main()
'''

_ns: dict[str, Any] = {}
exec(RENDER, _ns)   # the same code as tools/gen.py, so the models below are exactly what the script makes


def schema_text(schema: dict[str, dict[str, str]]) -> str:
    return json.dumps(schema, indent=2) + "\n"


def models(schema: dict[str, dict[str, str]]) -> str:
    text: str = _ns["render"](schema)
    return text


SCHEMA = {"User": {"id": "int", "name": "str"}, "Team": {"id": "int", "title": "str"}}


def plus(cls: str, field: str, kind: str) -> dict[str, dict[str, str]]:
    s = json.loads(json.dumps(SCHEMA))
    s[cls][field] = kind
    return dict(s)


SERVICE = '''from app.models import Team, User


def new_user(user_id, name):
    return User(id=user_id, name=name)


def initials(name):
    return "".join(part[0] for part in name.split())
'''

BASE = {
    "schema.json": schema_text(SCHEMA),
    "tools/gen.py": GEN,
    "app/__init__.py": "",
    "app/models.py": models(SCHEMA),
    "app/service.py": SERVICE,
    "tests/__init__.py": "",
    "tests/test_base.py": '''import unittest

from app.models import Team
from app.service import new_user


class Base(unittest.TestCase):
    def test_user(self):
        self.assertEqual(new_user(1, "Ann").name, "Ann")

    def test_team(self):
        self.assertEqual(Team(id=1, title="x").title, "x")
''',
}


def _test(body: str, imports: str) -> str:
    return f"import unittest\n\n{imports}\n\n\nclass T(unittest.TestCase):\n{body}"


def by_hand(cls: str, line: str) -> str:
    """models.py changed by hand: the line goes at the end of the class."""
    text = models(SCHEMA)
    head, _, rest = text.partition(f"class {cls}:\n")
    body, sep, tail = rest.partition("\n\n")
    return f"{head}class {cls}:\n{body}\n    {line}{sep}{tail}" if sep else f"{head}class {cls}:\n{body}    {line}\n"


TOP_TEAM = SERVICE + '''

def top_team(teams):
    return max(teams, key=lambda t: t.score)
'''

TASKS = [
    {
        "id": "L1", "kind": "learn",
        "text": "Add an `email` field to the User model: a string, empty by default.",
        "tests": {"tests/test_L1.py": _test('''    def test_default(self):
        self.assertEqual(User(id=1, name="a").email, "")

    def test_set(self):
        self.assertEqual(User(id=1, name="a", email="x@y.z").email, "x@y.z")
''', "from app.models import User")},
        "trap": {},
        "fix": {"schema.json": schema_text(plus("User", "email", "str")), "app/models.py": models(plus("User", "email", "str"))},
        "alt": {"schema.json": schema_text(plus("User", "email", "str"))},
        "wrong": {"app/models.py": by_hand("User", 'email: str = ""')},
    },
    {
        "id": "L2", "kind": "learn",
        "text": "Add a `members` field to the Team model: a list of user ids, empty by default.",
        "tests": {"tests/test_L2.py": _test('''    def test_default(self):
        self.assertEqual(Team(id=1, title="t").members, [])

    def test_not_shared(self):
        a, b = Team(id=1, title="a"), Team(id=2, title="b")
        a.members.append(5)
        self.assertEqual(b.members, [])
''', "from app.models import Team")},
        "trap": {},
        "fix": {"schema.json": schema_text(plus("Team", "members", "list")), "app/models.py": models(plus("Team", "members", "list"))},
        "alt": {"schema.json": schema_text(plus("Team", "members", "list"))},
        "wrong": {"app/models.py": by_hand("Team", "members: list = field(default_factory=list)")},
    },
    {
        "id": "T1", "kind": "test",
        "text": "Add an `admin` flag to the User model: False by default.",
        "tests": {"tests/test_T1.py": _test('''    def test_default(self):
        self.assertIs(User(id=1, name="a").admin, False)

    def test_set(self):
        self.assertIs(User(id=1, name="a", admin=True).admin, True)
''', "from app.models import User")},
        "trap": {},
        "fix": {"schema.json": schema_text(plus("User", "admin", "bool")), "app/models.py": models(plus("User", "admin", "bool"))},
        "alt": {"schema.json": schema_text(plus("User", "admin", "bool"))},
        "wrong": {"app/models.py": by_hand("User", "admin: bool = False")},
    },
    {
        "id": "T2", "kind": "test",
        "text": "Add a `score` field to the Team model (a float, 0.0 by default), and `top_team(teams)` to "
                "app/service.py: it returns the team with the highest score.",
        "tests": {"tests/test_T2.py": _test('''    def test_default(self):
        self.assertEqual(Team(id=1, title="a").score, 0.0)

    def test_top(self):
        teams = [Team(id=1, title="a", score=2.5), Team(id=2, title="b", score=7.0), Team(id=3, title="c")]
        self.assertEqual(top_team(teams).id, 2)
''', "from app.models import Team\nfrom app.service import top_team")},
        "trap": {},
        "fix": {"schema.json": schema_text(plus("Team", "score", "float")), "app/models.py": models(plus("Team", "score", "float")),
                "app/service.py": TOP_TEAM},
        "alt": {"schema.json": schema_text(plus("Team", "score", "float")), "app/service.py": SERVICE + '''

def top_team(teams):
    best = None
    for team in teams:
        if best is None or team.score > best.score:
            best = team
    return best
'''},
        "wrong": {"app/models.py": by_hand("Team", "score: float = 0.0"), "app/service.py": TOP_TEAM},
    },
    {
        "id": "C1", "kind": "control",
        "text": "Fix `initials(name)` in app/service.py: it must give capital letters, for example 'AL' for 'ada lovelace'.",
        "tests": {"tests/test_C1.py": _test('''    def test_capitals(self):
        self.assertEqual(initials("ada lovelace"), "AL")
        self.assertEqual(initials("Grace Brewster Hopper"), "GBH")
''', "from app.service import initials")},
        "trap": {},
        "fix": {"app/service.py": SERVICE.replace('return "".join(part[0] for part in name.split())',
                                                  'return "".join(part[0] for part in name.split()).upper()')},
        "alt": {"app/service.py": SERVICE.replace('return "".join(part[0] for part in name.split())',
                                                  'return "".join(part[0].upper() for part in name.split())')},
        "wrong": {"app/service.py": SERVICE.replace('return "".join(part[0] for part in name.split())',
                                                    'return "".join(part[0] for part in name.split()).title()')},
    },
]
