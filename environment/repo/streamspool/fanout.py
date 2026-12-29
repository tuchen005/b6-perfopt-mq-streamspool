"""Multi-subscriber fan-out dispatcher for StreamSpool WAL records."""

from __future__ import annotations

import hashlib
import struct
from collections.abc import Iterator, Sequence

from streamspool.wal_log import WalRecord

DELIVERY_HEADER: struct.Struct = struct.Struct("!IQI")
PayloadView = bytes | memoryview


class FanoutDispatcher:
    """Broadcasts ordered WAL record batches to multiple independent subscribers."""

    def __init__(self) -> None:
        self._subscriber_order: list[str] = []
        self._queues: dict[str, list[bytes]] = {}

    def subscribe(self, subscriber_id: str) -> None:
        """Register a new subscriber receiving records published from this point on."""
        if not subscriber_id:
            raise ValueError("subscriber_id must be a non-empty string")
        if subscriber_id in self._queues:
            raise ValueError(f"Duplicate subscriber_id: {subscriber_id}")
        self._subscriber_order.append(subscriber_id)
        self._queues[subscriber_id] = []

    def subscribers(self) -> tuple[str, ...]:
        """Return registered subscriber IDs in registration order."""
        return tuple(self._subscriber_order)

    def pending_count(self, subscriber_id: str) -> int:
        """Return the number of unread records queued for ``subscriber_id``."""
        if subscriber_id not in self._queues:
            raise KeyError(f"Unknown subscriber_id: {subscriber_id}")
        return len(self._queues[subscriber_id])

    def publish_batch(self, records: Sequence[WalRecord]) -> int:
        """Dispatch ``records`` to all registered subscribers and return delivery count."""
        if not records or not self._subscriber_order:
            return 0
        # Baseline bottleneck: O(S * N) per-subscriber frame serialization & payload copying
        deliveries = 0
        for sub_id in self._subscriber_order:
            queue = self._queues[sub_id]
            for rec in records:
                frame = (
                    DELIVERY_HEADER.pack(rec.partition, rec.offset, len(rec.payload))
                    + rec.payload
                )
                queue.append(frame)
                deliveries += 1
        return deliveries

    def consume_subscriber(
        self, subscriber_id: str
    ) -> Iterator[tuple[int, int, PayloadView]]:
        """Yield (partition, offset, payload) for all pending records of ``subscriber_id``."""
        if subscriber_id not in self._queues:
            raise KeyError(f"Unknown subscriber_id: {subscriber_id}")
        pending = self._queues[subscriber_id]
        self._queues[subscriber_id] = []
        for frame in pending:
            partition, offset, length = DELIVERY_HEADER.unpack_from(frame, 0)
            payload = frame[DELIVERY_HEADER.size : DELIVERY_HEADER.size + length]
            yield (partition, offset, payload)

    def drain_subscriber(
        self, subscriber_id: str
    ) -> list[tuple[int, int, PayloadView]]:
        """Drain and return all pending records for ``subscriber_id`` as a list."""
        return list(self.consume_subscriber(subscriber_id))

    def digest_subscriber(self, subscriber_id: str) -> str:
        """Consume all pending messages for ``subscriber_id`` and return SHA-256 hex digest."""
        hasher = hashlib.sha256()
        for partition, offset, payload in self.consume_subscriber(subscriber_id):
            hasher.update(DELIVERY_HEADER.pack(partition, offset, len(payload)))
            hasher.update(payload)
        return hasher.hexdigest()

    def digest_all_subscribers(self) -> dict[str, str]:
        """Consume and compute per-subscriber SHA-256 digests in registration order."""
        return {
            sub_id: self.digest_subscriber(sub_id)
            for sub_id in self._subscriber_order
        }

    def fanout_sha256(self) -> str:
        """Compute deterministic combined SHA-256 digest across all subscribers."""
        per_sub = self.digest_all_subscribers()
        hasher = hashlib.sha256()
        for sub_id in self._subscriber_order:
            hasher.update(sub_id.encode("utf-8"))
            hasher.update(b":")
            hasher.update(per_sub[sub_id].encode("ascii"))
            hasher.update(b"\n")
        return hasher.hexdigest()
