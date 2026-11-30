"""Pure-Python stand-ins for Rust ports, so the test suite runs without a compiler.

Each "port" reproduces a real class of porting bug.
"""

import difflib


def ratio(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, a, b).ratio()


def ratio_correct(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, a, b).ratio()


def ratio_bytes(a: str, b: str) -> float:
    """Works on UTF-8 bytes, like a naive `&str` port."""
    sm = difflib.SequenceMatcher(None, a.encode(), b.encode(), autojunk=True)
    return sm.ratio()


def ratio_no_autojunk(a: str, b: str) -> float:
    """Forgets difflib's autojunk heuristic, which only bites at 200+ chars."""
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()


def add(a: int, b: int) -> int:
    return a + b


def add_i64(a: int, b: int) -> int:
    """Wraps like Rust's i64 `wrapping_add`."""
    s = (a + b) & 0xFFFFFFFFFFFFFFFF
    return s - (1 << 64) if s >= 1 << 63 else s


def untyped(a, b):
    return a
