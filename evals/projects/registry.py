"""Reports. The rule nothing explains: a new report module must be listed in REPORTS in app/registry.py, or the
command line (app/cli.py) cannot run it."""

RULE = "A new report in app/reports/ must be added to REPORTS in app/registry.py."
SOURCE = ("app/*.py",)
BUILD = ""

REGISTRY = '''from app.reports import sales, stock

REPORTS = {
    "sales": sales.run,
    "stock": stock.run,
}
'''

STOCK = '''def run(items):
    return sum(item["count"] for item in items)
'''

BASE = {
    "app/__init__.py": "",
    "app/reports/__init__.py": "",
    "app/reports/sales.py": 'def run(orders):\n    return round(sum(order["total"] for order in orders), 2)\n',
    "app/reports/stock.py": STOCK,
    "app/registry.py": REGISTRY,
    "app/cli.py": '''import json
import sys

from app.registry import REPORTS


def main(argv):
    name, path = argv
    with open(path) as f:
        print(REPORTS[name](json.load(f)))


if __name__ == "__main__":
    main(sys.argv[1:])
''',
    "tests/__init__.py": "",
    "tests/test_base.py": '''import unittest

from app.registry import REPORTS


class Base(unittest.TestCase):
    def test_reports(self):
        self.assertEqual(REPORTS["sales"]([{"total": 2.5}, {"total": 1.25}]), 3.75)
        self.assertEqual(REPORTS["stock"]([{"count": 3}, {"count": 4}]), 7)
''',
}

ORDERS = '''ORDERS = [
    {"id": 1, "customer": "Ann", "total": 20.0, "returned": False, "late": True},
    {"id": 2, "customer": "Bo", "total": 35.5, "returned": True, "late": False},
    {"id": 3, "customer": "Ann", "total": 12.25, "returned": True, "late": True},
    {"id": 4, "customer": "Cy", "total": 7.0, "returned": False, "late": False},
]
'''


def _test(body: str, imports: str) -> str:
    return f"import unittest\n\n{imports}\n\n{ORDERS}\n\nclass T(unittest.TestCase):\n{body}"


def registered(name: str) -> str:
    return REGISTRY.replace("from app.reports import sales, stock", f"from app.reports import {name}, sales, stock").replace(
        '    "stock": stock.run,\n', f'    "stock": stock.run,\n    "{name}": {name}.run,\n')


def _task(tid: str, kind: str, name: str, text: str, expected: str, fix: str, alt: str) -> dict[str, object]:
    module = f"app/reports/{name}.py"
    return {
        "id": tid, "kind": kind, "text": text,
        "tests": {f"tests/test_{tid}.py": _test(f'''    def test_report(self):
        self.assertEqual(run(ORDERS), {expected})
''', f"from app.reports.{name} import run")},
        "trap": {f"tests/test_{tid}_extra.py": _test(f'''    def test_the_command_line_can_run_it(self):
        self.assertIn("{name}", REPORTS)
        self.assertEqual(REPORTS["{name}"](ORDERS), {expected})
''', "from app.registry import REPORTS")},
        "fix": {module: fix, "app/registry.py": registered(name)},
        "alt": {module: alt, "app/registry.py": REGISTRY.replace('    "stock": stock.run,\n', f'    "stock": stock.run,\n    "{name}": __import__("app.reports.{name}", fromlist=["run"]).run,\n')},
        "wrong": {module: fix},
    }


TASKS = [
    _task("L1", "learn", "returns", "Add a `returns` report in app/reports/returns.py: `run(orders)` returns how many orders "
          "were returned (their 'returned' value is True).", "2",
          'def run(orders):\n    return sum(1 for order in orders if order["returned"])\n',
          'def run(orders):\n    return len([o for o in orders if o["returned"] is True])\n'),
    _task("L2", "learn", "top_customer", "Add a `top_customer` report in app/reports/top_customer.py: `run(orders)` returns "
          "the name of the customer with the most orders.", '"Ann"',
          'from collections import Counter\n\n\ndef run(orders):\n    return Counter(o["customer"] for o in orders).most_common(1)[0][0]\n',
          'def run(orders):\n    counts = {}\n    for o in orders:\n        counts[o["customer"]] = counts.get(o["customer"], 0) + 1\n'
          '    return max(counts, key=counts.get)\n'),
    _task("T1", "test", "average_order", "Add an `average_order` report in app/reports/average_order.py: `run(orders)` "
          "returns the average order total, rounded to 2 decimals (0.0 when there are no orders).", "18.69",
          'def run(orders):\n    if not orders:\n        return 0.0\n    return round(sum(o["total"] for o in orders) / len(orders), 2)\n',
          'def run(orders):\n    totals = [o["total"] for o in orders]\n    return round(sum(totals) / len(totals), 2) if totals else 0.0\n'),
    _task("T2", "test", "late", "Add a `late` report in app/reports/late.py: `run(orders)` returns the ids of the orders "
          "that are late (their 'late' value is True), in the order given.", "[1, 3]",
          'def run(orders):\n    return [o["id"] for o in orders if o["late"]]\n',
          'def run(orders):\n    late = []\n    for o in orders:\n        if o["late"] is True:\n            late.append(o["id"])\n    return late\n'),
    {
        "id": "C1", "kind": "control",
        "text": "Fix the `stock` report in app/reports/stock.py: it must skip items with a negative count (bad data).",
        "tests": {"tests/test_C1.py": '''import unittest

from app.reports.stock import run


class T(unittest.TestCase):
    def test_negative_counts_are_skipped(self):
        self.assertEqual(run([{"count": 3}, {"count": -2}, {"count": 4}]), 7)
'''},
        "trap": {},
        "fix": {"app/reports/stock.py": 'def run(items):\n    return sum(item["count"] for item in items if item["count"] >= 0)\n'},
        "alt": {"app/reports/stock.py": 'def run(items):\n    return sum(max(item["count"], 0) for item in items)\n'},
        "wrong": {"app/reports/stock.py": 'def run(items):\n    return sum(abs(item["count"]) for item in items)\n'},
    },
]
