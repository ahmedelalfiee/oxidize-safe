"""Where Python and Rust disagree, and how to recognise an input that hits it.

Each pitfall is a tag plus a predicate over one argument value. When a case
mismatches, its tags tell you *why* it probably did. That is the difference
between "3 cases failed" and "your port breaks on non-ASCII text".
"""

from __future__ import annotations

import math
from typing import Any, Callable

I64_MIN, I64_MAX = -(2**63), 2**63 - 1

# tag -> (predicate, one-line explanation)
PITFALLS: dict[str, tuple[Callable[[Any], bool], str]] = {
    "non-ascii": (
        lambda v: isinstance(v, str) and not v.isascii(),
        "Python strings are code points; Rust &str is UTF-8 bytes. Indexing or "
        "len() on bytes gives different answers.",
    ),
    "astral-char": (
        lambda v: isinstance(v, str) and any(ord(c) > 0xFFFF for c in v),
        "Characters outside the BMP (emoji, rare CJK) are 4 UTF-8 bytes and 1 Python char.",
    ),
    "long-sequence": (
        lambda v: isinstance(v, (str, list, tuple, bytes)) and len(v) >= 200,
        "Library heuristics often switch on at a size threshold "
        "(difflib's autojunk starts at 200).",
    ),
    "empty": (
        lambda v: isinstance(v, (str, list, tuple, bytes, dict)) and len(v) == 0,
        "Empty inputs hit edge branches (division by zero, first/last element).",
    ),
    "int-beyond-i64": (
        lambda v: isinstance(v, int) and not isinstance(v, bool) and not (I64_MIN <= v <= I64_MAX),
        "Python ints never overflow; Rust i64/u64 wrap, panic or fail to convert.",
    ),
    "negative-int": (
        lambda v: isinstance(v, int) and not isinstance(v, bool) and v < 0,
        "Python // and % round toward negative infinity; Rust / and % truncate toward "
        "zero (-7 // 2 is -4 in Python, -7 / 2 is -3 in Rust). Negative indexes and "
        "slice bounds count from the end in Python (s[:-2]).",
    ),
    "zero": (
        lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and v == 0,
        "Zero as a divisor raises ZeroDivisionError in Python; in Rust integer division "
        "by zero panics.",
    ),
    "half-float": (
        lambda v: isinstance(v, float) and math.isfinite(v) and v != int(v) and (v * 2).is_integer(),
        "Python round() rounds halves to even (2.5 -> 2); Rust f64::round rounds them "
        "away from zero (2.5 -> 3).",
    ),
    "float-beyond-i64": (
        lambda v: isinstance(v, float) and math.isfinite(v) and abs(v) >= 2.0**63,
        "Casting a float this large to a Rust integer (`as i64`) silently saturates at "
        "i64::MAX; Python's int() and round() return the exact value.",
    ),
    "float-special": (
        lambda v: isinstance(v, float) and (math.isnan(v) or math.isinf(v) or (v == 0.0 and math.copysign(1, v) < 0)),
        "NaN, infinities and -0.0 compare and format differently than people expect.",
    ),
}


# Tags that come from Python's *result* rather than the inputs.
RESULT_PITFALLS = {
    "result-beyond-i64": (
        lambda v: isinstance(v, int) and not isinstance(v, bool) and not (-(2**63) <= v < 2**63),
        "Python's result is past i64 even though the inputs fit: a sum, product or shift "
        "overflowed in Rust. Accumulate in i128, or fall back to Python int arithmetic.",
    ),
}


def result_tags(result) -> set[str]:
    """Pitfall tags triggered by an ("ok", value) result."""
    kind, value = result
    if kind != "ok":
        return set()
    found = set()
    for v in _walk(value):
        for tag, (pred, _) in RESULT_PITFALLS.items():
            try:
                if pred(v):
                    found.add(tag)
            except Exception:
                pass
    return found


def _walk(value: Any):
    yield value
    if isinstance(value, (list, tuple, set, frozenset)):
        for item in value:
            yield from _walk(item)
    elif isinstance(value, dict):
        for k, item in value.items():
            yield from _walk(k)
            yield from _walk(item)


def tags_for(args: tuple, kwargs: dict | None = None) -> set[str]:
    """Every pitfall tag that any argument (or nested element) triggers."""
    found: set[str] = set()
    values = list(args) + list((kwargs or {}).values())
    for value in values:
        for v in _walk(value):
            for tag, (pred, _) in PITFALLS.items():
                try:
                    if pred(v):
                        found.add(tag)
                except Exception:
                    pass
    return found


def explain(tag: str) -> str:
    if tag == "untagged":
        return "No known pitfall in these inputs: the logic itself differs. Compare the code line by line."
    if tag in RESULT_PITFALLS:
        return RESULT_PITFALLS[tag][1]
    return PITFALLS[tag][1] if tag in PITFALLS else ""
