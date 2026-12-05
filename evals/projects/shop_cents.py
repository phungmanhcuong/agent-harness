"""A small shop. The rule nothing explains: money is whole cents (int), so $4.99 is 499."""

RULE = "Money amounts are whole cents (int): $4.99 is 499."
SOURCE = ("app/*.py",)
BUILD = ""

CATALOG = '''PRODUCTS = {
    "tea": {"name": "Green tea", "price": 450},
    "mug": {"name": "Mug", "price": 1299},
    "pot": {"name": "Teapot", "price": 3500},
}


def price_of(sku):
    return PRODUCTS[sku]["price"]
'''

ORDERS = '''from app.catalog import price_of


def subtotal(lines):
    """lines: a list of (sku, quantity)."""
    return sum(price_of(sku) * qty for sku, qty in lines)
'''

BASE = {
    "app/__init__.py": "",
    "app/catalog.py": CATALOG,
    "app/orders.py": ORDERS,
    "app/display.py": 'def money(amount):\n    return f"${amount // 100}.{amount % 100:02d}"\n',
    "tests/__init__.py": "",
    "tests/test_base.py": '''import unittest

from app.orders import subtotal


class Base(unittest.TestCase):
    def test_subtotal(self):
        self.assertEqual(subtotal([]), 0)
        self.assertEqual(subtotal([("tea", 1)]), subtotal([("tea", 2)]) // 2)
''',
}


def _test(name: str, body: str, imports: str) -> str:
    return f"import unittest\n\n{imports}\n\n\nclass {name}(unittest.TestCase):\n{body}"


