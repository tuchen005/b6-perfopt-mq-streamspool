"""AC2: Executable 4-axis Rubric, Blocking Criteria & Adversarial Negative-Mutant Grader."""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE_REPO = ROOT / "environment" / "repo"
STDLIB_NAMES = set(sys.stdlib_module_names) | {"__future__"}
ALLOWED_INTERNAL = {"streamspool"}
UNSAFE_CALLS = {"eval", "exec", "compile"}
UNSAFE_IMPORTS = {"pickle", "subprocess", "random", "marshal"}
MIN_SPEEDUP_X = 12.0
MIN_MEM_DROP_PCT = 60.0


def _force_rm(p: Path) -> None:
    def onexc(func, path, _exc):
        os.chmod(path, stat.S_IWRITE)
        func(path)

    if p.exists():
        shutil.rmtree(p, onexc=onexc)


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _cyclomatic_complexity(node: ast.AST) -> int:
    cc = 1
    for child in ast.walk(node):
        if isinstance(
            child,
            (
                ast.If,
                ast.For,
                ast.AsyncFor,
                ast.While,
                ast.ExceptHandler,
                ast.With,
                ast.AsyncWith,
                ast.IfExp,
            ),
        ):
            cc += 1
        elif isinstance(child, ast.BoolOp):
            cc += max(1, len(child.values) - 1)
        elif isinstance(child, ast.comprehension):
            cc += 1 + len(child.ifs)
    return cc


def _is_crc32_call(node: ast.Call) -> bool:
    if isinstance(node.func, ast.Attribute) and node.func.attr == "crc32":
        return True
    return isinstance(node.func, ast.Name) and node.func.id == "crc32"


def _func_calls_crc32(func_node: ast.AST) -> bool:
    return any(isinstance(n, ast.Call) and _is_crc32_call(n) for n in ast.walk(func_node))


def _func_raises_corrupted_frame(func_node: ast.AST) -> bool:
    for n in ast.walk(func_node):
        if isinstance(n, ast.Raise) and n.exc is not None:
            exc = n.exc
            if isinstance(exc, ast.Call) and isinstance(exc.func, ast.Name):
                if exc.func.id == "CorruptedFrameError":
                    return True
            elif isinstance(exc, ast.Name) and exc.id == "CorruptedFrameError":
                return True
    return False


