"""Locked 20-test functional, corruption, index, and fan-out parity suite for StreamSpool."""

from __future__ import annotations

import hashlib
import struct
import sys
import zlib
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from streamspool import (
    HEADER_FMT,
    HEADER_SIZE,
    MAGIC,
    CorruptedFrameError,
    FanoutDispatcher,
    OffsetIndex,
    PartitionedWal,
    PartitionLog,
    WalRecord,
    decode_frame,
    encode_frame,
)


def _reference_fanout_digest(records: list[WalRecord]) -> str:
    """Compute independent ground-truth SHA-256 digest for one subscriber."""
    h = hashlib.sha256()
    for rec in records:
        h.update(struct.pack("!IQI", rec.partition, rec.offset, len(rec.payload)))
        h.update(rec.payload)
    return h.hexdigest()


# 1. Binary WAL framing layout & CRC32 validation
def test_wal_frame_header_magic_and_crc32_layout() -> None:
    payload = b"streamspool-binary-wal-frame-test"
    frame = encode_frame(42, payload)
    assert len(frame) == HEADER_SIZE + len(payload)
    magic, offset, payload_len, crc = struct.unpack(HEADER_FMT, frame[:HEADER_SIZE])
    assert magic == MAGIC == b"SPWL"
    assert offset == 42
    assert payload_len == len(payload)
    assert crc == (zlib.crc32(payload) & 0xFFFFFFFF)
    assert frame[HEADER_SIZE:] == payload


# 2. Frame roundtrip across empty, tiny, and large payloads
def test_wal_decode_frame_roundtrip() -> None:
    for idx, payload in enumerate([b"", b"x", bytes(range(256)) * 16]):
        frame = encode_frame(idx, payload)
        rec, next_pos = decode_frame(frame, 0, partition_id=3)
        assert rec == WalRecord(partition=3, offset=idx, payload=payload)
        assert next_pos == len(frame)


# 3. Invalid magic rejection
def test_wal_rejects_invalid_magic() -> None:
    frame = bytearray(encode_frame(0, b"valid-payload"))
    frame[0:4] = b"BAD!"
    with pytest.raises(CorruptedFrameError):
        decode_frame(bytes(frame), 0, partition_id=0)


# 4. Single-bit payload corruption rejection across all read paths
def test_wal_rejects_single_bit_payload_corruption() -> None:
    log = PartitionLog(0)
    log.append_batch([b"record-zero", b"record-one-sensitive", b"record-two"])
    raw = bytearray(log.raw_bytes())
    # Flip a single bit inside record 1's payload
    rec0_len = HEADER_SIZE + len(b"record-zero")
    target_byte = rec0_len + HEADER_SIZE + 3
    raw[target_byte] ^= 0x01

    corrupted = PartitionLog.from_bytes(0, bytes(raw))
    with pytest.raises(CorruptedFrameError):
        decode_frame(bytes(raw), rec0_len, partition_id=0)
    with pytest.raises(CorruptedFrameError):
        list(corrupted.iter_records())
    with pytest.raises(CorruptedFrameError):
        corrupted.verify_integrity()
    with pytest.raises(CorruptedFrameError):
        OffsetIndex(stride=2).read_range(corrupted, 1, 2)


# 5. Single-bit CRC32 header corruption rejection
def test_wal_rejects_single_bit_crc_corruption() -> None:
    frame = bytearray(encode_frame(7, b"crc-check-payload"))
    frame[HEADER_SIZE - 1] ^= 0x80
    with pytest.raises(CorruptedFrameError):
        decode_frame(bytes(frame), 0, partition_id=1)


# 6. Truncated header rejection
def test_wal_rejects_truncated_header() -> None:
    frame = encode_frame(0, b"short-header-check")
    truncated = frame[: HEADER_SIZE - 4]
    with pytest.raises(CorruptedFrameError):
        decode_frame(truncated, 0, partition_id=0)
    corrupted = PartitionLog.from_bytes(0, truncated)
    with pytest.raises(CorruptedFrameError):
        corrupted.verify_integrity()


