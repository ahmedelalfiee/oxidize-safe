"""Compare a Rust port against the original Python function.

Two passes:
1. Recorded cases: what the function saw in a real run.
2. Generated cases: Hypothesis inputs aimed at known Python/Rust pitfalls.

A port passes only if both agree on every case. Mismatches are grouped by
pitfall tag, so the report says *why* the port is wrong, not just that it is.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import math
import os
import sys
import tempfile
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from hypothesis import HealthCheck, given, settings

from . import pitfalls, strategies
from .record import load_cases
from .target import resolve, split_target

LOCK_PATH = Path(".oxidize-safe/lock.json")


@contextlib.contextmanager
def quiet_stderr():
    """Silence the process-level stderr while ports run.

    A Rust panic prints its message and backtrace straight to file descriptor 2,
    bypassing Python. Thousands of generated cases would bury the report.
    """
    try:
        sys.stderr.flush()
        saved = os.dup(2)
    except (OSError, ValueError):
        yield
        return
    with tempfile.TemporaryFile() as sink:
        os.dup2(sink.fileno(), 2)
        try:
            yield
        finally:
            sys.stderr.flush()
            os.dup2(saved, 2)
            os.close(saved)


def outcome(func, args):
    try:
        return ("ok", func(*args))
    except (KeyboardInterrupt, SystemExit):
        raise
    except BaseException as exc:  # noqa: BLE001 - PyO3 panics surface as BaseException
        return ("raise", type(exc).__name__)


def same(a, b) -> bool:
    """Strict equality: same outcome kind, same type, same value (NaN == NaN),
    and the same exception type when both raise."""
    if a[0] != b[0]:
        return False
    if a[0] == "raise":
        # Callers catch specific types (`except ZeroDivisionError`), so the type
        # must match. A Rust panic arrives as PanicException and never does.
        return a[1] == b[1]
    x, y = a[1], b[1]
    if type(x) is not type(y):
        return False
    if isinstance(x, float):
        return (math.isnan(x) and math.isnan(y)) or (x == y and math.copysign(1, x) == math.copysign(1, y))
    if isinstance(x, (list, tuple)):
        return len(x) == len(y) and all(same(("ok", p), ("ok", q)) for p, q in zip(x, y))
    return x == y


@dataclass
class Mismatch:
    source: str  # "recorded" or "generated"
    args: tuple
    expected: tuple
    got: tuple
    tags: list[str]


@dataclass
class Report:
    original: str
    candidate: str
    recorded_total: int = 0
    recorded_failed: int = 0
    generated_total: int = 0
    generated_failed: int = 0
    tag_coverage: Counter = field(default_factory=Counter)
    mismatches: list[Mismatch] = field(default_factory=list)
    exception_type_diffs: int = 0
    exception_pairs: Counter = field(default_factory=Counter)  # (python, candidate) -> n
    minimal: dict = field(default_factory=dict)  # tag -> Mismatch, shrunk by Hypothesis
    alone: set = field(default_factory=set)  # tags that fail with no other pitfall present
    not_cause: set = field(default_factory=set)  # tags whose example fails without them too
    seconds: float = 0.0

    @property
    def passed(self) -> bool:
        return self.recorded_failed == 0 and self.generated_failed == 0

    def by_tag(self) -> dict[str, list[Mismatch]]:
        groups: dict[str, list[Mismatch]] = defaultdict(list)
        for m in self.mismatches:
            for tag in m.tags or ["untagged"]:
                groups[tag].append(m)
        return dict(groups)


def run_check(original_target: str, candidate_target: str, cases_path: Path | None,
              examples: int = 500, seed: int = 0, shrink: bool = True) -> Report:
    original = resolve(original_target)
    candidate = resolve(candidate_target)
    report = Report(original_target, candidate_target)
    started = time.perf_counter()

    def compare(args, source):
        exp, got = outcome(original, args), outcome(candidate, args)
        tags = sorted(pitfalls.tags_for(args))
        if source == "generated":
            report.tag_coverage.update(tags or ["plain"])
        if exp[0] == got[0] == "raise" and exp[1] != got[1]:
            report.exception_type_diffs += 1
        if not same(exp, got):
            if "raise" in (exp[0], got[0]):
                report.exception_pairs[(_kind(exp), _kind(got))] += 1
            tags = sorted(set(tags) | pitfalls.result_tags(exp))
            report.mismatches.append(Mismatch(source, args, exp, got, tags))
            return False
        return True

    # 1. Recorded cases
    if cases_path is not None:
        with quiet_stderr():
            for case in load_cases(cases_path):
                report.recorded_total += 1
                if not compare(tuple(case["args"]), "recorded"):
                    report.recorded_failed += 1

    # 2. Generated cases (deterministic with derandomize so reports are reproducible)
    strategy = strategies.for_function(original)

    from hypothesis import seed as hyp_seed

    @settings(max_examples=examples, database=None, derandomize=not seed, deadline=None,
              suppress_health_check=list(HealthCheck))
    @hyp_seed(seed)
    @given(strategy)
    def generated(args):
        report.generated_total += 1
        if not compare(args, "generated"):
            report.generated_failed += 1

    with quiet_stderr():
        generated()
        if shrink and report.mismatches:
            report.minimal = shrink_by_tag(original, candidate, strategy, report)
    report.seconds = time.perf_counter() - started
    return report


class _OutOfTime(Exception):
    pass


def shrink_by_tag(original, candidate, strategy, report: Report,
                  per_tag: float = 20.0, total: float = 60.0) -> dict:
    """For each pitfall that caused a mismatch, ask Hypothesis for the simplest
    input that still fails. Prefer inputs that trigger *only* that pitfall, so
    each example shows one cause instead of three tangled together.

    Shrinking only improves the report, so it runs on a time budget: a slow
    function, or an older Hypothesis, keeps the unshrunk example instead of
    stalling the check."""
    from hypothesis import find
    from hypothesis.errors import NoSuchExample

    end_all = time.perf_counter() + total

    def failing(args):
        return not same(outcome(original, args), outcome(candidate, args))

    def all_tags(args):
        return pitfalls.tags_for(args) | pitfalls.result_tags(outcome(original, args))

    out = {}
    for tag in report.by_tag():
        end_tag = min(time.perf_counter() + per_tag, end_all)
        if time.perf_counter() >= end_all:
            break
        for want_only in ((True,) if tag == "untagged" else (True, False)):
            def cond(args, tag=tag, want_only=want_only, end_tag=end_tag):
                if time.perf_counter() > end_tag:
                    raise _OutOfTime
                tags = all_tags(args)
                if tag == "untagged":
                    ok = not tags
                else:
                    ok = (tags - pitfalls.IMPLIES.get(tag, set()) == {tag}) if want_only else tag in tags
                return ok and failing(args)
            try:
                args = find(strategy, cond, settings=settings(
                    max_examples=2000, database=None, derandomize=True, deadline=None,
                    suppress_health_check=list(HealthCheck)))
            except NoSuchExample:
                continue
            except Exception:
                # Shrinking only improves the report. Some Hypothesis releases
                # crash in their own shrink passes; keep the unshrunk example.
                break
            args = _polish(args, cond)
            tags = all_tags(args)
            out[tag] = Mismatch("shrunk", args, outcome(original, args), outcome(candidate, args),
                                sorted(tags))
            if want_only or tags - pitfalls.IMPLIES.get(tag, set()) == {tag}:
                report.alone.add(tag)
            break
    # A string pitfall is only a cause if removing its characters makes the
    # example pass. ('Y\u200d' failing because of the 'Y' is not a non-ASCII bug.)
    for tag, m in out.items():
        strip = pitfalls.STRIP.get(tag)
        if strip is None:
            continue
        stripped = tuple(strip(a) if isinstance(a, str) else a for a in m.args)
        if stripped != m.args and failing(stripped):
            report.alone.discard(tag)
            report.not_cause.add(tag)
    # If plain non-ASCII text already fails, a failure on emoji or on the Unicode
    # sample is the same cause, not a second one.
    for tag, implied in pitfalls.IMPLIES.items():
        if tag in report.alone and implied & report.alone:
            report.alone.discard(tag)
    return out


def smallest_examples(report: Report, per_tag: int = 1) -> dict[str, list[Mismatch]]:
    out = {}
    for tag, items in report.by_tag().items():
        out[tag] = sorted(items, key=lambda m: len(repr(m.args)))[:per_tag]
    return out


SMALL_INTS = (0, 1, -1, 2, -2)


def _polish(args: tuple, cond) -> tuple:
    """Hypothesis sometimes stops at a local minimum like (2**63 - 5, 2**63).
    Greedily try small integers in each position (top level and one list deep)
    and keep any swap that still fails for the same reason."""
    def swaps(args):
        for i, a in enumerate(args):
            if isinstance(a, int) and not isinstance(a, bool):
                yield i, None
            elif isinstance(a, list):
                for j, x in enumerate(a):
                    if isinstance(x, int) and not isinstance(x, bool):
                        yield i, j

    for i, j in list(swaps(args)):
        current = args[i] if j is None else args[i][j]
        # Closer to zero is simpler; so is a small non-negative number in place of
        # a negative one (it drops the negative-int pitfall).
        candidates = [v for v in SMALL_INTS if abs(v) < abs(current)]
        if current < 0:
            candidates += [v for v in (0, 1, 2, 3) if v not in candidates]
        for small in candidates:
            if j is None:
                trial = args[:i] + (small,) + args[i + 1:]
            else:
                trial = args[:i] + (args[i][:j] + [small] + args[i][j + 1:],) + args[i + 1:]
            try:
                if cond(trial):
                    args = trial
                    break
            except Exception:
                pass
    return args


def _kind(result) -> str:
    return result[1] if result[0] == "raise" else "ok"


def _show(result) -> str:
    kind, value = result
    return f"raises {value}" if kind == "raise" else _short(value)


def _short(value, width=70) -> str:
    text = repr(value)
    return text if len(text) <= width else text[: width - 15] + f"... ({len(text)} chars)"


def render(report: Report) -> str:
    lines = [
        f"oxidize-safe check: {report.candidate}  vs  {report.original}",
        "",
        f"  recorded cases   {report.recorded_total - report.recorded_failed:>5}/{report.recorded_total:<5} match",
        f"  generated cases  {report.generated_total - report.generated_failed:>5}/{report.generated_total:<5} match",
    ]
    if report.tag_coverage:
        cov = ", ".join(f"{t} {n}" for t, n in sorted(report.tag_coverage.items()))
        lines.append(f"  pitfalls covered {cov}")
    if report.exception_pairs:
        pairs = ", ".join(f"python {p} / rust {c} x{n}"
                          for (p, c), n in report.exception_pairs.most_common(3))
        lines.append(f"  exceptions differ: {pairs}")
        if any(c == "PanicException" for _, c in report.exception_pairs):
            lines.append("  (PanicException means the Rust code panicked: never panic, raise the Python exception)")
    if report.mismatches:
        lines += ["", "  mismatches by pitfall:"]
        groups = report.by_tag()
        shrunk = bool(report.minimal)
        def order(kv):
            return (shrunk and kv[0] not in report.alone, -len(kv[1]))
        for tag, items in sorted(groups.items(), key=order):
            if tag in report.not_cause:
                why = "not the cause: its example still fails without these characters"
            elif shrunk and tag not in report.alone and tag in report.minimal:
                implied = pitfalls.IMPLIES.get(tag, set())
                others = [t for t in report.minimal[tag].tags if t != tag and t not in implied]
                if implied & report.alone:
                    others = sorted(implied & report.alone)
                    why = f"same cause as {', '.join(others)}: fix that first"
                elif others:
                    why = f"only fails together with {', '.join(others)}: fix that first"
                else:
                    why = pitfalls.explain(tag)
            else:
                why = pitfalls.explain(tag)
            lines.append(f"    {tag:<17} {len(items):>4}   {why}")
        examples = {t: ms[0] for t, ms in smallest_examples(report).items()}
        examples.update(report.minimal)
        for t in report.not_cause:
            examples.pop(t, None)
        causes = {t: m for t, m in examples.items() if t in report.alone}
        if report.minimal and causes:
            # Tags marked "same cause" or "fix that first" above add nothing here.
            examples = causes
        label = "simplest failing input per pitfall (shrunk)" if report.minimal else "smallest failing example per pitfall"
        lines += ["", f"  {label}:"]
        counts = {t: len(ms) for t, ms in report.by_tag().items()}
        for tag, m in sorted(examples.items(), key=lambda kv: (-counts.get(kv[0], 0), kv[0])):
            lines.append(f"    [{tag}] args={_short(m.args)}")
            lines.append(f"      python -> {_show(m.expected)}   rust -> {_show(m.got)}")
    lines += ["", f"  verdict: {'PASS, no difference found' if report.passed else 'FAIL, keep the Python version'}"
              f"   ({report.seconds:.1f}s)"]
    return "\n".join(lines)


def file_hash(target: str) -> str:
    module_name, _ = split_target(target)
    import importlib

    module = importlib.import_module(module_name)
    path = Path(module.__file__)
    if not hasattr(module, "__path__"):
        return hashlib.sha256(path.read_bytes()).hexdigest()
    # A package. maturin installs the port as a folder whose __init__.py never
    # changes; the compiled library next to it does. Hash every file in it.
    digest = hashlib.sha256()
    root = path.parent
    for f in sorted(root.rglob("*")):
        if f.is_file() and "__pycache__" not in f.parts and f.suffix != ".pyc":
            digest.update(f.relative_to(root).as_posix().encode() + b"\0")
            digest.update(hashlib.sha256(f.read_bytes()).digest())
    return digest.hexdigest()


def write_lock(report: Report, path: Path = LOCK_PATH) -> None:
    """Record the verdict for this exact build of the candidate."""
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    lock[report.candidate] = {
        "original": report.original,
        "passed": report.passed,
        "sha256": file_hash(report.candidate),
        "recorded": [report.recorded_total, report.recorded_failed],
        "generated": [report.generated_total, report.generated_failed],
    }
    path.write_text(json.dumps(lock, indent=2, sort_keys=True) + "\n", encoding="utf-8")