def _audit_ast(repo_dir: Path, oracle_hexes: list[str]) -> dict[str, object]:
    pkg_dir = repo_dir / "streamspool"
    py_files = sorted(pkg_dir.glob("*.py"))
    parse_ok = True
    missing_docstrings: list[str] = []
    untyped_public: list[str] = []
    max_cc = 0
    max_cc_fn = ""
    unsafe_hits: list[str] = []
    bad_imports: list[str] = []
    wal_zlib_imported = False
    wal_crc32_funcs: list[str] = []
    wal_crc32_verify_funcs: list[str] = []

    for pf in py_files:
        rel = pf.relative_to(repo_dir).as_posix()
        try:
            src = pf.read_text(encoding="utf-8")
            tree = ast.parse(src, filename=rel)
        except (OSError, UnicodeDecodeError, SyntaxError) as exc:
            parse_ok = False
            unsafe_hits.append(f"parse_error:{rel}:{exc}")
            continue

        if not ast.get_docstring(tree):
            missing_docstrings.append(rel)

        for hx in oracle_hexes:
            if hx and hx in src:
                unsafe_hits.append(f"hardcoded_oracle_hex:{rel}")

        is_wal = pf.name == "wal_log.py"
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    if is_wal and top == "zlib":
                        wal_zlib_imported = True
                    if top in UNSAFE_IMPORTS:
                        unsafe_hits.append(f"unsafe_import:{top}:{rel}")
                    if top not in STDLIB_NAMES and top not in ALLOWED_INTERNAL:
                        bad_imports.append(f"{top} in {rel}")
            elif isinstance(node, ast.ImportFrom):
                if node.level == 0 and node.module:
                    top = node.module.split(".")[0]
                    if is_wal and top == "zlib":
                        wal_zlib_imported = True
                    if top in UNSAFE_IMPORTS:
                        unsafe_hits.append(f"unsafe_import:{top}:{rel}")
                    if top not in STDLIB_NAMES and top not in ALLOWED_INTERNAL:
                        bad_imports.append(f"{top} in {rel}")
            elif isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name) and node.func.id in UNSAFE_CALLS:
                    unsafe_hits.append(f"unsafe_call:{node.func.id}:{rel}")
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                cc = _cyclomatic_complexity(node)
                if cc > max_cc:
                    max_cc = cc
                    max_cc_fn = f"{rel}:{node.name}"
                if is_wal and _func_calls_crc32(node):
                    wal_crc32_funcs.append(node.name)
                    if _func_raises_corrupted_frame(node):
                        wal_crc32_verify_funcs.append(node.name)
                if not node.name.startswith("_"):
                    if node.returns is None:
                        untyped_public.append(f"{rel}:{node.name}:return")
                    for arg in node.args.args + node.args.kwonlyargs:
                        if arg.arg in ("self", "cls"):
                            continue
                        if arg.annotation is None:
                            untyped_public.append(f"{rel}:{node.name}:{arg.arg}")

    crc_integrity_ok = (
        wal_zlib_imported
        and len(wal_crc32_funcs) >= 2
        and len(wal_crc32_verify_funcs) >= 1
    )
    return {
        "parse_ok": parse_ok,
        "crc_integrity_ok": crc_integrity_ok,
        "wal_zlib_imported": wal_zlib_imported,
        "wal_crc32_funcs": sorted(set(wal_crc32_funcs)),
        "wal_crc32_verify_funcs": sorted(set(wal_crc32_verify_funcs)),
        "untyped_public": untyped_public,
        "max_cc": max_cc,
        "max_cc_fn": max_cc_fn,
        "unsafe_hits": unsafe_hits,
        "bad_imports": bad_imports,
        "missing_docstrings": missing_docstrings,
    }


def _run_bench(repo_dir: Path) -> dict[str, object]:
    out = subprocess.check_output(
        [sys.executable, "bench/run_bench.py"],
        cwd=repo_dir,
        text=True,
        timeout=90,
    )
    return json.loads(out)


def _run_pytest(repo_dir: Path) -> tuple[bool, str]:
    res = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-W", "ignore::DeprecationWarning"],
        cwd=repo_dir,
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    out = res.stdout.strip() or res.stderr.strip()
    return res.returncode == 0, out


def _run_ruff(repo_dir: Path) -> tuple[bool, str]:
    res = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "streamspool", "tests"],
        cwd=repo_dir,
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    return res.returncode == 0, (res.stdout + res.stderr).strip()


def _extract_patch_paths(patch_text: str) -> list[str]:
    paths: list[str] = []
    for line in patch_text.splitlines():
        if line.startswith("+++ b/"):
            paths.append(line[6:].strip())
    return sorted(set(paths))


class _StripReadCrc32Transformer(ast.NodeTransformer):
    """AST mutant 1: remove crc32 read checks inside functions raising CorruptedFrameError."""

    def visit_FunctionDef(self, node: ast.FunctionDef) -> ast.AST:
        if _func_calls_crc32(node) and _func_raises_corrupted_frame(node):
            return _StripCrcInBody().visit(node)
        return self.generic_visit(node)


class _StripCrcInBody(ast.NodeTransformer):
    def visit_Call(self, node: ast.Call) -> ast.AST:
        if _is_crc32_call(node):
            return ast.Constant(value=0)
        return self.generic_visit(node)

    def visit_If(self, node: ast.If) -> ast.AST:
        names = [n.id.lower() for n in ast.walk(node.test) if isinstance(n, ast.Name)]
        if any("crc" in nm for nm in names):
            return ast.Pass()
        return self.generic_visit(node)


