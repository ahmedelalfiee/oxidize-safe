---
name: oxidize-port
description: Port one Python function to Rust (PyO3) and iterate until oxidize-safe proves it behaves the same. Use when asked to port, rewrite or speed up a Python function in Rust, or to make an existing Rust port pass `oxidize-safe check`.
---

# oxidize-port

Port a single Python function to Rust and keep fixing it until
`oxidize-safe check` passes. The check is the judge. Your job is to make the
port match Python, never to make the check easier.

## Before you start

- `pip install oxidize-safe maturin` in an active virtualenv (maturin needs one),
  and a Rust toolchain (`cargo --version`).
- The target is `module:function`, importable from the project root. It needs
  type hints on every parameter and the return. If it has none, add hints that
  match how it is actually called, and tell the user you did.
- Supported types: `str`, `int`, `float`, `bool`, `bytes`, `list[...]`,
  `tuple[...]`, `Optional[...]`, positional arguments only. If the function is
  a method, has side effects, does I/O or is async, stop and say it is out of
  scope rather than forcing it.
- Worth porting? A one-liner rarely gets faster: crossing from Python to Rust
  costs about as much as the work. Say so up front if the function is tiny.

## The loop

**1. Record real calls if there is a workload** (a script, a test run, a CLI
invocation that exercises the function):

```bash
oxidize-safe --path . record mod:func --run workload.py --out cases.jsonl
```

No workload is fine; generated cases still run, and you drop `--cases` from
the commands below. Never write cases by hand to make a port pass.

**2. Scaffold:**

```bash
oxidize-safe --path . init mod:func
```

It prints the crate folder (underscores become dashes: `chunk_sums` gives
`chunk-sums-rs/`) and the module name (`chunk_sums_rs`). Use exactly those.
`src/lib.rs` starts with the Python source and the pitfalls for its types.
Read them before writing anything. The stub's types are a starting point:
change the signature if the pitfalls say so (e.g. `&Bound<PyAny>` for ints
that can exceed i64).

**3. Write a faithful port.** Faithful first, fast second. Read the Python
source and anything it calls (stdlib included: `re`'s `\w`, `round()`,
slicing, `str.lower()` all have semantics to copy), including the exceptions
builtins raise (`range(0, n, 0)` raises `ValueError`). Keep the function name
and argument order.

**4. Build and check:**

```bash
(cd func-rs && maturin develop --release)    # the folder init printed
oxidize-safe --path . check mod:func func_rs:func --cases cases.jsonl --json report.json
```

Exit code 0 is PASS, 1 is FAIL. Without recorded cases, leave out `--cases`.

**5. Read the report, fix one cause, repeat.** `report.json` has
`mismatches_by_tag` and, per tag, the simplest failing input (`args`,
`python`, `candidate`), its `tags`, `fails_alone`, `is_cause` and the reason (`why`). Ignore tags with `is_cause: false`: the example fails without them too.

- Fix tags with `fails_alone: true` first. A tag with `fails_alone: false` only
  fails together with another pitfall (its `tags` say which); it usually
  disappears when that one is fixed, so don't act on its explanation yet.
- Several tags pointing at one shrunk cause means one fix, not several.
- `exceptions differ` in the text report names the actual exception pairs.

Then fix in this order, rebuilding and re-checking after each:

| Tag | Usual fix |
|---|---|
| any `PanicException` | never panic: checked arithmetic, no unchecked indexing, raise the same Python exception |
| `int-beyond-i64` | take `&Bound<PyAny>`, extract `i64`, and handle the overflow case explicitly (clamp where Python's semantics clamp, e.g. slice bounds, otherwise call the Python original for that input only) |
| `result-beyond-i64` | the inputs fit but the result doesn't (a sum or product): accumulate in i128, or use Python int arithmetic for that case |
| `negative-int` | floor division and modulo (`div_euclid` is wrong for negative divisors); Python negative slice bounds count from the end |
| `zero` | raise `PyZeroDivisionError` |
| `non-ascii`, `astral-char` | work on `chars()`, not bytes; count and slice by chars |
| `unicode-tables` | Rust's `char` methods are not Python's str methods (10,000+ characters differ for `is_alphanumeric` vs `isalnum`, dozens for case mapping). Keep ASCII in Rust; for non-ASCII, call the Python str method (cache per character where you can) |
| `py-whitespace` | `str.split()`/`isspace()` include `\x1c`-`\x1f`: `c.is_whitespace() \|\| ('\x1c'..='\x1f').contains(&c)` |
| `half-float` | `f64::round_ties_even` |
| `float-special`, `float-beyond-i64` | NaN raises `ValueError`, inf raises `OverflowError`, never `as i64` without a range check |
| `long-sequence` | look for a size-triggered rule in what the Python calls (difflib autojunk at 200) |
| `untagged` | the logic differs; diff the code line by line against the shrunk example |

Stop after 8 rounds without a pass and report what still fails and why.

**6. When it passes,** run it once more with `--examples 2000 --seed 1` (a
different seed explores different cases), then measure:

```bash
oxidize-safe --path . bench mod:func func_rs:func --cases cases.jsonl
```

Without recorded cases, `bench` times generated inputs. Those are deliberately
awkward, so the number is only a rough guide: say so, and suggest timing a
real workload before deciding. Writing a workload script purely for timing
is fine; recording it for `check` is fine too, since those cases come from
running the original.

If the port relies on a Unicode table, float formatting or anything else the
generator only samples, probe it directly (for a per-character function, try
every code point against Python) and report what you checked.

**7. Wire it in**, but only if the speed-up is worth it (2x or more on a real
workload); otherwise ask the user first. Use the lock, so a rebuilt or failing
port never goes live:

```python
from oxidize_safe import swap
func = swap(func, "func_rs:func")
# the lock is read from ./.oxidize-safe/lock.json; pass lock_path=... if the
# code doesn't run from the directory where you ran `check`
```

`check` also creates `.hypothesis/`; add it to `.gitignore`. Commit
`.oxidize-safe/lock.json` if the port is committed.

## Rules

- Never edit the original function's behaviour, the recorded cases, or
  oxidize-safe itself to get a pass.
- Never lower `--examples`, use `--no-shrink`, or check with `--no-lock` for
  the final run, to hide a failure.
- Never catch a panic and return the Python result.
- Falling back to Python is allowed for two things only, and must be stated in
  the summary: values Rust cannot represent (ints past i64: Python int
  arithmetic, or the original function for that input), and Python semantics
  Rust has no equivalent for (Python's str methods on non-ASCII characters,
  because Rust's Unicode tables differ). Calling the original function for
  ordinary inputs is not a port.
- PASS means no difference on the inputs tried, not a proof. The generator
  uses a sample of awkward characters and numbers. Say what it didn't cover.

## Report back

One short block: rounds taken, what each round fixed (by pitfall), final
check (recorded and generated matched/total, as the text report prints them),
speed-up, anything delegated to Python, and anything not covered. If the
speed-up is under 2x, say plainly that swapping it in probably isn't worth it.
Then the diff or the file.