# 7. Truncated payload tail rejection
def test_wal_rejects_truncated_payload_tail() -> None:
    log = PartitionLog(2)
    log.append_batch([b"first-ok", b"second-will-be-truncated"])
    truncated_raw = log.raw_bytes()[:-1]
    corrupted = PartitionLog.from_bytes(2, truncated_raw)
    with pytest.raises(CorruptedFrameError):
        list(corrupted.iter_records())
    with pytest.raises(CorruptedFrameError):
        OffsetIndex(stride=1).read_range(corrupted, 1, 1)


# 8. Negative offset rejected on encode
def test_wal_negative_offset_rejected() -> None:
    with pytest.raises(ValueError):
        encode_frame(-1, b"bad-offset")


# 9. Partitioned WAL append ordering and deterministic digest
def test_partitioned_wal_append_and_ordering() -> None:
    wal = PartitionedWal(4)
    items = [(i % 4, f"msg-{i:03d}".encode("ascii")) for i in range(40)]
    assigned = wal.append_routed_batch(items)
    assert len(assigned) == 40
    assert wal.total_records == 40

    for pid in range(4):
        part = wal.partition(pid)
        assert part.record_count == 10
        assert part.verify_integrity() == 10
        recs = list(part.iter_records())
        assert [r.offset for r in recs] == list(range(10))
        assert [r.payload for r in recs] == [
            f"msg-{pid + 4 * k:03d}".encode("ascii") for k in range(10)
        ]

    # Single-append WAL with identical data must match wal_sha256 bit-for-bit
    wal2 = PartitionedWal(4)
    for pid, payload in items:
        wal2.append(pid, payload)
    assert wal.wal_sha256() == wal2.wal_sha256()


# 10. Empty batches and invalid partition arguments
def test_partitioned_wal_empty_batch_and_invalid_partition() -> None:
    with pytest.raises(ValueError):
        PartitionedWal(0)
    wal = PartitionedWal(2)
    assert wal.append_batch(0, []) == (0, 0)
    assert wal.append_routed_batch([]) == []
    assert wal.total_records == 0
    with pytest.raises(IndexError):
        wal.partition(2)
    with pytest.raises(IndexError):
        wal.partition(-1)


# 11. Boundary offset seeks across start, stride boundaries, middle, and end
def test_offset_index_boundary_seeks() -> None:
    log = PartitionLog(1)
    payloads = [f"rec-{i:04d}-".encode("ascii") + bytes([i % 251]) * (10 + (i % 19)) for i in range(100)]
    log.append_batch(payloads)

    expected_positions: dict[int, int] = {}
    pos = 0
    for i, p in enumerate(payloads):
        expected_positions[i] = pos
        pos += HEADER_SIZE + len(p)

    index = OffsetIndex(stride=16)
    for target in (0, 1, 15, 16, 17, 31, 32, 33, 49, 64, 98, 99):
        found_pos = index.seek_offset(log, target)
        assert found_pos == expected_positions[target]
        rec, _ = log.read_frame_at(found_pos)
        assert rec.offset == target
        assert rec.payload == payloads[target]


# 12. Out-of-range offset seeks and empty/boundary range reads
def test_offset_index_out_of_range_seeks() -> None:
    empty_log = PartitionLog(0)
    index = OffsetIndex(stride=8)
    with pytest.raises(IndexError):
        index.seek_offset(empty_log, 0)
    assert index.read_range(empty_log, 0, 5) == []

    log = PartitionLog(0)
    log.append_batch([b"a", b"b", b"c"])
    for bad in (-1, 3, 100):
        with pytest.raises(IndexError):
            index.seek_offset(log, bad)
    assert index.read_range(log, 3, 5) == []
    assert index.read_range(log, 0, 0) == []
    with pytest.raises(ValueError):
        index.read_range(log, -1, 2)
    with pytest.raises(ValueError):
        index.read_range(log, 0, -1)