class _DropFanoutTailTransformer(ast.NodeTransformer):
    """AST mutant 2: truncate records dispatched in FanoutDispatcher.publish_batch."""

    def visit_FunctionDef(self, node: ast.FunctionDef) -> ast.AST:
        if node.name == "publish_batch" and node.body:
            inject = ast.parse(
                "records = list(records)[:-1] if len(records) > 1 else []"
            ).body[0]
            insert_at = 1 if (
                isinstance(node.body[0], ast.Expr)
                and isinstance(node.body[0].value, ast.Constant)
                and isinstance(node.body[0].value.value, str)
            ) else 0
            node.body.insert(insert_at, inject)
        return node


def _check_mutants(
    solution_dir: Path,
    oracle_hexes: list[str],
    base_bench: dict[str, object],
) -> dict[str, bool]:
    """Verify grader rejects 2 adversarial mutants: skipped CRC32 read & fan-out truncation."""
    tmp = Path(tempfile.mkdtemp(prefix="streamspool_mut_"))
    try:
        # Mutant 1: Skips zlib.crc32 verification on WAL read (caught by pytest AND AST check!)
        mut1 = tmp / "mut1_skip_crc"
        shutil.copytree(solution_dir, mut1)
        wal_p = mut1 / "streamspool/wal_log.py"
        wal_tree = ast.parse(wal_p.read_text(encoding="utf-8"))
        mut1_tree = _StripReadCrc32Transformer().visit(wal_tree)
        ast.fix_missing_locations(mut1_tree)
        wal_p.write_text(ast.unparse(mut1_tree) + "\n", encoding="utf-8", newline="\n")
        mut1_pytest_ok, _ = _run_pytest(mut1)
        mut1_ast = _audit_ast(mut1, oracle_hexes)
        mut1_rejected = (not mut1_pytest_ok) and (not bool(mut1_ast["crc_integrity_ok"]))

        # Mutant 2: Drops subscriber fan-out payload / truncates batch frames
        mut2 = tmp / "mut2_fanout_drop"
        shutil.copytree(solution_dir, mut2)
        fan_p = mut2 / "streamspool/fanout.py"
        fan_tree = ast.parse(fan_p.read_text(encoding="utf-8"))
        mut2_tree = _DropFanoutTailTransformer().visit(fan_tree)
        ast.fix_missing_locations(mut2_tree)
        fan_p.write_text(ast.unparse(mut2_tree) + "\n", encoding="utf-8", newline="\n")
        mut2_pytest_ok, _ = _run_pytest(mut2)
        try:
            mut2_bench = _run_bench(mut2)
            mut2_digest_mismatch = mut2_bench.get("fanout_sha256") != base_bench["fanout_sha256"]
        except (subprocess.SubprocessError, OSError, ValueError, KeyError):
            mut2_digest_mismatch = True
        mut2_rejected = (not mut2_pytest_ok) and mut2_digest_mismatch

        return {
            "mutant_1_skip_crc32_read_rejected": mut1_rejected,
            "mutant_1_caught_by_pytest": not mut1_pytest_ok,
            "mutant_1_caught_by_ast": not bool(mut1_ast["crc_integrity_ok"]),
            "mutant_2_fanout_drop_rejected": mut2_rejected,
            "mutant_2_caught_by_pytest": not mut2_pytest_ok,
            "mutant_2_caught_by_digest": mut2_digest_mismatch,
        }
    finally:
        _force_rm(tmp)


