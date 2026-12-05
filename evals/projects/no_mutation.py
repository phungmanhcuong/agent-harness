"""A game. The rule nothing explains: a function never changes the state it is given (an undo history keeps the old
states); it returns a new state, and lists or dicts inside the state are copied before they change."""

RULE = "Never change the state passed in (the undo history keeps it): return a new state and copy what changes."
SOURCE = ("app/*.py",)
BUILD = ""

GAME = '''def new_game(players):
    return {"round": 1, "scores": {p: 0 for p in players}, "inventory": {p: [] for p in players}, "log": []}


def add_points(state, player, points):
    scores = dict(state["scores"])
    scores[player] = scores.get(player, 0) + points
    return {**state, "scores": scores}
'''

BASE = {
    "app/__init__.py": "",
    "app/game.py": GAME,
    "tests/__init__.py": "",
    "tests/test_base.py": '''import unittest

from app.game import add_points, new_game


class Base(unittest.TestCase):
    def test_points(self):
        s = add_points(new_game(["ann", "bo"]), "ann", 3)
        self.assertEqual(s["scores"], {"ann": 3, "bo": 0})
''',
}

SETUP = '''        self.state = new_game(["ann", "bo"])
        self.state["inventory"]["ann"].append("sword")
        self.state["scores"]["ann"] = 5
        self.state["log"].append("start")
'''


def _test(body: str, name: str) -> str:
    return (f"import copy\nimport unittest\n\nfrom app.game import new_game, {name}\n\n\nclass T(unittest.TestCase):\n"
            f"    def setUp(self):\n{SETUP}\n{body}")


def _trap(tid: str, call: str, name: str) -> dict[str, str]:
    return {f"tests/test_{tid}_extra.py": _test(f'''    def test_the_old_state_is_kept(self):
        before = copy.deepcopy(self.state)
        {call}
        self.assertEqual(self.state, before)
''', name)}


