# Agent notes

Jurisavya AI is a local portfolio prototype. Use `.venv/bin/python` for Python commands.

- Do not modify global Git config or push to GitHub unless the owner asks.
- Do not deploy to Vercel unless the owner asks.
- Do not add Supabase, Postgres, Docker, PyTorch, Transformers, Ollama, or a vector database.
- Do not enable cloud calls by default. `.env` stays untracked.
- Use the fictional contracts in `sample_documents/`. Do not add real client documents.
- Hosted mode (`VERCEL` set or `APP_MODE=hosted`) must keep uploads, deletes, and cloud AI off even if other variables say otherwise.
- Quote source text or abstain. Do not invent clauses, statutes, or evaluation scores.
- Risk severity is a review priority, not a legal conclusion.

Local start:

```bash
source .venv/bin/activate
python -m uvicorn app:app --reload
```

Tests: `python -m pytest`