# 13. Range reads spanning multiple sparse index strides
def test_offset_index_read_range_spans_multiple_strides() -> None:
    log = PartitionLog(3)
    payloads = [f"payload-{i:03d}".encode("ascii") for i in range(95)]
    log.append_batch(payloads)

    for stride in (1, 8, 16, 32):
        index = OffsetIndex(stride=stride)
        recs = index.read_range(log, 29, 40)
        assert len(recs) == 40
        assert [r.offset for r in recs] == list(range(29, 69))
        assert [r.payload for r in recs] == payloads[29:69]
        # Clamping at end of log
        tail = index.read_range(log, 90, 20)
        assert [r.offset for r in tail] == [90, 91, 92, 93, 94]


# 14. Sparse index stays coherent across incremental appends
def test_offset_index_incremental_sync_after_appends() -> None:
    log = PartitionLog(0)
    index = OffsetIndex(stride=8)

    log.append_batch([f"b1-{i}".encode("ascii") for i in range(20)])
    assert [r.offset for r in index.read_range(log, 15, 5)] == [15, 16, 17, 18, 19]

    log.append_batch([f"b2-{i}".encode("ascii") for i in range(25)])
    assert [r.offset for r in index.read_range(log, 18, 5)] == [18, 19, 20, 21, 22]
    assert index.read_range(log, 44, 2)[0].payload == b"b2-24"

    log.append(b"b3-tail")
    last = index.read_range(log, 45, 5)
    assert len(last) == 1
    assert last[0].offset == 45
    assert last[0].payload == b"b3-tail"


# 15. OffsetIndex.read_range detects payload corruption inside target range
def test_offset_index_detects_corrupted_record_on_read_range() -> None:
    log = PartitionLog(0)
    payloads = [f"item-{i:04d}-abcdefgh".encode("ascii") for i in range(60)]
    log.append_batch(payloads)

    index = OffsetIndex(stride=16)
    pos_40 = index.seek_offset(log, 40)
    raw = bytearray(log.raw_bytes())
    raw[pos_40 + HEADER_SIZE + 2] ^= 0x04
    corrupted = PartitionLog.from_bytes(0, bytes(raw))

    # Earlier uncorrupted slice still verifies cleanly
    ok_recs = OffsetIndex(stride=16).read_range(corrupted, 0, 5)
    assert len(ok_recs) == 5
    # Reading across corrupted offset 40 MUST raise CorruptedFrameError
    with pytest.raises(CorruptedFrameError):
        OffsetIndex(stride=16).read_range(corrupted, 38, 5)


