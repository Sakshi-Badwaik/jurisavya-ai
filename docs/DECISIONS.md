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
