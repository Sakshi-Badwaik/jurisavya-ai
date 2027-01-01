# Agent notes

Jurisavya AI is a local portfolio prototype. Use `.venv/bin/python` for Python commands.

- Do not modify global Git config or push to GitHub unless the owner asks.
- Do not deploy to Vercel unless the owner asks.
- Do not add Supabase, Postgres, Docker, PyTorch, Transformers, Ollama, or a vector database.
- Do not enable cloud calls by default. `.env` stays untracked.
- Use the fictional contracts in `sample_documents/`. Do not add real client documents.
- Hosted mode (`VERCEL` set or `APP_MODE=hosted`) keeps uploads and cloud AI off for public visitors and never writes to disk or shared server memory. Exceptions, all off by default: `HOSTED_BYOK_ENABLED=true` lets any visitor use their own key; `WORKSPACE_ACCESS_TOKEN` (24+ characters) lets visitors who send that code upload temporary browser-held documents and use their own key; `HOSTED_ADMIN_AI_ENABLED=true` additionally lets those code holders use operator keys. Operator keys are not loaded in hosted mode otherwise, and are never used for requests without the code.
- General legal knowledge answers are labeled general information, carry no citations, and never name statutes, cases, or legal figures.
- Quote source text or abstain. Do not invent clauses, statutes, or evaluation scores.
- Risk severity is a review priority, not a legal conclusion.

Local start:

```bash
source .venv/bin/activate
python -m uvicorn app:app --reload
```

Tests: `python -m pytest`
