# Deployment

Do not deploy until the owner asks. This file is the checklist for a later Vercel project. The CLI is not required.

## What Vercel will run

Vercel's Python runtime detects FastAPI from `requirements.txt` and loads the `app` object in `app.py`. `.python-version` is `3.14`, which is one of the versions Vercel documents. No `vercel.json` is required for that entrypoint.

The deploy bundle includes `templates/`, `static/`, and `sample_documents/`. Hosted mode reads those files and does not write `data/jurisavya.db`.

## Settings to enter in the Vercel project

Set these before the first production deploy:

- `APP_MODE=hosted`
- `AI_ENABLED=false`
- Leave `GEMINI_API_KEY` empty

Vercel also sets `VERCEL` on its own. If `APP_MODE` is missing or wrongly set to `local`, the app still stays in hosted mode and still refuses uploads. Do not turn on public Gemini until access control and rate limits exist.

## Steps

1. Push the GitHub repository only after a review of the diff. Confirm `.env`, `data/`, and `.venv/` are not in the commit.
2. In Vercel, import `https://github.com/Sakshi-Badwaik/jurisavya-ai`.
3. Framework preset: FastAPI. Root directory: the repository root. Do not set a custom build command.
4. Add the environment variables above.
5. Deploy and open the URL.
6. Check that the three sample contracts load, a governing-law question quotes Delaware, and an upload returns 403.
7. Check that the mode label reads "Hosted demo", AI Model Studio and the upload and Configure AI actions are absent, and delete and index calls return 403. `scripts/browser_acceptance.py` runs the same hosted checks locally (with `VERCEL=1` and a fake key that must be ignored); run it before pushing.
8. Model Benchmarking and AI Analytics read only files in the bundle. They never start an evaluation.

## What the public demo must show

A banner that metrics are session-only, a reset control, no upload form, and the legal disclaimer. Session history disappears when the tab's session storage is cleared.

## What can go wrong

A writable disk is not guaranteed. Any new feature that opens SQLite on import will break the demo. Keep writes behind `settings.hosted`.
