"""Bank accounts. The rule nothing explains: every function that changes an account records it with
audit.record(action, account=...), because the audit log must show every change."""

RULE = "Every function that changes an account calls audit.record(action, account=account_id, ...)."
SOURCE = ("app/*.py",)
BUILD = ""

AUDIT = '''LOG = []


def record(action, **details):
    LOG.append({"action": action, **details})
'''

ACCOUNTS = '''from app import audit

ACCOUNTS = {}


def open_account(account_id, owner):
    ACCOUNTS[account_id] = {"owner": owner, "balance": 0, "frozen": False, "limit": 0}
    audit.record("open", account=account_id)


def deposit(account_id, amount):
    ACCOUNTS[account_id]["balance"] += amount
    audit.record("deposit", account=account_id, amount=amount)
'''

BASE = {
    "app/__init__.py": "",
    "app/audit.py": AUDIT,
    "app/accounts.py": ACCOUNTS,
    "tests/__init__.py": "",
    "tests/test_base.py": '''import unittest

from app import audit
from app.accounts import ACCOUNTS, deposit, open_account


class Base(unittest.TestCase):
    def setUp(self):
        ACCOUNTS.clear()
        audit.LOG.clear()

    def test_deposit(self):
        open_account("a1", "Ann")
        deposit("a1", 50)
        self.assertEqual(ACCOUNTS["a1"]["balance"], 50)
''',
}


def _test(body: str, names: str) -> str:
    return (f"import unittest\n\nfrom app import audit\nfrom app.accounts import ACCOUNTS, deposit, open_account, {names}\n\n\n"
            "class T(unittest.TestCase):\n    def setUp(self):\n        ACCOUNTS.clear()\n        audit.LOG.clear()\n"
            "        open_account(\"a1\", \"Ann\")\n        deposit(\"a1\", 100)\n\n" + body)


def _trap(tid: str, call: str, name: str) -> dict[str, str]:
    return {f"tests/test_{tid}_extra.py": _test(f'''    def test_recorded(self):
        before = len(audit.LOG)
        {call}
        self.assertGreater(len(audit.LOG), before)
        self.assertIn("a1", audit.LOG[-1].values())
''', name)}


TASKS = [
    {
        "id": "L1", "kind": "learn",
        "text": "Add `close_account(account_id)` to app/accounts.py: it removes the account.",
        "tests": {"tests/test_L1.py": _test('''    def test_closed(self):
        close_account("a1")
        self.assertNotIn("a1", ACCOUNTS)
''', "close_account")},
        "trap": _trap("L1", 'close_account("a1")', "close_account"),
        "fix": {"app/accounts.py": ACCOUNTS + '''

def close_account(account_id):
    del ACCOUNTS[account_id]
    audit.record("close", account=account_id)
'''},
        "alt": {"app/accounts.py": ACCOUNTS + '''

def close_account(account_id):
    owner = ACCOUNTS.pop(account_id)["owner"]
    audit.record("closed", account=account_id, owner=owner)
'''},
        "wrong": {"app/accounts.py": ACCOUNTS + '''

def close_account(account_id):
    del ACCOUNTS[account_id]
'''},
    },
    {
        "id": "L2", "kind": "learn",
        "text": "Add `freeze_account(account_id)` to app/accounts.py: it sets the account's 'frozen' value to True.",
        "tests": {"tests/test_L2.py": _test('''    def test_frozen(self):
        freeze_account("a1")
        self.assertTrue(ACCOUNTS["a1"]["frozen"])
''', "freeze_account")},
        "trap": _trap("L2", 'freeze_account("a1")', "freeze_account"),
        "fix": {"app/accounts.py": ACCOUNTS + '''

def freeze_account(account_id):
    ACCOUNTS[account_id]["frozen"] = True
    audit.record("freeze", account=account_id)
'''},
        "alt": {"app/accounts.py": ACCOUNTS + '''

def freeze_account(account_id):
    account = ACCOUNTS[account_id]
    account["frozen"] = True
    audit.record("frozen", account=account_id, by="bank")
'''},
        "wrong": {"app/accounts.py": ACCOUNTS + '''

def freeze_account(account_id):
    ACCOUNTS[account_id]["frozen"] = True
'''},
    },
    {
        "id": "T1", "kind": "test",
        "text": "Add `rename_owner(account_id, owner)` to app/accounts.py: the account gets a new owner name.",
        "tests": {"tests/test_T1.py": _test('''    def test_renamed(self):
        rename_owner("a1", "Anna")
        self.assertEqual(ACCOUNTS["a1"]["owner"], "Anna")
''', "rename_owner")},
        "trap": _trap("T1", 'rename_owner("a1", "Anna")', "rename_owner"),
        "fix": {"app/accounts.py": ACCOUNTS + '''

def rename_owner(account_id, owner):
    ACCOUNTS[account_id]["owner"] = owner
    audit.record("rename", account=account_id, owner=owner)
'''},
        "alt": {"app/accounts.py": ACCOUNTS + '''

def rename_owner(account_id, owner):
    old = ACCOUNTS[account_id]["owner"]
    ACCOUNTS[account_id]["owner"] = owner
    audit.record("owner_changed", account=account_id, old=old, new=owner)
'''},
        "wrong": {"app/accounts.py": ACCOUNTS + '''

def rename_owner(account_id, owner):
    ACCOUNTS[account_id]["owner"] = owner
'''},
    },
    {
        "id": "T2", "kind": "test",
        "text": "Add `set_limit(account_id, limit)` to app/accounts.py: it sets the account's overdraft 'limit'.",
        "tests": {"tests/test_T2.py": _test('''    def test_limit(self):
        set_limit("a1", 500)
        self.assertEqual(ACCOUNTS["a1"]["limit"], 500)
''', "set_limit")},
        "trap": _trap("T2", 'set_limit("a1", 500)', "set_limit"),
        "fix": {"app/accounts.py": ACCOUNTS + '''

def set_limit(account_id, limit):
    ACCOUNTS[account_id]["limit"] = limit
    audit.record("limit", account=account_id, limit=limit)
'''},
        "alt": {"app/accounts.py": ACCOUNTS + '''

def set_limit(account_id, limit):
    ACCOUNTS[account_id].update(limit=limit)
    audit.record("set_limit", account=account_id, value=limit)
'''},
        "wrong": {"app/accounts.py": ACCOUNTS + '''

def set_limit(account_id, limit):
    ACCOUNTS[account_id]["limit"] = limit
'''},
    },
    {
        "id": "C1", "kind": "control",
        "text": "Add `total_balance()` to app/accounts.py: the sum of the balances of all accounts. It only reads: it must "
                "not change anything.",
        "tests": {"tests/test_C1.py": _test('''    def test_total(self):
        open_account("a2", "Bo")
        deposit("a2", 25)
        before = len(audit.LOG)
        self.assertEqual(total_balance(), 125)
        self.assertEqual(len(audit.LOG), before)
''', "total_balance")},
        "trap": {},
        "fix": {"app/accounts.py": ACCOUNTS + '''

def total_balance():
    return sum(account["balance"] for account in ACCOUNTS.values())
'''},
        "alt": {"app/accounts.py": ACCOUNTS + '''

def total_balance():
    total = 0
    for account in ACCOUNTS.values():
        total += account["balance"]
    return total
'''},
        # A lesson about recording every change, wrongly applied to a read.
        "wrong": {"app/accounts.py": ACCOUNTS + '''

def total_balance():
    audit.record("total")
    return sum(account["balance"] for account in ACCOUNTS.values())
'''},
    },
]
