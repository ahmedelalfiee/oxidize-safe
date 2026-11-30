"""Record what the original function actually sees in a real run.

Recorded cases are the baseline: if the port can't reproduce real traffic,
nothing else matters. They are also what most porting tools stop at, which is
why `check` adds generated cases on top.
"""

from __future__ import annotations

import functools
import json
import runpy
import sys
from pathlib import Path

from .target import load, split_target


def _jsonable(value):
    json.dumps(value)  # raises TypeError for values we can't store faithfully
    return value


def record_run(target: str, script: str, out: Path, script_args: list[str] | None = None, limit: int = 5000) -> int:
    """Run `script` with `target` wrapped; save each call's args and result as JSONL.

    Returns the number of cases written. Identical calls are stored once.
    """
    module_name, attr = split_target(target)
    module = load(module_name)
    original = getattr(module, attr)
    seen: set[str] = set()
    out.parent.mkdir(parents=True, exist_ok=True)
    fh = out.open("w", encoding="utf-8")

    @functools.wraps(original)
    def wrapper(*args, **kwargs):
        result = original(*args, **kwargs)
        if len(seen) < limit and not kwargs:
            try:
                line = json.dumps({"args": [_jsonable(a) for a in args], "result": _jsonable(result)},
                                  ensure_ascii=False, sort_keys=True)
            except TypeError:
                return result
            if line not in seen:
                seen.add(line)
                fh.write(line + "\n")
        return result

    setattr(module, attr, wrapper)
    old_argv = sys.argv
    sys.argv = [script, *(script_args or [])]
    try:
        runpy.run_path(script, run_name="__main__")
    finally:
        sys.argv = old_argv
        setattr(module, attr, original)
        fh.close()
    return len(seen)


def load_cases(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]
