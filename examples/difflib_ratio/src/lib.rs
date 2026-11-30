//! Rust ports of `difflib.SequenceMatcher(None, a, b).ratio()`.
//!
//! Two versions live here on purpose:
//!
//! * `ratio_naive` is the port a coding agent typically writes first. It works on
//!   bytes and skips difflib's "autojunk" heuristic. It agrees with Python on
//!   short ASCII strings, which is exactly what most recorded runs contain.
//! * `ratio` is the faithful port. It works on Unicode code points (as Python
//!   strings do) and applies autojunk for sequences of 200+ items.
//!
//! oxidize-safe's job is to tell these two apart before either ships.

use pyo3::prelude::*;
use std::collections::{HashMap, HashSet};
use std::hash::Hash;

/// Index of every position each element appears at in `b`, minus "popular"
/// elements when autojunk applies (CPython `SequenceMatcher.__chain_b`).
fn chain_b<T: Copy + Eq + Hash>(b: &[T], autojunk: bool) -> HashMap<T, Vec<usize>> {
    let mut b2j: HashMap<T, Vec<usize>> = HashMap::new();
    for (i, &elt) in b.iter().enumerate() {
        b2j.entry(elt).or_default().push(i);
    }
    let n = b.len();
    if autojunk && n >= 200 {
        let ntest = n / 100 + 1;
        let popular: HashSet<T> = b2j
            .iter()
            .filter(|(_, idxs)| idxs.len() > ntest)
            .map(|(&elt, _)| elt)
            .collect();
        for elt in popular {
            b2j.remove(&elt);
        }
    }
    b2j
}

/// Longest matching block in a[alo..ahi] and b[blo..bhi]
/// (CPython `find_longest_match` with no isjunk function).
fn find_longest_match<T: Copy + Eq + Hash>(
    a: &[T],
    b: &[T],
    b2j: &HashMap<T, Vec<usize>>,
    alo: usize,
    ahi: usize,
    blo: usize,
    bhi: usize,
) -> (usize, usize, usize) {
    let (mut besti, mut bestj, mut bestsize) = (alo, blo, 0usize);
    // CPython keeps `j2len` in a dict that it rebuilds for every i. Here it is two
    // dense arrays (indexed by j + 1, so j - 1 never underflows) plus the list of
    // slots touched last round, which we zero instead of reallocating.
    let mut j2len = vec![0usize; b.len() + 1];
    let mut newj2len = vec![0usize; b.len() + 1];
    let mut touched: Vec<usize> = Vec::new();
    let mut new_touched: Vec<usize> = Vec::new();
    for (i, ai) in a.iter().enumerate().take(ahi).skip(alo) {
        if let Some(js) = b2j.get(ai) {
            for &j in js {
                if j < blo {
                    continue;
                }
                if j >= bhi {
                    break;
                }
                let k = j2len[j] + 1; // j2len[j] holds the run length ending at j - 1
                newj2len[j + 1] = k;
                new_touched.push(j + 1);
                if k > bestsize {
                    besti = i + 1 - k;
                    bestj = j + 1 - k;
                    bestsize = k;
                }
            }
        }
        for &t in &touched {
            j2len[t] = 0;
        }
        std::mem::swap(&mut j2len, &mut newj2len);
        std::mem::swap(&mut touched, &mut new_touched);
        new_touched.clear();
    }
    // Extend the match over equal elements on both sides. With no isjunk
    // function nothing is junk; popular elements can still be extended over.
    while besti > alo && bestj > blo && a[besti - 1] == b[bestj - 1] {
        besti -= 1;
        bestj -= 1;
        bestsize += 1;
    }
    while besti + bestsize < ahi && bestj + bestsize < bhi && a[besti + bestsize] == b[bestj + bestsize] {
        bestsize += 1;
    }
    (besti, bestj, bestsize)
}

/// Total size of all matching blocks (CPython `get_matching_blocks`).
fn matching_total<T: Copy + Eq + Hash>(a: &[T], b: &[T], autojunk: bool) -> usize {
    let b2j = chain_b(b, autojunk);
    let mut queue = vec![(0usize, a.len(), 0usize, b.len())];
    let mut total = 0usize;
    while let Some((alo, ahi, blo, bhi)) = queue.pop() {
        let (i, j, k) = find_longest_match(a, b, &b2j, alo, ahi, blo, bhi);
        if k > 0 {
            total += k;
            if alo < i && blo < j {
                queue.push((alo, i, blo, j));
            }
            if i + k < ahi && j + k < bhi {
                queue.push((i + k, ahi, j + k, bhi));
            }
        }
    }
    total
}

fn ratio_of(matches: usize, length: usize) -> f64 {
    if length == 0 {
        1.0
    } else {
        2.0 * matches as f64 / length as f64
    }
}

/// First-draft port: bytes, no autojunk.
#[pyfunction]
fn ratio_naive(a: &str, b: &str) -> f64 {
    let (a, b) = (a.as_bytes(), b.as_bytes());
    ratio_of(matching_total(a, b, false), a.len() + b.len())
}

/// Faithful port: Unicode code points, autojunk on.
#[pyfunction]
fn ratio(a: &str, b: &str) -> f64 {
    let a: Vec<char> = a.chars().collect();
    let b: Vec<char> = b.chars().collect();
    ratio_of(matching_total(&a, &b, true), a.len() + b.len())
}

#[pymodule]
fn difflib_rs(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(ratio_naive, m)?)?;
    m.add_function(wrap_pyfunction!(ratio, m)?)?;
    Ok(())
}
