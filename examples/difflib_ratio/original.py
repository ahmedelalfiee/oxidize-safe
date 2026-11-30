"""The Python function we want to speed up.

`difflib.SequenceMatcher(...).ratio()` is pure Python and shows up in a lot of
fuzzy-matching code (dedup, "did you mean", diff tools). It is a good target:
slow on long strings, and full of behaviour that is easy to get subtly wrong.
"""

import difflib


def ratio(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, a, b).ratio()
