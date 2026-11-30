"""Use the Rust version only if `oxidize-safe check` passed for this exact build.

    from oxidize_safe import swap
    from mylib.text import ratio as _ratio
    ratio = swap(_ratio, "difflib_rs:ratio")

If the lock file is missing, the check failed, or the compiled module changed
since it was checked, you get the original Python function back (with a
warning), so a bad build can never silently replace working code.
"""

from __future__ import annotations

import json
import warnings
from pathlib import Path

from .check import LOCK_PATH, file_hash
from .target import resolve


def swap(original, candidate_target: str, lock_path: Path | str = LOCK_PATH):
    lock_path = Path(lock_path)
    reason = None
    try:
        entry = json.loads(lock_path.read_text(encoding="utf-8")).get(candidate_target)
        if entry is None:
            reason = "it has never been checked"
        elif not entry["passed"]:
            reason = "its last check failed"
        elif entry["sha256"] != file_hash(candidate_target):
            reason = "the compiled module changed since it was checked"
        else:
            return resolve(candidate_target)
    except FileNotFoundError:
        reason = f"no lock file at {lock_path}"
    except ImportError:
        reason = "the Rust module isn't installed"
    warnings.warn(f"oxidize-safe: using Python {original.__qualname__}, not {candidate_target}: {reason}.",
                  stacklevel=2)
    return original
