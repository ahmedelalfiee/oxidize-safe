"""`oxidize-safe init`: scaffold a PyO3 crate for one Python function.

The stub has the right signature, the Python source as a comment, and the
pitfalls that apply to its argument types. Its body raises NotImplementedError,
so the first `check` fails loudly until the port is written.
"""

from __future__ import annotations

import inspect
import re
import textwrap
import typing
from pathlib import Path

from .target import resolve, split_target

HINTS = {
    "str": [
        "Index and slice by chars (`s.chars()`), not bytes: Python counts code points.",
        "Python's str methods are Unicode-aware: 'ß'.upper() is 'SS', 'İ'.lower() is 2 chars,",
        "  isalnum()/isdigit() accept non-ASCII. Rust's is_ascii_* versions do not.",
        "Rust's char tables are NOT Python's: is_alphanumeric differs from isalnum() on",
        "  10,000+ characters, to_uppercase from upper() on dozens. For non-ASCII, call the",
        "  Python str method. str.split() also splits on \\x1c-\\x1f; split_whitespace doesn't.",
    ],
    "int": [
        "Python ints are unbounded. Take `&Bound<PyAny>` and fall back to Python past i64,",
        "  or reject explicitly; an i64 argument raises OverflowError on big values.",
        "Python // and % floor toward -inf; Rust / and % truncate. div_euclid is also",
        "  wrong for negative divisors. Division by zero must raise ZeroDivisionError, not panic.",
        "Negative indexes and slice bounds count from the end in Python.",
    ],
    "float": [
        "round() rounds halves to even: use f64::round_ties_even, not f64::round.",
        "NaN/inf: round(nan) raises ValueError, int(inf) raises OverflowError.",
        "`as i64` saturates silently; Python returns the exact integer.",
    ],
    "list": [
        "Sizes past ~200 can switch on library heuristics (difflib's autojunk, for one).",
    ],
}

PRELUDE = '''use pyo3::prelude::*;
use pyo3::exceptions::PyNotImplementedError;
'''


def rust_type(ann, arg: bool) -> str:
    if ann is str:
        return "&str" if arg else "String"
    if ann is int:
        return "i64"
    if ann is float:
        return "f64"
    if ann is bool:
        return "bool"
    if ann is bytes:
        return "&[u8]" if arg else "std::borrow::Cow<'static, [u8]>"
    if ann is type(None) or ann is None:
        return "()"
    origin, params = typing.get_origin(ann), typing.get_args(ann)
    if origin in (list, typing.List):
        return f"Vec<{rust_type(params[0], False) if params else 'String'}>"
    if origin in (tuple, typing.Tuple) and params and params[-1] is not Ellipsis:
        inner = ", ".join(rust_type(p, False) for p in params)
        return f"({inner},)" if len(params) == 1 else f"({inner})"
    if origin is typing.Union and type(None) in params:
        rest = [p for p in params if p is not type(None)]
        if len(rest) == 1:
            return f"Option<{rust_type(rest[0], arg)}>"
    raise TypeError(f"init doesn't know a Rust type for {ann!r}")


def kinds(ann) -> set[str]:
    out = set()
    if ann in (str, int, float):
        out.add(ann.__name__)
    for p in typing.get_args(ann):
        out |= kinds(p)
    if typing.get_origin(ann) in (list, tuple):
        out.add("list")
    return out


def scaffold(target: str, out_dir: Path, crate: str | None = None) -> tuple[Path, str]:
    func = resolve(target)
    _, name = split_target(target)
    crate = crate or f"{name}_rs"
    if not re.fullmatch(r"[a-z_][a-z0-9_]*", crate):
        raise ValueError(f"crate name must be a lowercase identifier, got {crate!r}")

    hints = typing.get_type_hints(func)
    params = list(inspect.signature(func).parameters)
    missing = [p for p in params if p not in hints] + ([] if "return" in hints else ["return"])
    if missing:
        raise TypeError(f"{target} needs type hints for: {', '.join(missing)}")

    args = ", ".join(f"{p}: {rust_type(hints[p], True)}" for p in params)
    ret = rust_type(hints["return"], False)
    used = set()
    for p in params:
        used |= kinds(hints[p])
    used |= kinds(hints["return"])

    try:
        source = textwrap.dedent(inspect.getsource(func)).rstrip()
    except (OSError, TypeError):
        source = f"(source not available for {target})"
    lines = ["// Python original:", "//"] + [f"//   {l}" if l else "//" for l in source.splitlines()]
    notes = [h for k in ("str", "int", "float", "list") if k in used for h in HINTS[k]]
    if notes:
        lines += ["//", "// Pitfalls for these types:"] + [f"//   {n}" for n in notes]

    int_note = ("// int arguments are i64 here. If callers can pass ints past i64, take\n"
                "// &Bound<'_, PyAny> and handle the overflow case (see the pitfalls above).\n"
                if "int" in used else "")
    body = f'''
{int_note}#[pyfunction]
pub fn {name}({args}) -> PyResult<{ret}> {{
    let _ = ({", ".join(params)}{"," if len(params) == 1 else ""});
    Err(PyNotImplementedError::new_err("port not written yet"))
}}

#[pymodule]
fn {crate}(m: &Bound<'_, PyModule>) -> PyResult<()> {{
    m.add_function(wrap_pyfunction!({name}, m)?)?;
    Ok(())
}}
'''
    lib = "\n".join(lines) + "\n\n" + PRELUDE + body

    dash = crate.replace("_", "-")
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "src").mkdir(exist_ok=True)
    files = {
        "Cargo.toml": f'''[package]
name = "{dash}"
version = "0.1.0"
edition = "2021"
publish = false

[lib]
name = "{crate}"
crate-type = ["cdylib"]

[dependencies]
pyo3 = "0.30"
''',
        "pyproject.toml": f'''[build-system]
requires = ["maturin>=1.5,<2"]
build-backend = "maturin"

[project]
name = "{dash}"
version = "0.1.0"
requires-python = ">=3.9"

[tool.maturin]
module-name = "{crate}"
''',
        "src/lib.rs": lib,
        ".gitignore": "target/\n*.so\n",
    }
    for rel, text in files.items():
        path = out_dir / rel
        if path.exists():
            raise FileExistsError(f"{path} already exists; not overwriting")
    for rel, text in files.items():
        (out_dir / rel).write_text(text, encoding="utf-8")
    return out_dir, f"{crate}:{name}"
