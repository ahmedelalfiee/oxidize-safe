"""Hypothesis strategies that aim at the pitfalls instead of hoping to hit them.

Plain random inputs rarely produce a 250-character string where one letter
appears 30 times, or an integer past 2**63. These strategies mix ordinary
values with deliberately awkward ones, so a few hundred examples cover the
places where ports go wrong.
"""

from __future__ import annotations

import inspect
import typing

from hypothesis import strategies as st

from .pitfalls import PY_ONLY_WHITESPACE, UNICODE_TABLE_DIFFS

# Punctuation that word-splitting and slugging code treats specially (Python's
# \w includes _, Rust's is_alphanumeric doesn't). Plain random ASCII rarely
# produces it, so it gets its own branch.
WORD_EDGES = "_-.'/ "
ASCII = st.text(
    alphabet=st.one_of(st.characters(min_codepoint=32, max_codepoint=126), st.sampled_from(WORD_EDGES)),
    max_size=40,
)
UNICODE = st.text(
    alphabet=st.one_of(
        st.sampled_from("éèüñçßøå"),  # accented Latin
        st.sampled_from("日本語中文한국어"),  # CJK
        st.sampled_from("😀🚀🦀👍🏽"),  # astral-plane emoji
        st.sampled_from("́‍"),  # combining accent, zero-width joiner
        st.sampled_from(PY_ONLY_WHITESPACE + " \t\n"),  # whitespace only Python splits on
        st.sampled_from(UNICODE_TABLE_DIFFS),  # where Rust's and Python's Unicode tables disagree
        st.characters(min_codepoint=32, max_codepoint=126),
        st.sampled_from(WORD_EDGES),
    ),
    max_size=40,
)
# Long strings over a small alphabet: repeated characters make "popular"
# elements, which is what size-triggered heuristics react to.
LONG = st.integers(min_value=200, max_value=600).flatmap(
    lambda n: st.text(alphabet=st.sampled_from("abcde é"), min_size=n, max_size=n)
)

TEXT = st.one_of(ASCII, UNICODE, LONG, st.just(""))
INTS = st.one_of(
    st.integers(min_value=-1000, max_value=1000),
    st.sampled_from([0, 1, -1, 2**63 - 1, -(2**63)]),
    st.integers(min_value=2**63 - 5, max_value=2**64 + 5),
    st.integers(max_value=-(2**63) + 5, min_value=-(2**64) - 5),
    st.integers(),
)
FLOATS = st.one_of(
    st.floats(allow_nan=False, allow_infinity=False, width=64),
    st.integers(min_value=-1000, max_value=1000).map(lambda n: n + 0.5),  # exact halves
    st.sampled_from([float("nan"), float("inf"), float("-inf"), -0.0, 0.0, 1e308, 5e-324]),
)


def for_annotation(ann) -> st.SearchStrategy:
    """A pitfall-biased strategy for one type annotation."""
    if ann is str:
        return TEXT
    if ann is bool:
        return st.booleans()
    if ann is int:
        return INTS
    if ann is float:
        return FLOATS
    if ann is bytes:
        return st.binary(max_size=300)
    origin, params = typing.get_origin(ann), typing.get_args(ann)
    if origin in (list, typing.List):
        inner = for_annotation(params[0]) if params else TEXT
        return st.lists(inner, max_size=20)
    if origin in (tuple, typing.Tuple) and params and params[-1] is not Ellipsis:
        return st.tuples(*[for_annotation(p) for p in params])
    if origin is typing.Union:
        return st.one_of(*[for_annotation(p) if p is not type(None) else st.none() for p in params])
    raise TypeError(
        f"oxidize-safe can't generate values for {ann!r} yet. "
        "Supported: str, int, float, bool, bytes, list[...], tuple[...], Optional[...]."
    )


def sample_inputs(func, n: int = 1000) -> list[tuple]:
    """n deterministic generated argument tuples for `func` (used by bench when
    there are no recorded calls). Inputs on which `func` raises are dropped."""
    from hypothesis import HealthCheck, given, settings

    out: list[tuple] = []

    @settings(max_examples=n, database=None, derandomize=True, deadline=None,
              suppress_health_check=list(HealthCheck))
    @given(for_function(func))
    def collect(args):
        try:
            func(*args)
        except Exception:
            return
        out.append(args)

    collect()
    return out


def for_function(func) -> st.SearchStrategy:
    """Strategy producing positional-argument tuples for `func`, from its type hints."""
    hints = typing.get_type_hints(func)
    params = [
        p for p in inspect.signature(func).parameters.values()
        if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)
    ]
    missing = [p.name for p in params if p.name not in hints]
    if missing:
        raise TypeError(
            f"{func.__qualname__} needs type hints on {', '.join(missing)} "
            "so oxidize-safe knows what to generate."
        )
    return st.tuples(*[for_annotation(hints[p.name]) for p in params])
