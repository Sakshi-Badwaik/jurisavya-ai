"""SQLite store for local mode. All queries are parameterized."""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from pathlib import Path

from services.failures import KINDS, kind_of
from services.textutil import utcnow

SCHEMA_PATH = Path(__file__).with_name("schema.sql")

# Columns added after the first release. Existing databases are migrated in place.
MIGRATIONS = {
    "embeddings": [
        ("input_format", "TEXT NOT NULL DEFAULT 'legacy'"),
        ("content_hash", "TEXT"),
    ],
    "messages": [("mode_label", "TEXT")],
    "risk_findings": [("source", "TEXT NOT NULL DEFAULT 'rule'"), ("ai_json", "TEXT")],
    "query_events": [("answer_mode", "TEXT")],
    "ai_events": [
        ("provider", "TEXT"),
        ("key_source", "TEXT"),
        ("requested_model", "TEXT"),
        ("provider_cost_usd", "REAL"),
        ("error_kind", "TEXT"),
    ],
}


AI_FINDING_KEYS = ("confirmed_by_ai", "ai_severity", "ai_rationale", "ai_citations", "related_citations", "detection_label")


class SqliteRepository:
    writes_enabled = True

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()

    def init(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
            for table, columns in MIGRATIONS.items():
                existing = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
                for name, definition in columns:
                    if name not in existing:
                        conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")

    @contextmanager
    def _connect(self):
        conn = sqlite3.connect(self.path, timeout=5)
        try:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def save_document(self, document: dict, chunks: list[dict]) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO documents (
                    id, filename, file_ext, content_hash, byte_size, status, preview,
                    full_text, page_count, synthetic, source, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    document["id"],
                    document["filename"],
                    document["file_ext"],
                    document["content_hash"],
                    document["byte_size"],
                    document["status"],
                    document.get("preview"),
                    document.get("full_text"),
                    document.get("page_count"),
                    1 if document.get("synthetic") else 0,
                    document.get("source") or "upload",
                    document["created_at"],
                    document["updated_at"],
                ),
            )
            conn.executemany(
                """
                INSERT INTO document_chunks (
                    id, document_id, filename, page_number, paragraph_number, section_label,
                    chunk_index, text, content_hash, word_count, locator_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        chunk["id"],
                        chunk["document_id"],
                        chunk["filename"],
                        chunk.get("page_number"),
                        chunk.get("paragraph_number"),
                        chunk.get("section_label"),
                        chunk["chunk_index"],
                        chunk["text"],
                        chunk["content_hash"],
                        chunk["word_count"],
                        chunk.get("locator_json") or json.dumps(chunk.get("locators") or []),
                        chunk.get("created_at") or utcnow(),
                    )
                    for chunk in chunks
                ],
            )

    def find_by_hash(self, content_hash: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM documents WHERE content_hash = ?", (content_hash,)).fetchone()
        return _document_row(row) if row else None

    def get_document(self, document_id: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM documents WHERE id = ?", (document_id,)).fetchone()
        return _document_row(row) if row else None

    def list_documents(self) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM documents ORDER BY created_at DESC, filename ASC").fetchall()
        return [_document_row(row, include_text=False) for row in rows]

    def get_chunks(self, document_id: str) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM document_chunks WHERE document_id = ? ORDER BY chunk_index ASC",
                (document_id,),
            ).fetchall()
        return [_chunk_row(row) for row in rows]

    def delete_document(self, document_id: str) -> bool:
        with self._lock, self._connect() as conn:
            cursor = conn.execute("DELETE FROM documents WHERE id = ?", (document_id,))
            return cursor.rowcount == 1

    def count_documents(self) -> int:
        with self._connect() as conn:
            return int(conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0])

    def replace_analysis(self, document_id: str, payload: dict, mode: str) -> None:
        now = utcnow()
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM contract_analyses WHERE document_id = ?", (document_id,))
            conn.execute(
                """
                INSERT INTO contract_analyses (id, document_id, payload_json, mode, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (str(uuid.uuid4()), document_id, json.dumps(payload), mode, now, now),
            )

    def get_analysis(self, document_id: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT payload_json FROM contract_analyses WHERE document_id = ? ORDER BY updated_at DESC LIMIT 1",
                (document_id,),
            ).fetchone()
        return json.loads(row["payload_json"]) if row else None

    def replace_risks(self, document_id: str, findings: list[dict]) -> None:
        now = utcnow()
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM risk_findings WHERE document_id = ?", (document_id,))
            conn.executemany(
                """
                INSERT INTO risk_findings (
                    id, document_id, category, title, severity, evidence, evidence_type,
                    citation_json, explanation, review_question, review_status, created_at, source, ai_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        finding.get("id") or str(uuid.uuid4()),
                        document_id,
                        finding["category"],
                        finding["title"],
                        finding["severity"],
                        finding["evidence"],
                        finding.get("evidence_type") or "quote",
                        json.dumps(finding.get("citation") or {}),
                        finding["explanation"],
                        finding["review_question"],
                        finding.get("review_status") or "needs_review",
                        finding.get("created_at") or now,
                        finding.get("source") or "rule",
                        json.dumps({key: finding[key] for key in AI_FINDING_KEYS if key in finding}),
                    )
                    for finding in findings
                ],
            )

    def list_risks(self, document_id: str) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM risk_findings WHERE document_id = ? ORDER BY created_at ASC",
                (document_id,),
            ).fetchall()
        return [_risk_row(row) for row in rows]

    def add_query_event(self, event: dict) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO query_events (
                    id, document_id, question, outcome, retrieval_mode, latency_ms,
                    retrieval_hit, cloud_used, input_tokens, output_tokens, estimated_cost_usd, created_at,
                    answer_mode
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event.get("id") or str(uuid.uuid4()),
                    event.get("document_id"),
                    event.get("question"),
                    event["outcome"],
                    event.get("retrieval_mode"),
                    event.get("latency_ms"),
                    event.get("retrieval_hit"),
                    1 if event.get("cloud_used") else 0,
                    event.get("input_tokens"),
                    event.get("output_tokens"),
                    event.get("estimated_cost_usd"),
                    event.get("created_at") or utcnow(),
                    event.get("answer_mode"),
                ),
            )

    def add_ai_events(self, events: list[dict], *, source: str, request_id: str | None, document_id: str | None) -> None:
        if not events:
            return
        now = utcnow()
        with self._lock, self._connect() as conn:
            conn.executemany(
                """
                INSERT INTO ai_events (
                    id, request_id, source, document_id, operation, model, status, http_status, attempts,
                    latency_ms, input_tokens, output_tokens, thought_tokens, estimated_cost_usd,
                    retrieval_method, chunk_ids_json, error, created_at,
                    provider, key_source, requested_model, provider_cost_usd, error_kind
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        str(uuid.uuid4()),
                        request_id,
                        source,
                        document_id,
                        event["operation"],
                        event.get("model"),
                        event.get("status") or "ok",
                        event.get("http_status"),
                        event.get("attempts"),
                        event.get("latency_ms"),
                        event.get("input_tokens"),
                        event.get("output_tokens"),
                        event.get("thought_tokens"),
                        event.get("estimated_cost_usd"),
                        event.get("retrieval_method"),
                        json.dumps(event["chunk_ids"]) if event.get("chunk_ids") is not None else None,
                        event.get("error"),
                        now,
                        event.get("provider"),
                        event.get("key_source"),
                        event.get("requested_model"),
                        event.get("provider_cost_usd"),
                        event.get("error_kind"),
                    )
                    for event in events
                ],
            )

    def list_ai_events(self, limit: int = 50) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM ai_events ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (limit,),
            ).fetchall()
        events = []
        for row in rows:
            event = dict(row)
            event["chunk_ids"] = json.loads(event.pop("chunk_ids_json") or "null")
            events.append(event)
        return events

    def ai_metrics(self) -> dict:
        cloud_ops = (
            "embed_document",
            "embed_query",
            "generate_answer",
            "generate_contract_review",
            "generate_explanation",
            "test_connection",
        )
        marks = ",".join("?" for _ in cloud_ops)
        with self._connect() as conn:
            by_op = conn.execute(
                f"""
                SELECT COALESCE(provider, 'gemini') AS provider_name, operation, model, COUNT(*) AS calls,
                       SUM(CASE WHEN status = 'ok' THEN 1 ELSE 0 END) AS ok,
                       AVG(latency_ms) AS avg_latency_ms,
                       SUM(input_tokens) AS input_tokens,
                       SUM(output_tokens) AS output_tokens,
                       SUM(thought_tokens) AS thought_tokens,
                       SUM(estimated_cost_usd) AS cost,
                       COUNT(estimated_cost_usd) AS priced
                FROM ai_events WHERE operation IN ({marks})
                GROUP BY provider_name, operation, model ORDER BY provider_name, operation
                """,
                cloud_ops,
            ).fetchall()
            fallbacks = int(conn.execute("SELECT COUNT(*) FROM ai_events WHERE operation = 'fallback'").fetchone()[0])
            fallback_rows = conn.execute(
                "SELECT error_kind, error, COUNT(*) AS n FROM ai_events WHERE operation = 'fallback' GROUP BY error_kind, error"
            ).fetchall()
            errors = conn.execute(
                f"SELECT error, COUNT(*) AS n FROM ai_events WHERE status = 'error' AND operation IN ({marks}) GROUP BY error",
                cloud_ops,
            ).fetchall()
            retrieval = conn.execute(
                "SELECT retrieval_method, COUNT(*) AS n FROM ai_events WHERE operation = 'retrieve' GROUP BY retrieval_method"
            ).fetchall()
            latency_rows = conn.execute(
                f"""SELECT COALESCE(provider, 'gemini') AS provider_name, operation, latency_ms FROM ai_events
                WHERE status = 'ok' AND latency_ms IS NOT NULL AND operation IN ({marks})""",
                cloud_ops,
            ).fetchall()
            reported = conn.execute(
                f"SELECT SUM(provider_cost_usd) AS total, COUNT(provider_cost_usd) AS n FROM ai_events WHERE status = 'ok' AND operation IN ({marks})",
                cloud_ops,
            ).fetchone()
        operations = []
        calls = ok_calls = priced = 0
        cost_total = 0.0
        for row in by_op:
            calls += row["calls"]
            ok_calls += row["ok"]
            priced += row["priced"]
            cost_total += row["cost"] or 0.0
            operations.append(
                {
                    "provider": row["provider_name"],
                    "operation": row["operation"],
                    "model": row["model"],
                    "calls": row["calls"],
                    "succeeded": row["ok"],
                    "average_latency_ms": row["avg_latency_ms"],
                    "input_tokens": row["input_tokens"],
                    "output_tokens": row["output_tokens"],
                    "thought_tokens": row["thought_tokens"],
                    "estimated_cost_usd": row["cost"] if row["priced"] == row["ok"] and row["ok"] else None,
                }
            )
        if ok_calls == 0:
            cost = None
            cost_note = "No successful cloud calls have been logged."
        elif priced == ok_calls:
            cost = cost_total
            cost_note = (
                "Gemini calls use the paid-tier list-price equivalent from configured prices. "
                "OpenRouter calls use the charge OpenRouter reported, which is $0 for free models."
            )
        else:
            cost = None
            cost_note = "Some calls had no configured price or no reported token count, so the estimate is unknown."
        return {
            "cloud_calls": calls,
            "cloud_calls_succeeded": ok_calls,
            "cloud_errors": calls - ok_calls,
            "fallback_events": fallbacks,
            "fallbacks_by_class": _fallback_classes(fallback_rows),
            "errors": [{"error": row["error"], "count": row["n"]} for row in errors],
            "retrieval_methods": {row["retrieval_method"]: row["n"] for row in retrieval},
            "operations": operations,
            "estimated_paid_tier_cost_usd": cost,
            "latency_distribution": _latency_distribution(latency_rows),
            "provider_reported_cost_usd": reported["total"] if reported["n"] else None,
            "provider_reported_cost_calls": reported["n"],
            "successful_generations": sum(
                row["ok"] for row in by_op if row["operation"] in ("generate_answer", "generate_contract_review", "generate_explanation")
            ),
            "estimated_cost_note": cost_note,
            "billed_cost_usd": None,
            "billed_cost_note": (
                "Not reported by the Gemini API. Check billing in Google AI Studio or Cloud Billing. "
                "OpenRouter's per-request charge is shown in the estimate; check your OpenRouter activity page to confirm."
            ),
        }

    def add_feedback(self, feedback: dict) -> dict:
        row = {
            "id": feedback.get("id") or str(uuid.uuid4()),
            "message_id": feedback.get("message_id"),
            "document_id": feedback.get("document_id"),
            "rating": feedback["rating"],
            "comment": feedback.get("comment"),
            "created_at": feedback.get("created_at") or utcnow(),
        }
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO feedback (id, message_id, document_id, rating, comment, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (row["id"], row["message_id"], row["document_id"], row["rating"], row["comment"], row["created_at"]),
            )
        return row

    def get_conversation(self, conversation_id: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM conversations WHERE id = ?", (conversation_id,)).fetchone()
        if row is None:
            return None
        return {
            "id": row["id"],
            "document_id": row["document_id"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def create_conversation(self, document_id: str) -> dict:
        now = utcnow()
        conversation = {"id": str(uuid.uuid4()), "document_id": document_id, "created_at": now, "updated_at": now}
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO conversations (id, document_id, created_at, updated_at) VALUES (?, ?, ?, ?)",
                (conversation["id"], document_id, now, now),
            )
        return conversation

    def add_message(self, message: dict) -> dict:
        row = {
            "id": message.get("id") or str(uuid.uuid4()),
            "conversation_id": message["conversation_id"],
            "role": message["role"],
            "content": message["content"],
            "retrieval": message.get("retrieval"),
            "citations": message.get("citations") or [],
            "abstained": bool(message.get("abstained")),
            "created_at": message.get("created_at") or utcnow(),
            "mode_label": message.get("mode_label"),
        }
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO messages (
                    id, conversation_id, role, content, retrieval, citations_json, abstained, created_at, mode_label
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    row["id"],
                    row["conversation_id"],
                    row["role"],
                    row["content"],
                    row["retrieval"],
                    json.dumps(row["citations"]),
                    1 if row["abstained"] else 0,
                    row["created_at"],
                    row["mode_label"],
                ),
            )
            conn.execute(
                "UPDATE conversations SET updated_at = ? WHERE id = ?",
                (row["created_at"], row["conversation_id"]),
            )
        return row

    def list_messages(self, conversation_id: str) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM messages WHERE conversation_id = ? ORDER BY created_at ASC, rowid ASC",
                (conversation_id,),
            ).fetchall()
        return [_message_row(row) for row in rows]

    def get_embeddings(self, document_id: str, model: str, dimensions: int, input_format: str) -> dict[str, list[float]]:
        """Vectors for this profile whose chunk text has not changed since it was embedded."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT e.chunk_id, e.vector_json FROM embeddings e
                JOIN document_chunks c ON c.id = e.chunk_id AND c.content_hash = e.content_hash
                WHERE e.document_id = ? AND e.model = ? AND e.dimensions = ? AND e.input_format = ?
                """,
                (document_id, model, dimensions, input_format),
            ).fetchall()
        return {row["chunk_id"]: json.loads(row["vector_json"]) for row in rows}

    def count_embeddings(self, document_id: str) -> int:
        with self._connect() as conn:
            return int(conn.execute("SELECT COUNT(*) FROM embeddings WHERE document_id = ?", (document_id,)).fetchone()[0])

    def save_embeddings(self, rows: list[dict]) -> None:
        with self._lock, self._connect() as conn:
            _insert_embeddings(conn, rows)

    def replace_embeddings(self, document_id: str, rows: list[dict]) -> None:
        """Swap every vector for a document in one transaction, so a failure keeps the old index."""
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM embeddings WHERE document_id = ?", (document_id,))
            _insert_embeddings(conn, rows)

    def delete_stale_embeddings(self, document_id: str, model: str, dimensions: int, input_format: str) -> int:
        with self._lock, self._connect() as conn:
            cursor = conn.execute(
                """
                DELETE FROM embeddings WHERE document_id = ? AND NOT (
                    model = ? AND dimensions = ? AND input_format = ?
                    AND content_hash = (SELECT content_hash FROM document_chunks WHERE id = embeddings.chunk_id)
                )
                """,
                (document_id, model, dimensions, input_format),
            )
            return cursor.rowcount

    def metrics(self) -> dict:
        with self._connect() as conn:
            documents = int(conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0])
            contracts = int(conn.execute("SELECT COUNT(DISTINCT document_id) FROM contract_analyses").fetchone()[0])
            risks = int(conn.execute("SELECT COUNT(*) FROM risk_findings").fetchone()[0])
            questions = int(
                conn.execute("SELECT COUNT(*) FROM query_events WHERE outcome IN ('answered', 'insufficient')").fetchone()[0]
            )
            answered = int(conn.execute("SELECT COUNT(*) FROM query_events WHERE outcome = 'answered'").fetchone()[0])
            insufficient = int(
                conn.execute("SELECT COUNT(*) FROM query_events WHERE outcome = 'insufficient'").fetchone()[0]
            )
            hits = int(conn.execute("SELECT COUNT(*) FROM query_events WHERE retrieval_hit = 1").fetchone()[0])
            latency_rows = conn.execute(
                "SELECT latency_ms FROM query_events WHERE latency_ms IS NOT NULL AND outcome IN ('answered', 'insufficient')"
            ).fetchall()
            positive = int(conn.execute("SELECT COUNT(*) FROM feedback WHERE rating = 'positive'").fetchone()[0])
            negative = int(conn.execute("SELECT COUNT(*) FROM feedback WHERE rating = 'negative'").fetchone()[0])
            cloud = int(conn.execute("SELECT COUNT(*) FROM query_events WHERE cloud_used = 1").fetchone()[0])
            token_row = conn.execute(
                """
                SELECT SUM(input_tokens), SUM(output_tokens), COUNT(input_tokens), COUNT(*)
                FROM query_events WHERE cloud_used = 1
                """
            ).fetchone()
            cost_row = conn.execute(
                """
                SELECT SUM(estimated_cost_usd), COUNT(estimated_cost_usd), COUNT(*)
                FROM query_events WHERE cloud_used = 1
                """
            ).fetchone()
            modes = conn.execute(
                """
                SELECT COALESCE(answer_mode, 'unrecorded') AS mode, COUNT(*) AS n FROM query_events
                WHERE outcome IN ('answered', 'insufficient') GROUP BY mode
                """
            ).fetchall()
            severities = conn.execute(
                "SELECT severity, COUNT(*) AS n FROM risk_findings GROUP BY severity"
            ).fetchall()
            recent_docs = conn.execute(
                "SELECT id, filename, created_at, source FROM documents ORDER BY created_at DESC LIMIT 6"
            ).fetchall()
            recent_questions = conn.execute(
                """
                SELECT question, outcome, created_at, latency_ms FROM query_events
                WHERE outcome IN ('answered', 'insufficient')
                ORDER BY created_at DESC LIMIT 6
                """
            ).fetchall()
        latencies = [row["latency_ms"] for row in latency_rows]
        input_tokens = token_row[0] if token_row and token_row[2] else None
        output_tokens = token_row[1] if token_row and token_row[2] else None
        if cloud == 0:
            cost = None
            cost_note = "No cloud AI calls have been made."
        elif cost_row and cost_row[1] == cost_row[2] and cost_row[0] is not None:
            cost = cost_row[0]
            cost_note = "Estimated from configured per-million token prices."
        else:
            cost = None
            cost_note = "Cloud calls occurred, but verified pricing is not configured, so cost is unknown."
        severity_map = {"High": 0, "Medium": 0, "Low": 0}
        for row in severities:
            severity_map[row["severity"]] = row["n"]
        activity = [
            {
                "type": "document",
                "label": f"Processed {row['filename']}",
                "detail": "Bundled sample import" if row["source"] == "bundle" else "Upload",
                "created_at": row["created_at"],
            }
            for row in recent_docs
        ]
        activity.extend(
            {
                "type": "question",
                "label": row["question"] or "Question",
                "detail": row["outcome"],
                "created_at": row["created_at"],
            }
            for row in recent_questions
        )
        activity.sort(key=lambda item: item["created_at"], reverse=True)
        retrieval_attempts = answered + insufficient
        return {
            "documents_processed": documents,
            "contracts_reviewed": contracts,
            "risks_identified": risks,
            "questions_asked": questions,
            "answers_returned": answered,
            "insufficient_responses": insufficient,
            "retrieval_success_rate": (hits / retrieval_attempts) if retrieval_attempts else None,
            "average_latency_ms": (sum(latencies) / len(latencies)) if latencies else None,
            "median_latency_ms": _median(latencies),
            "positive_feedback": positive,
            "negative_feedback": negative,
            "cloud_requests": cloud,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "estimated_cost_usd": cost,
            "estimated_cost_note": cost_note,
            "answer_modes": {row["mode"]: row["n"] for row in modes},
            "severity": severity_map,
            "recent_activity": activity[:8],
        }

    def save_evaluation(self, results: dict) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO evaluation_runs (id, mode, results_json, created_at) VALUES (?, ?, ?, ?)",
                (str(uuid.uuid4()), results.get("mode") or "extractive", json.dumps(results), utcnow()),
            )


