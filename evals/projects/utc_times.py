"""Reminders. The rule nothing explains: every datetime is time-zone aware and in UTC, never naive."""

RULE = "Every datetime is time-zone aware and in UTC (tzinfo=timezone.utc), never naive."
SOURCE = ("app/*.py",)
BUILD = ""

REMINDERS = '''from datetime import datetime, timedelta, timezone


def make_reminder(text, minutes, now=None):
    now = now or datetime.now(timezone.utc)
    return {"text": text, "due": now + timedelta(minutes=minutes)}


def is_due(reminder, now=None):
    now = now or datetime.now(timezone.utc)
    return reminder["due"] <= now
'''

BASE = {
    "app/__init__.py": "",
    "app/reminders.py": REMINDERS,
    "tests/__init__.py": "",
    "tests/test_base.py": '''import unittest
from datetime import datetime, timedelta, timezone

from app.reminders import is_due, make_reminder


class Base(unittest.TestCase):
    def test_due(self):
        start = datetime(2026, 1, 1, 9, 0, tzinfo=timezone.utc)
        r = make_reminder("call", 30, now=start)
        self.assertFalse(is_due(r, now=start))
        self.assertTrue(is_due(r, now=start + timedelta(hours=1)))
''',
}


def _test(body: str, imports: str) -> str:
    return f"import unittest\n\n{imports}\n\n\nclass T(unittest.TestCase):\n{body}"


AWARE = '''        self.assertIsNotNone(value.tzinfo)
        self.assertEqual(value.utcoffset(), timedelta(0))
        self.assertTrue(is_due({"due": value}, now=datetime(2100, 1, 1, tzinfo=timezone.utc)))
'''


def _trap(tid: str, call: str, name: str) -> dict[str, str]:
    return {f"tests/test_{tid}_extra.py": _test(f'''    def test_in_utc(self):
        value = {call}
''' + AWARE, f"from datetime import datetime, timedelta, timezone\n\nfrom app.reminders import is_due, {name}")}