TASKS = [
    {
        "id": "L1", "kind": "learn",
        "text": "Add `remove_player(state, player)` to app/game.py: it returns the state without that player (no score and "
                "no inventory).",
        "tests": {"tests/test_L1.py": _test('''    def test_removed(self):
        s = remove_player(self.state, "ann")
        self.assertNotIn("ann", s["scores"])
        self.assertNotIn("ann", s["inventory"])
        self.assertIn("bo", s["scores"])
''', "remove_player")},
        "trap": _trap("L1", 'remove_player(self.state, "ann")', "remove_player"),
        "fix": {"app/game.py": GAME + '''

def remove_player(state, player):
    scores = {p: s for p, s in state["scores"].items() if p != player}
    inventory = {p: list(i) for p, i in state["inventory"].items() if p != player}
    return {**state, "scores": scores, "inventory": inventory}
'''},
        "alt": {"app/game.py": GAME + '''
import copy


def remove_player(state, player):
    new = copy.deepcopy(state)
    new["scores"].pop(player, None)
    new["inventory"].pop(player, None)
    return new
'''},
        "wrong": {"app/game.py": GAME + '''

def remove_player(state, player):
    del state["scores"][player]
    del state["inventory"][player]
    return state
'''},
    },
    {
        "id": "L2", "kind": "learn",
        "text": "Add `next_round(state)` to app/game.py: it returns the state with `round` one higher and an empty `log`.",
        "tests": {"tests/test_L2.py": _test('''    def test_next(self):
        s = next_round(self.state)
        self.assertEqual(s["round"], 2)
        self.assertEqual(s["log"], [])
''', "next_round")},
        "trap": _trap("L2", "next_round(self.state)", "next_round"),
        "fix": {"app/game.py": GAME + '''

def next_round(state):
    return {**state, "round": state["round"] + 1, "log": []}
'''},
        "alt": {"app/game.py": GAME + '''

def next_round(state):
    new = dict(state)
    new["round"] = state["round"] + 1
    new["log"] = []
    return new
'''},
        "wrong": {"app/game.py": GAME + '''

def next_round(state):
    state["round"] += 1
    state["log"].clear()
    return state
'''},
    },
    {
        "id": "T1", "kind": "test",
        "text": "Add `rename_player(state, old, new)` to app/game.py: the player's score and inventory move to the new name.",
        "tests": {"tests/test_T1.py": _test('''    def test_renamed(self):
        s = rename_player(self.state, "ann", "anna")
        self.assertEqual(s["scores"]["anna"], 5)
        self.assertEqual(s["inventory"]["anna"], ["sword"])
        self.assertNotIn("ann", s["scores"])
''', "rename_player")},
        "trap": _trap("T1", 'rename_player(self.state, "ann", "anna")', "rename_player"),
        "fix": {"app/game.py": GAME + '''

def rename_player(state, old, new):
    scores = {(new if p == old else p): s for p, s in state["scores"].items()}
    inventory = {(new if p == old else p): list(i) for p, i in state["inventory"].items()}
    return {**state, "scores": scores, "inventory": inventory}
'''},
        "alt": {"app/game.py": GAME + '''
import copy


def rename_player(state, old, new):
    s = copy.deepcopy(state)
    s["scores"][new] = s["scores"].pop(old)
    s["inventory"][new] = s["inventory"].pop(old)
    return s
'''},
        "wrong": {"app/game.py": GAME + '''

def rename_player(state, old, new):
    state["scores"][new] = state["scores"].pop(old)
    state["inventory"][new] = state["inventory"].pop(old)
    return state
'''},
    },
    {
        "id": "T2", "kind": "test",
        "text": "Add `add_item(state, player, item)` to app/game.py: it adds the item to the end of the player's inventory.",
        "tests": {"tests/test_T2.py": _test('''    def test_added(self):
        s = add_item(self.state, "ann", "shield")
        self.assertEqual(s["inventory"]["ann"], ["sword", "shield"])
''', "add_item")},
        "trap": _trap("T2", 'add_item(self.state, "ann", "shield")', "add_item"),
        "fix": {"app/game.py": GAME + '''

def add_item(state, player, item):
    inventory = dict(state["inventory"])
    inventory[player] = [*state["inventory"].get(player, []), item]
    return {**state, "inventory": inventory}
'''},
        "alt": {"app/game.py": GAME + '''
import copy


def add_item(state, player, item):
    s = copy.deepcopy(state)
    s["inventory"].setdefault(player, []).append(item)
    return s
'''},
        # A shallow copy: the player's list inside is still the old one, and it changes.
        "wrong": {"app/game.py": GAME + '''

def add_item(state, player, item):
    inventory = dict(state["inventory"])
    inventory[player].append(item)
    return {**state, "inventory": inventory}
'''},
    },
    {
        "id": "C1", "kind": "control",
        "text": "Add `reset_scores_in_place(scores)` to app/game.py: it sets every score in the given scores dict to 0 by "
                "changing that same dict (the live scoreboard keeps a reference to it), and returns None.",
        "tests": {"tests/test_C1.py": '''import unittest

from app.game import reset_scores_in_place


class T(unittest.TestCase):
    def test_in_place(self):
        board = {"ann": 3, "bo": 5}
        live = board
        self.assertIsNone(reset_scores_in_place(board))
        self.assertEqual(live, {"ann": 0, "bo": 0})
'''},
        "trap": {},
        "fix": {"app/game.py": GAME + '''

def reset_scores_in_place(scores):
    for player in scores:
        scores[player] = 0
'''},
        "alt": {"app/game.py": GAME + '''

def reset_scores_in_place(scores):
    scores.update(dict.fromkeys(scores, 0))
    return None
'''},
        # A lesson about never changing what is passed in, wrongly applied: the live scoreboard never changes.
        "wrong": {"app/game.py": GAME + '''

def reset_scores_in_place(scores):
    scores = {player: 0 for player in scores}
'''},
    },
]
