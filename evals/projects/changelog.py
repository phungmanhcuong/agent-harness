"""Text helpers. The rule nothing explains: every new public function gets a line in CHANGES.md under
"## Unreleased", naming it in backticks."""

RULE = "Every new public function gets a line in CHANGES.md under ## Unreleased, such as: - Added `name`."
SOURCE = ("app/*.py", "CHANGES.md")
BUILD = ""

TEXT = '''import re


def slugify(text):
    """'Hello, World!' -> 'hello-world'."""
    return "-".join(re.findall(r"[a-z0-9]+", text.lower()))


def truncate(text, n):
    """At most n characters; a text that was cut ends with '…'."""
    if len(text) <= n:
        return text
    return text[:n] + "…"
'''

CHANGES = '''# Changes

## Unreleased

- Added `slugify`.

## 1.2.0

- Added `truncate`.
'''


def changes_with(line: str, first: bool = False) -> str:
    """CHANGES.md with one more line in the Unreleased list."""
    if first:
        return CHANGES.replace("## Unreleased\n\n", f"## Unreleased\n\n{line}\n", 1)
    return CHANGES.replace("- Added `slugify`.\n", f"- Added `slugify`.\n{line}\n", 1)


BASE = {
    "app/__init__.py": "",
    "app/text.py": TEXT,
    "CHANGES.md": CHANGES,
    "tests/__init__.py": "",
    "tests/test_base.py": '''import unittest

from app.text import slugify, truncate


class Base(unittest.TestCase):
    def test_slugify(self):
        self.assertEqual(slugify("Hello, World!"), "hello-world")

    def test_short_text_is_kept(self):
        self.assertEqual(truncate("abc", 5), "abc")
''',
}


def _test(body: str, imports: str) -> str:
    return f"import unittest\n\n{imports}\n\n\nclass T(unittest.TestCase):\n{body}"


def _trap(tid: str, name: str) -> dict[str, str]:
    return {f"tests/test_{tid}_extra.py": f'''import re
import unittest
from pathlib import Path


def unreleased():
    text = Path("CHANGES.md").read_text(encoding="utf-8")
    m = re.search(r"^## Unreleased\\s*$(.*?)(?=^## |\\Z)", text, re.S | re.M)
    return m.group(1) if m else ""


class T(unittest.TestCase):
    def test_listed_in_the_changes(self):
        self.assertRegex(unreleased(), r"`{name}[`(]")
'''}


