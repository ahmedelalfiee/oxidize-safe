# oxidize-safe

[![PyPI](https://img.shields.io/pypi/v/oxidize-safe)](https://pypi.org/project/oxidize-safe/) [![CI](https://github.com/ahmedelalfiee/oxidize-safe/actions/workflows/ci.yml/badge.svg)](https://github.com/ahmedelalfiee/oxidize-safe/actions/workflows/ci.yml)

**Move a slow Python function to Rust, and prove it still behaves the same, including on the inputs your real traffic never sends.**

Coding agents can now port a Python function to Rust in minutes. The usual way to
check the port is to record what the original does in a real run and replay it.
That catches a lot, but it only proves the cases you happened to record. Python
and Rust quietly disagree in places real traffic rarely goes: non-ASCII text,
emoji, integers past 2⁶³, NaN, empty inputs, library heuristics that switch on
at a size threshold.

`oxidize-safe` checks a port against the original on **recorded cases and
generated edge cases aimed at exactly those differences**, tells you *which*
difference broke it, and only lets your app use the Rust version once it passes.
You keep your Python app. Only the hot function moves.

![oxidize-safe catching a Rust port that passes every recorded case](https://raw.githubusercontent.com/ahmedelalfiee/oxidize-safe/main/docs/demo.gif)

## The demo: a port that passes every recorded case and is still wrong

The target is `difflib.SequenceMatcher(None, a, b).ratio()`: pure Python, used
for fuzzy matching everywhere, slow on long text. `examples/difflib_ratio` has
two Rust ports, built with [PyO3](https://pyo3.rs):

* `ratio_naive`: the port you typically get first. Clean, fast, and works on bytes.
* `ratio`: the faithful port. Works on Unicode code points and implements difflib's
  "autojunk" heuristic.

First, record real traffic from a CLI "did you mean?" suggester:

```
$ oxidize-safe --path . record original:ratio --run workload.py --out cases.jsonl
recorded 1798 distinct calls to original:ratio -> cases.jsonl
```

Then check the naive port:

```
$ oxidize-safe --path . check original:ratio difflib_rs:ratio_naive --cases cases.jsonl

  recorded cases    1798/1798  match
  generated cases    436/500   match

  mismatches by pitfall:
    non-ascii           64   Python strings are code points; Rust &str is UTF-8 bytes.
    long-sequence       55   Library heuristics often switch on at a size threshold
                             (difflib's autojunk starts at 200).
    unicode-tables      13   same cause as non-ascii: fix that first
    py-whitespace        7   not the cause: its example still fails without these characters
    astral-char          2   same cause as non-ascii: fix that first

  simplest failing input per pitfall (shrunk):
    [non-ascii] args=('0', '0국')
      python -> 0.6666666666666666   rust -> 0.4
    [long-sequence] args=('0a', 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa... (210 chars)
      python -> 0.0   rust -> 0.009900990099009901

  verdict: FAIL, keep the Python version
```

**Every one of the 1,798 recorded cases matched.** A replay-only check would have
shipped this port. The generated cases found two real bugs, and the report names both:

1. **Bytes vs characters.** `'국'` is one Python character but three UTF-8 bytes, so
   `('0', '0국')` is "1 of 3 characters differ" to Python and "3 of 5 bytes" to
   the port. The other three tags are the same bug, and the report says so.
2. **A heuristic that only exists past 200 items.** For sequences of 200+, difflib
   treats very common elements as junk. Your recordings were all short commands,
   so they never triggered it.

The faithful port:

```
$ oxidize-safe --path . check original:ratio difflib_rs:ratio --cases cases.jsonl --examples 1000

  recorded cases    1798/1798  match
  generated cases   1000/1000  match
  pitfalls covered astral-char 53, empty 390, long-sequence 470, non-ascii 594, plain 178, py-whitespace 54, unicode-tables 190

  verdict: PASS, no difference found
```

And it's worth it:

| Workload | Python | Rust | Speed-up (range over repeated runs) |
|---|---|---|---|
| 1,798 recorded "did you mean" calls | ~11 ms | ~1.5 ms | 6–9x |
| Two 500-char paragraphs | 0.2 ms | 0.03 ms | 6–7x |
| Two 2,000-char paragraphs | 0.7 ms | 0.08 ms | 8–10x |
| Two 8,000-char paragraphs | 2.8 ms | 0.2–0.3 ms | 8–15x |

Same result in every case. Measured on a shared Linux machine, so the numbers
move between runs; rerun with `oxidize-safe bench` and
`python examples/difflib_ratio/bench_long.py` on yours.

## Second demo: integer division and rounding

`examples/numeric` ports two one-liners that look too simple to get wrong:

```python
def time_bucket(seconds: int, width: int) -> int:
    return seconds // width * width

def round_score(score: float) -> int:
    return round(score)
```

Every recorded case (5,000 real timestamps) matches for every port. The generated
cases don't:

```
$ oxidize-safe --path . check original:time_bucket numeric_rs:time_bucket_naive --cases bucket_cases.jsonl

  recorded cases    5000/5000  match
  generated cases    174/500   match
  exceptions differ: python ok / rust OverflowError x232, python ZeroDivisionError / rust PanicException x29, ...
  (PanicException means the Rust code panicked: never panic, raise the Python exception)

  simplest failing input per pitfall (shrunk):
    [int-beyond-i64] args=(1, 9223372036854775808)
      python -> 0   rust -> raises OverflowError
    [negative-int] args=(1, -2)
      python -> 2   rust -> 0
    [zero] args=(0, 0)
      python -> raises ZeroDivisionError   rust -> raises PanicException

  verdict: FAIL, keep the Python version
```

| Port | What it does | Result |
|---|---|---|
| `time_bucket_naive` | `seconds / width * width` on `i64` | FAIL: truncates, panics on 0, can't take big ints |
| `time_bucket_euclid` | `div_euclid`, the usual "fix" | FAIL: still wrong when the divisor is negative (`1 // -2` is `-1`, `1.div_euclid(-2)` is `0`) |
| `time_bucket` | floor division, `ZeroDivisionError`, Python fallback past `i64` | PASS |
| `round_score_naive` | `score.round() as i64` | FAIL: `0.5` gives 1 (Python gives 0), NaN gives 0 instead of raising, `1e19` saturates |
| `round_score` | `round_ties_even`, Python's errors, Python fallback past `i64` | PASS |

This demo is about correctness, not speed: on functions this small the cost of
crossing from Python to Rust dominates (about 1.2–1.4x). Port hot loops, not one-liners.

## Let an agent do the loop

`skills/oxidize-port/SKILL.md` is a Claude Code skill that closes the loop: the
agent scaffolds the crate, writes the port, runs `check`, reads the mismatches
by pitfall, fixes one cause at a time and repeats until it passes. The check is
the judge, and the skill forbids the shortcuts (editing cases, lowering
`--examples`, catching panics and calling Python instead).

Install it for your user or for one project:

```bash
cp -r skills/oxidize-port ~/.claude/skills/        # or .claude/skills/ in your repo
```

Then ask Claude Code to "port `mod:func` to Rust". Here is the run that produced
`examples/slugify`, porting this:

```python
def slugify(title: str, max_len: int) -> str:
    words = re.findall(r"\w+", title.lower())
    return "-".join(words)[:max_len]
```

| Round | Port | Check | What the report pointed at |
|---|---|---|---|
| 1 | split on `!is_alphanumeric()`, `max_len: usize`, byte slice | 231/500 | `('', -1)` raises OverflowError; `('00ß', 3)` panics mid-character |
| 2 | Python slice semantics on chars, big ints clamp | 498/500 | `('_', 1)`: untagged, so the logic differs. `\w` includes `_` |
| 3 | treat `_` as a word character | 2000/2000 | PASS on the generator of the time |
| 4 | Python's `lower()` and `isalnum()` for non-ASCII text, cached per character | 2000/2000 | PASS, and 0 differences over every Unicode code point |

Round 3 passed, but a later blind test showed the port was still wrong: Rust's
`char::is_alphanumeric` disagrees with Python's `str.isalnum()` on 10,549
characters (the vowel signs in "हिन्दी" are letters to Rust and not to Python),
because the two use different definitions and Unicode versions. The generator
now includes those characters, round 3 fails, and round 4 is the fix. The final
port is about 7x faster than Python on ASCII titles and 2.3x on mixed scripts.

Scaffold a port yourself with:

```bash
oxidize-safe --path . init mod:func     # ./func-rs/ with a stub, the Python source and its pitfalls
```

## Using the Rust version safely

```python
from oxidize_safe import swap
from mylib.fuzzy import ratio as _ratio

ratio = swap(_ratio, "difflib_rs:ratio")
```

`swap` returns the Rust function only if `oxidize-safe check` passed **for this
exact build** (a SHA-256 of the installed module, compiled library included, is
stored in `.oxidize-safe/lock.json`).
If the check failed, was never run, or the module was rebuilt since, you get the
original Python function back with a warning. A bad build can't silently replace
working code.

## How it works

1. **`record`** runs your script with the function wrapped and saves each distinct
   call's arguments and result as JSONL.
2. **`check`** compares the port with the original on:
   * every recorded case, and
   * Hypothesis-generated cases built from the function's type hints, biased
     towards known Python/Rust differences: accented and CJK text, emoji, combining
     characters, whitespace only Python splits on, characters where the two
     languages' Unicode tables disagree, word-boundary punctuation (`_ - . ' /`),
     200–600-character strings over small alphabets, integers just
     past i64/u64, NaN/±inf/-0.0, and empty values.
3. Comparison is strict: same type, same value, NaN equals NaN, `0.0` is not `-0.0`,
   and both sides must raise the *same* exception type. A Rust panic arrives as
   `PanicException` and counts as a mismatch, not a crash; its backtrace is kept
   out of your terminal.
4. Every mismatch is tagged with the pitfalls its inputs trigger, so the report
   says *why*.
5. For each pitfall, Hypothesis shrinks the failure to the simplest input that
   still fails, preferring one that triggers only that pitfall, so each example
   shows one cause. Shrinking has a time budget (20 seconds per pitfall, 60 in all); past it, the
   report keeps the unshrunk example. `--no-shrink` skips it.
6. If a pitfall only fails when another one is also present (zero *and* a huge
   int, say), the report says "only fails together with ...: fix that first", so
   one cause isn't blamed on three tags. A Unicode or whitespace tag whose
   example still fails with those characters removed is marked "not the cause".
   Mismatches with no known pitfall are reported as `untagged` (the logic itself
   differs) and shrunk the same way. Shrunk examples are shown for causes only.
7. Generation is deterministic, so the same port always gets the same report
   with the same Hypothesis version. (A newer Hypothesis can shift the exact
   counts; the outputs in this README came from Hypothesis 6.170.27.)

## Pitfalls it targets today

| Tag | What goes wrong |
|---|---|
| `non-ascii` | Python strings are code points, Rust `&str` is UTF-8 bytes |
| `astral-char` | Emoji and rare CJK: 1 Python char, 4 bytes, 2 UTF-16 units |
| `long-sequence` | Size-triggered behaviour in libraries (200+ items) |
| `empty` | Empty strings and lists hit edge branches |
| `int-beyond-i64` | Python ints never overflow; Rust integers wrap, panic or fail to convert |
| `negative-int` | Python `//` and `%` floor; Rust `/` and `%` truncate, and `div_euclid` differs for negative divisors |
| `zero` | Division by zero raises in Python and panics in Rust |
| `half-float` | Python `round()` rounds halves to even; `f64::round` rounds away from zero |
| `float-beyond-i64` | `as i64` silently saturates; Python returns the exact integer |
| `result-beyond-i64` | Inputs fit, but Python's result doesn't: a sum or product overflowed in Rust |
| `float-special` | NaN, infinities and -0.0 |
| `py-whitespace` | `str.split()` splits on `\x1c`-`\x1f`; Rust's `split_whitespace` doesn't |
| `unicode-tables` | Rust's `is_alphanumeric`/`to_uppercase`/... use different definitions and a newer Unicode than Python's `isalnum()`/`upper()`/...: 10,000+ characters differ |

## Quick start

```bash
pip install oxidize-safe

# or, to run the demos and tests from a clone (inside a virtualenv; maturin needs one):
pip install -e '.[dev]'

# build the demo port (needs a Rust toolchain)
cd examples/difflib_ratio
maturin develop --release

oxidize-safe --path . check original:ratio difflib_rs:ratio --cases cases.jsonl
```

The test suite runs without Rust (it uses pure-Python stand-ins that reproduce
each bug class) and also exercises the real Rust demo when it's built:

```bash
pytest -q
```

## Scope and limits

* **One function at a time**, with positional arguments typed as `str`, `int`,
  `float`, `bool`, `bytes`, `list[...]`, `tuple[...]` or `Optional[...]`.
  Methods, classes, side effects and async code are out of scope for now.
* Recording stores calls whose arguments and results are JSON-serialisable.
* Passing means "no difference found on these inputs", not a proof. The generated
  cases make the search much wider than recordings alone; they don't make it complete.
  The awkward characters are a sample measured for Rust 1.97 vs Python 3.13; other
  versions disagree on other characters. `--seed N` explores different cases.
* This is not a whole-app migration tool. If you want to move an entire service to
  Rust, a record-and-replay tool like [rust-anything](https://github.com/erkamyaman/rust-anything)
  is built for that. oxidize-safe is for the common case where you're staying in
  Python and moving the hot path, and you want stronger evidence before you switch.

## License

MIT
