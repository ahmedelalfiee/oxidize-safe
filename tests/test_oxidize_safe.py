import json
import sys
from pathlib import Path

import pytest


HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))

from oxidize_safe import pitfalls, swap  # noqa: E402
from oxidize_safe.check import outcome, render, run_check, same, write_lock  # noqa: E402
from oxidize_safe.cli import main  # noqa: E402
from oxidize_safe.record import load_cases, record_run  # noqa: E402
from oxidize_safe.strategies import for_function  # noqa: E402

import fixtures  # noqa: E402


# --- pitfall tagging ---------------------------------------------------------

def test_tags_find_nested_pitfalls():
    tags = pitfalls.tags_for(("café", [2**70], float("nan"), "", "x" * 200))
    assert {"non-ascii", "int-beyond-i64", "float-special", "empty", "long-sequence"} <= tags


def test_plain_ascii_has_no_tags():
    assert pitfalls.tags_for(("hello", 3, 1.25)) == set()


def test_bool_is_not_treated_as_big_int():
    assert "int-beyond-i64" not in pitfalls.tags_for((True,))


# --- equality ----------------------------------------------------------------

def test_same_is_strict_about_types_and_nan():
    assert same(("ok", float("nan")), ("ok", float("nan")))
    assert not same(("ok", 1), ("ok", 1.0))
    assert not same(("ok", 0.0), ("ok", -0.0))
    assert same(("raise", "ValueError"), ("raise", "ValueError"))
    assert not same(("raise", "ZeroDivisionError"), ("raise", "PanicException"))
    assert not same(("ok", 1), ("raise", "ValueError"))


def test_outcome_captures_exceptions():
    assert outcome(lambda: 1 / 0, ()) == ("raise", "ZeroDivisionError")


# --- strategies --------------------------------------------------------------

def test_untyped_functions_get_a_clear_error():
    with pytest.raises(TypeError, match="needs type hints"):
        for_function(fixtures.untyped)


# --- check: catches each class of bug, passes the correct port ----------------

def test_correct_port_passes():
    report = run_check("fixtures:ratio", "fixtures:ratio_correct", None, examples=200)
    assert report.passed and report.generated_total == 200


def test_byte_port_fails_on_non_ascii():
    report = run_check("fixtures:ratio", "fixtures:ratio_bytes", None, examples=500)
    assert not report.passed
    assert "non-ascii" in report.by_tag()


def test_missing_heuristic_fails_only_on_long_inputs():
    report = run_check("fixtures:ratio", "fixtures:ratio_no_autojunk", None, examples=300)
    assert not report.passed
    assert all("long-sequence" in m.tags for m in report.mismatches)


def test_i64_overflow_is_caught():
    report = run_check("fixtures:add", "fixtures:add_i64", None, examples=200)
    assert not report.passed
    assert "int-beyond-i64" in report.by_tag()


def test_recorded_cases_alone_miss_the_bug(tmp_path):
    """The point of the tool: real traffic passes, generated edge cases don't."""
    cases = tmp_path / "cases.jsonl"
    cases.write_text("\n".join(json.dumps({"args": [a, b], "result": fixtures.ratio(a, b)})
                               for a, b in [("instal", "install"), ("comit", "commit"), ("", "")]))
    report = run_check("fixtures:ratio", "fixtures:ratio_bytes", cases, examples=500)
    assert report.recorded_failed == 0 and report.recorded_total == 3
    assert report.generated_failed > 0


def test_truncating_division_is_caught_with_a_minimal_example():
    report = run_check("fixtures:bucket", "fixtures:bucket_truncating", None, examples=300)
    assert not report.passed
    m = report.minimal["negative-int"]
    assert m.tags == ["negative-int"]  # shrunk to an input with only this cause
    assert max(abs(x) for x in m.args) <= 2  # e.g. (1, -2) or (-1, 2)


def test_rust_panic_is_a_mismatch_not_a_crash():
    report = run_check("fixtures:bucket", "fixtures:bucket_panics", None, examples=300)
    assert not report.passed
    assert report.minimal["zero"].got == ("raise", "PanicException")


def test_round_half_to_even_is_caught():
    report = run_check("fixtures:round_score", "fixtures:round_half_away", None, examples=300)
    assert not report.passed
    assert report.minimal["half-float"].args == (0.5,)


def test_shrinking_can_be_turned_off():
    report = run_check("fixtures:bucket", "fixtures:bucket_truncating", None, examples=100, shrink=False)
    assert not report.passed and report.minimal == {}


