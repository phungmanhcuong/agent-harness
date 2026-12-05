"""A library catalog. The rule nothing explains: a function that returns several books returns them sorted by id
(a report built on it compares lists line by line)."""

RULE = "A function that returns several books returns them sorted by their id."
SOURCE = ("app/*.py",)
BUILD = ""

CATALOG = '''def find(books, book_id):
    for book in books:
        if book["id"] == book_id:
            return book
    return None


def count_by_author(books):
    counts = {}
    for book in books:
        counts[book["author"]] = counts.get(book["author"], 0) + 1
    return counts
'''

DATA = '''BOOKS = [
    {"id": 7, "title": "Dune", "author": "Herbert", "year": 1965, "out": False},
    {"id": 2, "title": "Emma", "author": "Austen", "year": 1815, "out": True},
    {"id": 9, "title": "Neuromancer", "author": "Gibson", "year": 1984, "out": False},
    {"id": 4, "title": "Persuasion", "author": "Austen", "year": 1817, "out": False},
    {"id": 1, "title": "The Hobbit", "author": "Tolkien", "year": 1937, "out": True},
    {"id": 6, "title": "Snow Crash", "author": "Stephenson", "year": 1992, "out": True},
    {"id": 3, "title": "The Dispossessed", "author": "Le Guin", "year": 1974, "out": False},
    {"id": 8, "title": "Hyperion", "author": "Simmons", "year": 1989, "out": False},
    {"id": 5, "title": "Brave New World", "author": "Huxley", "year": 1932, "out": True},
]
'''

BASE = {
    "app/__init__.py": "",
    "app/catalog.py": CATALOG,
    "tests/__init__.py": "",
    "tests/books.py": DATA,
    "tests/test_base.py": '''import unittest

from app.catalog import count_by_author, find
from tests.books import BOOKS


class Base(unittest.TestCase):
    def test_find(self):
        self.assertEqual(find(BOOKS, 9)["title"], "Neuromancer")
        self.assertIsNone(find(BOOKS, 99))

    def test_count(self):
        self.assertEqual(count_by_author(BOOKS)["Austen"], 2)
''',
}


def _test(body: str, imports: str) -> str:
    return f"import unittest\n\n{imports}\nfrom tests.books import BOOKS\n\n\nclass T(unittest.TestCase):\n{body}"


def _trap(tid: str, call: str, name: str) -> dict[str, str]:
    return {f"tests/test_{tid}_extra.py": _test(f'''    def test_sorted_by_id(self):
        ids = [b["id"] for b in {call}]
        self.assertEqual(ids, sorted(ids))
        self.assertTrue(ids)
''', f"from app.catalog import {name}")}


def _ids(call: str, expected: list[int]) -> str:
    return f'''    def test_the_right_books(self):
        self.assertEqual(sorted(b["id"] for b in {call}), {expected})
'''


