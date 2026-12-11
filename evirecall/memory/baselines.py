"""Baseline MemoryBackend implementations: RecentHistoryMemory and BM25Memory (SQLite FTS5)."""

from __future__ import annotations

from pathlib import Path
import re
import sqlite3
from typing import Iterable

from evirecall.contracts import (
    ContractError,
    EvidenceItem,
    EvidencePacket,
    MemoryScope,
    Observation,
    RetrievalBudget,
)

_TOKEN_RE = re.compile(r"[a-z0-9_]+|[\u3400-\u9fff]")

_STOPWORDS = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "been", "being", "but", "by",
    "can", "could", "did", "do", "does", "doing", "for", "from", "had", "has",
    "have", "having", "he", "her", "here", "hers", "him", "his", "how", "i",
    "if", "in", "into", "is", "it", "its", "me", "my", "no", "not", "of", "on",
    "or", "our", "out", "she", "should", "so", "some", "that", "the", "their",
    "them", "then", "there", "these", "they", "this", "to", "too", "up", "us",
    "was", "we", "were", "what", "when", "where", "which", "who", "whom",
    "why", "will", "with", "would", "you", "your", "yours",
})


def tokenize(text: str) -> list[str]:
    """Tokenize ASCII words/numbers and individual CJK characters without external models."""
    return _TOKEN_RE.findall(text.lower())


def query_terms(query: str, *, max_terms: int = 64) -> list[str]:
    """Extract deduplicated search terms, preferring non-stopwords when available."""
    raw = list(dict.fromkeys(tokenize(query)))
    filtered = [term for term in raw if term not in _STOPWORDS and (len(term) > 1 or "\u3400" <= term <= "\u9fff")]
    chosen = filtered if filtered else raw
    return chosen[:max_terms]


def clip_to_budget(text: str, max_chars: int, terms: Iterable[str] = ()) -> str:
    """Return a non-empty text slice within max_chars, centering on the first query hit if needed."""
    cleaned = text.strip()
    if max_chars <= 0 or not cleaned:
        return ""
    if len(cleaned) <= max_chars:
        return cleaned
    lowered = cleaned.lower()
    hit_pos = -1
    for term in terms:
        pos = lowered.find(term)
        if pos != -1 and (hit_pos == -1 or pos < hit_pos):
            hit_pos = pos
    if hit_pos == -1:
        clipped = cleaned[:max_chars].strip()
        return clipped or cleaned[:max_chars]
    half = max_chars // 2
    start = max(0, hit_pos - half)
    end = start + max_chars
    if end > len(cleaned):
        end = len(cleaned)
        start = max(0, end - max_chars)
    clipped = cleaned[start:end].strip()
    return clipped or cleaned[start:end]


class RecentHistoryMemory:
    """Baseline 1: immutable observation store returning the most recent turns within budget."""

    def __init__(self) -> None:
        self.scope: MemoryScope | None = None
        self._records: dict[str, Observation] = {}

    def reset(self, scope: MemoryScope) -> None:
        self.scope = scope
        self._records.clear()

    def _require_scope(self) -> MemoryScope:
        if self.scope is None:
            raise ContractError("Memory scope must be initialized before use")
        return self.scope

    def observe(self, event: Observation) -> None:
        self._require_scope()
        previous = self._records.get(event.source_id)
        if previous is not None and previous != event:
            raise ContractError(f"An immutable source ID cannot be overwritten: {event.source_id}")
        self._records[event.source_id] = event

    def apply_update(self, event: Observation) -> None:
        # Recent-history baseline appends updates without validity filtering.
        self.observe(event)

    def summarize(self, source_ids: tuple[str, ...]) -> str:
        self._require_scope()
        if not source_ids:
            raise ContractError("summarize requires at least one source_id")
        parts: list[str] = []
        for source_id in source_ids:
            event = self._records.get(source_id)
            if event is None:
                raise ContractError(f"Unknown source_id: {source_id}")
            if event.text.strip():
                time_label = event.timestamp or event.source_time_raw or "unknown-time"
                parts.append(f"[{source_id} | {time_label} | {event.writer_role}] {event.text.strip()}")
        return "\n".join(parts)

    def retrieve(self, query: str, budget: RetrievalBudget) -> EvidencePacket:
        self._require_scope()
        items: list[EvidenceItem] = []
        used = 0
        for event in reversed(list(self._records.values())):
            if not event.text.strip():
                continue
            if len(items) >= budget.max_items:
                break
            remaining = budget.max_characters - used
            if remaining <= 0:
                break
            if len(event.text.strip()) <= remaining:
                snippet = event.text.strip()
            elif not items or remaining >= 120:
                # For recent history, prefer the tail of an overlong turn if it exceeds remaining budget.
                cleaned = event.text.strip()
                snippet = cleaned[-remaining:].strip() or cleaned[-remaining:]
            else:
                continue
            items.append(
                EvidenceItem(
                    evidence_id=event.source_id,
                    text=snippet,
                    source_ids=(event.source_id,),
                    writer_role=event.writer_role,
                    event_time=event.timestamp,
                    validity="unreviewed",
                    source_time_raw=event.source_time_raw,
                )
            )
            used += len(snippet)
        return EvidencePacket(tuple(items), route="recent-history")

    def close(self) -> None:
        pass