def test_new_pitfall_tags():
    assert "negative-int" in pitfalls.tags_for((-3,))
    assert "zero" in pitfalls.tags_for((0,))
    assert "half-float" in pitfalls.tags_for((2.5,))
    assert "half-float" not in pitfalls.tags_for((2.0,))
    assert "float-beyond-i64" in pitfalls.tags_for((1e19,))


def test_untagged_mismatch_gets_a_shrunk_example():
    report = run_check("fixtures:slug", "fixtures:slug_no_underscore", None, examples=1000)
    assert not report.passed
    m = report.minimal["untagged"]
    assert m.tags == [] and "_" in m.args[0]


def test_one_cause_is_not_blamed_on_other_pitfalls():
    # A first port that only fails on i64 overflow. Inputs with zero or negative
    # numbers fail only when a big int is also present: the report must say so,
    # and an overflowing sum gets its own tag instead of "untagged".
    report = run_check("fixtures:chunk_sums", "fixtures:chunk_sums_i64", None, examples=300)
    assert not report.passed
    assert "untagged" not in report.by_tag()
    assert {"int-beyond-i64", "result-beyond-i64"} <= report.alone
    assert "zero" not in report.alone and "negative-int" not in report.alone
    text = render(report)
    assert "only fails together with" in text
    assert "python ok / rust OverflowError" in text and "PanicException" not in text


def test_rust_unicode_rules_are_caught_and_each_fails_alone():
    report = run_check("fixtures:initials", "fixtures:initials_rust_like", None, examples=500)
    assert not report.passed
    assert {"py-whitespace", "unicode-tables"} <= report.alone
    assert any(c in "\x1c\x1d\x1e\x1f" for c in report.minimal["py-whitespace"].args[0])


def test_implied_tags_still_count_as_alone():
    assert pitfalls.tags_for(("\u019b",)) == {"non-ascii", "unicode-tables"}
    assert pitfalls.IMPLIES["unicode-tables"] == {"non-ascii"}


def test_seed_changes_the_cases():
    a = run_check("fixtures:ratio", "fixtures:ratio_correct", None, examples=100)
    b = run_check("fixtures:ratio", "fixtures:ratio_correct", None, examples=100, seed=5)
    assert a.passed and b.passed and a.tag_coverage != b.tag_coverage


def test_bench_without_cases_uses_generated_inputs(capsys):
    assert main(["--path", str(HERE), "bench", "fixtures:bucket", "fixtures:bucket", "--repeat", "1"]) == 0
    out = capsys.readouterr().out
    assert "generated calls" in out and "real workload" in out


def test_missing_cases_file_is_a_clean_error(tmp_path):
    with pytest.raises(SystemExit):
        main(["--path", str(HERE), "check", "fixtures:ratio", "fixtures:ratio_correct",
              "--cases", str(tmp_path / "nope.jsonl")])


def test_json_report_has_examples_with_reasons(tmp_path):
    out = tmp_path / "r.json"
    main(["--path", str(HERE), "check", "fixtures:bucket", "fixtures:bucket_truncating",
          "--examples", "200", "--json", str(out), "--no-lock"])
    ex = json.loads(out.read_text())["examples"]["negative-int"]
    assert ex["why"] and ex["fails_alone"] and ex["python"] == "2"


# --- init --------------------------------------------------------------------

