"""Legal copilot routes."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from fastapi import APIRouter, Depends

from routes.deps import get_ctx, get_route
from services.chat_service import ask, clean_id
from services.errors import DocumentNotFound
from services.knowledge import MAX_HISTORY_TURNS, explain
from services.retrieval import lexical_answer

router = APIRouter(prefix="/api", tags=["chat"])


class Turn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=4000)


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    document_id: str
    conversation_id: str | None = None
    history: list[Turn] = Field(default_factory=list, max_length=MAX_HISTORY_TURNS)


class KnowledgeRequest(BaseModel):
    """Talk to Agent. There is no document field: documents are never sent in this mode."""

    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=1, max_length=2000)
    history: list[Turn] = Field(default_factory=list, max_length=MAX_HISTORY_TURNS)


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=4000)
    document_id: str


@router.post("/chat")
def chat(body: ChatRequest, ctx=Depends(get_ctx), route=Depends(get_route)):
    return ask(
        ctx,
        body.question,
        body.document_id,
        body.conversation_id,
        route=route,
        history=[turn.model_dump() for turn in body.history],
    )


@router.post("/knowledge")
def knowledge(body: KnowledgeRequest, ctx=Depends(get_ctx), route=Depends(get_route)):
    """Talk to Agent. No document is read and no citation is produced."""
    return explain(ctx, body.question, route, history=[turn.model_dump() for turn in body.history])


@router.post("/search")
def search(body: SearchRequest, ctx=Depends(get_ctx)):
    document_id = clean_id(body.document_id)
    document = ctx.repo.get_document(document_id)
    if document is None:
        raise DocumentNotFound()
    result = lexical_answer(body.query, ctx.repo.get_chunks(document_id), ctx.settings.top_k)
    return {
        "document_id": document_id,
        "retrieval": "lexical",
        "abstained": result["abstained"],
        "matches": result["citations"],
        "note": "Lexical overlap search. This is not semantic retrieval.",
    }