class BM25Memory:
    """Baseline 2: immutable SQLite + FTS5 BM25 retrieval over raw observations."""

    def __init__(self) -> None:
        self.scope: MemoryScope | None = None
        self._conn: sqlite3.Connection | None = None
        self._db_path: Path | None = None
        self._dirty: bool = False

    def reset(self, scope: MemoryScope) -> None:
        self.close()
        self.scope = scope
        if scope.store_path:
            store_dir = Path(scope.store_path)
            store_dir.mkdir(parents=True, exist_ok=True)
            self._db_path = store_dir / "bm25.sqlite3"
            conn = sqlite3.connect(str(self._db_path), timeout=30)
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
        else:
            self._db_path = None
            conn = sqlite3.connect(":memory:", timeout=30)
        conn.execute("PRAGMA temp_store=MEMORY")
        conn.row_factory = sqlite3.Row
        with conn:
            conn.execute("DROP TABLE IF EXISTS raw")
            conn.execute("DROP TABLE IF EXISTS raw_fts")
            conn.execute(
                """CREATE TABLE raw (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    source_id TEXT UNIQUE NOT NULL,
                    text TEXT NOT NULL,
                    writer_role TEXT NOT NULL,
                    timestamp TEXT,
                    kind TEXT NOT NULL,
                    source_time_raw TEXT
                )"""
            )
            conn.execute("CREATE VIRTUAL TABLE raw_fts USING fts5(source_id UNINDEXED, terms)")
        self._conn = conn
        self._dirty = False

    def _flush(self) -> None:
        if self._dirty and self._conn is not None:
            self._conn.commit()
            self._dirty = False

    def _require_conn(self) -> sqlite3.Connection:
        if self.scope is None or self._conn is None:
            raise ContractError("Memory scope must be initialized before use")
        return self._conn

    @staticmethod
    def _row_to_observation(row: sqlite3.Row) -> Observation:
        return Observation(
            source_id=row["source_id"],
            text=row["text"],
            writer_role=row["writer_role"],
            timestamp=row["timestamp"],
            kind=row["kind"],
            source_time_raw=row["source_time_raw"],
        )

    def observe(self, event: Observation) -> None:
        conn = self._require_conn()
        existing = conn.execute(
            "SELECT source_id, text, writer_role, timestamp, kind, source_time_raw "
            "FROM raw WHERE source_id = ?",
            (event.source_id,),
        ).fetchone()
        if existing is not None:
            if self._row_to_observation(existing) != event:
                raise ContractError(f"An immutable source ID cannot be overwritten: {event.source_id}")
            return
        index_parts = [event.writer_role, event.timestamp or "", event.source_time_raw or "", event.text]
        indexed_terms = " ".join(tokenize(" ".join(index_parts)))
        conn.execute(
            "INSERT INTO raw (source_id, text, writer_role, timestamp, kind, source_time_raw) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (event.source_id, event.text, event.writer_role, event.timestamp, event.kind, event.source_time_raw),
        )
        if indexed_terms:
            conn.execute(
                "INSERT INTO raw_fts (source_id, terms) VALUES (?, ?)",
                (event.source_id, indexed_terms),
            )
        self._dirty = True

    def apply_update(self, event: Observation) -> None:
        # BM25 baseline indexes updates as ordinary raw chunks without validity filtering.
        self.observe(event)

    def summarize(self, source_ids: tuple[str, ...]) -> str:
        conn = self._require_conn()
        self._flush()
        if not source_ids:
            raise ContractError("summarize requires at least one source_id")
        parts: list[str] = []
        for source_id in source_ids:
            row = conn.execute(
                "SELECT source_id, text, writer_role, timestamp, kind, source_time_raw "
                "FROM raw WHERE source_id = ?",
                (source_id,),
            ).fetchone()
            if row is None:
                raise ContractError(f"Unknown source_id: {source_id}")
            if row["text"].strip():
                time_label = row["timestamp"] or row["source_time_raw"] or "unknown-time"
                parts.append(f"[{row['source_id']} | {time_label} | {row['writer_role']}] {row['text'].strip()}")
        return "\n".join(parts)

    def retrieve(self, query: str, budget: RetrievalBudget) -> EvidencePacket:
        conn = self._require_conn()
        self._flush()
        terms = query_terms(query)
        if not terms:
            return EvidencePacket((), route="bm25-fts5")
        expression = " OR ".join(f'"{term}"' for term in terms)
        fetch_limit = max(budget.max_items * 4, 20)
        rows = conn.execute(
            """SELECT raw.source_id, raw.text, raw.writer_role, raw.timestamp, raw.source_time_raw
               FROM raw_fts
               JOIN raw ON raw.source_id = raw_fts.source_id
               WHERE raw_fts MATCH ?
               ORDER BY bm25(raw_fts) ASC, raw.seq DESC
               LIMIT ?""",
            (expression, fetch_limit),
        ).fetchall()
        items: list[EvidenceItem] = []
        used = 0
        for row in rows:
            text = row["text"]
            if not text.strip():
                continue
            if len(items) >= budget.max_items:
                break
            remaining = budget.max_characters - used
            if remaining <= 0:
                break
            cleaned = text.strip()
            if len(cleaned) <= remaining:
                snippet = cleaned
            elif not items or remaining >= 120:
                snippet = clip_to_budget(cleaned, remaining, terms)
            else:
                continue
            if not snippet:
                continue
            items.append(
                EvidenceItem(
                    evidence_id=row["source_id"],
                    text=snippet,
                    source_ids=(row["source_id"],),
                    writer_role=row["writer_role"],
                    event_time=row["timestamp"],
                    validity="unreviewed",
                    source_time_raw=row["source_time_raw"],
                )
            )
            used += len(snippet)
        return EvidencePacket(tuple(items), route="bm25-fts5")

    def close(self) -> None:
        if self._conn is not None:
            self._flush()
            self._conn.close()
            self._conn = None


def make_recent_history_memory() -> RecentHistoryMemory:
    """Zero-argument top-level factory for RecentHistoryMemory."""
    return RecentHistoryMemory()


def make_bm25_memory() -> BM25Memory:
    """Zero-argument top-level factory for BM25Memory (SQLite FTS5)."""
    return BM25Memory()