# 16. 16-subscriber fan-out bit-exact delivery & ordering
def test_fanout_sixteen_subscribers_bit_exact_delivery() -> None:
    dispatcher = FanoutDispatcher()
    sub_ids = [f"sub-{i:02d}" for i in range(16)]
    for sid in sub_ids:
        dispatcher.subscribe(sid)

    records = [
        WalRecord(partition=i % 4, offset=i // 4, payload=f"fanout-{i:03d}-data".encode("ascii"))
        for i in range(128)
    ]
    delivered = dispatcher.publish_batch(records)
    assert delivered == 16 * 128

    expected_digest = _reference_fanout_digest(records)
    for sid in sub_ids:
        assert dispatcher.pending_count(sid) == 128

    digests = dispatcher.digest_all_subscribers()
    assert set(digests.keys()) == set(sub_ids)
    for sid in sub_ids:
        assert digests[sid] == expected_digest
        assert dispatcher.pending_count(sid) == 0


# 17. Independent subscriber cursors and late-joining subscriber semantics
def test_fanout_independent_subscriber_cursors_and_late_join() -> None:
    dispatcher = FanoutDispatcher()
    dispatcher.subscribe("fast")
    dispatcher.subscribe("slow")

    batch1 = [WalRecord(0, i, f"b1-{i}".encode("ascii")) for i in range(5)]
    dispatcher.publish_batch(batch1)
    fast_first = dispatcher.drain_subscriber("fast")
    assert [(p, o, bytes(v)) for p, o, v in fast_first] == [(0, i, f"b1-{i}".encode("ascii")) for i in range(5)]
    assert dispatcher.pending_count("fast") == 0
    assert dispatcher.pending_count("slow") == 5

    dispatcher.subscribe("late")
    assert dispatcher.pending_count("late") == 0

    batch2 = [WalRecord(0, 5 + i, f"b2-{i}".encode("ascii")) for i in range(3)]
    dispatcher.publish_batch(batch2)

    assert len(dispatcher.drain_subscriber("fast")) == 3
    assert len(dispatcher.drain_subscriber("slow")) == 8
    late_items = dispatcher.drain_subscriber("late")
    assert [(p, o, bytes(v)) for p, o, v in late_items] == [(0, 5 + i, f"b2-{i}".encode("ascii")) for i in range(3)]


# 18. Zero mutation isolation across subscribers
def test_fanout_zero_mutation_isolation_across_subscribers() -> None:
    dispatcher = FanoutDispatcher()
    dispatcher.subscribe("s0")
    dispatcher.subscribe("s1")
    dispatcher.publish_batch([WalRecord(1, 0, b"immutable-payload-1234")])

    items_s0 = dispatcher.drain_subscriber("s0")
    _, _, payload_s0 = items_s0[0]
    with pytest.raises(TypeError):
        payload_s0[0] = 0xFF  # type: ignore[index]

    items_s1 = dispatcher.drain_subscriber("s1")
    _, _, payload_s1 = items_s1[0]
    assert bytes(payload_s0) == b"immutable-payload-1234"
    assert bytes(payload_s1) == b"immutable-payload-1234"


# 19. Fan-out empty batch and invalid/duplicate/unknown subscriber errors
def test_fanout_empty_batch_and_error_handling() -> None:
    dispatcher = FanoutDispatcher()
    assert dispatcher.publish_batch([WalRecord(0, 0, b"no-subs")]) == 0
    with pytest.raises(ValueError):
        dispatcher.subscribe("")
    dispatcher.subscribe("alpha")
    with pytest.raises(ValueError):
        dispatcher.subscribe("alpha")
    assert dispatcher.publish_batch([]) == 0
    assert dispatcher.pending_count("alpha") == 0
    with pytest.raises(KeyError):
        dispatcher.pending_count("missing")
    with pytest.raises(KeyError):
        dispatcher.drain_subscriber("missing")


# 20. End-to-end WAL -> OffsetIndex -> 16-subscriber FanoutDispatcher parity
def test_end_to_end_wal_index_fanout_consistency() -> None:
    wal = PartitionedWal(4)
    index = OffsetIndex(stride=16)
    dispatcher = FanoutDispatcher()
    for s in range(16):
        dispatcher.subscribe(f"sub-{s:02d}")

    routed = [(i % 4, f"e2e-payload-{i:04d}".encode("ascii")) for i in range(200)]
    wal.append_routed_batch(routed)

    expected_stream: list[WalRecord] = []
    for pid in range(4):
        part = wal.partition(pid)
        chunk = index.read_range(part, 0, 50)
        assert len(chunk) == 50
        expected_stream.extend(chunk)
        dispatcher.publish_batch(chunk)

    expected_sub_digest = _reference_fanout_digest(expected_stream)
    expected_combined = hashlib.sha256()
    for s in range(16):
        expected_combined.update(f"sub-{s:02d}:{expected_sub_digest}\n".encode("ascii"))

    assert dispatcher.fanout_sha256() == expected_combined.hexdigest()