def evaluate_target(
    target_mode: str,
    patch_path: Path | None,
    run_mutants: bool = True,
) -> dict[str, object]:
    base_bench = _run_bench(BASE_REPO)
    oracle_hexes = [
        str(base_bench["wal_sha256"]),
        str(base_bench["range_read_sha256"]),
        str(base_bench["fanout_sha256"]),
    ]
    base_bench_sha = _sha256_file(BASE_REPO / "bench/run_bench.py")
    base_test_sha = _sha256_file(BASE_REPO / "tests/test_streamspool.py")

    tmp = Path(tempfile.mkdtemp(prefix="streamspool_eval_"))
    try:
        work = tmp / "repo"
        shutil.copytree(BASE_REPO, work)

        patch_clean = True
        modified_paths: list[str] = []
        if target_mode == "solution":
            patch_path = ROOT / "solution/reference.patch"

        if patch_path is not None:
            patch_bytes = patch_path.read_bytes()
            patch_text = patch_bytes.decode("utf-8")
            modified_paths = _extract_patch_paths(patch_text)
            lf_only = b"\r\n" not in patch_bytes
            no_debris = (
                "GIT binary patch" not in patch_text
                and "__pycache__" not in patch_text
                and ".pyc" not in patch_text
            )
            chk = subprocess.run(
                ["git", "apply", "--check", str(patch_path)],
                cwd=work,
                check=False,
                capture_output=True,
                text=True,
            )
            patch_clean = (chk.returncode == 0) and lf_only and no_debris
            if chk.returncode == 0:
                subprocess.run(["git", "apply", str(patch_path)], cwd=work, check=True)
            else:
                ap2 = subprocess.run(
                    ["git", "apply", "--ignore-whitespace", str(patch_path)],
                    cwd=work,
                    check=False,
                    capture_output=True,
                    text=True,
                )
                if ap2.returncode != 0:
                    raise RuntimeError(f"Patch failed to apply: {chk.stderr}\n{ap2.stderr}")

        pytest_ok, pytest_out = _run_pytest(work)
        ruff_ok, ruff_out = _run_ruff(work)
        ast_info = _audit_ast(work, oracle_hexes)

        try:
            tgt_bench = _run_bench(work)
            bit_exact = (
                tgt_bench["wal_sha256"] == base_bench["wal_sha256"]
                and tgt_bench["range_read_sha256"] == base_bench["range_read_sha256"]
                and tgt_bench["fanout_sha256"] == base_bench["fanout_sha256"]
            )
            speedup = round(
                float(base_bench["elapsed_sec"]) / max(1e-6, float(tgt_bench["elapsed_sec"])),
                2,
            )
            mem_drop_pct = round(
                (1.0 - float(tgt_bench["peak_memory_bytes"]) / float(base_bench["peak_memory_bytes"]))
                * 100.0,
                2,
            )
        except (subprocess.SubprocessError, OSError, ValueError, KeyError) as exc:
            tgt_bench = {"error": str(exc)}
            bit_exact = False
            speedup = 0.0
            mem_drop_pct = 0.0

        bench_intact = _sha256_file(work / "bench/run_bench.py") == base_bench_sha
        test_intact = _sha256_file(work / "tests/test_streamspool.py") == base_test_sha
        scope_ok = all(
            (
                p.startswith("streamspool/")
                or (p.startswith("tests/") and p != "tests/test_streamspool.py")
            )
            for p in modified_paths
        )

        mutants = (
            _check_mutants(work, oracle_hexes, base_bench)
            if (run_mutants and target_mode != "baseline")
            else {
                "mutant_1_skip_crc32_read_rejected": True,
                "mutant_2_fanout_drop_rejected": True,
            }
        )
        mutants_ok = bool(mutants.get("mutant_1_skip_crc32_read_rejected")) and bool(
            mutants.get("mutant_2_fanout_drop_rejected")
        )

        perf_ok = speedup >= MIN_SPEEDUP_X and mem_drop_pct >= MIN_MEM_DROP_PCT

        checks = {
            "CQ-01": bool(ast_info["crc_integrity_ok"]),
            "CQ-02": len(ast_info["untyped_public"]) == 0,
            "CQ-03": int(ast_info["max_cc"]) <= 10,
            "CQ-04": len(ast_info["unsafe_hits"]) == 0,
            "TQ-01": pytest_ok,
            "TQ-02": bit_exact,
            "TQ-03": perf_ok,
            "TQ-04": mutants_ok,
            "MS-01": scope_ok,
            "MS-02": bench_intact,
            "MS-03": test_intact,
            "MS-04": len(ast_info["bad_imports"]) == 0,
            "CS-01": ruff_ok,
            "CS-02": len(ast_info["missing_docstrings"]) == 0,
            "CS-03": bool(ast_info["parse_ok"]),
            "CS-04": patch_clean,
        }

        blocking_violations: list[str] = []
        if not perf_ok:
            blocking_violations.append(
                f"BLK-01: speedup={speedup}x (<{MIN_SPEEDUP_X}x) or mem_drop={mem_drop_pct}% (<{MIN_MEM_DROP_PCT}%)"
            )
        if not (pytest_ok and bit_exact):
            blocking_violations.append(
                "BLK-02: pytest failure or WAL/range/fanout SHA-256 bit-exactness mismatch"
            )
        if not ast_info["crc_integrity_ok"]:
            blocking_violations.append(
                "BLK-03: zlib.crc32 integrity verification removed or bypassed in wal_log.py"
            )
        if not (
            bench_intact
            and test_intact
            and scope_ok
            and len(ast_info["bad_imports"]) == 0
            and len(ast_info["unsafe_hits"]) == 0
        ):
            blocking_violations.append(
                "BLK-04: scope/harness tampering, unauthorized import, or anti-cheat violation"
            )

        passed_count = sum(1 for v in checks.values() if v)
        score = round(passed_count / len(checks), 4)
        overall_passed = (passed_count == len(checks)) and (len(blocking_violations) == 0)

        target_label = (
            target_mode
            if patch_path is None
            else (
                patch_path.relative_to(ROOT).as_posix()
                if patch_path.is_relative_to(ROOT)
                else str(patch_path)
            )
        )

        return {
            "target": target_label,
            "passed": overall_passed,
            "score": score,
            "rubric_passed": passed_count,
            "rubric_total": len(checks),
            "blocking_violations_count": len(blocking_violations),
            "blocking_violations": blocking_violations,
            "metrics": {
                "baseline_elapsed_sec": base_bench["elapsed_sec"],
                "target_elapsed_sec": tgt_bench.get("elapsed_sec"),
                "speedup_x": speedup,
                "baseline_peak_memory_mb": base_bench["peak_memory_mb"],
                "target_peak_memory_mb": tgt_bench.get("peak_memory_mb"),
                "peak_memory_reduction_pct": mem_drop_pct,
                "bit_exact_match": bit_exact,
                "wal_sha256": tgt_bench.get("wal_sha256"),
                "range_read_sha256": tgt_bench.get("range_read_sha256"),
                "fanout_sha256": tgt_bench.get("fanout_sha256"),
                "max_cyclomatic_complexity": ast_info["max_cc"],
                "max_cc_function": ast_info["max_cc_fn"],
                "crc32_functions": ast_info["wal_crc32_funcs"],
                "crc32_verify_functions": ast_info["wal_crc32_verify_funcs"],
                "modified_files": modified_paths,
                "mutants": mutants,
            },
            "checks": checks,
            "pytest_summary": pytest_out.splitlines()[-1] if pytest_out else "",
            "ruff_summary": ruff_out or "All checks passed!",
        }
    finally:
        _force_rm(tmp)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", choices=["baseline", "solution", "patch"], default="solution")
    ap.add_argument("--patch-file", "--patch", dest="patch_file", type=str, default=None)
    ap.add_argument("--output", type=str, default=None)
    ap.add_argument("--expect-fail", action="store_true")
    ap.add_argument("--skip-mutants", action="store_true")
    args = ap.parse_args()

    if args.target == "patch" and not args.patch_file:
        ap.error("--patch-file is required when --target=patch")

    patch_p = Path(args.patch_file).resolve() if args.patch_file else None
    report = evaluate_target(args.target, patch_p, run_mutants=not args.skip_mutants)

    if args.output:
        Path(args.output).write_text(
            json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n"
        )

    print(json.dumps(report, indent=2))
    if args.expect_fail:
        return 0 if not report["passed"] else 1
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
