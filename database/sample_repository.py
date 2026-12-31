"""Read-only repository of the bundled fictional contracts."""

from __future__ import annotations

from services.errors import WriteNotAllowed
from services.ingest import prepare_document

BUNDLE_DATE = "2026-03-01T00:00:00+00:00"

SAMPLE_SPECS = [
    {"id": "sample-mutual-nda", "filename": "mutual-nda.pdf"},
    {"id": "sample-vendor-services", "filename": "vendor-services-agreement.docx"},
    {"id": "sample-employment", "filename": "employment-agreement.txt"},
]


class SampleRepository:
    """Loads the three demonstration contracts from disk on each call. It never writes."""

    writes_enabled = False

    def __init__(self, settings) -> None:
        self.settings = settings

    def init(self) -> None:
        return None

    def _materialize(self) -> list[tuple[dict, list[dict]]]:
        loaded = []
        for spec in SAMPLE_SPECS:
            path = self.settings.sample_dir / spec["filename"]
            data = path.read_bytes()
            document, chunks = prepare_document(
                data,
                spec["filename"],
                max_bytes=None,
                chunk_words=self.settings.chunk_words,
                chunk_overlap=self.settings.chunk_overlap,
                document_id=spec["id"],
                synthetic=True,
                source="bundle",
                created_at=BUNDLE_DATE,
            )
            loaded.append((document, chunks))
        return loaded

    def _find(self, document_id: str) -> tuple[dict, list[dict]] | None:
        for document, chunks in self._materialize():
            if document["id"] == document_id:
                return document, chunks
        return None

    def save_document(self, document: dict, chunks: list[dict]) -> None:
        raise WriteNotAllowed()

    def find_by_hash(self, content_hash: str) -> dict | None:
        for document, _chunks in self._materialize():
            if document["content_hash"] == content_hash:
                return document
        return None

    def get_document(self, document_id: str) -> dict | None:
        found = self._find(document_id)
        return found[0] if found else None

    def list_documents(self) -> list[dict]:
        documents = []
        for document, _chunks in self._materialize():
            copy = dict(document)
            copy.pop("full_text", None)
            documents.append(copy)
        return documents

    def get_chunks(self, document_id: str) -> list[dict]:
        found = self._find(document_id)
        return found[1] if found else []

    def delete_document(self, document_id: str) -> bool:
        raise WriteNotAllowed()

    def count_documents(self) -> int:
        return len(SAMPLE_SPECS)

    def replace_analysis(self, document_id: str, payload: dict, mode: str) -> None:
        raise WriteNotAllowed()

    def get_analysis(self, document_id: str) -> dict | None:
        return None

    def replace_risks(self, document_id: str, findings: list[dict]) -> None:
        raise WriteNotAllowed()

    def list_risks(self, document_id: str) -> list[dict]:
        return []

    def add_query_event(self, event: dict) -> None:
        raise WriteNotAllowed()

    def add_feedback(self, feedback: dict) -> dict:
        raise WriteNotAllowed()

    def get_conversation(self, conversation_id: str) -> dict | None:
        return None

    def create_conversation(self, document_id: str) -> dict:
        raise WriteNotAllowed()

    def add_message(self, message: dict) -> dict:
        raise WriteNotAllowed()

    def list_messages(self, conversation_id: str) -> list[dict]:
        return []

    def get_embeddings(self, document_id: str, model: str, dimensions: int, input_format: str) -> dict[str, list[float]]:
        return {}

    def count_embeddings(self, document_id: str) -> int:
        return 0

    def save_embeddings(self, rows: list[dict]) -> None:
        raise WriteNotAllowed()

    def replace_embeddings(self, document_id: str, rows: list[dict]) -> None:
        raise WriteNotAllowed()

    def delete_stale_embeddings(self, document_id: str, model: str, dimensions: int, input_format: str) -> int:
        raise WriteNotAllowed()

    def add_ai_events(self, events: list[dict], *, source: str, request_id: str | None, document_id: str | None) -> None:
        raise WriteNotAllowed()

    def list_ai_events(self, limit: int = 50) -> list[dict]:
        return []

    def metrics(self) -> dict:
        raise WriteNotAllowed("Hosted mode does not keep server-side usage metrics.")

    def save_evaluation(self, results: dict) -> None:
        raise WriteNotAllowed()
