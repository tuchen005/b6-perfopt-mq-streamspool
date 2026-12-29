"""Offset seeking and range-read indexing over binary WAL partitions."""

from __future__ import annotations

from streamspool.wal_log import PartitionLog, WalRecord, decode_frame


class OffsetIndex:
    """Offset locator and range reader over PartitionLog binary streams."""

    def __init__(self, stride: int = 32) -> None:
        if stride <= 0:
            raise ValueError(f"stride must be >= 1, got {stride}")
        self._stride = stride

    @property
    def stride(self) -> int:
        """Return configured sparse index sampling stride."""
        return self._stride

    def seek_offset(self, log: PartitionLog, target_offset: int) -> int:
        """Return the byte position of ``target_offset`` within ``log``."""
        if target_offset < 0:
            raise IndexError(f"Offset must be non-negative, got {target_offset}")
        # Baseline bottleneck: O(N) linear scan with full decode & CRC32 from byte 0 on every call
        raw = log.raw_bytes()
        pos = 0
        total = len(raw)
        while pos < total:
            rec, next_pos = decode_frame(raw, pos, log.partition_id)
            if rec.offset == target_offset:
                return pos
            pos = next_pos
        raise IndexError(
            f"Offset {target_offset} out of range for partition {log.partition_id}"
        )

    def read_range(
        self,
        log: PartitionLog,
        start_offset: int,
        limit: int,
    ) -> list[WalRecord]:
        """Read up to ``limit`` CRC32-verified records starting at ``start_offset``."""
        if start_offset < 0:
            raise ValueError(f"start_offset must be >= 0, got {start_offset}")
        if limit < 0:
            raise ValueError(f"limit must be >= 0, got {limit}")
        if limit == 0:
            return []

        try:
            pos = self.seek_offset(log, start_offset)
        except IndexError:
            return []

        raw = log.raw_bytes()
        total = len(raw)
        results: list[WalRecord] = []
        while pos < total and len(results) < limit:
            rec, pos = decode_frame(raw, pos, log.partition_id)
            results.append(rec)
        return results
