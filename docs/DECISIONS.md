# Decisions

## SQLite instead of a hosted database

The prototype is single-user and local. A hosted database would add credentials, migrations, and a privacy story the portfolio does not need. `data/` is gitignored.

## No Supabase and no vector database

Embeddings for a handful of chunks fit in a SQLite text column. NumPy computes cosine similarity exactly. A vector service would be another moving part without a retrieval-quality gain on this corpus.

## Extractive mode is the default

The product has to run with no key and no network. Quoting sentences makes the citation check mechanical. Gemini is optional and cannot silently replace a failed call with a fluent guess.

## Section-first chunks

A 400-word window would glue unrelated clauses together in these short samples. Chunks follow section and page breaks. The golden set confirmed that the quoted answers still land on the right lines, including page 2 of the NDA for governing law.

## Hosted mode is read-only

Vercel sets `VERCEL`. The app treats that as hosted even if `APP_MODE=local` is also set. Uploads and deletes return 403 from the API, not only from the hidden buttons. Session metrics live in `sessionStorage` and are labeled as such.

## Gemini model ids

As of the December 2026 Gemini docs, `gemini-3.5-flash-lite` is a current low-cost text model and `gemini-embedding-2` is a current embedding model with recommended sizes 768, 1536, and 3072. They are comments in `.env.example`, not active defaults. Prices are not hardcoded because they change. Unknown cost stays unknown.

## No Streamlit in the deploy manifest

Streamlit was installed earlier in the virtual environment and is unused. `requirements.txt` lists only what the FastAPI app imports.

## Vercel native FastAPI, no adapter

Vercel's Python runtime detects the `app` object in `app.py` and supports Python 3.14 through `.python-version`. That avoids an `api/` wrapper, a custom build command, and any Node.js tooling. The Vercel CLI is not needed; the project is imported from GitHub in the dashboard.

## `vercel.json` only trims the bundle

Vercel bundles every reachable file and does not tree-shake. `functions["app.py"].excludeFiles` drops tests, docs (about 4 MB, mostly screenshots), scripts, and the development datasets, so the function carries about 1.2 MB of project files. Files the hosted app reads at runtime are never excluded, and a test enforces that. Nothing is removed from the repository.

## Static files stay inside the function

FastAPI serves `static/` through `app.mount`. Because the app has top-level middleware that sets the Content-Security-Policy, `nosniff`, and `no-referrer` headers, Vercel keeps those files in the function instead of moving them to its CDN. The small latency cost is worth having the same security headers on every asset.

## The public demo says it is a demo

A portfolio visitor cannot tell an extractive quote from model output by looking at it. The hosted page therefore carries a banner stating that no AI model is called, that answers are not live LLM output, and that cloud AI and semantic RAG run locally. The index panel says the same in context. Hiding the limits would make the evaluation figures look like they describe the public demo.

## Public cloud AI and public BYOK stay off

Accepting a key or spending a managed key on a public site needs authentication, rate limits, abuse controls, and a retention policy. None exist, so hosted mode refuses Studio and AI headers regardless of configuration.
