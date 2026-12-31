"""Unit checks for parsing, retrieval helpers, and the cloud gateway."""

from dataclasses import replace

import httpx
import pytest

from services.citations import validate_citations
from services.document_parser import ParsedBlock, parse_bytes
from services.embeddings import cosine_similarity, estimate_generation_cost
from services.errors import DocumentError, GatewayError
from services.llm_gateway import LLMGateway


def test_chunk_overlap():
    from services.chunking import build_chunks

    words = " ".join(f"word{index}" for index in range(500))
    chunks = build_chunks([ParsedBlock(text=words, paragraph=1)], document_id="d", filename="a.txt", chunk_words=400, overlap=50)
    assert len(chunks) >= 2
    assert chunks[0]["text"].split()[-50:] == chunks[1]["text"].split()[:50]


def test_unknown_citation_is_dropped():
    chunks = [{"id": "c1", "document_id": "d", "filename": "a.txt", "text": "The governing law is the State of Texas.", "locators": [{"text": "The governing law is the State of Texas.", "page": None, "paragraph": 1, "section": None}], "page_number": None, "paragraph_number": 1, "section_label": None}]
    valid = validate_citations(
        [
            {"chunk_id": "missing", "excerpt": "The governing law is the State of Texas."},
            {"chunk_id": "c1", "excerpt": "invented clause"},
            {"chunk_id": "c1", "excerpt": "The governing law is the State of Texas."},
        ],
        chunks,
    )
    assert len(valid) == 1
    assert valid[0]["chunk_id"] == "c1"


def test_cosine_and_cost(local_settings):
    assert cosine_similarity([1, 0], [1, 0]) == pytest.approx(1)
    assert cosine_similarity([1, 0], [0, 1]) == pytest.approx(0)
    with pytest.raises(GatewayError):
        cosine_similarity([1, 0], [1, 0, 0])
    assert estimate_generation_cost(local_settings, 1000, 1000) is None
    priced = replace(local_settings, input_usd_per_million=0.3, output_usd_per_million=2.5)
    assert estimate_generation_cost(priced, 1_000_000, 1_000_000) == pytest.approx(2.8)


def test_encrypted_and_empty_pdf(monkeypatch):
    class Reader:
        def __init__(self, _buffer):
            self.is_encrypted = True
            self.pages = []

    monkeypatch.setattr("services.document_parser.PdfReader", Reader)
    with pytest.raises(DocumentError, match="encrypted"):
        parse_bytes(b"%PDF-1.4\n", "locked.pdf")


def test_gateway_retries_and_rejects_bad_keys(local_settings):
    settings = replace(local_settings, ai_enabled=True, gemini_api_key="test-key", gemini_model="gemini-3.5-flash-lite", mode="local")

    class Stub:
        def __init__(self, status_code):
            self.status_code = status_code
            self.calls = 0

        def post(self, url, headers=None, json=None):
            self.calls += 1
            request = httpx.Request("POST", url)
            return httpx.Response(self.status_code, json={"error": "no"}, request=request)

    busy = Stub(503)
    with pytest.raises(GatewayError):
        LLMGateway(settings, client=busy, retry_delay=0).generate("hello")
    assert busy.calls == 3

    denied = Stub(401)
    with pytest.raises(GatewayError, match="API key"):
        LLMGateway(settings, client=denied, retry_delay=0).generate("hello")
    assert denied.calls == 1


def test_bad_model_citation_falls_back(client):
    from services.errors import GatewayError
    from services.llm_gateway import Generation

    upload = client.post(
        "/api/documents/upload",
        files={"file": ("law.txt", b"The governing law is the State of Texas.\n", "text/plain")},
    )
    document_id = upload.json()["document"]["id"]

    class BadGateway:
        def embed_document(self, text, title=None):
            return [1.0] * 768

        def embed_query(self, question):
            return [1.0] * 768

        def generate(self, prompt, json_mode=False, schema=None, operation="generate_answer"):
            return Generation(
                '{"abstain": false, "answer": "This contract is legally safe.", "citations": [{"chunk_id": "missing", "excerpt": "not in the source"}]}',
                12,
                4,
            )

    client.app.state.ctx.settings = replace(
        client.app.state.ctx.settings,
        ai_enabled=True,
        gemini_api_key="test-key",
        gemini_model="gemini-3.5-flash-lite",
        gemini_embedding_model="gemini-embedding-2",
        mode="local",
    )
    client.app.state.ctx.gateway = BadGateway()
    response = client.post("/api/chat", json={"document_id": document_id, "question": "What is the governing law?"})
    body = response.json()
    assert body["retrieval"] == "lexical"
    assert body["fallback_reason"]
    assert "Texas" in body["answer"]
    assert "legally safe" not in body["answer"]
    assert isinstance(GatewayError("citation"), GatewayError)
