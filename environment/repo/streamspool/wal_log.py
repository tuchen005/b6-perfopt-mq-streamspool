"""Partitioned binary Write-Ahead Log (WAL) framing with CRC32 integrity checks."""

from __future__ import annotations

import hashlib
import struct
import zlib
from collections.abc import Iterator, Sequence
from dataclasses import dataclass

MAGIC: bytes = b"SPWL"
HEADER_FMT: str = "!4sQII"
HEADER_STRUCT: struct.Struct = struct.Struct(HEADER_FMT)
HEADER_SIZE: int = HEADER_STRUCT.size

PayloadLike = bytes | bytearray | memoryview


class CorruptedFrameError(ValueError):
    """Raised when a WAL frame fails magic, bounds, or CRC32 validation."""


@dataclass(frozen=True, slots=True)
class WalRecord:
    """Decoded WAL record belonging to a specific partition and offset."""

    partition: int
    offset: int
    payload: bytes


def encode_frame(offset: int, payload: PayloadLike) -> bytes:
    """Encode a single WAL record into binary framing with CRC32 checksum."""
    if offset < 0:
        raise ValueError(f"Offset must be non-negative, got {offset}")
    data = bytes(payload)
    checksum = zlib.crc32(data) & 0xFFFFFFFF
    header = HEADER_STRUCT.pack(MAGIC, offset, len(data), checksum)
    return header + data


def decode_frame(
    buf: PayloadLike,
    pos: int,
    partition_id: int = 0,
) -> tuple[WalRecord, int]:
    """Decode and CRC32-verify one WAL frame starting at byte offset ``pos``."""
    total_len = len(buf)
    if pos < 0 or pos + HEADER_SIZE > total_len:
        raise CorruptedFrameError(f"Truncated WAL header at byte {pos}")

    magic, offset, payload_len, expected_crc = HEADER_STRUCT.unpack_from(buf, pos)
    if magic != MAGIC:
        raise CorruptedFrameError(f"Invalid WAL magic {magic!r} at byte {pos}")

    payload_start = pos + HEADER_SIZE
    payload_end = payload_start + payload_len
    if payload_end > total_len:
        raise CorruptedFrameError(
            f"Truncated WAL payload at byte {pos}: need {payload_len} bytes"
        )

    payload = bytes(buf[payload_start:payload_end])
    computed_crc = zlib.crc32(payload) & 0xFFFFFFFF
    if computed_crc != expected_crc:
        raise CorruptedFrameError(
            f"CRC32 mismatch at offset {offset}: expected {expected_crc:#x}, got {computed_crc:#x}"
        )

    return WalRecord(partition=partition_id, offset=offset, payload=payload), payload_end


