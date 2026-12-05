import unittest

from shop.cart import count, total

ITEMS = [{"price": 10.0, "quantity": 2}, {"price": 5.5, "quantity": 1}]


class CartTest(unittest.TestCase):
    def test_total(self):
        self.assertEqual(total(ITEMS), 25.5)

    def test_discount_is_a_percentage(self):
        self.assertEqual(total(ITEMS, discount_percent=10), 22.95)

    def test_count(self):
        self.assertEqual(count(ITEMS), 3)


if __name__ == "__main__":
    unittest.main()