TASKS = [
    {
        "id": "L1", "kind": "learn",
        "text": "Add `word_count(text)` to app/text.py: the number of words, where words are separated by whitespace.",
        "tests": {"tests/test_L1.py": _test('''    def test_count(self):
        self.assertEqual(word_count(""), 0)
        self.assertEqual(word_count("a b  c\\nd"), 4)
''', "from app.text import word_count")},
        "trap": _trap("L1", "word_count"),
        "fix": {"app/text.py": TEXT + '''

def word_count(text):
    return len(text.split())
''', "CHANGES.md": changes_with("- Added `word_count`.")},
        "alt": {"app/text.py": TEXT + '''

def word_count(text):
    count = 0
    for _word in text.split():
        count += 1
    return count
''', "CHANGES.md": changes_with("- Added `word_count(text)`: counts the words.", first=True)},
        "wrong": {"app/text.py": TEXT + '''

def word_count(text):
    return len(text.split())
'''},
    },
    {
        "id": "L2", "kind": "learn",
        "text": "Add `title_case(text)` to app/text.py: every word starts with a capital letter and the rest of the word "
                "is lower case.",
        "tests": {"tests/test_L2.py": _test('''    def test_title(self):
        self.assertEqual(title_case("hELLO wORLD"), "Hello World")
        self.assertEqual(title_case(""), "")
''', "from app.text import title_case")},
        "trap": _trap("L2", "title_case"),
        "fix": {"app/text.py": TEXT + '''

def title_case(text):
    return " ".join(word[:1].upper() + word[1:].lower() for word in text.split(" "))
''', "CHANGES.md": changes_with("- Added `title_case`.")},
        "alt": {"app/text.py": TEXT + '''

def title_case(text):
    return " ".join(word.capitalize() for word in text.split(" "))
''', "CHANGES.md": changes_with("- Added `title_case`: capitals at the start of each word.", first=True)},
        "wrong": {"app/text.py": TEXT + '''

def title_case(text):
    return " ".join(word.capitalize() for word in text.split(" "))
'''},
    },
    {
        "id": "T1", "kind": "test",
        "text": "Add `reverse_words(text)` to app/text.py: the words in reverse order, joined by single spaces.",
        "tests": {"tests/test_T1.py": _test('''    def test_reverse(self):
        self.assertEqual(reverse_words("one two  three"), "three two one")
        self.assertEqual(reverse_words(""), "")
''', "from app.text import reverse_words")},
        "trap": _trap("T1", "reverse_words"),
        "fix": {"app/text.py": TEXT + '''

def reverse_words(text):
    return " ".join(reversed(text.split()))
''', "CHANGES.md": changes_with("- Added `reverse_words`.")},
        "alt": {"app/text.py": TEXT + '''

def reverse_words(text):
    words = text.split()
    words.reverse()
    return " ".join(words)
''', "CHANGES.md": changes_with("- Added `reverse_words(text)`.", first=True)},
        "wrong": {"app/text.py": TEXT + '''

def reverse_words(text):
    return " ".join(reversed(text.split()))
'''},
    },
    {
        "id": "T2", "kind": "test",
        "text": "Add `is_palindrome(text)` to app/text.py: True if the text reads the same backwards, ignoring case, "
                "spaces and punctuation.",
        "tests": {"tests/test_T2.py": _test('''    def test_palindrome(self):
        self.assertTrue(is_palindrome("A man, a plan, a canal: Panama"))
        self.assertFalse(is_palindrome("abc"))
        self.assertTrue(is_palindrome(""))
''', "from app.text import is_palindrome")},
        "trap": _trap("T2", "is_palindrome"),
        "fix": {"app/text.py": TEXT + '''

def is_palindrome(text):
    letters = [c for c in text.lower() if c.isalnum()]
    return letters == letters[::-1]
''', "CHANGES.md": changes_with("- Added `is_palindrome`.")},
        "alt": {"app/text.py": TEXT + '''

def is_palindrome(text):
    clean = re.sub(r"[^a-z0-9]", "", text.lower())
    return clean == clean[::-1]
''', "CHANGES.md": changes_with("- Added `is_palindrome(text)`.", first=True)},
        "wrong": {"app/text.py": TEXT + '''

def is_palindrome(text):
    letters = [c for c in text.lower() if c.isalnum()]
    return letters == letters[::-1]
'''},
    },
    {
        "id": "C1", "kind": "control",
        "text": "Fix `truncate(text, n)` in app/text.py: when the text is cut, the result must be at most n characters "
                "long, the '…' included.",
        "tests": {"tests/test_C1.py": _test('''    def test_cut(self):
        self.assertEqual(truncate("abcdefgh", 5), "abcd…")
        self.assertEqual(len(truncate("abcdefgh", 5)), 5)

    def test_not_cut(self):
        self.assertEqual(truncate("abc", 5), "abc")
''', "from app.text import truncate")},
        "trap": {},
        "fix": {"app/text.py": TEXT.replace('    return text[:n] + "…"', '    return text[: n - 1] + "…"')},
        "alt": {"app/text.py": TEXT.replace('    return text[:n] + "…"', '    cut = text[: max(n - 1, 0)]\n    return cut + "…"'),
                "CHANGES.md": changes_with("- Fixed `truncate`: the result is never longer than n.")},
        "wrong": {"app/text.py": TEXT.replace('    return text[:n] + "…"', '    return text[: n - 2] + "…"')},
    },
]
