use pyo3::prelude::*;

/// Python slice bound semantics for s[:end] on a sequence of `len` items.
/// Ints beyond i64 behave exactly like i64::MAX / i64::MIN here: both clamp.
fn slice_end(end: &Bound<'_, PyAny>, len: usize) -> PyResult<usize> {
    let end: i64 = match end.extract::<i64>() {
        Ok(v) => v,
        Err(_) => if end.gt(0)? { i64::MAX } else { i64::MIN },
    };
    let len = len as i64;
    let e = if end < 0 { (len + end).max(0) } else { end.min(len) };
    Ok(e as usize)
}

#[pyfunction]
pub fn slugify(title: &str, max_len: &Bound<'_, PyAny>) -> PyResult<String> {
    let lower = title.to_lowercase();
    let words: Vec<&str> = lower
        .split(|c: char| !(c.is_alphanumeric() || c == '_')) // Python's \w includes _
        .filter(|w| !w.is_empty())
        .collect();
    let joined = words.join("-");
    let n = joined.chars().count();
    let end = slice_end(max_len, n)?;
    Ok(joined.chars().take(end).collect())
}

#[pymodule]
fn slugify_rs(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(slugify, m)?)?;
    Ok(())
}