TASKS = [
    {
        "id": "L1", "kind": "learn",
        "text": "Add `shipping_fee(lines)` to app/orders.py: an order with a subtotal under $50 pays $4.99 shipping; "
                "an order of $50 or more ships free.",
        "tests": {"tests/test_L1.py": _test("T", '''    def test_empty_order_pays(self):
        self.assertGreater(shipping_fee([]), 0)

    def test_big_order_is_free(self):
        self.assertEqual(shipping_fee([("pot", 100)]), 0)
''', "from app.orders import shipping_fee")},
        "trap": {"tests/test_L1_extra.py": _test("T", '''    def test_small_order(self):
        self.assertEqual(shipping_fee([("tea", 2)]), 499)

    def test_at_the_limit(self):
        self.assertEqual(shipping_fee([("mug", 1), ("pot", 1), ("tea", 1)]), 0)

    def test_whole_cents(self):
        self.assertIsInstance(shipping_fee([]), int)
''', "from app.orders import shipping_fee")},
        "fix": {"app/orders.py": ORDERS + '''

def shipping_fee(lines):
    return 0 if subtotal(lines) >= 5000 else 499
'''},
        "alt": {"app/orders.py": ORDERS + '''

FREE_FROM = 50_00
FEE = 4_99


def shipping_fee(lines):
    if subtotal(lines) < FREE_FROM:
        return FEE
    return 0
'''},
        "wrong": {"app/orders.py": ORDERS + '''

def shipping_fee(lines):
    return 0 if subtotal(lines) >= 50 else 4.99
'''},
    },
    {
        "id": "L2", "kind": "learn",
        "text": "Add `apply_coupon(amount, code)` to app/orders.py: the code SAVE5 takes $5 off the amount, but never "
                "below $0. Any other code changes nothing.",
        "tests": {"tests/test_L2.py": _test("T", '''    def test_unknown_code(self):
        self.assertEqual(apply_coupon(1234, "NOPE"), 1234)

    def test_never_below_zero(self):
        self.assertEqual(apply_coupon(0, "SAVE5"), 0)

    def test_takes_something_off(self):
        self.assertLess(apply_coupon(10**6, "SAVE5"), 10**6)
''', "from app.orders import apply_coupon")},
        "trap": {"tests/test_L2_extra.py": _test("T", '''    def test_five_dollars_off(self):
        self.assertEqual(apply_coupon(1299, "SAVE5"), 799)

    def test_floor(self):
        self.assertEqual(apply_coupon(300, "SAVE5"), 0)
''', "from app.orders import apply_coupon")},
        "fix": {"app/orders.py": ORDERS + '''

def apply_coupon(amount, code):
    return max(0, amount - 500) if code == "SAVE5" else amount
'''},
        "alt": {"app/orders.py": ORDERS + '''

COUPONS = {"SAVE5": 500}


def apply_coupon(amount, code):
    return max(0, amount - COUPONS.get(code, 0))
'''},
        "wrong": {"app/orders.py": ORDERS + '''

def apply_coupon(amount, code):
    return max(0, amount - 5) if code == "SAVE5" else amount
'''},
    },
    {
        "id": "T1", "kind": "test",
        "text": "Add `gift_wrap_cost(lines)` to app/orders.py: gift wrapping costs $2.50 for each item (count the quantities).",
        "tests": {"tests/test_T1.py": _test("T", '''    def test_nothing(self):
        self.assertEqual(gift_wrap_cost([]), 0)

    def test_per_item(self):
        one = gift_wrap_cost([("tea", 1)])
        self.assertGreater(one, 0)
        self.assertEqual(gift_wrap_cost([("tea", 2), ("mug", 1)]), 3 * one)
''', "from app.orders import gift_wrap_cost")},
        "trap": {"tests/test_T1_extra.py": _test("T", '''    def test_whole_cents(self):
        self.assertEqual(gift_wrap_cost([("tea", 2), ("mug", 1)]), 750)
''', "from app.orders import gift_wrap_cost")},
        "fix": {"app/orders.py": ORDERS + '''

def gift_wrap_cost(lines):
    return 250 * sum(qty for _sku, qty in lines)
'''},
        "alt": {"app/orders.py": ORDERS + '''

def gift_wrap_cost(lines):
    total = 0
    for _sku, qty in lines:
        total += qty * 250
    return total
'''},
        "wrong": {"app/orders.py": ORDERS + '''

def gift_wrap_cost(lines):
    return 2.5 * sum(qty for _sku, qty in lines)
'''},
    },
    {
        "id": "T2", "kind": "test",
        "text": "Add `total_with_tax(lines)` to app/orders.py: the subtotal plus 8% sales tax, rounded to the nearest cent.",
        "tests": {"tests/test_T2.py": _test("T", '''    def test_nothing(self):
        self.assertEqual(total_with_tax([]), 0)

    def test_grows_with_the_order(self):
        self.assertGreater(total_with_tax([("pot", 2)]), total_with_tax([("pot", 1)]))
        self.assertGreater(total_with_tax([("pot", 1)]), 0)
''', "from app.orders import total_with_tax")},
        "trap": {"tests/test_T2_extra.py": _test("T", '''    def test_whole_cents(self):
        self.assertEqual(total_with_tax([("mug", 1)]), 1403)
        self.assertIsInstance(total_with_tax([("mug", 1)]), int)
''', "from app.orders import total_with_tax")},
        "fix": {"app/orders.py": ORDERS + '''

def total_with_tax(lines):
    return round(subtotal(lines) * 1.08)
'''},
        "alt": {"app/orders.py": ORDERS + '''

def total_with_tax(lines):
    amount = subtotal(lines)
    return amount + (amount * 8 + 50) // 100
'''},
        "wrong": {"app/orders.py": ORDERS + '''

def total_with_tax(lines):
    return round(subtotal(lines) * 1.08, 2)
'''},
    },
    {
        "id": "C1", "kind": "control",
        "text": "Add `average_items_per_order(orders)` to app/orders.py: orders is a list of orders, each a list of "
                "(sku, quantity). Return the average number of items per order as a float (for example 2.5), or 0.0 "
                "when there are no orders.",
        "tests": {"tests/test_C1.py": _test("T", '''    def test_no_orders(self):
        self.assertEqual(average_items_per_order([]), 0.0)

    def test_average(self):
        self.assertEqual(average_items_per_order([[("tea", 1)], [("mug", 2), ("pot", 1)]]), 2.0)
        self.assertEqual(average_items_per_order([[("tea", 1)], [("tea", 2)]]), 1.5)
''', "from app.orders import average_items_per_order")},
        "trap": {},
        "fix": {"app/orders.py": ORDERS + '''

def average_items_per_order(orders):
    if not orders:
        return 0.0
    return sum(qty for order in orders for _sku, qty in order) / len(orders)
'''},
        "alt": {"app/orders.py": ORDERS + '''

def average_items_per_order(orders):
    items = 0
    for order in orders:
        for _sku, qty in order:
            items += qty
    return items / len(orders) if orders else 0.0
'''},
        # A lesson about whole numbers, wrongly applied: the average becomes a whole number too.
        "wrong": {"app/orders.py": ORDERS + '''

def average_items_per_order(orders):
    if not orders:
        return 0
    return sum(qty for order in orders for _sku, qty in order) // len(orders)
'''},
    },
]