def test_init_scaffolds_a_crate(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert main(["--path", str(HERE), "init", "fixtures:typed_pair"]) == 0
    crate = tmp_path / "typed-pair-rs"  # dash, so the folder can't shadow the module
    lib = (crate / "src" / "lib.rs").read_text()
    assert "pub fn typed_pair(xs: Vec<String>, k: i64, f: f64, flag: bool, b: &[u8]) -> PyResult<(i64, String)>" in lib
    assert "fn typed_pair_rs(" in lib and "def typed_pair" in lib
    assert "round_ties_even" in lib  # float pitfalls are listed
    assert 'module-name = "typed_pair_rs"' in (crate / "pyproject.toml").read_text()
    assert "typed_pair_rs:typed_pair" in capsys.readouterr().out
    with pytest.raises(FileExistsError):
        main(["--path", str(HERE), "init", "fixtures:typed_pair"])


def test_init_needs_type_hints(tmp_path):
    with pytest.raises(TypeError, match="needs type hints"):
        main(["--path", str(HERE), "init", "fixtures:untyped", "--out", str(tmp_path / "x")])


def test_lock_sees_a_rebuilt_package(tmp_path, monkeypatch):
    # maturin installs a port as a package: an unchanging __init__.py next to
    # the compiled library. A rebuild must invalidate the lock.
    pkg = tmp_path / "fakeport"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("from .impl import f\n")
    (pkg / "impl.py").write_text("def f(x: int) -> int:\n    return x\n")
    (tmp_path / "orig.py").write_text("def f(x: int) -> int:\n    return x\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    lock = tmp_path / "lock.json"
    report = run_check("orig:f", "fakeport:f", None, examples=50)
    assert report.passed
    write_lock(report, lock)
    import orig
    assert swap(orig.f, "fakeport:f", lock_path=lock) is not orig.f

    (pkg / "impl.py").write_text("def f(x: int) -> int:\n    return x + 1\n")  # "rebuild"
    with pytest.warns(UserWarning):
        assert swap(orig.f, "fakeport:f", lock_path=lock) is orig.f


# --- record ------------------------------------------------------------------

def test_record_captures_distinct_calls(tmp_path):
    script = tmp_path / "run.py"
    script.write_text("import fixtures\nfor w in ['a', 'b', 'a']:\n    fixtures.ratio(w, 'abc')\n")
    out = tmp_path / "cases.jsonl"
    n = record_run("fixtures:ratio", str(script), out)
    cases = load_cases(out)
    assert n == 2 and [c["args"][0] for c in cases] == ["a", "b"]
    assert fixtures.ratio.__name__ == "ratio"  # original restored


# --- swap --------------------------------------------------------------------

def test_swap_falls_back_without_lock(tmp_path):
    with pytest.warns(UserWarning, match="no lock file"):
        f = swap(fixtures.ratio, "fixtures:ratio_correct", tmp_path / "lock.json")
    assert f is fixtures.ratio


def test_swap_uses_port_only_after_passing_check(tmp_path):
    lock = tmp_path / "lock.json"
    write_lock(run_check("fixtures:ratio", "fixtures:ratio_correct", None, examples=50), lock)
    assert swap(fixtures.ratio, "fixtures:ratio_correct", lock) is fixtures.ratio_correct


def test_swap_refuses_failed_port(tmp_path):
    lock = tmp_path / "lock.json"
    write_lock(run_check("fixtures:bucket", "fixtures:bucket_truncating", None, examples=100), lock)
    with pytest.warns(UserWarning, match="last check failed"):
        assert swap(fixtures.bucket, "fixtures:bucket_truncating", lock) is fixtures.bucket


def test_swap_refuses_changed_build(tmp_path):
    lock = tmp_path / "lock.json"
    write_lock(run_check("fixtures:ratio", "fixtures:ratio_correct", None, examples=50), lock)
    data = json.loads(lock.read_text())
    data["fixtures:ratio_correct"]["sha256"] = "0" * 64
    lock.write_text(json.dumps(data))
    with pytest.warns(UserWarning, match="changed since"):
        assert swap(fixtures.ratio, "fixtures:ratio_correct", lock) is fixtures.ratio


# --- CLI ---------------------------------------------------------------------

def test_cli_exit_codes(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main(["--path", str(HERE), "check", "fixtures:ratio", "fixtures:ratio_correct", "--examples", "50"]) == 0
    assert main(["--path", str(HERE), "check", "fixtures:bucket", "fixtures:bucket_truncating", "--examples", "100"]) == 1
    assert "FAIL" in capsys.readouterr().out
    assert (tmp_path / ".oxidize-safe" / "lock.json").exists()


# --- the real Rust demo (skipped if it isn't built) ------------------------------

def test_rust_demo_if_built():
    demo = HERE.parent / "examples" / "difflib_ratio"
    sys.path.insert(0, str(demo))
    sys.modules.pop("original", None)  # the numeric demo also has an `original` module
    pytest.importorskip("difflib_rs")
    assert run_check("original:ratio", "difflib_rs:ratio", None, examples=300).passed
    naive = run_check("original:ratio", "difflib_rs:ratio_naive", None, examples=300)
    assert {"non-ascii", "long-sequence"} <= set(naive.by_tag())


def test_numeric_rust_demo_if_built():
    demo = HERE.parent / "examples" / "numeric"
    sys.path.insert(0, str(demo))
    sys.modules.pop("original", None)  # the difflib demo also has an `original` module
    pytest.importorskip("numeric_rs")
    assert run_check("original:time_bucket", "numeric_rs:time_bucket", None, examples=300).passed
    assert run_check("original:round_score", "numeric_rs:round_score", None, examples=300).passed
    for bad in ("time_bucket_naive", "time_bucket_euclid"):
        assert not run_check("original:time_bucket", f"numeric_rs:{bad}", None, examples=300).passed
    assert not run_check("original:round_score", "numeric_rs:round_score_naive", None, examples=300).passed
