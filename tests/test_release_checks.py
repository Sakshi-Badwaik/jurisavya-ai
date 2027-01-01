"""Phase 4 release checks: operating modes, index reuse, conflicting clauses, and absence wording. Offline."""

import shutil
from dataclasses import replace

import pytest

from config import ROOT
from database.sqlite_repository import SqliteRepository
from services.embeddings import ensure_index, index_status
from services.risk_engine import assess_risks
from test_cloud_ai import FakeGateway, _chunk_with, _cloud, _upload
from test_openrouter import FREE_MODEL, USER_KEY, FakeHTTP, _answer, _ask, _setup, or_payload, studio

CONFLICT_TEXT = (
    "Section 1: Governing law\nThe governing law is the State of Texas.\n"
    "Section 2: Termination\nThe Supplier may terminate this Agreement immediately for convenience.\n"
    "Either party may terminate this Agreement on sixty (60) days written notice.\n"
    "These termination terms conflict: sixty (60) days notice versus immediate termination.\n"
)
IMMEDIATE = "The Supplier may terminate this Agreement immediately for convenience."
NOTICE = "Either party may terminate this Agreement on sixty (60) days written notice."
REMARK = "These termination terms conflict: sixty (60) days notice versus immediate termination."
QUESTION = "How can the Supplier terminate this Agreement?"


# Operating modes. Each mode must call only the services it names.


@pytest.mark.parametrize(
    "mode, headers, hosts, gemini_generate, gemini_query, retrieval, provider",
    [
        ("gemini+gemini_embeddings", {}, [], 1, 1, "semantic", "gemini"),
        ("openrouter+gemini_embeddings", studio(retrieval="semantic"), ["openrouter.ai"], 0, 1, "semantic", "openrouter"),
        ("openrouter+lexical", studio(retrieval="lexical"), ["openrouter.ai"], 0, 0, "lexical", "openrouter"),
    ],
)
def test_cloud_operating_modes(client, local_settings, mode, headers, hosts, gemini_generate, gemini_query, retrieval, provider):
    document_id = _upload(client)
    gemini = FakeGateway()
    http = FakeHTTP()
    _setup(client, http, settings=_cloud(local_settings), gateway=gemini)
    gemini.answer = _answer(client, document_id)
    http.chat = [(200, or_payload(_answer(client, document_id)))]
    payload = _ask(client, document_id, headers).json()
    assert payload["mode_label"] == "cloud_ai", mode
    assert payload["generation_provider"] == provider
    assert payload["retrieval"] == retrieval
    assert payload["embedding_model"] == ("gemini-embedding-2" if retrieval == "semantic" else None)
    assert http.hosts() == hosts
    assert (gemini.generate_calls, gemini.query_calls) == (gemini_generate, gemini_query)
    assert payload["citations"][0]["excerpt"] == "The governing law is the State of Texas."


def test_extractive_mode_makes_no_cloud_call(client):
    document_id = _upload(client)
    gemini = FakeGateway()
    http = FakeHTTP()
    _setup(client, http, gateway=gemini)
    payload = _ask(client, document_id, {}).json()
    assert payload["mode_label"] == "extractive" and payload["cloud_used"] is False
    assert http.calls == [] and (gemini.generate_calls, gemini.query_calls, gemini.document_calls) == (0, 0, 0)


def test_after_disconnect_requests_use_no_user_key(client):
    """The browser forgets the key on Disconnect, so the next request has no Studio headers."""
    document_id = _upload(client)
    http = FakeHTTP(chat=[(200, or_payload(_answer(client, document_id)))])
    _setup(client, http)
    assert _ask(client, document_id, studio()).json()["key_source"] == "user"
    after = _ask(client, document_id, {}).json()
    assert after["mode_label"] == "extractive" and after["cloud_used"] is False
    assert len(http.calls) == 1
    assert USER_KEY not in after["answer"]


# Index reuse


class NoEmbedding(FakeGateway):
    def embed_document(self, text, title=None):
        raise AssertionError("A cached chunk was embedded again.")


@pytest.mark.skipif(not (ROOT / "data" / "jurisavya.db").exists(), reason="no local index to check")
def test_existing_local_index_is_reused_without_embedding(tmp_path, local_settings):
    """Runs on a copy, so the real database is never changed."""
    copy = tmp_path / "copy.db"
    shutil.copy(ROOT / "data" / "jurisavya.db", copy)
    repo = SqliteRepository(copy)
    repo.init()
    settings = replace(_cloud(local_settings), database_path=copy)
    documents = [doc for doc in repo.list_documents() if repo.count_embeddings(doc["id"])]
    if not documents:
        pytest.skip("the local database has no stored vectors")
    for document in documents:
        chunks = repo.get_chunks(document["id"])
        status = index_status(repo, settings, document["id"], chunks)
        assert status["status"] == "indexed" and status["indexed_chunks"] == len(chunks)
        vectors, created = ensure_index(repo, NoEmbedding(), settings, chunks, document["id"])
        assert created == 0 and len(vectors) == len(chunks)


# Conflicting clauses


def _conflict_answer(client, document_id, answer, excerpts):
    chunk = _chunk_with(client, document_id, IMMEDIATE)
    return {"abstain": False, "answer": answer, "citations": [{"chunk_id": chunk["id"], "excerpt": e} for e in excerpts]}


