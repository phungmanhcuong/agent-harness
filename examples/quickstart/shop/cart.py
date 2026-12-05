"""A tiny shopping cart."""


def total(items, discount_percent=0):
    """Sum of price * quantity, minus a percentage discount, rounded to 2 places."""
    amount = sum(i["price"] * i["quantity"] for i in items)
    return round(amount - discount_percent, 2)


def count(items):
    return sum(i["quantity"] for i in items)