class PartitionLog:
    """Single-partition append-only binary WAL log."""

    def __init__(self, partition_id: int) -> None:
        if partition_id < 0:
            raise ValueError(f"partition_id must be >= 0, got {partition_id}")
        self._partition_id = partition_id
        self._buf: bytes = b""
        self._next_offset: int | None = 0
        self._generation: int = 0
        self._decoded_history: list[WalRecord] = []

    @classmethod
    def from_bytes(cls, partition_id: int, raw: bytes) -> PartitionLog:
        """Create a PartitionLog backed by raw serialized WAL bytes."""
        log = cls(partition_id)
        log._buf = bytes(raw)
        log._next_offset = None
        log._generation = 1
        return log

    @property
    def partition_id(self) -> int:
        """Return integer partition identifier."""
        return self._partition_id

    @property
    def byte_length(self) -> int:
        """Return total serialized byte length of this partition log."""
        return len(self._buf)

    @property
    def generation(self) -> int:
        """Return monotonically increasing buffer generation identifier."""
        return self._generation

    @property
    def record_count(self) -> int:
        """Return total number of records stored in this partition."""
        if self._next_offset is None:
            self._next_offset = self.verify_integrity()
        return self._next_offset

    def append(self, payload: PayloadLike) -> int:
        """Append one payload frame to the partition and return its offset."""
        offset = self.record_count
        raw_copy = bytes(bytearray(payload))
        frame = encode_frame(offset, raw_copy)
        # Baseline bottleneck: O(N^2) immutable bytes concatenation + redundant decoded history copy
        self._buf = self._buf + frame
        self._decoded_history.append(
            WalRecord(partition=self._partition_id, offset=offset, payload=raw_copy)
        )
        self._next_offset = offset + 1
        return offset

    def append_batch(self, payloads: Sequence[PayloadLike]) -> tuple[int, int]:
        """Append a sequence of payloads and return half-open (start_offset, end_offset)."""
        start_offset = self.record_count
        if not payloads:
            return (start_offset, start_offset)
        for payload in payloads:
            self.append(payload)
        return (start_offset, self.record_count)

    def raw_bytes(self) -> bytes:
        """Return an immutable bytes copy of the serialized WAL buffer."""
        return bytes(self._buf)

    def raw_buffer(self) -> bytes | bytearray:
        """Return the underlying read-only buffer for framing inspection."""
        return self._buf

    def read_frame_at(self, byte_pos: int) -> tuple[WalRecord, int]:
        """Decode and verify a single WAL frame at ``byte_pos``."""
        return decode_frame(self._buf, byte_pos, self._partition_id)

    def iter_records(self) -> Iterator[WalRecord]:
        """Yield all WAL records in order after verifying framing and CRC32."""
        pos = 0
        total = len(self._buf)
        records: list[WalRecord] = []
        while pos < total:
            rec, pos = decode_frame(self._buf, pos, self._partition_id)
            records.append(rec)
        return iter(records)

    def verify_integrity(self) -> int:
        """Verify every frame header, bounds, CRC32, and monotonic offset."""
        count = 0
        for rec in self.iter_records():
            if rec.offset != count:
                raise CorruptedFrameError(
                    f"Non-monotonic offset in partition {self._partition_id}: "
                    f"expected {count}, got {rec.offset}"
                )
            count += 1
        return count


class PartitionedWal:
    """Multi-partition append-only WAL coordinator."""

    def __init__(self, num_partitions: int) -> None:
        if num_partitions <= 0:
            raise ValueError(f"num_partitions must be >= 1, got {num_partitions}")
        self._partitions: list[PartitionLog] = [
            PartitionLog(pid) for pid in range(num_partitions)
        ]

    @property
    def num_partitions(self) -> int:
        """Return number of partitions managed by this WAL."""
        return len(self._partitions)

    @property
    def total_records(self) -> int:
        """Return total records across all partitions."""
        return sum(part.record_count for part in self._partitions)

    @property
    def total_bytes(self) -> int:
        """Return total serialized bytes across all partitions."""
        return sum(part.byte_length for part in self._partitions)

    def partition(self, partition_id: int) -> PartitionLog:
        """Return the PartitionLog for ``partition_id``."""
        if partition_id < 0 or partition_id >= len(self._partitions):
            raise IndexError(f"Partition {partition_id} out of range")
        return self._partitions[partition_id]

    def append(self, partition_id: int, payload: PayloadLike) -> int:
        """Append one record to ``partition_id`` and return its offset."""
        return self.partition(partition_id).append(payload)

    def append_batch(
        self, partition_id: int, payloads: Sequence[PayloadLike]
    ) -> tuple[int, int]:
        """Append a batch of payloads to ``partition_id``."""
        return self.partition(partition_id).append_batch(payloads)

    def append_routed_batch(
        self, items: Sequence[tuple[int, PayloadLike]]
    ) -> list[tuple[int, int]]:
        """Append (partition_id, payload) pairs preserving per-partition order."""
        assigned: list[tuple[int, int]] = []
        for partition_id, payload in items:
            offset = self.append(partition_id, payload)
            assigned.append((partition_id, offset))
        return assigned

    def wal_sha256(self) -> str:
        """Compute deterministic SHA-256 hex digest over all partition logs."""
        hasher = hashlib.sha256()
        for pid, part in enumerate(self._partitions):
            buf = part.raw_buffer()
            hasher.update(struct.pack("!IQ", pid, len(buf)))
            hasher.update(buf)
        return hasher.hexdigest()
