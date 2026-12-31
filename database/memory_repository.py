"""In-memory store used by the evaluation runner. It is discarded after the request."""

from __future__ import annotations

import uuid

from services.textutil import utcnow


class MemoryRepository:
    writes_enabled = True

    def __init__(self) -> None:
        self.documents: dict[str, dict] = {}
        self.chunks: dict[str, list[dict]] = {}
        self.analyses: dict[str, dict] = {}
        self.risks: dict[str, list[dict]] = {}
        self.conversations: dict[str, dict] = {}
        self.messages: dict[str, list[dict]] = {}
        self.events: list[dict] = []
        self.feedback: list[dict] = []
        self.embeddings: dict[tuple[str, str, int, str], dict[str, dict]] = {}
        self.evaluations: list[dict] = []
        self.ai_events: list[dict] = []

    def init(self) -> None:
        return None

    def save_document(self, document: dict, chunks: list[dict]) -> None:
        self.documents[document["id"]] = dict(document)
        self.chunks[document["id"]] = [dict(chunk) for chunk in chunks]

    def find_by_hash(self, content_hash: str) -> dict | None:
        for document in self.documents.values():
            if document["content_hash"] == content_hash:
                return dict(document)
        return None

    def get_document(self, document_id: str) -> dict | None:
        document = self.documents.get(document_id)
        return dict(document) if document else None

    def list_documents(self) -> list[dict]:
        rows = []
        for document in self.documents.values():
            copy = dict(document)
            copy.pop("full_text", None)
            rows.append(copy)
        return rows

    def get_chunks(self, document_id: str) -> list[dict]:
        return [dict(chunk) for chunk in self.chunks.get(document_id, [])]

    def delete_document(self, document_id: str) -> bool:
        if document_id not in self.documents:
            return False
        del self.documents[document_id]
        self.chunks.pop(document_id, None)
        self.analyses.pop(document_id, None)
        self.risks.pop(document_id, None)
        self.embeddings = {key: value for key, value in self.embeddings.items() if key[0] != document_id}
        for conversation in list(self.conversations.values()):
            if conversation["document_id"] == document_id:
                self.messages.pop(conversation["id"], None)
                del self.conversations[conversation["id"]]
        return True

    def count_documents(self) -> int:
        return len(self.documents)

    def replace_analysis(self, document_id: str, payload: dict, mode: str) -> None:
        self.analyses[document_id] = {"payload": payload, "mode": mode, "created_at": utcnow()}

    def get_analysis(self, document_id: str) -> dict | None:
        stored = self.analyses.get(document_id)
        return dict(stored["payload"]) if stored else None

    def replace_risks(self, document_id: str, findings: list[dict]) -> None:
        self.risks[document_id] = [dict(finding) for finding in findings]

    def list_risks(self, document_id: str) -> list[dict]:
        return [dict(finding) for finding in self.risks.get(document_id, [])]

    def add_query_event(self, event: dict) -> None:
        self.events.append(dict(event))

    def add_feedback(self, feedback: dict) -> dict:
        row = dict(feedback)
        row.setdefault("id", str(uuid.uuid4()))
        row.setdefault("created_at", utcnow())
        self.feedback.append(row)
        return row

    def get_conversation(self, conversation_id: str) -> dict | None:
        conversation = self.conversations.get(conversation_id)
        return dict(conversation) if conversation else None

    def create_conversation(self, document_id: str) -> dict:
        now = utcnow()
        conversation = {"id": str(uuid.uuid4()), "document_id": document_id, "created_at": now, "updated_at": now}
        self.conversations[conversation["id"]] = conversation
        self.messages[conversation["id"]] = []
        return dict(conversation)

    def add_message(self, message: dict) -> dict:
        row = dict(message)
        row.setdefault("id", str(uuid.uuid4()))
        row.setdefault("created_at", utcnow())
        row.setdefault("citations", [])
        self.messages.setdefault(row["conversation_id"], []).append(row)
        return row

    def list_messages(self, conversation_id: str) -> list[dict]:
        return [dict(message) for message in self.messages.get(conversation_id, [])]

    def get_embeddings(self, document_id: str, model: str, dimensions: int, input_format: str) -> dict[str, list[float]]:
        hashes = {chunk["id"]: chunk["content_hash"] for chunk in self.chunks.get(document_id, [])}
        stored = self.embeddings.get((document_id, model, dimensions, input_format), {})
        return {
            chunk_id: list(row["vector"])
            for chunk_id, row in stored.items()
            if hashes.get(chunk_id) == row["content_hash"]
        }

    def count_embeddings(self, document_id: str) -> int:
        return sum(len(rows) for key, rows in self.embeddings.items() if key[0] == document_id)

    def save_embeddings(self, rows: list[dict]) -> None:
        for row in rows:
            key = (row["document_id"], row["model"], row["dimensions"], row["input_format"])
            self.embeddings.setdefault(key, {})[row["chunk_id"]] = {
                "vector": list(row["vector"]),
                "content_hash": row["content_hash"],
            }

    def replace_embeddings(self, document_id: str, rows: list[dict]) -> None:
        self.embeddings = {key: value for key, value in self.embeddings.items() if key[0] != document_id}
        self.save_embeddings(rows)

    def delete_stale_embeddings(self, document_id: str, model: str, dimensions: int, input_format: str) -> int:
        keep = (document_id, model, dimensions, input_format)
        fresh = self.get_embeddings(*keep)
        removed = self.count_embeddings(document_id) - len(fresh)
        current = self.embeddings.get(keep, {})
        self.embeddings = {key: value for key, value in self.embeddings.items() if key[0] != document_id}
        if fresh:
            self.embeddings[keep] = {chunk_id: current[chunk_id] for chunk_id in fresh}
        return removed

    def add_ai_events(self, events: list[dict], *, source: str, request_id: str | None, document_id: str | None) -> None:
        for event in events:
            self.ai_events.append({**event, "source": source, "request_id": request_id, "document_id": document_id})

    def list_ai_events(self, limit: int = 50) -> list[dict]:
        return [dict(event) for event in reversed(self.ai_events[-limit:])]

    def ai_metrics(self) -> dict:
        return {"cloud_calls": len([event for event in self.ai_events if event.get("operation", "").startswith(("embed", "generate"))])}

    def metrics(self) -> dict:
        return {"documents_processed": len(self.documents), "questions_asked": len(self.events)}

    def save_evaluation(self, results: dict) -> None:
        self.evaluations.append(results)