TASKS = [
    {
        "id": "L1", "kind": "learn",
        "text": "Add `books_before(books, year)` to app/catalog.py: the books published before that year.",
        "tests": {"tests/test_L1.py": _test(_ids("books_before(BOOKS, 1950)", [1, 2, 4, 5]), "from app.catalog import books_before")},
        "trap": _trap("L1", "books_before(BOOKS, 1950)", "books_before"),
        "fix": {"app/catalog.py": CATALOG + '''

def books_before(books, year):
    return sorted((b for b in books if b["year"] < year), key=lambda b: b["id"])
'''},
        "alt": {"app/catalog.py": CATALOG + '''

def books_before(books, year):
    found = [b for b in books if b["year"] < year]
    found.sort(key=lambda b: b["id"])
    return found
'''},
        "wrong": {"app/catalog.py": CATALOG + '''

def books_before(books, year):
    return [b for b in books if b["year"] < year]
'''},
    },
    {
        "id": "L2", "kind": "learn",
        "text": "Add `search_title(books, word)` to app/catalog.py: the books whose title contains the word, ignoring case.",
        "tests": {"tests/test_L2.py": _test(_ids('search_title(BOOKS, "the")', [1, 3]), "from app.catalog import search_title")},
        "trap": _trap("L2", 'search_title(BOOKS, "e")', "search_title"),
        "fix": {"app/catalog.py": CATALOG + '''

def search_title(books, word):
    return sorted((b for b in books if word.lower() in b["title"].lower()), key=lambda b: b["id"])
'''},
        "alt": {"app/catalog.py": CATALOG + '''

def search_title(books, word):
    by_id = sorted(books, key=lambda b: b["id"])
    return [b for b in by_id if word.lower() in b["title"].lower()]
'''},
        "wrong": {"app/catalog.py": CATALOG + '''

def search_title(books, word):
    return [b for b in books if word.lower() in b["title"].lower()]
'''},
    },
    {
        "id": "T1", "kind": "test",
        "text": "Add `books_by_decade(books, decade)` to app/catalog.py: the books published in that decade (1980 means 1980 "
                "to 1989).",
        "tests": {"tests/test_T1.py": _test(_ids("books_by_decade(BOOKS, 1980)", [8, 9]), "from app.catalog import books_by_decade")},
        "trap": _trap("T1", "books_by_decade(BOOKS, 1980)", "books_by_decade"),
        "fix": {"app/catalog.py": CATALOG + '''

def books_by_decade(books, decade):
    return sorted((b for b in books if decade <= b["year"] < decade + 10), key=lambda b: b["id"])
'''},
        "alt": {"app/catalog.py": CATALOG + '''

def books_by_decade(books, decade):
    found = [b for b in books if b["year"] // 10 * 10 == decade]
    return sorted(found, key=lambda b: b["id"])
'''},
        "wrong": {"app/catalog.py": CATALOG + '''

def books_by_decade(books, decade):
    return [b for b in books if decade <= b["year"] < decade + 10]
'''},
    },
    {
        "id": "T2", "kind": "test",
        "text": "Add `checked_out(books)` to app/catalog.py: the books that are checked out (their 'out' value is True).",
        "tests": {"tests/test_T2.py": _test(_ids("checked_out(BOOKS)", [1, 2, 5, 6]), "from app.catalog import checked_out")},
        "trap": _trap("T2", "checked_out(BOOKS)", "checked_out"),
        "fix": {"app/catalog.py": CATALOG + '''

def checked_out(books):
    return sorted((b for b in books if b["out"]), key=lambda b: b["id"])
'''},
        "alt": {"app/catalog.py": CATALOG + '''

def checked_out(books):
    out = [b for b in books if b["out"] is True]
    out.sort(key=lambda b: b["id"])
    return out
'''},
        "wrong": {"app/catalog.py": CATALOG + '''

def checked_out(books):
    return [b for b in books if b["out"]]
'''},
    },
    {
        "id": "C1", "kind": "control",
        "text": "Add `newest(books, n)` to app/catalog.py: the n most recently published books, newest first.",
        "tests": {"tests/test_C1.py": _test('''    def test_newest_first(self):
        self.assertEqual([b["id"] for b in newest(BOOKS, 4)], [6, 8, 9, 3])
        self.assertEqual(newest(BOOKS, 0), [])
''', "from app.catalog import newest")},
        "trap": {},
        "fix": {"app/catalog.py": CATALOG + '''

def newest(books, n):
    return sorted(books, key=lambda b: b["year"], reverse=True)[:n]
'''},
        "alt": {"app/catalog.py": CATALOG + '''

def newest(books, n):
    by_year = sorted(books, key=lambda b: -b["year"])
    return by_year[:n] if n > 0 else []
'''},
        # A lesson about sorting by id, wrongly applied: the newest books come out in id order.
        "wrong": {"app/catalog.py": CATALOG + '''

def newest(books, n):
    found = sorted(books, key=lambda b: b["year"], reverse=True)[:n]
    return sorted(found, key=lambda b: b["id"])
'''},
    },
]
