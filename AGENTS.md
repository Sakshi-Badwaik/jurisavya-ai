# Agent notes

Jurisavya AI is a local portfolio prototype. Use `.venv/bin/python` for Python commands.

- Do not modify global Git config or push to GitHub unless the owner asks.
- Do not deploy to Vercel unless the owner asks.
- Do not add Supabase, Postgres, Docker, PyTorch, Transformers, Ollama, or a vector database.
- Do not enable cloud calls by default. `.env` stays untracked.
- Use the fictional contracts in `sample_documents/`. Do not add real client documents.
- Hosted mode (`VERCEL` set or `APP_MODE=hosted`) never writes to disk or shared server memory and never loads operator API keys. Public visitors can upload temporary browser-held documents and use their own key. `WORKSPACE_ACCESS_TOKEN` and `HOSTED_ADMIN_AI_ENABLED` do not unlock operator keys. OpenRouter free-only mode stays on unless `OPENROUTER_FREE_ONLY` is explicitly false.
- General legal knowledge answers are labeled general information, carry no citations, and never name statutes, cases, or legal figures.
- Quote source text or abstain. Do not invent clauses, statutes, or evaluation scores.
- Risk severity is a review priority, not a legal conclusion.

Local start:

```bash
source .venv/bin/activate
python -m uvicorn app:app --reload
```

Tests: `python -m pytest`
