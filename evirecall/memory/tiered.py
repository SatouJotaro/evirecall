"""Tiered provenance memory baseline and EviRecall evidence-aware memory with ablation switches."""

from __future__ import annotations

import json
from pathlib import Path
import re
import sqlite3
from typing import Any

from evirecall.contracts import (
    ContractError,
    EvidenceItem,
    EvidencePacket,
    MemoryScope,
    Observation,
    RetrievalBudget,
)
from evirecall.memory.baselines import clip_to_budget, query_terms, tokenize

AUTHORITATIVE_ROLES = frozenset({"user", "environment", "system", "tool"})

_SESSION_PREFIX_RE = re.compile(r"^(.+-s\d+)-t\d+$")

_UPDATE_CUES = (
    "actually", "anymore", "cancelled", "canceled", "change", "changed", "correction",
    "decided", "instead", "lower", "lowered", "moved", "new", "no longer", "now",
    "reduce", "reduced", "revised", "switched", "update", "updated",
    "改为", "改成", "调整", "降低", "调低", "取消", "换成", "更新", "不再", "现在",
)


def _session_bucket(source_id: str) -> str:
    match = _SESSION_PREFIX_RE.match(source_id)
    if match:
        return match.group(1)
    return source_id


def _is_authoritative(writer_role: str, authoritative_roles: frozenset[str] = AUTHORITATIVE_ROLES) -> bool:
    return writer_role.strip().lower() in authoritative_roles


def _has_update_cue(text: str) -> bool:
    lowered = text.lower()
    return any(cue in lowered for cue in _UPDATE_CUES)


def _compact_snippet(text: str, max_chars: int = 320) -> str:
    cleaned = " ".join(text.split())
    if len(cleaned) <= max_chars:
        return cleaned
    return cleaned[: max_chars - 3].rstrip() + "..."


