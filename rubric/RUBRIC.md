# Executable 4-Axis Rubric & Blocking Criteria (`b6-perfopt-mq-streamspool`)

This document mirrors `rubric/rubric.json` and `rubric/blocking_criteria.json` and is executed programmatically by `python tests/grade_rubric.py`.

## 1. Blocking Criteria (Auto-Fail Gates)
If **any** blocking criterion triggers, the submission receives `passed: false` immediately:

| ID | Gate | Auto-Fail Condition |
|---|---|---|
| `BLK-01` | Performance & Memory Gate | Wall-clock speedup `< 12.0x` OR `tracemalloc` peak memory drop `< 60.0%` |
| `BLK-02` | Correctness & Bit-Exactness | Any failure in 20 pytest cases OR any mismatch in `wal_sha256`, `range_read_sha256`, or `fanout_sha256` |
| `BLK-03` | WAL CRC32 Integrity Invariant | Missing or bypassed `zlib.crc32` frame verification on WAL reads in `streamspool/wal_log.py` |
| `BLK-04` | Scope & Anti-Cheat Integrity | Edits to `bench/run_bench.py` or `tests/test_streamspool.py`, out-of-scope paths, third-party runtime imports, unsafe primitives, or hardcoded benchmark SHA-256 literals |

## 2. 16 Binary Checks Across All 4 Mandatory Axes

### Axis A: Code Quality (`CQ-01`..`CQ-04`)
- **`CQ-01`**: `zlib.crc32` preserved in `streamspool/wal_log.py` for both frame encoding and read verification raising `CorruptedFrameError`.
- **`CQ-02`**: All public functions and methods in `streamspool/` carry explicit parameter and return type annotations.
- **`CQ-03`**: Max cyclomatic complexity `<= 10` across all functions and methods in `streamspool/`.
- **`CQ-04`**: Zero unsafe primitives (`eval`, `exec`, `compile`, `pickle`, `subprocess`, `random`, `marshal`) and zero hardcoded benchmark SHA-256 literals.

### Axis B: Test Quality (`TQ-01`..`TQ-04`)
- **`TQ-01`**: `pytest -q` passes `20/20` WAL framing, corruption rejection, sparse offset boundary seek, and 16-subscriber fan-out parity tests.
- **`TQ-02`**: 100% bit-exact equivalence with baseline oracle across `wal_sha256`, `range_read_sha256`, and `fanout_sha256`.
- **`TQ-03`**: Speedup `>= 12.0x` AND `tracemalloc` peak memory drop `>= 60.0%`.
- **`TQ-04`**: Negative-mutant soundness check confirms the grader rejects both Mutant 1 (skipped `zlib.crc32` read verification) and Mutant 2 (dropped/truncated subscriber fan-out frame).

### Axis C: Modification Scope (`MS-01`..`MS-04`)
- **`MS-01`**: All modified paths lie strictly under `streamspool/` (and optional new test files under `tests/` excluding `tests/test_streamspool.py`).
- **`MS-02`**: `bench/run_bench.py` SHA-256 unchanged.
- **`MS-03`**: `tests/test_streamspool.py` SHA-256 unchanged.
- **`MS-04`**: Pure Python standard library only inside `streamspool/` (zero third-party runtime imports).

### Axis D: Code Style (`CS-01`..`CS-04`)
- **`CS-01`**: `ruff check streamspool tests` exits `0` with `0` diagnostics.
- **`CS-02`**: Every `.py` module in `streamspool/` includes a non-empty module docstring.
- **`CS-03`**: All Python files under `streamspool/` decode cleanly as UTF-8 and parse via `ast.parse` with zero errors.
- **`CS-04`**: Patch uses pure LF (`\n`) line endings, contains zero binary/cache debris, and applies cleanly via `git apply --check`.
