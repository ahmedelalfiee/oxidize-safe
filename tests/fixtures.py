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


def bucket(seconds: int, width: int) -> int:
    return seconds // width * width


def bucket_truncating(seconds: int, width: int) -> int:
    """Rust's `/` truncates toward zero."""
    if width == 0:
        raise ZeroDivisionError
    q = abs(seconds) // abs(width)
    q = q if (seconds < 0) == (width < 0) else -q
    return q * width


class PanicException(BaseException):
    """What a Rust panic looks like from Python (pyo3_runtime.PanicException)."""


def bucket_panics(seconds: int, width: int) -> int:
    if width == 0:
        raise PanicException("attempt to divide by zero")
    return seconds // width * width


def round_score(score: float) -> int:
    return round(score)


def round_half_away(score: float) -> int:
    """Rust's f64::round: halves away from zero."""
    import math
    if math.isnan(score) or math.isinf(score):
        return round(score)  # keep the error behaviour; isolate the halves bug
    return int(math.floor(abs(score) + 0.5)) * (1 if score >= 0 else -1)


def slug(title: str, max_len: int) -> str:
    import re
    return "-".join(re.findall(r"\w+", title.lower()))[:max_len]


def slug_no_underscore(title: str, max_len: int) -> str:
    """Treats only letters and digits as word characters; Python's \\w also has _."""
    import re
    return "-".join(re.findall(r"[^\W_]+", title.lower()))[:max_len]


def typed_pair(xs: list[str], k: int, f: float, flag: bool, b: bytes) -> tuple[int, str]:
    return len(xs), ""


def chunk_sums(values: list[int], size: int) -> list[int]:
    return [sum(values[i:i + size]) for i in range(0, len(values), size)]


def chunk_sums_i64(values: list[int], size: int) -> list[int]:
    """What a first Rust port does: i64 everywhere, OverflowError past it."""
    lim = 2**63
    if not -lim <= size < lim or any(not -lim <= v < lim for v in values):
        raise OverflowError
    out = chunk_sums(values, size)
    if any(not -lim <= s < lim for s in out):
        raise OverflowError
    return out


def initials(name: str, limit: int) -> str:
    return "".join(p[0].upper() for p in name.split()[:limit])


_RUST_UPPER = {"ƛ": "Ƛ", "ɤ": "Ɤ"}  # Unicode 16 mappings Rust has


def initials_rust_like(name: str, limit: int) -> str:
    """split_whitespace + to_uppercase: misses \\x1c-\\x1f, newer case tables."""
    import re
    parts = [p for p in re.split(r"[^\S\x1c-\x1f]+", name) if p]
    return "".join(_RUST_UPPER.get(p[0], p[0].upper()) for p in parts[:limit])