class TieredSummaryMemory:
    """Native SQLite+FTS5 tiered summary memory with immutable raw provenance (no validity filtering)."""

    route_name: str = "tiered-summary"

    def __init__(self, *, window_turns: int = 4, summary_max_chars: int = 640) -> None:
        self.window_turns = max(1, int(window_turns))
        self.summary_max_chars = max(120, int(summary_max_chars))
        self.scope: MemoryScope | None = None
        self._conn: sqlite3.Connection | None = None
        self._db_path: Path | None = None
        self._dirty: bool = False
        self._pending_bucket: str | None = None
        self._pending_sources: list[str] = []
        self._summary_counter: int = 0

    def reset(self, scope: MemoryScope) -> None:
        self.close()
        self.scope = scope
        if scope.store_path:
            store_dir = Path(scope.store_path)
            store_dir.mkdir(parents=True, exist_ok=True)
            self._db_path = store_dir / "tiered.sqlite3"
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
            conn.execute("DROP TABLE IF EXISTS summaries")
            conn.execute("DROP TABLE IF EXISTS summaries_fts")
            conn.execute(
                """CREATE TABLE raw (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    source_id TEXT UNIQUE NOT NULL,
                    text TEXT NOT NULL,
                    writer_role TEXT NOT NULL,
                    timestamp TEXT,
                    kind TEXT NOT NULL,
                    source_time_raw TEXT,
                    is_authoritative INTEGER NOT NULL
                )"""
            )
            conn.execute("CREATE VIRTUAL TABLE raw_fts USING fts5(source_id UNINDEXED, terms)")
            conn.execute(
                """CREATE TABLE summaries (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    summary_id TEXT UNIQUE NOT NULL,
                    text TEXT NOT NULL,
                    source_ids_json TEXT NOT NULL,
                    writer_role TEXT NOT NULL,
                    event_time TEXT,
                    source_time_raw TEXT,
                    validity TEXT NOT NULL,
                    superseded_by_json TEXT NOT NULL,
                    is_authoritative INTEGER NOT NULL,
                    max_raw_seq INTEGER NOT NULL
                )"""
            )
            conn.execute("CREATE VIRTUAL TABLE summaries_fts USING fts5(summary_id UNINDEXED, terms)")
        self._conn = conn
        self._dirty = False
        self._pending_bucket = None
        self._pending_sources = []
        self._summary_counter = 0

    def _require_conn(self) -> sqlite3.Connection:
        if self.scope is None or self._conn is None:
            raise ContractError("Memory scope must be initialized before use")
        return self._conn

    def _flush(self) -> None:
        if self._conn is None:
            return
        self._flush_pending_summary()
        if self._dirty:
            self._conn.commit()
            self._dirty = False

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

    def _insert_raw(self, event: Observation, *, authoritative: bool) -> int | None:
        conn = self._require_conn()
        existing = conn.execute(
            "SELECT seq, source_id, text, writer_role, timestamp, kind, source_time_raw "
            "FROM raw WHERE source_id = ?",
            (event.source_id,),
        ).fetchone()
        if existing is not None:
            if self._row_to_observation(existing) != event:
                raise ContractError(f"An immutable source ID cannot be overwritten: {event.source_id}")
            return None
        index_parts = [event.writer_role, event.timestamp or "", event.source_time_raw or "", event.text]
        indexed_terms = " ".join(tokenize(" ".join(index_parts)))
        cursor = conn.execute(
            "INSERT INTO raw (source_id, text, writer_role, timestamp, kind, source_time_raw, is_authoritative) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                event.source_id,
                event.text,
                event.writer_role,
                event.timestamp,
                event.kind,
                event.source_time_raw,
                1 if authoritative else 0,
            ),
        )
        if indexed_terms:
            conn.execute(
                "INSERT INTO raw_fts (source_id, terms) VALUES (?, ?)",
                (event.source_id, indexed_terms),
            )
        self._dirty = True
        return int(cursor.lastrowid)

    def _create_summary_from_sources(
        self,
        source_ids: tuple[str, ...],
        *,
        validity: str = "unreviewed",
        custom_text: str | None = None,
    ) -> str:
        conn = self._require_conn()
        if not source_ids:
            raise ContractError("summarize requires at least one source_id")
        rows: list[sqlite3.Row] = []
        for sid in source_ids:
            row = conn.execute("SELECT * FROM raw WHERE source_id = ?", (sid,)).fetchone()
            if row is None:
                raise ContractError(f"Unknown source_id: {sid}")
            rows.append(row)
        non_empty = [r for r in rows if r["text"].strip()]
        if custom_text is not None:
            summary_text = custom_text.strip()
        elif not non_empty:
            return ""
        else:
            per_turn = max(100, self.summary_max_chars // max(1, len(non_empty)))
            lines = []
            for r in non_empty:
                tlabel = r["timestamp"] or r["source_time_raw"] or "unknown-time"
                lines.append(f"[{r['writer_role']} | {tlabel}] {_compact_snippet(r['text'], per_turn)}")
            summary_text = "\n".join(lines)[: self.summary_max_chars]
        if not summary_text:
            return ""

        last_row = non_empty[-1] if non_empty else rows[-1]
        primary_row = next((r for r in reversed(non_empty) if r["is_authoritative"] == 1), last_row)
        # A summary is authoritative ONLY if at least one supporting record is authoritative
        # and the summary's primary writer is authoritative.
        auth_flag = 1 if (any(r["is_authoritative"] == 1 for r in rows) and primary_row["is_authoritative"] == 1) else 0
        max_seq = max(int(r["seq"]) for r in rows)
        self._summary_counter += 1
        summary_id = f"sum-{self._summary_counter:05d}"
        indexed_terms = " ".join(
            tokenize(
                " ".join(
                    [
                        summary_text,
                        primary_row["writer_role"],
                        last_row["timestamp"] or "",
                        last_row["source_time_raw"] or "",
                    ]
                )
            )
        )
        conn.execute(
            """INSERT INTO summaries (
                summary_id, text, source_ids_json, writer_role, event_time,
                source_time_raw, validity, superseded_by_json, is_authoritative, max_raw_seq
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                summary_id,
                summary_text,
                json.dumps(list(dict.fromkeys(source_ids))),
                primary_row["writer_role"],
                last_row["timestamp"],
                last_row["source_time_raw"],
                validity,
                "[]",
                auth_flag,
                max_seq,
            ),
        )
        if indexed_terms:
            conn.execute(
                "INSERT INTO summaries_fts (summary_id, terms) VALUES (?, ?)",
                (summary_id, indexed_terms),
            )
        self._dirty = True
        return summary_text

    def _flush_pending_summary(self) -> None:
        if not self._pending_sources:
            return
        sources = tuple(self._pending_sources)
        self._pending_sources = []
        self._pending_bucket = None
        self._create_summary_from_sources(sources, validity="unreviewed")

    def observe(self, event: Observation) -> None:
        auth = _is_authoritative(event.writer_role)
        seq = self._insert_raw(event, authoritative=auth)
        if seq is None or not event.text.strip():
            return
        bucket = _session_bucket(event.source_id)
        if self._pending_bucket is not None and (
            bucket != self._pending_bucket or len(self._pending_sources) >= self.window_turns
        ):
            self._flush_pending_summary()
        self._pending_bucket = bucket
        self._pending_sources.append(event.source_id)
        if len(self._pending_sources) >= self.window_turns:
            self._flush_pending_summary()

    def apply_update(self, event: Observation) -> None:
        # Unmodified tiered summary baseline treats updates as ordinary observations without invalidation.
        self._flush_pending_summary()
        self.observe(event)
        self._flush_pending_summary()

    def summarize(self, source_ids: tuple[str, ...]) -> str:
        self._require_conn()
        self._flush_pending_summary()
        text = self._create_summary_from_sources(source_ids, validity="unreviewed")
        self._flush()
        return text

    def inspect_summaries(self) -> list[dict[str, Any]]:
        """Read-only inspection of all stored summaries and their validity/provenance metadata."""
        conn = self._require_conn()
        self._flush()
        rows = conn.execute("SELECT * FROM summaries ORDER BY seq ASC").fetchall()
        return [
            {
                "summary_id": r["summary_id"],
                "text": r["text"],
                "source_ids": tuple(json.loads(r["source_ids_json"])),
                "writer_role": r["writer_role"],
                "event_time": r["event_time"],
                "source_time_raw": r["source_time_raw"],
                "validity": r["validity"],
                "superseded_by": tuple(json.loads(r["superseded_by_json"])),
                "is_authoritative": bool(r["is_authoritative"]),
                "max_raw_seq": r["max_raw_seq"],
            }
            for r in rows
        ]

    def _search_summaries(self, terms: list[str], limit: int) -> list[sqlite3.Row]:
        conn = self._require_conn()
        if not terms or limit <= 0:
            return []
        expression = " OR ".join(f'"{term}"' for term in terms)
        return conn.execute(
            """SELECT summaries.*
               FROM summaries_fts
               JOIN summaries ON summaries.summary_id = summaries_fts.summary_id
               WHERE summaries_fts MATCH ?
               ORDER BY bm25(summaries_fts) ASC, summaries.max_raw_seq DESC
               LIMIT ?""",
            (expression, limit),
        ).fetchall()

    def _search_raw(self, terms: list[str], limit: int) -> list[sqlite3.Row]:
        conn = self._require_conn()
        if not terms or limit <= 0:
            return []
        expression = " OR ".join(f'"{term}"' for term in terms)
        return conn.execute(
            """SELECT raw.*
               FROM raw_fts
               JOIN raw ON raw.source_id = raw_fts.source_id
               WHERE raw_fts MATCH ?
               ORDER BY bm25(raw_fts) ASC, raw.seq DESC
               LIMIT ?""",
            (expression, limit),
        ).fetchall()

    def _fetch_raw_by_ids(self, source_ids: tuple[str, ...]) -> list[sqlite3.Row]:
        conn = self._require_conn()
        rows: list[sqlite3.Row] = []
        for sid in dict.fromkeys(source_ids):
            row = conn.execute("SELECT * FROM raw WHERE source_id = ?", (sid,)).fetchone()
            if row is not None and row["text"].strip():
                rows.append(row)
        return rows

    def retrieve(self, query: str, budget: RetrievalBudget) -> EvidencePacket:
        self._require_conn()
        self._flush()
        terms = query_terms(query)
        if not terms:
            return EvidencePacket((), route=self.route_name)

        rows = self._search_summaries(terms, max(budget.max_items * 4, 16))
        items: list[EvidenceItem] = []
        used = 0
        for row in rows:
            if len(items) >= budget.max_items:
                break
            remaining = budget.max_characters - used
            if remaining <= 0:
                break
            cleaned = row["text"].strip()
            if not cleaned:
                continue
            if len(cleaned) <= remaining:
                snippet = cleaned
            elif not items or remaining >= 120:
                snippet = clip_to_budget(cleaned, remaining, terms)
            else:
                continue
            if not snippet:
                continue
            source_ids = tuple(json.loads(row["source_ids_json"]))
            items.append(
                EvidenceItem(
                    evidence_id=row["summary_id"],
                    text=snippet,
                    source_ids=source_ids,
                    writer_role=row["writer_role"],
                    event_time=row["event_time"],
                    validity=row["validity"],
                    source_time_raw=row["source_time_raw"],
                )
            )
            used += len(snippet)
        return EvidencePacket(tuple(items), route=self.route_name)

    def close(self) -> None:
        if self._conn is not None:
            self._flush()
            self._conn.close()
            self._conn = None


class EviRecallMemory(TieredSummaryMemory):
    """Evidence-aware shared memory: provenance + authority validity filtering + bounded raw recovery.

    Ablation switches:
    - enable_validity=False (-validity): legacy ablation falling back to plain BM25 raw hits.
    - keep_pipeline_without_validity=True with enable_validity=False (-validity-only): keeps the full
      v4 retrieval pipeline (raw anchors, slot-quota summary fusion, neighbor expansion, DeepSearch)
      while dropping every validity signal, isolating validity cleanly.
    - enable_recovery=False (-recovery): disables bounded raw evidence recovery on affected summaries.
    """

    def __init__(
        self,
        *,
        enable_validity: bool = True,
        enable_recovery: bool = True,
        authoritative_roles: frozenset[str] = AUTHORITATIVE_ROLES,
        window_turns: int = 4,
        summary_max_chars: int = 640,
        keep_pipeline_without_validity: bool = False,
    ) -> None:
        super().__init__(window_turns=window_turns, summary_max_chars=summary_max_chars)
        self.enable_validity = bool(enable_validity)
        self.keep_pipeline_without_validity = bool(keep_pipeline_without_validity)
        self.enable_recovery = bool(enable_recovery)
        self.authoritative_roles = frozenset(r.strip().lower() for r in authoritative_roles)

    def _base_route(self) -> str:
        if self.enable_validity and self.enable_recovery:
            return "evirecall"
        if not self.enable_validity and self.enable_recovery and self.keep_pipeline_without_validity:
            return "evirecall-validity-only-off"
        if not self.enable_validity and self.enable_recovery:
            return "evirecall-no-validity"
        if self.enable_validity and not self.enable_recovery:
            return "evirecall-no-recovery"
        return "evirecall-no-validity-no-recovery"

    def _mark_affected_summaries(self, update_event: Observation, update_seq: int) -> list[str]:
        """Mark earlier summaries affected by an authoritative update without deleting them."""
        conn = self._require_conn()
        update_terms = set(query_terms(update_event.text))
        if not update_terms:
            return []
        affected_ids: list[str] = []
        earlier = conn.execute(
            "SELECT summary_id, text, validity, superseded_by_json FROM summaries WHERE max_raw_seq < ?",
            (update_seq,),
        ).fetchall()
        for row in earlier:
            sum_terms = set(query_terms(row["text"]))
            overlap = update_terms & sum_terms
            if not overlap:
                continue
            denom = max(1, min(len(update_terms), len(sum_terms)))
            ratio = len(overlap) / denom
            if len(overlap) >= 2 or ratio >= 0.35:
                new_validity = "superseded"
            else:
                new_validity = "uncertain" if row["validity"] != "superseded" else "superseded"
            sup_list = json.loads(row["superseded_by_json"])
            if update_event.source_id not in sup_list:
                sup_list.append(update_event.source_id)
            conn.execute(
                "UPDATE summaries SET validity = ?, superseded_by_json = ? WHERE summary_id = ?",
                (new_validity, json.dumps(sup_list), row["summary_id"]),
            )
            affected_ids.append(row["summary_id"])
            self._dirty = True
        return affected_ids

    def observe(self, event: Observation) -> None:
        if event.kind == "update":
            self.apply_update(event)
            return
        # Write-time invalidation is restricted to explicit authoritative updates (kind="update" /
        # apply_update). Ordinary observations are never heuristically invalidated at write time,
        # preventing over-invalidation across long multi-session chat histories (see ENG-005).
        super().observe(event)

    def apply_update(self, event: Observation) -> None:
        self._flush_pending_summary()
        auth = _is_authoritative(event.writer_role, self.authoritative_roles)
        seq = self._insert_raw(event, authoritative=auth)
        if seq is None or not event.text.strip():
            return
        if not self.enable_validity:
            # -validity ablation: store as unreviewed summary, do not invalidate prior summaries.
            self._create_summary_from_sources((event.source_id,), validity="unreviewed")
            return
        if not auth:
            # Core invariant: another agent repeating or asserting a claim does NOT acquire authority
            # and CANNOT supersede existing summaries.
            self._create_summary_from_sources((event.source_id,), validity="unreviewed")
            return
        self._create_summary_from_sources((event.source_id,), validity="current")
        self._mark_affected_summaries(event, seq)

    def recover_raw(
        self,
        source_ids: tuple[str, ...],
        budget: RetrievalBudget,
        *,
        query: str = "",
        validity_map: dict[str, str] | None = None,
    ) -> EvidencePacket:
        """Bounded raw evidence recovery for explicit source_ids (used by retrieval and Verifier hooks)."""
        self._require_conn()
        self._flush()
        terms = query_terms(query) if query else []
        rows = self._fetch_raw_by_ids(source_ids)
        items: list[EvidenceItem] = []
        used = 0
        multi_item = len(rows) > 1 and budget.max_items > 1
        # Prevent verbose non-authoritative assistant essays from starving other sessions' facts.
        non_auth_cap = (
            max(240, budget.max_characters // min(budget.max_items, 6))
            if multi_item
            else budget.max_characters
        )
        for row in rows:
            if len(items) >= budget.max_items:
                break
            remaining = budget.max_characters - used
            if remaining <= 0:
                break
            cleaned = row["text"].strip()
            effective_limit = remaining if row["is_authoritative"] == 1 else min(remaining, non_auth_cap)
            if len(cleaned) <= effective_limit:
                snippet = cleaned
            elif not items or effective_limit >= 120:
                snippet = clip_to_budget(cleaned, effective_limit, terms)
            else:
                continue
            if not snippet:
                continue
            sid = row["source_id"]
            if validity_map and sid in validity_map:
                validity = validity_map[sid]
            elif self.enable_validity and row["kind"] == "update" and row["is_authoritative"]:
                validity = "current"
            else:
                validity = "unreviewed"
            items.append(
                EvidenceItem(
                    evidence_id=sid,
                    text=snippet,
                    source_ids=(sid,),
                    writer_role=row["writer_role"],
                    event_time=row["timestamp"],
                    validity=validity,  # type: ignore[arg-type]
                    source_time_raw=row["source_time_raw"],
                )
            )
            used += len(snippet)
        return EvidencePacket(tuple(items), route=f"{self._base_route()}-recovered")

    def _same_session_neighbors(self, source_ids: list[str], *, limit_anchors: int = 3) -> list[str]:
        """Return immediate adjacent turn IDs within the same session for top anchors."""
        conn = self._require_conn()
        neighbors: list[str] = []
        for sid in source_ids[:limit_anchors]:
            row = conn.execute("SELECT seq, source_id FROM raw WHERE source_id = ?", (sid,)).fetchone()
            if row is None:
                continue
            bucket = _session_bucket(sid)
            for delta in (-1, 1):
                nb = conn.execute(
                    "SELECT source_id, text FROM raw WHERE seq = ?", (int(row["seq"]) + delta,)
                ).fetchone()
                if nb is not None and nb["text"].strip() and _session_bucket(nb["source_id"]) == bucket:
                    if nb["source_id"] not in neighbors:
                        neighbors.append(nb["source_id"])
        return neighbors

    def _superseded_source_ids(self) -> set[str]:
        if not self.enable_validity:
            return set()
        conn = self._require_conn()
        rows = conn.execute("SELECT source_ids_json FROM summaries WHERE validity = 'superseded'").fetchall()
        out: set[str] = set()
        for row in rows:
            out.update(json.loads(row["source_ids_json"]))
        return out

    def search_extra(
        self,
        queries: list[str],
        *,
        exclude_ids: set[str],
        budget: RetrievalBudget,
    ) -> EvidencePacket:
        """Bounded secondary retrieval (DeepSearch) for expansion queries across raw + summary layers."""
        self._require_conn()
        self._flush()
        superseded_ids = self._superseded_source_ids()
        candidate_ids: list[str] = []
        combined_terms: list[str] = []
        for q in queries[:3]:
            terms = query_terms(q)
            if not terms:
                continue
            combined_terms.extend(terms)
            for r in self._search_raw(terms, max(budget.max_items * 2, 12)):
                sid = r["source_id"]
                if sid not in exclude_ids and sid not in superseded_ids and sid not in candidate_ids:
                    candidate_ids.append(sid)
            for srow in self._search_summaries(terms, 4):
                if srow["validity"] == "superseded" and self.enable_validity:
                    continue
                for sid in json.loads(srow["source_ids_json"]):
                    if sid not in exclude_ids and sid not in superseded_ids and sid not in candidate_ids:
                        candidate_ids.append(sid)
        if not candidate_ids:
            return EvidencePacket((), route=f"{self._base_route()}-deepsearch")
        packet = self.recover_raw(
            tuple(candidate_ids),
            budget,
            query=" ".join(dict.fromkeys(combined_terms)),
        )
        return EvidencePacket(packet.items, route=f"{self._base_route()}-deepsearch", usage=packet.usage)

    def retrieve(self, query: str, budget: RetrievalBudget) -> EvidencePacket:
        self._require_conn()
        self._flush()
        terms = query_terms(query)
        if not terms:
            return EvidencePacket((), route=self._base_route())

        summary_rows = self._search_summaries(terms, max(budget.max_items * 4, 20))

        # Check if validity filtering is disabled (legacy -validity ablation).
        if not self.enable_validity and not self.keep_pipeline_without_validity:
            if not self.enable_recovery:
                return self._pack_summaries(summary_rows, budget, terms, route=self._base_route())
            # Without validity filtering, recover raw hits by ordinary BM25 without supersession logic.
            raw_rows = self._search_raw(terms, max(budget.max_items * 4, 20))
            return self._pack_raw(raw_rows, budget, terms, route=self._base_route())

        # Validity filtering is ENABLED (or -validity-only keeps the full pipeline with all summaries unreviewed).
        if self.enable_validity:
            affected_rows = [r for r in summary_rows if r["validity"] in ("superseded", "uncertain")]
            current_rows = [r for r in summary_rows if r["validity"] == "current"]
            unreviewed_rows = [r for r in summary_rows if r["validity"] == "unreviewed"]
        else:
            affected_rows, current_rows, unreviewed_rows = [], [], list(summary_rows)

        # If recovery is disabled (-recovery ablation), filter out superseded summaries
        # and return current/uncertain/unreviewed summaries only (no raw record lookup).
        if not self.enable_recovery:
            ordered = current_rows + [r for r in affected_rows if r["validity"] == "uncertain"] + unreviewed_rows
            return self._pack_summaries(ordered, budget, terms, route=self._base_route())

        # Full EviRecall (v2): query-scoped validity filtering + bounded raw evidence recovery.
        # 1) Always anchor on query-relevant BM25 raw hits so irrelevant turns never hijack the budget.
        # 2) If any query-relevant summary was explicitly superseded/uncertain via authoritative
        #    apply_update(), promote its superseding raw observation(s) ("current") and demote the
        #    superseded raw source(s) (preserving them with validity="superseded" if budget allows).
        # 3) On implicit-update histories (ordinary observations without explicit kind="update"),
        #    when multiple query-relevant authoritative turns span different timestamps/sequences,
        #    mark the newest relevant authoritative turn(s) "current" and earlier overlapping ones
        #    "uncertain" so downstream Answer/Verifier roles attend to temporal recency without
        #    evicting relevant BM25 matches.
        superseded_sources: set[str] = set()
        uncertain_sources: set[str] = set()
        superseding_ids: list[str] = []
        for row in affected_rows:
            sids = json.loads(row["source_ids_json"])
            if row["validity"] == "superseded":
                superseded_sources.update(sids)
            else:
                uncertain_sources.update(sids)
            for sup_id in json.loads(row["superseded_by_json"]):
                if sup_id not in superseding_ids:
                    superseding_ids.append(sup_id)

        current_source_ids: list[str] = []
        for row in current_rows:
            for sid in json.loads(row["source_ids_json"]):
                if sid not in current_source_ids and sid not in superseded_sources:
                    current_source_ids.append(sid)

        raw_hits = self._search_raw(terms, max(budget.max_items * 4, 24))

        validity_map: dict[str, str] = {}
        for sid in superseding_ids:
            validity_map[sid] = "current"
        for sid in current_source_ids:
            validity_map.setdefault(sid, "current")
        for sid in superseded_sources:
            validity_map.setdefault(sid, "superseded")
        for sid in uncertain_sources:
            validity_map.setdefault(sid, "uncertain")

        # Query-scoped temporal recency tagging among top relevant authoritative hits
        # (handles implicit knowledge-update histories without evicting high-BM25 hits).
        top_window = raw_hits[: max(budget.max_items, 8)]
        auth_top = [
            r for r in top_window
            if r["is_authoritative"] == 1 and r["source_id"] not in superseded_sources
        ]
        distinct_times = {
            (r["timestamp"] or r["source_time_raw"])
            for r in auth_top
            if (r["timestamp"] or r["source_time_raw"])
        }
        has_temporal_span = len(distinct_times) >= 2
        implicit_update_detected = False
        if self.enable_validity and has_temporal_span and auth_top:
            newest_row = max(auth_top, key=lambda r: int(r["seq"]))
            newest_seq = int(newest_row["seq"])
            newest_has_cue = _has_update_cue(newest_row["text"])
            if newest_has_cue:
                implicit_update_detected = True
            for r in auth_top:
                sid = r["source_id"]
                if sid in validity_map:
                    continue
                if int(r["seq"]) == newest_seq:
                    validity_map[sid] = "current"
                elif newest_has_cue or _has_update_cue(r["text"]):
                    validity_map[sid] = "uncertain"
            if newest_has_cue:
                for r in top_window:
                    sid = r["source_id"]
                    if r["is_authoritative"] != 1 and sid not in validity_map:
                        validity_map[sid] = "uncertain"

        prioritized_ids: list[str] = []
        # 1) Explicit authoritative superseding updates + current summaries (if any).
        for sid in superseding_ids + current_source_ids:
            if sid not in prioritized_ids:
                prioritized_ids.append(sid)

        # 2) Query-relevant BM25 raw hits (non-superseded first; when explicit or implicit
        #    authoritative updates exist, prioritize authoritative hits ahead of non-authoritative repetitions).
        active_rows = [r for r in raw_hits if r["source_id"] not in superseded_sources]
        if self.enable_validity and (superseding_ids or implicit_update_detected):
            active_rows = (
                [r for r in active_rows if r["is_authoritative"] == 1]
                + [r for r in active_rows if r["is_authoritative"] != 1]
            )
        active_hits = [r["source_id"] for r in active_rows]
        stale_hits = [r["source_id"] for r in raw_hits if r["source_id"] in superseded_sources]

        # 3) Slot-quota fusion: reserve dedicated top-k slots for cross-session summary turns
        #    and immediate same-session neighbor turns when budget.max_items >= 4 so multi-session
        #    and multi-turn evidence is actually reachable inside max_items.
        if budget.max_items >= 6:
            summary_quota, neighbor_quota = 2, 2
        elif budget.max_items >= 4:
            summary_quota, neighbor_quota = 1, 1
        else:
            summary_quota, neighbor_quota = 0, 0

        raw_quota = max(
            1,
            budget.max_items - len(prioritized_ids) - summary_quota - neighbor_quota,
        )
        added_raw = 0
        for sid in active_hits:
            if added_raw >= raw_quota:
                break
            if sid not in prioritized_ids:
                prioritized_ids.append(sid)
                added_raw += 1

        covered_sessions = {_session_bucket(sid) for sid in prioritized_ids}
        summary_cross_session: list[str] = []
        summary_other: list[str] = []
        conn = self._require_conn()
        for srow in (current_rows + unreviewed_rows)[:6]:
            sids = [sid for sid in json.loads(srow["source_ids_json"]) if sid not in superseded_sources]
            if not sids:
                continue
            # Prefer authoritative turns within each matched summary.
            ordered_sids: list[str] = []
            non_auth_sids: list[str] = []
            for sid in sids:
                r = conn.execute("SELECT is_authoritative FROM raw WHERE source_id = ?", (sid,)).fetchone()
                if r is not None and r["is_authoritative"] == 1:
                    ordered_sids.append(sid)
                else:
                    non_auth_sids.append(sid)
            for sid in ordered_sids + non_auth_sids:
                if sid in prioritized_ids or sid in summary_cross_session or sid in summary_other:
                    continue
                bucket = _session_bucket(sid)
                if bucket not in covered_sessions:
                    summary_cross_session.append(sid)
                    covered_sessions.add(bucket)
                    break  # One diverse anchor per novel session first.
                else:
                    summary_other.append(sid)

        added_sum = 0
        for sid in summary_cross_session:
            if added_sum >= summary_quota:
                break
            if sid not in prioritized_ids:
                prioritized_ids.append(sid)
                added_sum += 1

        neighbors = self._same_session_neighbors(active_hits, limit_anchors=3)
        added_nb = 0
        for sid in neighbors:
            if added_nb >= neighbor_quota:
                break
            if sid not in prioritized_ids and sid not in superseded_sources:
                prioritized_ids.append(sid)
                added_nb += 1

        # 4) Backfill any remaining slots (if quotas had fewer candidates or items got skipped).
        for sid in active_hits + summary_cross_session + summary_other + neighbors + stale_hits:
            if sid not in prioritized_ids:
                prioritized_ids.append(sid)

        recovered = bool(affected_rows or superseding_ids)
        packet = self.recover_raw(
            tuple(prioritized_ids),
            budget,
            query=query,
            validity_map=validity_map,
        )
        route = f"{self._base_route()}-recovered" if recovered else self._base_route()
        return EvidencePacket(packet.items, route=route, usage=packet.usage)

    def _pack_summaries(
        self,
        rows: list[sqlite3.Row],
        budget: RetrievalBudget,
        terms: list[str],
        *,
        route: str,
    ) -> EvidencePacket:
        items: list[EvidenceItem] = []
        used = 0
        for row in rows:
            if len(items) >= budget.max_items:
                break
            remaining = budget.max_characters - used
            if remaining <= 0:
                break
            cleaned = row["text"].strip()
            if not cleaned:
                continue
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
                    evidence_id=row["summary_id"],
                    text=snippet,
                    source_ids=tuple(json.loads(row["source_ids_json"])),
                    writer_role=row["writer_role"],
                    event_time=row["event_time"],
                    validity=row["validity"],
                    source_time_raw=row["source_time_raw"],
                )
            )
            used += len(snippet)
        return EvidencePacket(tuple(items), route=route)

    def _pack_raw(
        self,
        rows: list[sqlite3.Row],
        budget: RetrievalBudget,
        terms: list[str],
        *,
        route: str,
    ) -> EvidencePacket:
        items: list[EvidenceItem] = []
        used = 0
        for row in rows:
            if len(items) >= budget.max_items:
                break
            remaining = budget.max_characters - used
            if remaining <= 0:
                break
            cleaned = row["text"].strip()
            if not cleaned:
                continue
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
        return EvidencePacket(tuple(items), route=route)


def make_tiered_summary_memory() -> TieredSummaryMemory:
    """Zero-argument top-level factory for TieredSummaryMemory (native SQLite+FTS5 tiered baseline)."""
    return TieredSummaryMemory()


def make_evirecall_memory() -> EviRecallMemory:
    """Zero-argument top-level factory for full EviRecallMemory (validity + bounded raw recovery)."""
    return EviRecallMemory(enable_validity=True, enable_recovery=True)


def make_evirecall_no_validity_memory() -> EviRecallMemory:
    """Legacy ablation factory: EviRecall without validity filtering (-validity, plain BM25 raw fallback)."""
    return EviRecallMemory(enable_validity=False, enable_recovery=True)


def make_evirecall_validity_only_off_memory() -> EviRecallMemory:
    """Clean ablation factory: full v4 EviRecall pipeline with all validity signals removed (-validity-only)."""
    return EviRecallMemory(enable_validity=False, enable_recovery=True, keep_pipeline_without_validity=True)


def make_evirecall_no_recovery_memory() -> EviRecallMemory:
    """Ablation factory: EviRecall without raw evidence recovery (-recovery)."""
    return EviRecallMemory(enable_validity=True, enable_recovery=False)