def test_conflict_with_one_side_quoted_gets_the_other_side_added_and_labeled(client):
    document_id = _upload(client, CONFLICT_TEXT, "conflict.txt")
    http = FakeHTTP()
    _setup(client, http)
    answer = "The termination clauses conflict: the Supplier may terminate immediately, versus sixty (60) days notice."
    http.chat = [(200, or_payload(_conflict_answer(client, document_id, answer, [IMMEDIATE, REMARK])))]
    payload = _ask(client, document_id, studio(), QUESTION).json()
    assert payload["mode_label"] == "cloud_ai"
    excerpts = [c["excerpt"] for c in payload["citations"]]
    assert excerpts == [IMMEDIATE, REMARK, NOTICE]
    added = payload["citations"][2]
    assert added["added_by"] == "verifier" and "citation verifier" in added["note"]
    assert [c.get("added_by") for c in payload["citations"][:2]] == [None, None]


def test_conflict_quoted_only_as_a_remark_without_a_findable_side_is_rejected(client):
    text = "Section 1: Fees\nAll fees are due immediately upon invoice.\nThese fee terms conflict with the order form.\n"
    document_id = _upload(client, text, "fees.txt")
    http = FakeHTTP()
    _setup(client, http)
    chunk = _chunk_with(client, document_id, "All fees")
    answer = {
        "abstain": False,
        "answer": "The fee terms conflict: fees are due immediately upon invoice.",
        "citations": [{"chunk_id": chunk["id"], "excerpt": "All fees are due immediately upon invoice."}],
    }
    http.chat = [(200, or_payload(answer))]
    payload = _ask(client, document_id, studio(), "When are fees due?").json()
    assert payload["mode_label"] == "extractive_fallback"
    assert "quotes the clause for only one side" in payload["fallback_reason"]


def test_quote_block_holding_both_sides_is_kept_unchanged(client):
    document_id = _upload(client, CONFLICT_TEXT, "conflict.txt")
    http = FakeHTTP()
    _setup(client, http)
    block = f"{IMMEDIATE}\n{NOTICE}\n{REMARK}"
    answer = "The termination clauses conflict: immediate termination versus sixty (60) days notice."
    http.chat = [(200, or_payload(_conflict_answer(client, document_id, answer, [block])))]
    payload = _ask(client, document_id, studio(), QUESTION).json()
    assert payload["mode_label"] == "cloud_ai"
    assert len(payload["citations"]) == 1 and "added_by" not in payload["citations"][0]


def test_answer_saying_there_is_no_conflict_is_not_treated_as_a_conflict(client):
    document_id = _upload(client)
    http = FakeHTTP()
    _setup(client, http)
    http.chat = [(200, or_payload(_answer(client, document_id, answer="Texas law governs; there is no conflict.")))]
    payload = _ask(client, document_id, studio()).json()
    assert payload["mode_label"] == "cloud_ai" and len(payload["citations"]) == 1


def test_review_point_reporting_a_one_sided_conflict_is_rejected(client):
    document_id = _upload(client, CONFLICT_TEXT, "conflict.txt")
    http = FakeHTTP()
    _setup(client, http)
    chunk = _chunk_with(client, document_id, IMMEDIATE)
    review = {
        "summary": [
            {"point": "Termination terms conflict.", "citations": [{"chunk_id": chunk["id"], "excerpt": IMMEDIATE}]},
            {
                "point": "Termination terms conflict: immediate versus sixty (60) days notice.",
                "citations": [{"chunk_id": chunk["id"], "excerpt": IMMEDIATE}, {"chunk_id": chunk["id"], "excerpt": NOTICE}],
            },
        ],
        "fields": [],
        "risks": [],
    }
    http.chat = [(200, or_payload(review, model=FREE_MODEL))]
    analysis = client.post(f"/api/documents/{document_id}/analyze", headers=studio()).json()["analysis"]
    assert [item["point"] for item in analysis["summary"]] == ["Termination terms conflict: immediate versus sixty (60) days notice."]
    assert analysis["rejected_count"] == 1


# Missing-clause wording. These sentences are new wording, not copied from the evaluation contracts.


def _categories(text):
    chunk = {"id": "c1", "document_id": "d1", "chunk_index": 0, "text": text, "section_label": None, "page_number": None, "paragraph_number": 1}
    return {finding["category"] for finding in assess_risks([chunk], "t.txt")}


@pytest.mark.parametrize(
    "sentence, category",
    [
        ("The Recipient shall hold all proprietary information in trust.", "missing_confidentiality"),
        ("Neither party shall disclose the other's trade secrets.", "missing_confidentiality"),
        ("Each party will keep the pricing schedule secret.", "missing_confidentiality"),
        ("The parties submit to the jurisdiction of the courts of Ohio.", "unclear_dispute_resolution"),
        ("Claims shall be heard by the courts located in Dublin.", "unclear_dispute_resolution"),
        ("All deliverables become the sole property of the Client.", "unclear_ip"),
        ("The Client owns all right, title and interest in the reports.", "unclear_ip"),
    ],
)
def test_alternative_wording_satisfies_the_clause(sentence, category):
    assert category not in _categories(f"This Agreement is made between two parties. {sentence}")


def test_bare_agreement_is_still_flagged_for_every_missing_clause():
    found = _categories("This Agreement is made between two parties. The price is fixed.")
    assert {"missing_confidentiality", "unclear_dispute_resolution", "unclear_ip"} <= found
