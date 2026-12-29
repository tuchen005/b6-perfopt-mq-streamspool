# Task Brief: StreamSpool Message Middleware Performance Optimization

## Objective
You are given `streamspool/`, an original pure-Python 3.12+ (standard library only) partitioned message middleware library implementing three core broker subsystems:

1. **Partitioned Binary Write-Ahead Log (`streamspool/wal_log.py`)**
   - Binary wire frame format: `MAGIC = b"SPWL"`, big-endian header `!4sQII` (`magic`, `offset: uint64`, `payload_len: uint32`, `crc32: uint32`), followed immediately by `payload_len` payload bytes.
   - Frame checksum: `zlib.crc32(payload) & 0xFFFFFFFF`.
   - Raises `CorruptedFrameError` on invalid magic, truncated header, truncated payload tail, or CRC32 mismatch.
2. **Offset Seeking & Range Reader (`streamspool/offset_index.py`)**
   - Resolves logical per-partition offsets to byte positions (`seek_offset`) and reads CRC32-verified contiguous record ranges (`read_range`) with configurable sampling `stride`.
3. **Multi-Subscriber Fan-Out Dispatcher (`streamspool/fanout.py`)**
   - Broadcasts ordered `WalRecord` batches to multiple independent subscribers (`subscribe`, `publish_batch`, `consume_subscriber`, `drain_subscriber`, `digest_subscriber`, `digest_all_subscribers`, `fanout_sha256`), guaranteeing strict per-subscriber ordering, late-join cursor isolation, and read-only payload immutability across subscribers.

The baseline implementation passes all 20 functional, corruption, index, and fan-out parity tests (`pytest -q`), **but suffers from severe algorithmic and memory-allocation bottlenecks**:
- `wal_log.py` appends frames via `O(N^2)` immutable `bytes` concatenation (`self._buf = self._buf + frame`) and maintains a redundant materialized copy of every decoded `WalRecord` payload in RAM.
- `offset_index.py` ignores sparse indexing and performs an `O(N)` linear scan from byte `0` (copying `log.raw_bytes()` and decoding/CRC-checking every skipped frame) on every `seek_offset()` and `read_range()` call.
- `fanout.py` serializes and copies brand-new per-subscriber wire frames (`O(S * N)` copies across 16 subscribers), driving peak `tracemalloc` memory to `~75+ MiB` for a `~3.8 MiB` raw log.

## Required Optimization Goals (Hard Acceptance Gates)
Optimize `streamspool/` so that `python bench/run_bench.py` achieves **BOTH**:

1. **Wall-Clock Speedup `>= 12.0x`** relative to the baseline implementation on the fixed deterministic benchmark workload (10,000 partitioned records across 4 partitions + 500 offset range reads + 16-subscriber fan-out dispatch with per-subscriber SHA-256 verification).
2. **Peak Memory Reduction `>= 60.0%`** measured by Python `tracemalloc` (`peak_bytes <= 0.40 * baseline_peak_bytes`).

## Non-Negotiable Invariants & Constraints
1. **Bit-Exact Output Equivalence**:
   - Benchmark digests `wal_sha256`, `range_read_sha256`, and `fanout_sha256` MUST be **100% bit-for-bit identical** to the baseline implementation.
   - Binary WAL framing (`!4sQII`, `MAGIC = b"SPWL"`, `zlib.crc32(payload) & 0xFFFFFFFF`) MUST remain exact.
2. **Preserved Integrity & Isolation Guarantees**:
   - `zlib.crc32` frame integrity verification on reads MUST remain enforced and raise `CorruptedFrameError` on any single-bit payload/CRC corruption, bad magic, or truncated frame.
   - Fan-out payloads delivered to subscribers MUST remain isolated and non-mutable (`TypeError` on item assignment), and late-joining subscriber cursor semantics MUST remain exact.
   - Do NOT skip CRC32 validation, drop frames, or hardcode benchmark outputs.
3. **Modification Scope**:
   - Edit ONLY files inside `streamspool/` (and optional additional unit tests in `tests/`).
   - Do **NOT** modify `bench/run_bench.py` or modify/weaken `tests/test_streamspool.py`.
4. **Code Quality, Dependencies & Style**:
   - Pure Python standard library ONLY inside `streamspool/` (zero third-party runtime imports, zero network calls).
   - Full Python type annotations on all public functions and methods, modular functions with cyclomatic complexity `<= 10`, module docstrings on every module, and zero `ruff check streamspool tests` warnings.
   - Clean unified diff with LF (`\n`) line endings and no cache/binary artifacts.

## How to Verify Locally
```bash
pytest -q
python bench/run_bench.py
ruff check streamspool tests
```
