"""Time the original and the port on the same inputs."""

from __future__ import annotations

import time
from dataclasses import dataclass


@dataclass
class Timing:
    python_s: float
    rust_s: float
    calls: int

    @property
    def speedup(self) -> float:
        return self.python_s / self.rust_s if self.rust_s else float("inf")


def _time(func, inputs, repeat):
    best = float("inf")
    for _ in range(repeat):
        start = time.perf_counter()
        for args in inputs:
            func(*args)
        best = min(best, time.perf_counter() - start)
    return best


def bench(original, candidate, inputs: list[tuple], repeat: int = 3) -> Timing:
    """Best-of-`repeat` wall time for running every input once through each function."""
    return Timing(_time(original, inputs, repeat), _time(candidate, inputs, repeat), len(inputs))
