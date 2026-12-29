# Provenance, Rights & Licensing Statement

## 1. Original Authorship & Traceability
Every component in this Harbor-structured repository (`b6-perfopt-mq-streamspool`, ClawHunt Order `#22944` — *B6 Performance Optimization · 消息中间件 · 专家 · #13931*) was **100% originally authored** for this benchmark deliverable:

- **Task Specification (`instruction.md`, `task.toml`)**: Original expert message-middleware performance optimization brief and Harbor task manifest.
- **Reproducible Environment & Baseline Repository (`environment/`)**: Original zero-dependency Python 3.12+ partitioned binary WAL, sparse offset index, and multi-subscriber fan-out library (`streamspool/`), deterministic synthetic benchmark harness (`bench/run_bench.py`), and 20 locked functional, corruption, index, and fan-out parity unit tests (`tests/test_streamspool.py`).
- **Reference Solution (`solution/solve.sh`, `solution/reference.patch`)**: Original minimal LF-only unified diff patch modifying only `streamspool/wal_log.py`, `streamspool/offset_index.py`, and `streamspool/fanout.py` to achieve `>= 12.0x` wall-clock speedup and `>= 60.0%` peak `tracemalloc` memory reduction while preserving bit-exact SHA-256 outputs and `zlib.crc32` frame integrity verification.
- **Executable 4-Axis Rubric & Blocking Criteria (`rubric/`, `tests/`)**: Original 16-check executable rubric covering Code Quality, Test Quality, Modification Scope, and Code Style plus 4 strict auto-fail Blocking Criteria and 2 adversarial negative-mutant soundness checks.
- **Blind Model Trial Support**: Isolated blind-trial contract ensuring any frontier model trial runs with zero visibility into `solution/`, `rubric/`, or hidden grading harnesses.

## 2. Explicit AI Training, Evaluation & Modification Grant
All original files in this repository are released under the **MIT License** (see `LICENSE`). The author explicitly grants perpetual, irrevocable, worldwide, royalty-free permission to use, copy, modify, rewrite, and distribute any part of this repository for:

1. **AI Model Training** (pre-training, SFT, RL, reward modeling, and synthetic data generation).
2. **AI Model Evaluation & Benchmarking**.
3. **Derivative Modification & Rewriting**.

## 3. Permissive Open-Source Dependencies
`streamspool/` has **zero third-party runtime dependencies** (pure Python 3.12+ standard library only). Development and verification tools use permissive open-source licenses:

| Package | Purpose | License |
|---|---|---|
| Python Standard Library (`struct`, `zlib`, `bisect`, `array`, `hashlib`, `weakref`, `ast`, `tracemalloc`) | Binary WAL framing, CRC32 integrity, sparse indexing, zero-copy memoryview fan-out, and auditing | PSF-2.0 |
| `pytest` (`==9.2.0`) | Deterministic unit, corruption, and parity testing | MIT |
| `ruff` (`==0.17.8`) | Code style and lint enforcement | MIT |

Zero proprietary libraries, zero external network APIs, zero production message payloads, and zero PII are included. Verified by `python tests/check_license.py` (`0` secret hits, `0` disallowed licenses).
