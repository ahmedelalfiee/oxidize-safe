//! Rust ports of `original.time_bucket` and `original.round_score`.
//!
//! Each function has the port you'd write first, and the faithful one:
//!
//! * `time_bucket_naive` uses `/`, which truncates toward zero. Python's `//`
//!   floors. They agree on every positive timestamp you'll ever record.
//! * `time_bucket_euclid` uses `div_euclid`, the usual "fix". It matches `//` for
//!   positive widths and is still wrong for negative ones.
//! * `time_bucket` floors like Python, raises ZeroDivisionError for width 0, and
//!   hands values outside i64 back to Python instead of overflowing.
//! * `round_score_naive` uses `f64::round` (halves away from zero) and `as i64`,
//!   which silently turns NaN into 0 and infinity into i64::MAX.
//! * `round_score` rounds halves to even, raises like Python for NaN/infinity,
//!   and hands huge values back to Python.

use pyo3::exceptions::{PyOverflowError, PyValueError, PyZeroDivisionError};
use pyo3::prelude::*;

/// Floor division matching Python's `//` (rounds toward negative infinity).
/// None if the result doesn't fit in i64 (only i64::MIN // -1).
fn floor_div(a: i64, b: i64) -> Option<i64> {
    let q = a.checked_div(b)?;
    if a % b != 0 && ((a < 0) != (b < 0)) {
        q.checked_sub(1)
    } else {
        Some(q)
    }
}

/// Call Python's own implementation for values Rust's fixed-size integers
/// can't represent. Fast path in Rust, exact fallback in Python.
fn python_fallback<'py>(py: Python<'py>, func: &str, args: impl pyo3::call::PyCallArgs<'py>) -> PyResult<Bound<'py, PyAny>> {
    py.import("original")?.getattr(func)?.call1(args)
}

#[pyfunction]
fn time_bucket_naive(seconds: i64, width: i64) -> i64 {
    seconds / width * width
}

#[pyfunction]
fn time_bucket_euclid(seconds: i64, width: i64) -> i64 {
    seconds.div_euclid(width) * width
}

#[pyfunction]
fn time_bucket<'py>(py: Python<'py>, seconds: &Bound<'py, PyAny>, width: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    if let (Ok(s), Ok(w)) = (seconds.extract::<i64>(), width.extract::<i64>()) {
        if w == 0 {
            return Err(PyZeroDivisionError::new_err("integer division or modulo by zero"));
        }
        if let Some(out) = floor_div(s, w).and_then(|q| q.checked_mul(w)) {
            return Ok(out.into_pyobject(py)?.into_any());
        }
    }
    python_fallback(py, "time_bucket", (seconds, width))
}

#[pyfunction]
fn round_score_naive(score: f64) -> i64 {
    score.round() as i64
}

#[pyfunction]
fn round_score<'py>(py: Python<'py>, score: f64) -> PyResult<Bound<'py, PyAny>> {
    if score.is_nan() {
        return Err(PyValueError::new_err("cannot convert float NaN to integer"));
    }
    if score.is_infinite() {
        return Err(PyOverflowError::new_err("cannot convert float infinity to integer"));
    }
    let r = score.round_ties_even();
    // Only convert when the value is exactly representable as i64.
    if (-9_223_372_036_854_775_808.0..9_223_372_036_854_775_808.0).contains(&r) {
        return Ok((r as i64).into_pyobject(py)?.into_any());
    }
    python_fallback(py, "round_score", (score,))
}

#[pymodule]
fn numeric_rs(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(time_bucket_naive, m)?)?;
    m.add_function(wrap_pyfunction!(time_bucket_euclid, m)?)?;
    m.add_function(wrap_pyfunction!(time_bucket, m)?)?;
    m.add_function(wrap_pyfunction!(round_score_naive, m)?)?;
    m.add_function(wrap_pyfunction!(round_score, m)?)?;
    Ok(())
}
