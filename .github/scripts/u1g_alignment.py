"""U1-G3: reviewed alignment and closure changes, exact source only."""
import ast
import collections
import hashlib
import json
import os
import pathlib
import subprocess

ROOT = pathlib.Path.cwd()
BASE = "a1dd08d0a82aa4dda6cc2b073d21555425c079b0"
PREFIX = "btc_eth_terminal/"
ZIP_ROWS = json.loads('[["btc_eth_terminal/backend/f5_predictive_diagnostics.py",63,true],["btc_eth_terminal/backend/f5_predictive_diagnostics.py",77,true],["btc_eth_terminal/backend/f5_predictive_diagnostics.py",79,true],["btc_eth_terminal/backend/f7_pnl_attribution.py",173,false],["btc_eth_terminal/backend/f7_pnl_attribution.py",188,false],["btc_eth_terminal/backend/h11_covariance.py",124,true],["btc_eth_terminal/backend/h12_rebalance.py",52,true],["btc_eth_terminal/backend/h12_rebalance.py",64,true],["btc_eth_terminal/scripts/f2_research_contract.py",28,false],["btc_eth_terminal/scripts/h11c_real_covariance_gate.py",71,true],["btc_eth_terminal/scripts/h11c_real_covariance_gate.py",76,true],["btc_eth_terminal/scripts/h11c_real_covariance_gate.py",193,true],["btc_eth_terminal/scripts/h12_portfolio_allocation.py",96,true],["btc_eth_terminal/scripts/h12_portfolio_allocation.py",99,true],["btc_eth_terminal/scripts/h12_portfolio_allocation.py",100,true],["btc_eth_terminal/scripts/h12_portfolio_allocation.py",153,true],["btc_eth_terminal/scripts/h1_f6_dataset_replay.py",65,true],["btc_eth_terminal/scripts/h1_streaming_parquet.py",151,true],["btc_eth_terminal/scripts/h2_native_benchmark.py",42,true],["btc_eth_terminal/scripts/h2_tardis_l2.py",259,true],["btc_eth_terminal/scripts/h4_cross_session_catalog.py",158,false],["btc_eth_terminal/scripts/h5_fincept_robustness.py",174,true],["btc_eth_terminal/scripts/h5_fincept_robustness.py",253,true],["btc_eth_terminal/scripts/h5_fincept_robustness.py",301,false],["btc_eth_terminal/scripts/h8_qualification.py",69,true],["btc_eth_terminal/scripts/h8_qualification.py",89,true],["btc_eth_terminal/tests/test_h11_covariance.py",24,true]]')


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


def read(path):
    return pathlib.Path(PREFIX + path).read_text()


def write(path, text):
    pathlib.Path(PREFIX + path).write_text(text)


def replace(path, old, new):
    text = read(path)
    if text.count(old) != 1:
        raise ValueError(f"PATCH_CONTEXT: {path}: {old}")
    write(path, text.replace(old, new))


def lint(path="."):
    r = subprocess.run(
        ["ruff", "check", "--output-format=json", path], capture_output=True, text=True
    )
    if r.returncode not in (0, 1):
        raise RuntimeError("RUFF_FAILED")
    return json.loads(r.stdout)


def local(d):
    return pathlib.Path(d["filename"]).resolve().relative_to(ROOT).as_posix()


