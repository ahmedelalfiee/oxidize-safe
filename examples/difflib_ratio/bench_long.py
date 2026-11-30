"""Where the speed-up actually matters: comparing long texts.

Compares pairs of real paragraphs taken from Python's own standard-library
docstrings, at increasing sizes.
"""

import inspect
import os
import sys
import time

sys.path.insert(0, os.path.dirname(__file__))
import difflib  # noqa: E402
import json  # noqa: E402
import pathlib  # noqa: E402

import difflib_rs  # noqa: E402
import original  # noqa: E402

corpus = " ".join(inspect.getdoc(m) or "" for m in (difflib, json, pathlib, inspect, os))


def timed(func, a, b, repeat=3):
    best = float("inf")
    for _ in range(repeat):
        start = time.perf_counter()
        result = func(a, b)
        best = min(best, time.perf_counter() - start)
    return best, result


if __name__ == "__main__":
    print(f"{'chars':>6}  {'python':>10}  {'rust':>9}  {'speed-up':>8}  same result")
    for size in (500, 2000, 8000):
        a, b = corpus[:size], corpus[size // 3: size // 3 + size]
        tp, rp = timed(original.ratio, a, b)
        tr, rr = timed(difflib_rs.ratio, a, b)
        print(f"{size:>6}  {tp * 1000:>8.1f}ms  {tr * 1000:>7.2f}ms  {tp / tr:>7.0f}x  {rp == rr}")