def _insert_embeddings(conn, rows: list[dict]) -> None:
    now = utcnow()
    conn.executemany(
        """
        INSERT INTO embeddings (
            id, chunk_id, document_id, model, dimensions, vector_json, created_at, input_format, content_hash
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(chunk_id, model, dimensions) DO UPDATE SET
            vector_json = excluded.vector_json,
            input_format = excluded.input_format,
            content_hash = excluded.content_hash,
            created_at = excluded.created_at
        """,
        [
            (
                row.get("id") or str(uuid.uuid4()),
                row["chunk_id"],
                row["document_id"],
                row["model"],
                row["dimensions"],
                json.dumps(row["vector"]),
                row.get("created_at") or now,
                row["input_format"],
                row["content_hash"],
            )
            for row in rows
        ],
    )


def _median(values: list[int]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return float(ordered[mid])
    return (ordered[mid - 1] + ordered[mid]) / 2


def _document_row(row: sqlite3.Row, *, include_text: bool = True) -> dict:
    document = {
        "id": row["id"],
        "filename": row["filename"],
        "file_ext": row["file_ext"],
        "content_hash": row["content_hash"],
        "byte_size": row["byte_size"],
        "status": row["status"],
        "preview": row["preview"],
        "page_count": row["page_count"],
        "synthetic": bool(row["synthetic"]),
        "source": row["source"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }
    if include_text:
        document["full_text"] = row["full_text"]
    return document


def _chunk_row(row: sqlite3.Row) -> dict:
    locators = json.loads(row["locator_json"] or "[]")
    return {
        "id": row["id"],
        "document_id": row["document_id"],
        "filename": row["filename"],
        "page_number": row["page_number"],
        "paragraph_number": row["paragraph_number"],
        "section_label": row["section_label"],
        "chunk_index": row["chunk_index"],
        "text": row["text"],
        "content_hash": row["content_hash"],
        "word_count": row["word_count"],
        "locators": locators,
        "locator_json": row["locator_json"],
        "created_at": row["created_at"],
    }


def _risk_row(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "document_id": row["document_id"],
        "category": row["category"],
        "title": row["title"],
        "severity": row["severity"],
        "evidence": row["evidence"],
        "evidence_type": row["evidence_type"],
        "citation": json.loads(row["citation_json"] or "{}"),
        "explanation": row["explanation"],
        "review_question": row["review_question"],
        "review_status": row["review_status"],
        "created_at": row["created_at"],
        "source": row["source"],
        **json.loads(row["ai_json"] or "{}"),
    }


def _message_row(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "conversation_id": row["conversation_id"],
        "role": row["role"],
        "content": row["content"],
        "retrieval": row["retrieval"],
        "citations": json.loads(row["citations_json"] or "[]"),
        "abstained": bool(row["abstained"]),
        "created_at": row["created_at"],
        "mode_label": row["mode_label"],
    }


def _fallback_classes(rows) -> dict:
    """Fallbacks split into connection failures, model-quality failures, and policy blocks."""
    counts = {"connection": 0, "quality": 0, "policy": 0}
    for row in rows:
        kind = row["error_kind"] if row["error_kind"] in KINDS else kind_of(row["error"])
        counts[KINDS[kind][0]] += row["n"]
    return counts


def _latency_distribution(rows) -> list[dict]:
    """Nearest-rank percentiles of successful call latency, per provider and operation kind."""
    groups: dict[tuple[str, str], list[int]] = {}
    for row in rows:
        kind = "embedding" if row["operation"].startswith("embed") else "generation"
        groups.setdefault((row["provider_name"], kind), []).append(int(row["latency_ms"]))
    result = []
    for (provider, kind), values in sorted(groups.items()):
        values.sort()

        def rank(share: float) -> int:
            return values[max(0, min(len(values) - 1, -(-int(share * 100) * len(values) // 100) - 1))]

        result.append(
            {"provider": provider, "kind": kind, "calls": len(values), "min_ms": values[0],
             "p50_ms": rank(0.5), "p90_ms": rank(0.9), "max_ms": values[-1]}
        )
    return result

