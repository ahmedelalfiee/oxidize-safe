"""oxidize-safe command line.

  oxidize-safe init   ORIGINAL [--out DIR]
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
from .check import _show, render, run_check, write_lock
from .pitfalls import explain
from .record import load_cases, record_run
from .target import add_paths, resolve


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="oxidize-safe", description="Prove a Rust port behaves like the Python it replaces.")
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("--path", action="append", help="extra import path (repeatable)")
    sub = p.add_subparsers(dest="cmd", required=True)

    i = sub.add_parser("init", help="scaffold a PyO3 crate with a stub for the function")
    i.add_argument("original", help="module:function")
    i.add_argument("--out", type=Path, help="crate directory (default: ./<function>-rs)")
    i.add_argument("--crate", help="Rust crate / Python module name (default: <function>_rs)")

    r = sub.add_parser("record", help="record real calls to the original function")
    r.add_argument("original", help="module:function")
    r.add_argument("--run", required=True, help="script to run with the function wrapped")
    r.add_argument("--out", required=True, type=Path)
    r.add_argument("script_args", nargs="*")

    c = sub.add_parser("check", help="compare the port on recorded and generated cases")
    c.add_argument("original")
    c.add_argument("candidate")
    c.add_argument("--cases", type=Path, help="recorded calls from `record` (JSONL); replayed before generating")
    c.add_argument("--examples", type=int, default=500, help="generated cases to try (default 500)")
    c.add_argument("--seed", type=int, default=0,
                   help="0 (default) gives the same cases every run; any other value explores different ones")
    c.add_argument("--json", type=Path, help="also write the report as JSON (counts, and per pitfall the simplest failing input)")
    c.add_argument("--no-lock", action="store_true",
                   help="don't record the verdict in .oxidize-safe/lock.json (swap() only uses a build whose hash passed there)")
    c.add_argument("--no-shrink", action="store_true", help="skip shrinking failures to the simplest input")

    b = sub.add_parser("bench", help="time both versions on recorded inputs")
    b.add_argument("original")
    b.add_argument("candidate")
    b.add_argument("--cases", type=Path,
                   help="recorded calls to time (JSONL from `record`). Without it, 1000 generated inputs are "
                        "timed; they over-represent awkward cases, so prefer a real workload")
    b.add_argument("--repeat", type=int, default=3, help="runs per side; the best is reported (default 3)")

    args = p.parse_args(argv)
    # Reports contain non-ASCII inputs ('ß', emoji). On Windows a redirected
    # stdout uses the legacy code page and would crash printing them.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(errors="backslashreplace")
            except (ValueError, OSError):
                pass
    add_paths(args.path)

    if args.cmd == "init":
        from .init import scaffold
        from .target import split_target
        name = split_target(args.original)[1]
        out, candidate = scaffold(args.original, args.out or Path((args.crate or name + '_rs').replace('_', '-')), args.crate)
        print(f"created {out}/ with a stub for {args.original}\n")
        print("next:")
        print(f"  1. write the port in {out}/src/lib.rs (the Python source and pitfalls are at the top)")
        path = "".join(f" --path {p}" for p in (args.path or []))
        print(f"  2. (cd {out} && maturin develop --release)")
        print(f"  3. oxidize-safe{path} check {args.original} {candidate} --cases cases.jsonl")
        print("     (drop --cases if you didn't record any; module name: " + candidate.split(":")[0] + ")")
        return 0

    if args.cmd == "record":
        n = record_run(args.original, args.run, args.out, args.script_args)
        print(f"recorded {n} distinct calls to {args.original} -> {args.out}")
        return 0

    if args.cmd == "check":
        if args.cases is not None and not args.cases.exists():
            p.error(f"--cases {args.cases}: file not found (run `record` first, or drop --cases)")
        report = run_check(args.original, args.candidate, args.cases, args.examples,
                           seed=args.seed, shrink=not args.no_shrink)
        print(render(report))
        if args.json:
            args.json.write_text(json.dumps({
                "passed": report.passed,
                "recorded": {"total": report.recorded_total, "failed": report.recorded_failed},
                "generated": {"total": report.generated_total, "failed": report.generated_failed},
                "coverage": dict(report.tag_coverage),
                "mismatches_by_tag": {t: len(ms) for t, ms in report.by_tag().items()},
                "examples": {
                    tag: {"args": repr(m.args), "python": _show(m.expected), "candidate": _show(m.got),
                          "fails_alone": tag in report.alone or not report.minimal,
                          "is_cause": tag not in report.not_cause,
                          "tags": m.tags, "why": explain(tag)}
                    for tag, m in _examples(report).items()
                },
            }, indent=2), encoding="utf-8")
        if not args.no_lock:
            write_lock(report)
        return 0 if report.passed else 1

    if args.cmd == "bench":
        if args.cases is not None:
            if not args.cases.exists():
                p.error(f"--cases {args.cases}: file not found")
            inputs = [tuple(c["args"]) for c in load_cases(args.cases)]
            source = "recorded"
        else:
            from .strategies import sample_inputs
            inputs = sample_inputs(resolve(args.original))
            source = "generated"
        t = bench(resolve(args.original), resolve(args.candidate), inputs, args.repeat)
        print(f"{t.calls} {source} calls   python {t.python_s * 1000:.1f} ms   rust {t.rust_s * 1000:.1f} ms   "
              f"speed-up {t.speedup:.1f}x")
        if source == "generated":
            print("note: generated inputs are deliberately awkward; time a real workload before deciding")
        return 0
    return 2


def _examples(report):
    from .check import smallest_examples
    out = {t: ms[0] for t, ms in smallest_examples(report).items()}
    out.update(report.minimal)
    return out


if __name__ == "__main__":
    sys.exit(main())
