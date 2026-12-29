# StreamSpool — B6 Message Middleware Performance Optimization Benchmark (`#22944`)

> **ClawHunt Order `#22944`** · Category: **B6 Performance Optimization · 消息中间件 · 专家 · #13931**

## 1. Overview
This Harbor-structured repository delivers a complete, 100% original, offline-reproducible expert benchmark task for **high-throughput message middleware performance & memory engineering**:

- **Domain**: Pure Python 3.12+ stdlib message middleware library (`streamspool/`) implementing:
  1. **Partitioned Binary WAL Framing (`streamspool/wal_log.py`)**: `MAGIC = b"SPWL"`, big-endian `!4sQII` header (`magic`, `offset`, `payload_len`, `zlib.crc32(payload) & 0xFFFFFFFF`), strict `CorruptedFrameError` rejection on bad magic, truncated frames, or single-bit corruption.
  2. **Sparse Offset Index & Range Reader (`streamspool/offset_index.py`)**: `O(log N)` `bisect.bisect_right` sparse offset lookup with CRC32-verified contiguous range reads across partitions.
  3. **Zero-Copy Multi-Subscriber Fan-Out Dispatcher (`streamspool/fanout.py`)**: 16-subscriber ordered batch broadcast with independent subscriber cursors, late-join isolation, and read-only `memoryview` zero-mutation payload delivery.
- **Challenge**: Achieve **`>= 12.0x` wall-clock speedup** AND **`>= 60.0%` peak `tracemalloc` memory reduction** on the deterministic 10,000-record partitioned WAL + 500 offset range reads + 16-subscriber fan-out benchmark while preserving **100% bit-exact SHA-256 digests** (`wal_sha256`, `range_read_sha256`, `fanout_sha256`) and full `zlib.crc32` frame integrity verification.
- **Reference Solution Results** (verified locally on Python 3.14.3, pure stdlib runtime):
  - **Baseline**: `~3.92s` wall-clock, `76.77 MiB` peak `tracemalloc` (`20/20` pytest PASS, `BLK-01` FAIL)
  - **Reference Patch (`solution/reference.patch`)**: `~0.112s` wall-clock (**`34.89x` speedup**), `9.05 MiB` peak `tracemalloc` (**`88.21%` peak memory drop**), **100% bit-exact match** across all 3 digests, **`16/16` 4-axis Rubric PASS**, **`0` Blocking Violations**, **`2/2` adversarial mutants rejected** (`max_cc = 8 <= 10`, `ruff` 0 warnings).

## 2. Harbor Directory Layout

```text
b6-perfopt-mq-streamspool/
├── README.md                          # Overview & clean-room verification commands
├── instruction.md                     # Self-contained expert optimization brief
├── task.toml                          # Harbor task manifest
├── LICENSE                            # MIT License
├── PROVENANCE_AND_LICENSE.md          # Full provenance & AI training/modification grant
├── .gitignore                         # Standard Python/cache ignore rules
├── verification_report.json           # Generated 16/16 PASS grading report
├── environment/
│   ├── Dockerfile                     # Harbor Python 3.12-slim container spec
│   ├── requirements-lock.txt          # Dev-only permissive deps (pytest==9.2.0, ruff==0.17.8)
│   ├── setup_venv.py                  # Offline environment verification helper
│   └── repo/                          # Unoptimized bit-exact baseline repository
│       ├── streamspool/               # __init__.py, wal_log.py, offset_index.py, fanout.py
│       ├── bench/run_bench.py         # Locked deterministic speedup & tracemalloc harness
│       └── tests/test_streamspool.py  # 20 WAL, index & 16-subscriber fan-out parity tests
├── solution/
│   ├── solve.sh                       # Standard Harbor patch application script
│   └── reference.patch                # Minimal LF-only unified diff passing git apply --check
├── rubric/
│   ├── rubric.json                    # 16 executable binary checks across all 4 axes
│   ├── blocking_criteria.json         # 4 strict auto-fail blocking gates (BLK-01..04)
│   └── RUBRIC.md                      # Human-readable rubric & blocking specification
└── tests/
    ├── test.sh                        # Harbor verifier entrypoint
    ├── check_package.py               # AC1: Harbor structure, schemas & git apply --check
    ├── grade_rubric.py                # AC2: 4-axis Rubric + Blocking + 2-mutant grader
    ├── verify_trial_artifact.py       # AC3: Independently reproduces blind model trial score
    ├── check_license.py               # AC4: License allowlist, grant clauses & 0 secret hits
    └── build_metadata.py              # Generates SHA-256 manifest metadata.json
```

## 3. Clean-Room Offline Verification Commands

Requires only **Python 3.12+** with `pytest==9.2.0` and `ruff==0.17.8` (`pip install -r environment/requirements-lock.txt`); runtime uses **pure Python standard library only** and runs **100% offline**:

```bash
# Verify offline Python 3.12+ environment
python environment/setup_venv.py

# AC2 (negative): Confirm unpatched baseline passes 20/20 tests but fails Blocking Criterion BLK-01
python tests/grade_rubric.py --target=baseline --expect-fail

# AC2 (positive): Grade reference patch across all 4 axes (16/16 PASS, 0 blocking, 2/2 mutants caught)
python tests/grade_rubric.py --target=solution --output=verification_report.json

# AC4: Audit provenance, MIT + AI training/modification grant, dep licenses & 0 secret hits
python tests/check_license.py

# (After blind model trial artifacts are populated in model_trials/ and metadata.json is generated)
python tests/build_metadata.py
python tests/check_package.py
python tests/verify_trial_artifact.py
```
