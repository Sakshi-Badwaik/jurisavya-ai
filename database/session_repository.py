"""Request-scoped, read-only repository for one browser-held session document.

Hosted uploads are never stored on the server. The browser keeps the parsed chunks and sends
them with each request; this repository serves that document for one request and falls back to
the bundled examples for everything else. Nothing is written.
"""

from __future__ import annotations

from services.errors import WriteNotAllowed


class SessionRepository:
    writes_enabled = False

    def __init__(self, base, document: dict, chunks: list[dict]) -> None:
        self.base = base
        self.document = document
        self.chunks = chunks

    def get_document(self, document_id: str) -> dict | None:
        return dict(self.document) if document_id == self.document["id"] else self.base.get_document(document_id)

    def get_chunks(self, document_id: str) -> list[dict]:
        if document_id == self.document["id"]:
            return [dict(chunk) for chunk in self.chunks]
        return self.base.get_chunks(document_id)

    def get_conversation(self, conversation_id: str) -> dict | None:
        return None

    def list_messages(self, conversation_id: str) -> list[dict]:
        return []

    def get_embeddings(self, document_id: str, model: str, dimensions: int, input_format: str) -> dict:
        return {}

    def count_embeddings(self, document_id: str) -> int:
        return 0

    def get_analysis(self, document_id: str) -> dict | None:
        return None

    def list_risks(self, document_id: str) -> list[dict]:
        return []

    def __getattr__(self, name: str):
        if name.startswith(("save_", "replace_", "add_", "create_", "delete_")):
            def refuse(*_args, **_kwargs):
                raise WriteNotAllowed()
            return refuse
        raise AttributeError(name)
