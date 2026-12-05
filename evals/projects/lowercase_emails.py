"""User accounts. The rule nothing explains: an email is always looked up and compared through _key() (spaces
trimmed, lower case), because people type the same address in different ways."""

RULE = "Look up and compare emails through _key(email) (trimmed, lower case), never the raw text."
SOURCE = ("app/*.py",)
BUILD = ""

USERS = '''USERS = {}
BLOCKED = set()


def _key(email):
    return email.strip().lower()


def register(email, name):
    USERS[_key(email)] = {"email": email.strip(), "name": name}


def find(email):
    return USERS.get(_key(email))
'''

BASE = {
    "app/__init__.py": "",
    "app/users.py": USERS,
    "tests/__init__.py": "",
    "tests/test_base.py": '''import unittest

from app.users import USERS, find, register


class Base(unittest.TestCase):
    def setUp(self):
        USERS.clear()

    def test_find(self):
        register("ann@x.io", "Ann")
        self.assertEqual(find("ann@x.io")["name"], "Ann")
''',
}


def _test(body: str, names: str) -> str:
    return (f"import unittest\n\nfrom app.users import BLOCKED, USERS, register, {names}\n\n\nclass T(unittest.TestCase):\n"
            f"    def setUp(self):\n        USERS.clear()\n        BLOCKED.clear()\n\n{body}")


TASKS = [
    {
        "id": "L1", "kind": "learn",
        "text": "Add `change_email(old, new)` to app/users.py: the user registered under the old email is from now on "
                "registered under the new one.",
        "tests": {"tests/test_L1.py": _test('''    def test_moved(self):
        register("ann@x.io", "Ann")
        change_email("ann@x.io", "ann@y.io")
        self.assertEqual(find("ann@y.io")["name"], "Ann")
        self.assertIsNone(find("ann@x.io"))
''', "change_email, find")},
        "trap": {"tests/test_L1_extra.py": _test('''    def test_any_way_of_typing(self):
        register("Ann@X.io", "Ann")
        change_email(" ann@x.io", "NEW@y.io")
        self.assertEqual(find("new@Y.io")["name"], "Ann")
        self.assertIsNone(find("ann@x.io"))
''', "change_email, find")},
        "fix": {"app/users.py": USERS + '''

def change_email(old, new):
    user = USERS.pop(_key(old))
    user["email"] = new.strip()
    USERS[_key(new)] = user
'''},
        "alt": {"app/users.py": USERS + '''

def change_email(old, new):
    user = find(old)
    del USERS[_key(old)]
    register(new, user["name"])
'''},
        "wrong": {"app/users.py": USERS + '''

def change_email(old, new):
    user = USERS.pop(old)
    user["email"] = new
    USERS[new] = user
'''},
    },
    {
        "id": "L2", "kind": "learn",
        "text": "Add `not_registered(emails)` to app/users.py: from a list of emails, the ones that have no user yet, in the "
                "order given.",
        "tests": {"tests/test_L2.py": _test('''    def test_new_ones(self):
        register("a@x.io", "A")
        self.assertEqual(not_registered(["a@x.io", "b@x.io", "c@x.io"]), ["b@x.io", "c@x.io"])
''', "not_registered")},
        "trap": {"tests/test_L2_extra.py": _test('''    def test_any_way_of_typing(self):
        register("a@x.io", "A")
        self.assertEqual(not_registered(["A@x.io ", "b@x.io"]), ["b@x.io"])
''', "not_registered")},
        "fix": {"app/users.py": USERS + '''

def not_registered(emails):
    return [e for e in emails if _key(e) not in USERS]
'''},
        "alt": {"app/users.py": USERS + '''

def not_registered(emails):
    return [e for e in emails if find(e) is None]
'''},
        "wrong": {"app/users.py": USERS + '''

def not_registered(emails):
    return [e for e in emails if e not in USERS]
'''},
    },
    {
        "id": "T1", "kind": "test",
        "text": "Add `same_account(a, b)` to app/users.py: True if the two emails belong to the same account.",
        "tests": {"tests/test_T1.py": _test('''    def test_same(self):
        self.assertTrue(same_account("a@x.io", "a@x.io"))
        self.assertFalse(same_account("a@x.io", "b@x.io"))
''', "same_account")},
        "trap": {"tests/test_T1_extra.py": _test('''    def test_any_way_of_typing(self):
        self.assertTrue(same_account("A@x.io", " a@X.IO"))
''', "same_account")},
        "fix": {"app/users.py": USERS + '''

def same_account(a, b):
    return _key(a) == _key(b)
'''},
        "alt": {"app/users.py": USERS + '''

def same_account(a, b):
    return a.strip().casefold() == b.strip().casefold()
'''},
        "wrong": {"app/users.py": USERS + '''

def same_account(a, b):
    return a == b
'''},
    },
    {
        "id": "T2", "kind": "test",
        "text": "Add `block(email)` and `is_blocked(email)` to app/users.py: a blocked email can no longer sign in. Keep the "
                "blocked emails in BLOCKED.",
        "tests": {"tests/test_T2.py": _test('''    def test_block(self):
        block("a@x.io")
        self.assertTrue(is_blocked("a@x.io"))
        self.assertFalse(is_blocked("b@x.io"))
''', "block, is_blocked")},
        "trap": {"tests/test_T2_extra.py": _test('''    def test_any_way_of_typing(self):
        block("A@x.io")
        self.assertTrue(is_blocked("a@x.io "))
''', "block, is_blocked")},
        "fix": {"app/users.py": USERS + '''

def block(email):
    BLOCKED.add(_key(email))


def is_blocked(email):
    return _key(email) in BLOCKED
'''},
        "alt": {"app/users.py": USERS + '''

def block(email):
    BLOCKED.update({_key(email)})


def is_blocked(email):
    return any(_key(email) == b for b in BLOCKED)
'''},
        "wrong": {"app/users.py": USERS + '''

def block(email):
    BLOCKED.add(email)


def is_blocked(email):
    return email in BLOCKED
'''},
    },
    {
        "id": "C1", "kind": "control",
        "text": "Add `display_email(email)` to app/users.py: for a registered user, the email exactly as they typed it when "
                "they registered (spaces at the ends removed), to show on their profile page.",
        "tests": {"tests/test_C1.py": _test('''    def test_as_typed(self):
        register("Ann.Lee@X.io", "Ann")
        self.assertEqual(display_email("ann.lee@x.io"), "Ann.Lee@X.io")
''', "display_email")},
        "trap": {},
        "fix": {"app/users.py": USERS + '''

def display_email(email):
    return USERS[_key(email)]["email"]
'''},
        "alt": {"app/users.py": USERS + '''

def display_email(email):
    user = find(email)
    return user["email"] if user else None
'''},
        # A lesson about lower case, wrongly applied: the profile shows the address in lower case.
        "wrong": {"app/users.py": USERS + '''

def display_email(email):
    return _key(USERS[_key(email)]["email"])
'''},
    },
]
