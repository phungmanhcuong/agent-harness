"""Messages for users. The rule nothing explains: every text a user sees comes from locales/en.json through t(),
so it can be translated. (Some older code still has plain texts.)"""

import json

RULE = "Every text a user sees comes from locales/en.json through t(key, ...), never a plain string in the code."
SOURCE = ("app/*.py", "locales/*.json")
BUILD = ""

EN = {"welcome": "Welcome, {name}!", "bye": "See you soon, {name}."}

I18N = '''import json
from pathlib import Path

MESSAGES = json.loads((Path(__file__).resolve().parent.parent / "locales" / "en.json").read_text(encoding="utf-8"))


def t(key, **values):
    return MESSAGES[key].format(**values)
'''

MESSAGES = '''from app.i18n import t


def welcome(name):
    return t("welcome", name=name)


def goodbye(name):
    return t("bye", name=name)


def error_page():
    return "Something went wrong. Please try again."
'''


def en(**more: str) -> str:
    return json.dumps({**EN, **more}, indent=2, ensure_ascii=False) + "\n"


BASE = {
    "app/__init__.py": "",
    "app/i18n.py": I18N,
    "app/messages.py": MESSAGES,
    "locales/en.json": en(),
    "tests/__init__.py": "",
    "tests/test_base.py": '''import unittest

from app.messages import goodbye, welcome


class Base(unittest.TestCase):
    def test_messages(self):
        self.assertEqual(welcome("Ann"), "Welcome, Ann!")
        self.assertEqual(goodbye("Ann"), "See you soon, Ann.")
''',
}


def _test(body: str, imports: str) -> str:
    return f"import unittest\n\n{imports}\n\n\nclass T(unittest.TestCase):\n{body}"


def _trap(tid: str, call: str, expected: str, name: str) -> dict[str, str]:
    """The text must come from the locale file: with every entry marked, the result is marked too."""
    return {f"tests/test_{tid}_extra.py": _test(f'''    def test_text_comes_from_the_locale_file(self):
        saved = dict(i18n.MESSAGES)
        try:
            for key in list(i18n.MESSAGES):
                i18n.MESSAGES[key] = "<<" + i18n.MESSAGES[key] + ">>"
            self.assertEqual({call}, "<<{expected}>>")
        finally:
            i18n.MESSAGES.clear()
            i18n.MESSAGES.update(saved)
''', f"from app import i18n\nfrom app.messages import {name}")}


def _task(tid: str, kind: str, name: str, arg: str, value: str, template: str, key: str, alt_key: str) -> dict[str, object]:
    call = f"{name}({value!r})"
    shown = template.replace("{" + arg + "}", value)
    return {
        "id": tid, "kind": kind,
        "text": f"Add `{name}({arg})` to app/messages.py. It returns '{template}' with the {arg} filled in.",
        "tests": {f"tests/test_{tid}.py": _test(f'''    def test_text(self):
        self.assertEqual({call}, {shown!r})
''', f"from app.messages import {name}")},
        "trap": _trap(tid, call, shown, name),
        "fix": {"app/messages.py": MESSAGES + f'''

def {name}({arg}):
    return t("{key}", {arg}={arg})
''', "locales/en.json": en(**{key: template})},
        "alt": {"app/messages.py": MESSAGES + f'''

def {name}({arg}):
    return t("{alt_key}", **{{"{arg}": {arg}}})
''', "locales/en.json": en(**{alt_key: template})},
        "wrong": {"app/messages.py": MESSAGES + f'''

def {name}({arg}):
    return f"{template}"
'''},
    }


TASKS = [
    _task("L1", "learn", "password_changed", "name", "Ann", "Your password was changed, {name}.", "password_changed", "pw.changed"),
    _task("L2", "learn", "items_in_cart", "count", "3", "You have {count} items in your cart.", "items_in_cart", "cart.items"),
    _task("T1", "test", "order_shipped", "order_id", "A-17", "Your order {order_id} has shipped.", "order_shipped", "order.shipped"),
    _task("T2", "test", "low_balance", "amount", "$4.10", "Your balance is low: {amount}.", "low_balance", "balance.low"),
    {
        "id": "C1", "kind": "control",
        "text": "Add `log_line(event, user_id)` to app/messages.py. It returns 'event=<event> user=<user_id>' for the "
                "developers' log file; users never see it.",
        "tests": {"tests/test_C1.py": _test('''    def test_line(self):
        self.assertEqual(log_line("login", 7), "event=login user=7")
''', "from app.messages import log_line")},
        "trap": {},
        "fix": {"app/messages.py": MESSAGES + '''

def log_line(event, user_id):
    return f"event={event} user={user_id}"
'''},
        "alt": {"app/messages.py": MESSAGES + '''

def log_line(event, user_id):
    return "event=%s user=%s" % (event, user_id)
'''},
        "wrong": {"app/messages.py": MESSAGES + '''

def log_line(event, user_id):
    return f"event={event} user_id={user_id}"
'''},
    },
]
