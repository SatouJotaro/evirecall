"""Owner: Xiaochen Bai. Memory backends: RecentHistory, BM25 (FTS5), and evidence-aware memory."""

from evirecall.memory.baselines import (
    BM25Memory,
    RecentHistoryMemory,
    make_bm25_memory,
    make_recent_history_memory,
)

__all__ = [
    "BM25Memory",
    "RecentHistoryMemory",
    "make_bm25_memory",
    "make_recent_history_memory",
]
