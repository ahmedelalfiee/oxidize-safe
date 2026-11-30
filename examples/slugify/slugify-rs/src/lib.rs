// Port of:
//
//   def slugify(title: str, max_len: int) -> str:
//       words = re.findall(r"\w+", title.lower())
//       return "-".join(words)[:max_len]
//
// Produced in 4 rounds with oxidize-safe (see the README):
//   1. byte slicing and usize max_len   -> negative/huge max_len, non-ASCII panics
//   2. Python slice semantics on chars  -> '_' is a word character in Python's \w
//   3. treat '_' as a word character    -> passed the generator of the time
//   4. Rust's Unicode tables are not Python's: is_alphanumeric differs from
//      str.isalnum() on 10,000+ characters (Devanagari vowel signs, for one),
//      to_lowercase from str.lower() on dozens. Non-ASCII text now uses
//      Python's own lower() and isalnum(), cached per character.

use std::collections::HashMap;
use std::sync::{Mutex, OnceLock};

use pyo3::prelude::*;
use pyo3::types::PyString;

static ISALNUM: OnceLock<Mutex<HashMap<char, bool>>> = OnceLock::new();

/// Python's `\w`: str.isalnum() or '_'. ASCII is answered in Rust; anything
/// else asks the running interpreter once and is cached.
fn is_word(py: Python<'_>, c: char) -> PyResult<bool> {
    if c.is_ascii() {
        return Ok(c.is_ascii_alphanumeric() || c == '_');
    }
    let cache = ISALNUM.get_or_init(|| Mutex::new(HashMap::new()));
    if let Some(&hit) = cache.lock().unwrap().get(&c) {
        return Ok(hit);
    }
    let mut buf = [0u8; 4];
    let v = PyString::new(py, c.encode_utf8(&mut buf)).call_method0("isalnum")?.extract::<bool>()?;
    cache.lock().unwrap().insert(c, v);
    Ok(v)
}

/// Python slice-bound semantics for s[:end] on `len` items. Ints past i64
/// clamp exactly like i64::MAX / i64::MIN would.
fn slice_end(end: &Bound<'_, PyAny>, len: usize) -> PyResult<usize> {
    let end: i64 = match end.extract::<i64>() {
        Ok(v) => v,
        Err(_) => if end.gt(0)? { i64::MAX } else { i64::MIN },
    };
    let len = len as i64;
    Ok((if end < 0 { (len + end).max(0) } else { end.min(len) }) as usize)
}

#[pyfunction]
pub fn slugify(py: Python<'_>, title: &Bound<'_, PyString>, max_len: &Bound<'_, PyAny>) -> PyResult<String> {
    let s = title.to_str()?;
    let lower: String = if s.is_ascii() {
        s.to_ascii_lowercase()
    } else {
        title.call_method0("lower")?.extract()?
    };
    let mut joined = String::with_capacity(lower.len());
    let mut in_word = false;
    for c in lower.chars() {
        if is_word(py, c)? {
            if !in_word && !joined.is_empty() {
                joined.push('-');
            }
            joined.push(c);
            in_word = true;
        } else {
            in_word = false;
        }
    }
    let end = slice_end(max_len, joined.chars().count())?;
    Ok(joined.chars().take(end).collect())
}

#[pymodule]
fn slugify_rs(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(slugify, m)?)?;
    Ok(())
}
