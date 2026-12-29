"""Deterministic benchmark harness for StreamSpool (DO NOT MODIFY)."""

from __future__ import annotations

import hashlib
import json
import struct
import sys
import time
import tracemalloc
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from streamspool import (
    FanoutDispatcher,
    OffsetIndex,
    PartitionedWal,
    WalRecord,
)

NUM_PARTITIONS = 4
TOTAL_RECORDS = 10_000
BATCH_SIZE = 500
RANGE_QUERY_COUNT = 500
RANGE_LIMIT = 4
NUM_SUBSCRIBERS = 16
INDEX_STRIDE = 16


def _build_synthetic_batches() -> list[list[tuple[int, bytes]]]:
    """Generate deterministic 256-512B payloads routed across 4 partitions."""
    pool = bytearray()
    counter = 0
    while len(pool) < 4096:
        pool.extend(hashlib.sha256(b"streamspool-seed-" + counter.to_bytes(4, "big")).digest())
        counter += 1
    pool_bytes = bytes(pool)

    batches: list[list[tuple[int, bytes]]] = []
    current: list[tuple[int, bytes]] = []
    for seq in range(TOTAL_RECORDS):
        pid = (seq + (seq // 37)) % NUM_PARTITIONS
        payload_len = 256 + ((seq * 73) % 257)  # 256..512 bytes
        slice_start = (seq * 29) % (len(pool_bytes) - 512)
        prefix = struct.pack("!II", seq, pid)
        payload = prefix + pool_bytes[slice_start : slice_start + payload_len - 8]
        current.append((pid, payload))
        if len(current) == BATCH_SIZE:
            batches.append(current)
            current = []
    if current:
        batches.append(current)
    return batches


def main() -> int:
    batches = _build_synthetic_batches()

    tracemalloc.start()
    tracemalloc.reset_peak()
    t0 = time.perf_counter()

    # Stage 1: Partitioned binary WAL append (10,000 records across 4 partitions)
    wal = PartitionedWal(NUM_PARTITIONS)
    fanout_batches: list[list[WalRecord]] = []
    for batch in batches:
        assigned = wal.append_routed_batch(batch)
        fanout_batches.append([
            WalRecord(partition=pid, offset=off, payload=payload)
            for (pid, off), (_, payload) in zip(assigned, batch, strict=True)
        ])
    wal_sha256 = wal.wal_sha256()

    # Stage 2: 500 deterministic offset range reads across all partitions
    index = OffsetIndex(stride=INDEX_STRIDE)
    range_hasher = hashlib.sha256()
    records_per_part = [wal.partition(pid).record_count for pid in range(NUM_PARTITIONS)]
    for q in range(RANGE_QUERY_COUNT):
        pid = q % NUM_PARTITIONS
        part = wal.partition(pid)
        max_start = max(1, records_per_part[pid] - RANGE_LIMIT)
        start_offset = (q * 197 + pid * 43) % max_start
        recs = index.read_range(part, start_offset, RANGE_LIMIT)
        for rec in recs:
            range_hasher.update(struct.pack("!IQI", rec.partition, rec.offset, len(rec.payload)))
            range_hasher.update(rec.payload)
    range_read_sha256 = range_hasher.hexdigest()

    # Stage 3: 16-subscriber fan-out dispatch over all 10,000 WAL records
    dispatcher = FanoutDispatcher()
    for s in range(NUM_SUBSCRIBERS):
        dispatcher.subscribe(f"sub-{s:02d}")

    for rec_batch in fanout_batches:
        dispatcher.publish_batch(rec_batch)

    fanout_sha256 = dispatcher.fanout_sha256()

    elapsed_sec = time.perf_counter() - t0
    _, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    result = {
        "workload": {
            "partitions": NUM_PARTITIONS,
            "total_records": TOTAL_RECORDS,
            "range_queries": RANGE_QUERY_COUNT,
            "range_limit": RANGE_LIMIT,
            "subscribers": NUM_SUBSCRIBERS,
            "raw_wal_bytes": wal.total_bytes,
        },
        "elapsed_sec": round(elapsed_sec, 6),
        "peak_memory_bytes": peak_bytes,
        "peak_memory_mb": round(peak_bytes / (1024 * 1024), 4),
        "wal_sha256": wal_sha256,
        "range_read_sha256": range_read_sha256,
        "fanout_sha256": fanout_sha256,
    }
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