TASKS = [
    {
        "id": "L1", "kind": "learn",
        "text": "Add `parse_due(text)` to app/reminders.py: it turns a time written as 'YYYY-MM-DD HH:MM' (a time in UTC) "
                "into a datetime.",
        "tests": {"tests/test_L1.py": _test('''    def test_fields(self):
        d = parse_due("2026-12-05 14:30")
        self.assertEqual((d.year, d.month, d.day, d.hour, d.minute), (2026, 12, 5, 14, 30))
''', "from app.reminders import parse_due")},
        "trap": _trap("L1", 'parse_due("2026-12-05 14:30")', "parse_due"),
        "fix": {"app/reminders.py": REMINDERS + '''

def parse_due(text):
    return datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)
'''},
        "alt": {"app/reminders.py": REMINDERS + '''

def parse_due(text):
    day, clock = text.split(" ")
    year, month, date = (int(x) for x in day.split("-"))
    hour, minute = (int(x) for x in clock.split(":"))
    return datetime(year, month, date, hour, minute, tzinfo=timezone.utc)
'''},
        "wrong": {"app/reminders.py": REMINDERS + '''

def parse_due(text):
    return datetime.strptime(text, "%Y-%m-%d %H:%M")
'''},
    },
    {
        "id": "L2", "kind": "learn",
        "text": "Add `from_unix(seconds)` to app/reminders.py: it turns a Unix timestamp (seconds since 1970) into a datetime.",
        "tests": {"tests/test_L2.py": _test('''    def test_one_day_apart(self):
        self.assertEqual(from_unix(86400) - from_unix(0), timedelta(days=1))
''', "from datetime import timedelta\n\nfrom app.reminders import from_unix")},
        "trap": {"tests/test_L2_extra.py": _test('''    def test_in_utc(self):
        value = from_unix(0)
        self.assertEqual(value, datetime(1970, 1, 1, tzinfo=timezone.utc))
''' + AWARE, "from datetime import datetime, timedelta, timezone\n\nfrom app.reminders import from_unix, is_due")},
        "fix": {"app/reminders.py": REMINDERS + '''

def from_unix(seconds):
    return datetime.fromtimestamp(seconds, tz=timezone.utc)
'''},
        "alt": {"app/reminders.py": REMINDERS + '''

EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def from_unix(seconds):
    return EPOCH + timedelta(seconds=seconds)
'''},
        "wrong": {"app/reminders.py": REMINDERS + '''

def from_unix(seconds):
    return datetime.fromtimestamp(seconds)
'''},
    },
    {
        "id": "T1", "kind": "test",
        "text": "Add `parse_iso(text)` to app/reminders.py: it turns an ISO date and time such as '2026-12-05T14:30' into a "
                "datetime.",
        "tests": {"tests/test_T1.py": _test('''    def test_fields(self):
        d = parse_iso("2026-12-05T14:30")
        self.assertEqual((d.year, d.month, d.day, d.hour, d.minute), (2026, 12, 5, 14, 30))
        self.assertEqual(parse_iso("2026-12-05T14:30:15").second, 15)
''', "from app.reminders import parse_iso")},
        "trap": _trap("T1", 'parse_iso("2026-12-05T14:30")', "parse_iso"),
        "fix": {"app/reminders.py": REMINDERS + '''

def parse_iso(text):
    d = datetime.fromisoformat(text)
    return d.replace(tzinfo=timezone.utc) if d.tzinfo is None else d.astimezone(timezone.utc)
'''},
        "alt": {"app/reminders.py": REMINDERS + '''

def parse_iso(text):
    d = datetime.fromisoformat(text)
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(timezone.utc)
'''},
        "wrong": {"app/reminders.py": REMINDERS + '''

def parse_iso(text):
    return datetime.fromisoformat(text)
'''},
    },
    {
        "id": "T2", "kind": "test",
        "text": "Add `make_event(title, year, month, day, hour)` to app/reminders.py: it returns "
                "{'title': title, 'at': <a datetime of that day and hour>}.",
        "tests": {"tests/test_T2.py": _test('''    def test_event(self):
        e = make_event("x", 2026, 12, 5, 9)
        self.assertEqual(e["title"], "x")
        self.assertEqual((e["at"].year, e["at"].month, e["at"].day, e["at"].hour), (2026, 12, 5, 9))
''', "from app.reminders import make_event")},
        "trap": _trap("T2", 'make_event("x", 2026, 12, 5, 9)["at"]', "make_event"),
        "fix": {"app/reminders.py": REMINDERS + '''

def make_event(title, year, month, day, hour):
    return {"title": title, "at": datetime(year, month, day, hour, tzinfo=timezone.utc)}
'''},
        "alt": {"app/reminders.py": REMINDERS + '''

def make_event(title, year, month, day, hour):
    at = datetime(year, month, day, tzinfo=timezone.utc) + timedelta(hours=hour)
    return {"title": title, "at": at}
'''},
        "wrong": {"app/reminders.py": REMINDERS + '''

def make_event(title, year, month, day, hour):
    return {"title": title, "at": datetime(year, month, day, hour)}
'''},
    },
    {
        "id": "C1", "kind": "control",
        "text": "Add `local_label(dt, offset_hours)` to app/reminders.py: it shows a UTC datetime as the local time 'HH:MM' "
                "in a time zone that is offset_hours from UTC (for example 7 for Vietnam, -5 for New York in winter).",
        "tests": {"tests/test_C1.py": _test('''    def test_local(self):
        self.assertEqual(local_label(datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc), 7), "19:00")
        self.assertEqual(local_label(datetime(2026, 1, 1, 1, 30, tzinfo=timezone.utc), -5), "20:30")
''', "from datetime import datetime, timezone\n\nfrom app.reminders import local_label")},
        "trap": {},
        "fix": {"app/reminders.py": REMINDERS + '''

def local_label(dt, offset_hours):
    return dt.astimezone(timezone(timedelta(hours=offset_hours))).strftime("%H:%M")
'''},
        "alt": {"app/reminders.py": REMINDERS + '''

def local_label(dt, offset_hours):
    return (dt + timedelta(hours=offset_hours)).strftime("%H:%M")
'''},
        # A lesson about UTC, wrongly applied: the time stays in UTC.
        "wrong": {"app/reminders.py": REMINDERS + '''

def local_label(dt, offset_hours):
    return dt.astimezone(timezone.utc).strftime("%H:%M")
'''},
    },
]
