"""oxidize-safe command line.

  oxidize-safe record ORIGINAL --run script.py --out cases.jsonl
  oxidize-safe check  ORIGINAL CANDIDATE [--cases cases.jsonl] [--examples 500]
  oxidize-safe bench  ORIGINAL CANDIDATE --cases cases.jsonl
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .bench import bench
from .check import render, run_check, write_lock
from .record import load_cases, record_run
from .target import add_paths, resolve


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="oxidize-safe", description="Prove a Rust port behaves like the Python it replaces.")
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("--path", action="append", help="extra import path (repeatable)")
    sub = p.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("record", help="record real calls to the original function")
    r.add_argument("original", help="module:function")
    r.add_argument("--run", required=True, help="script to run with the function wrapped")
    r.add_argument("--out", required=True, type=Path)
    r.add_argument("script_args", nargs="*")

    c = sub.add_parser("check", help="compare the port on recorded and generated cases")
    c.add_argument("original")
    c.add_argument("candidate")
    c.add_argument("--cases", type=Path)
    c.add_argument("--examples", type=int, default=500)
    c.add_argument("--json", type=Path, help="also write the full report as JSON")
    c.add_argument("--no-lock", action="store_true", help="don't update .oxidize-safe/lock.json")
    c.add_argument("--no-shrink", action="store_true", help="skip shrinking failures to the simplest input")

    b = sub.add_parser("bench", help="time both versions on recorded inputs")
    b.add_argument("original")
    b.add_argument("candidate")
    b.add_argument("--cases", type=Path, required=True)
    b.add_argument("--repeat", type=int, default=3)

    args = p.parse_args(argv)
    add_paths(args.path)

    if args.cmd == "record":
        n = record_run(args.original, args.run, args.out, args.script_args)
        print(f"recorded {n} distinct calls to {args.original} -> {args.out}")
        return 0

    if args.cmd == "check":
        report = run_check(args.original, args.candidate, args.cases, args.examples, shrink=not args.no_shrink)
        print(render(report))
        if args.json:
            args.json.write_text(json.dumps({
                "passed": report.passed,
                "recorded": [report.recorded_total, report.recorded_failed],
                "generated": [report.generated_total, report.generated_failed],
                "coverage": dict(report.tag_coverage),
                "mismatches_by_tag": {t: len(ms) for t, ms in report.by_tag().items()},
            }, indent=2))
        if not args.no_lock:
            write_lock(report)
        return 0 if report.passed else 1

    if args.cmd == "bench":
        inputs = [tuple(c["args"]) for c in load_cases(args.cases)]
        t = bench(resolve(args.original), resolve(args.candidate), inputs, args.repeat)
        print(f"{t.calls} calls   python {t.python_s * 1000:.1f} ms   rust {t.rust_s * 1000:.1f} ms   "
              f"speed-up {t.speedup:.1f}x")
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