def apply():
    assert git("rev-parse", "HEAD^") == BASE
    assert not git("status", "--porcelain")
    frozen = ".github/release-evidence/q14_candidate_source_git_blobs.json"
    pins = json.loads(pathlib.Path(frozen).read_text())["source_git_blobs"]
    vendor = [p for p in git("ls-files").splitlines()
              if p.startswith(PREFIX + "vendor/fincept/")]
    protected = {p: git("hash-object", p) for p in set(pins) | set(vendor) | {frozen}}
    before = lint()
    assert len(before) == 95
    found = sorted((local(d), d["location"]["row"]) for d in before if d["code"] == "B905")
    assert found == sorted((p, row) for p, row, _ in ZIP_ROWS)

    # Equal-length pairs must fail on mismatch; adjacent-window pairs deliberately
    # stop at the shorter sequence, preserving the existing mathematical definition.
    by_path = collections.defaultdict(list)
    for path, row, strict in ZIP_ROWS:
        by_path[path].append((row, strict))
    for path, rows in by_path.items():
        p = pathlib.Path(path)
        text = p.read_text()
        lines = text.splitlines(keepends=True)
        tree = ast.parse(text)
        offsets = [0]
        for line in lines:
            offsets.append(offsets[-1] + len(line.encode()))
        edits = []
        for row, strict in rows:
            calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
                     and isinstance(n.func, ast.Name) and n.func.id == "zip"
                     and n.lineno == row and not n.keywords]
            assert len(calls) == 1, (path, row)
            n = calls[0]
            offset = offsets[n.end_lineno - 1] + n.end_col_offset - 1
            edits.append((offset, b", strict=True" if strict else b", strict=False"))
        raw = text.encode()
        for offset, addition in sorted(edits, reverse=True):
            assert raw[offset:offset + 1] == b")"
            raw = raw[:offset] + addition + raw[offset:]
        p.write_bytes(raw)

    replace("backend/f5_predictive_diagnostics.py",
            "def corr(xs, ys):\n    if len(xs) < MIN_N:",
            "def corr(xs, ys):\n    if len(xs) != len(ys):\n        raise ValueError(\"CORRELATION_LENGTH_MISMATCH\")\n    if len(xs) < MIN_N:")
    replace("scripts/h10_feature_cache.py", "def emit(row):", "def emit(row, h=h):")
    replace("scripts/h10_real_cache_gate.py", "def projector(packets, product):",
            "def projector(packets, product, policy=policy, signals=signals):")
    replace("scripts/h10_real_cache_gate.py",
            "projector=lambda packets, product: simulate(",
            "projector=lambda packets, product, direct_signals=direct_signals, policy=policy, cash=cash: simulate(")
    replace("scripts/h11_real_risk_gate.py",
            "projector=lambda packets, product: simulate(",
            "projector=lambda packets, product, policy=policy: simulate(")
    replace("scripts/h11c_real_covariance_gate.py",
            "projector=lambda packets, product: simulate(",
            "projector=lambda packets, product, p=p: simulate(")
    replace("scripts/h12_real_allocation_gate.py",
            "projector=lambda packets, product: simulate(",
            "projector=lambda packets, product, budget=budget: simulate(")
    replace("scripts/h12ef_real_gate.py",
            "projector=lambda packets, product: project(packets, p),",
            "projector=lambda packets, product, p=p: project(packets, p),")
    replace("scripts/h9_real_portfolio_gate.py", "def projector(packets, product):",
            "def projector(packets, product, signals=signals):")

    # The discarded quantity must still be parsed: its validation can raise.
    replace("backend/h1_historical_contract.py",
            'p, q = units(u["price_level"]), units(u["new_quantity"])',
            'p = units(u["price_level"])\n                units(u["new_quantity"])')
    replace("scripts/h1_f6_real_gate.py", "receipt = convert(root, PIN, dest)",
            "convert(root, PIN, dest)")

    # Lambda factories are invoked synchronously, and keep their original body.
    for path in ("scripts/h11_real_risk_gate.py", "scripts/h11c_real_covariance_gate.py",
                 "scripts/h12_real_allocation_gate.py", "scripts/h9_real_portfolio_gate.py"):
        replace(path, "factory = lambda: read_independent(root, m)",
                "def factory():\n            return read_independent(root, m)")
    replace("tests/test_h10_feature_cache.py", "factory = lambda: read_independent(raw, m)",
            "def factory():\n                return read_independent(raw, m)")

    # Explicitly retain import-path initialization ahead of these imports.
    path = "tests/test_f2_research_contract.py"
    replace(path, "from base import metrics, robustness\n",
            "from base import metrics, robustness  # noqa: E402 (vendor path initialized above)\n")
    replace(path, "from f2_research_contract import (\n",
            "from f2_research_contract import (  # noqa: E402 (script path initialized above)\n")
    replace(path, "from world_quant_system.backtest.metrics import _sharpe_ratio\n",
            "from world_quant_system.backtest.metrics import _sharpe_ratio  # noqa: E402\n")

    # Rename the ambiguous local l only in its reviewed lexical region.
    import re
    path = "backend/f5_predictive_diagnostics.py"
    s = read(path)
    a = s.index('    for l in report["future_labels"]:')
    b = s.index('    need(seen ==', a)
    write(path, s[:a] + re.sub(r"\bl\b", "label", s[a:b]) + s[b:])
    path = "backend/h12_rebalance.py"
    s = read(path)
    a = s.index("    g, w, a, l, t = (")
    b = s.index('    need(p["method"]', a)
    write(path, s[:a] + re.sub(r"\bl\b", "latency", s[a:b]) + s[b:])
    path = "scripts/h1_streaming_parquet.py"
    replace(path, 'p, l, t = normalized(row, wire, pin, c["file"])',
            'p, levels, t = normalized(row, wire, pin, c["file"])')
    replace(path, "yield p, l, t", "yield p, levels, t")
    replace(path, "for p, l, t in rows(root, m, pin):",
            "for p, levels, t in rows(root, m, pin):")
    replace(path, '("l2", l), ("trades", t)', '("l2", levels), ("trades", t)')

    # B007: unused loop binding only, exact diagnostic position and name.
    for d in reversed(sorted((d for d in before if d["code"] == "B007"),
                             key=lambda d: (local(d), d["location"]["row"], d["location"]["column"]))):
        path = pathlib.Path(local(d))
        name = re.search(r"\x60([A-Za-z_]\w*)\x60", d["message"])[1]
        # Locate the original loop header by its variable name, avoiding stale row offsets.
        tree = ast.parse(path.read_text())
        matches = [n for n in ast.walk(tree) if isinstance(n, ast.For)
                   for q in ast.walk(n.target) if isinstance(q, ast.Name) and q.id == name]
        # Ruff is re-run below; ambiguous bindings are not changed automatically.
        if len(matches) != 1:
            continue
        q = next(q for q in ast.walk(matches[0].target) if isinstance(q, ast.Name) and q.id == name)
        lines = path.read_bytes().splitlines(keepends=True)
        i = q.lineno - 1
        assert lines[i][q.col_offset:q.end_col_offset] == name.encode()
        lines[i] = lines[i][:q.col_offset] + b"_" + lines[i][q.col_offset:]
        path.write_bytes(b"".join(lines))

    # Add direct negative tests without modifying existing fixtures.
    test = pathlib.Path(PREFIX + "tests/test_u1g_alignment.py")
    assert not test.exists()
    test.write_text("""import unittest

from f5_predictive_diagnostics import corr


class AlignmentTests(unittest.TestCase):
    def test_correlations_reject_mismatched_lengths(self):
        for x, y in (([1], []), (list(range(30)), list(range(29)))):
            with self.subTest(x=len(x), y=len(y)):
                with self.assertRaisesRegex(ValueError, "CORRELATION_LENGTH_MISMATCH"):
                    corr(x, y)

    def test_aligned_and_constant(self):
        values = list(range(30))
        self.assertAlmostEqual(corr(values, values), 1.0)
        self.assertIsNone(corr(values, [1] * 30))


if __name__ == "__main__":
    unittest.main()
""")

    # Safe lint fixes only on first-party residual targets. Never apply unsafe
    # fixes, never change protected files, never hide alignment diagnostics.
    allowed = {"F401", "I001", "UP017", "SIM117"}
    targets = sorted({local(d) for d in lint() if d["code"] in allowed
                      and local(d).startswith(PREFIX) and local(d) not in protected})
    for path in targets:
        subprocess.run(["ruff", "check", "--fix", "--no-unsafe-fixes",
                        "--select", ",".join(sorted(allowed)), path], check=False)
    changed = sorted(git("diff", "--name-only").splitlines())
    for path in changed + [str(test)]:
        assert path.startswith(PREFIX) and path not in protected
        subprocess.run(["ruff", "format", path], check=True)
    assert {p: git("hash-object", p) for p in protected} == protected
    after = lint()
    assert not any(d["code"] in ("B905", "B023") for d in after), after
    assert len(after) < len(before)
    out = pathlib.Path(os.environ["RUNNER_TEMP"]) / "u1g3"
    out.mkdir(exist_ok=True)
    # Include the new test in the exact reviewed patch before qualification.
    subprocess.run(["git", "add", "-N", str(test)], check=True)
    patch = subprocess.check_output(["git", "diff", "--binary"])
    (out / "format.patch").write_bytes(patch)
    receipt = {"schema":"u1g3_alignment_v1", "before":len(before), "after":len(after),
               "strict_equal_pairs":22, "intentional_adjacent_pairs":5,
               "closure_diagnostics_remaining":0, "protected_count":len(protected),
               "remaining_codes":dict(collections.Counter(d["code"] for d in after)),
               "changed":git("diff", "--name-only").splitlines(),
               "patch_sha256":hashlib.sha256(patch).hexdigest(),
               "release_approved":False}
    (out / "receipt.json").write_text(json.dumps(receipt, indent=2) + "\n")
    (out / "remaining.json").write_text(json.dumps(after, indent=2) + "\n")
    print(json.dumps(receipt, indent=2))
    for d in after:
        print(f'{d["code"]} {local(d)}:{d["location"]["row"]}: {d["message"]}')


if __name__ == "__main__":
    apply()
