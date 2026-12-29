"""StreamSpool: Partitioned binary WAL, offset indexing, and multi-subscriber fan-out."""

from streamspool.fanout import FanoutDispatcher
from streamspool.offset_index import OffsetIndex
from streamspool.wal_log import (
    HEADER_FMT,
    HEADER_SIZE,
    MAGIC,
    CorruptedFrameError,
    PartitionedWal,
    PartitionLog,
    WalRecord,
    decode_frame,
    encode_frame,
)

__all__ = [
    "HEADER_FMT",
    "HEADER_SIZE",
    "MAGIC",
    "CorruptedFrameError",
    "FanoutDispatcher",
    "OffsetIndex",
    "PartitionLog",
    "PartitionedWal",
    "WalRecord",
    "decode_frame",
    "encode_frame",
]
