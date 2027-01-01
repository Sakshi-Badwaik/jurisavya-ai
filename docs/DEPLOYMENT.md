# Deployment runbook

This runbook publishes the hosted portfolio demo to Vercel. Pushing to GitHub and deploying each need the owner's explicit decision; nothing here runs automatically. The Vercel CLI is not needed.

The hosted demo is extractive and rule-based only. It serves three bundled synthetic contracts, calls no AI model, accepts no uploads, and writes nothing to disk.

## How Vercel runs this app

Checked against Vercel's Python runtime and FastAPI documentation (last updated December 2026):

- **Framework detection:** Vercel's native FastAPI support looks for an `app` object in an entrypoint such as `app.py` at the repository root. `app.py` defines `app = create_app()` at module level. No `api/` folder, adapter, or custom build command is needed.
- **Python version:** `.python-version` contains `3.14`. Vercel supports 3.12 (its default), 3.13, 3.14, and 3.15, and reads `.python-version`.
- **Dependencies:** Vercel installs `requirements.txt`. It lists ten pinned runtime packages only; `pytest` lives in `requirements-dev.txt`, which Vercel ignores. Every compiled dependency (`numpy`, `pydantic-core`, `lxml`, `markupsafe`) publishes a manylinux x86_64 wheel for Python 3.14, so nothing is compiled during the build.
- **One function:** the whole app runs as a single Vercel Function. File paths are resolved from `app.py`'s folder (`settings.root`), which is also the project root inside the function.
- **Static files stay inside the function.** `app.mount("/static", ...)` serves CSS and JavaScript. Because the app has a top-level HTTP middleware (it sets the Content-Security-Policy, `nosniff`, and `no-referrer` headers), Vercel does not move `static/` to its CDN, so those headers apply to every asset. `static/` must not be excluded.
- **Bundle trimming:** Vercel bundles every file it can reach, with no tree-shaking, up to 500 MB. `vercel.json` excludes only development files from the function: `tests/`, `docs/` (including screenshots), `scripts/`, the dev and held-out evaluation datasets, `requirements-dev.txt`, `pytest.ini`, and `AGENTS.md`. They stay in the repository.

Kept in the function because hosted mode reads them at runtime: `templates/`, `static/`, `sample_documents/`, `prompts/` (including `prompts/knowledge.py`), `database/` (the read-only sample repository and schema), the evaluation modules, the golden and live datasets, and the saved reports in `evaluation/results/`. The hosted smoke test on this branch measured 87 of 147 repository files kept, about 1.21 MB before dependencies.

### Why hosted mode is safe to publish

Vercel sets `VERCEL=1` in every deployment. The app treats `VERCEL` or `APP_MODE=hosted` as hosted mode, and nothing can switch it back:

- Cloud AI is off even if `AI_ENABLED=true` or a key is present in the environment.
- `X-AI-*` request headers (provider, key, consent) are ignored, and AI Model Studio routes return 403.
- Upload, delete, and index routes return 403 from the API, not only from hidden buttons.
- The read-only sample repository replaces SQLite, so no database file is opened or created.
- Feedback and activity counters live in the browser tab (`sessionStorage`); the server stores nothing.
- The golden-set run uses an in-memory repository. Model Benchmarking and AI Analytics only read saved files; no live evaluation can start.
- A "Portfolio demonstration" banner says answers are quoted extracts, not live LLM output, and that cloud AI and semantic RAG run locally.

## Project configuration

| Setting | Value |
| --- | --- |
| Project name | `jurisavya-ai` |
| Git repository | `Sakshi-Badwaik/jurisavya-ai` |
| Production branch | `main` |
| Framework preset | FastAPI |
| Root directory | `./` (repository root) |
| Build command, output directory, install command | Leave empty (defaults) |
| Python version | 3.14, from `.python-version` |
| Environment variable | `APP_MODE=hosted` |
| Environment variable | `AI_ENABLED=false` |
| API keys | None. Do not add `GEMINI_API_KEY`, `OPENROUTER_API_KEY`, or pricing variables. |
| Database, storage, integrations | None |

## 1. Pre-deployment checks (local, no network)

From the repository root:

```bash
source .venv/bin/activate
git status --short                       # expect nothing, or only files you mean to commit
git check-ignore .env data/jurisavya.db  # both paths must print
node --check static/js/app.js
python -m evaluation.release_checks      # pytest plus golden set; v1.1 branch: 220 passed, golden 31/31
python scripts/hosted_bundle_smoke.py    # v1.1 branch: 28/28 and "server errors: none"
python scripts/browser_acceptance.py     # optional, needs Google Chrome; v1.1 branch: 106/106
```

Then confirm that no secret is tracked. These commands print counts and file names, never values:

```bash
P='AIza[0-9A-Za-z_-]{35}|sk-or-v1-[0-9a-f]{64}|sk-[A-Za-z0-9_-]{40,}'
git grep -c -E "$P" || echo "no key patterns in tracked files"
git log -p --all | grep -c -E "$P"
git ls-files | grep -E '(^|/)\.env$|\.db$|^data/|^\.venv/' || echo "no env, db, or venv files tracked"
```

Both key-pattern checks must report nothing (the history count must be 0). The tests contain readable fake keys such as `sk-or-v1-user-test-…`; they do not have the shape of a real key and are not matched.

## 2. Verify the remote

```bash
git remote -v                  # expect https://github.com/Sakshi-Badwaik/jurisavya-ai.git
git branch --show-current      # expect main
git log --oneline -5
git tag --list
git config user.name           # expect the project-specific author for this repository
```

On GitHub, confirm that the repository `Sakshi-Badwaik/jurisavya-ai` exists. It can be private; Vercel can import private repositories once the Vercel GitHub app has access to it. If it does not exist yet, create it empty (no README, license, or `.gitignore`) so the first push does not conflict.

## 3. Push (owner only)

```bash
git push -u origin main
git push origin v1.0.0-rc.1
```

Check on GitHub that `.env`, `data/`, and `.venv/` are absent and that the README screenshots render.

## 4. Import into Vercel (dashboard)

1. Sign in at [vercel.com](https://vercel.com) and choose **Add New… → Project**.
2. Under **Import Git Repository**, connect GitHub if asked, grant access to `Sakshi-Badwaik/jurisavya-ai` only, and press **Import**.
3. **Project Name:** `jurisavya-ai`.
4. **Framework Preset:** FastAPI. It should be detected automatically; select it if not.
5. **Root Directory:** leave as `./`.
6. **Build and Output Settings:** leave every override off.
7. **Environment Variables:** add `APP_MODE` = `hosted` and `AI_ENABLED` = `false`. Add nothing else.
8. Press **Deploy** and wait for the build to finish.
9. After the first deploy, open **Settings → Git** and confirm the production branch is `main`.
10. Open **Settings → Environment Variables** and confirm exactly two variables exist, both with the values above.

## 5. Build troubleshooting

| Symptom | Likely cause | Fix |
| --- | --- | --- |
| "No FastAPI entrypoint found" or a 404 for every path | Root directory is not the repository root, or `app.py` moved | Set Root Directory to `./`; keep `app = create_app()` at the top level of `app.py` |
| Python version error | `.python-version` changed or Vercel's supported list changed | Keep `3.14`; check the current list in Vercel's Python runtime docs |
| A package fails to install | A pin with no Linux wheel, or a dev package in `requirements.txt` | Keep runtime pins only; `tests/test_release_readiness.py` enforces the expected set |
| `TemplateNotFound`, a missing CSS file, or a missing sample | `excludeFiles` matches a runtime path | Remove the pattern from `vercel.json`; the release-readiness test lists the paths that must stay |
| 500 with "Read-only file system" or an SQLite error | New code writes to disk or opens SQLite in hosted mode | Keep writes behind `settings.hosted`; rerun `scripts/hosted_bundle_smoke.py`, which runs from a read-only copy |
| Pages load without styling | Static assets blocked by the CSP or missing | Check the browser console; do not weaken the CSP with inline scripts or styles |
| Function too large | Large files added to the repository | Add development-only paths to `excludeFiles`; the current bundle is about 1.2 MB before dependencies |

Build logs are under the deployment's **Build Logs**, and request errors are under **Logs** in the project. The app never logs document text or keys.

## 6. Post-deployment smoke tests

Set `URL` to the deployment address and run:

```bash
URL=https://jurisavya-ai.vercel.app
curl -s "$URL/api/health"                                   # "mode":"hosted", "ai_enabled":false
curl -s "$URL/api/config"                                   # studio_enabled, uploads_enabled, ai_enabled all false
curl -s "$URL/api/documents" | grep -o '"id":"[^"]*"'       # the three sample ids
curl -s -X POST "$URL/api/chat" -H 'Content-Type: application/json' \
  -d '{"document_id":"sample-mutual-nda","question":"What is the governing law?"}'   # extractive, quotes Delaware, has citations
curl -s -X POST "$URL/api/documents/sample-vendor-services/analyze"                # rule_based findings
curl -s "$URL/api/evaluation/benchmarks" | head -c 300                              # saved results load
curl -s "$URL/api/evaluation" | grep -o '"cases_passed":[0-9]*'                     # 31
curl -sI "$URL/" | grep -i -E 'content-security-policy|x-content-type-options|referrer-policy'
curl -sI "$URL/static/css/app.css" | grep -i content-security-policy
```

In a private browser window, check:

- [ ] The mode label reads "Hosted demo · extractive" and the portfolio banner is visible.
- [ ] The legal disclaimer is visible on every screen.
- [ ] Overview, Legal Copilot, Document Library, Contract Intelligence, Risk Intelligence, AI Analytics, Model Benchmarking, and Responsible AI all open. AI Model Studio is absent.
- [ ] A Copilot answer on the NDA quotes the governing-law clause and the citation expands.
- [ ] "What is the weather on Mars?" returns Insufficient evidence.
- [ ] Contract Intelligence and Risk Intelligence work on all three samples.
- [ ] Model Benchmarking shows OpenRouter as "Not measured — network restricted".
- [ ] The Library shows no upload area, delete button, or index button.
- [ ] At 390 px width the menu works and nothing scrolls sideways.
- [ ] The browser console shows no CSP errors.

## 7. Hosted security verification

Each request below must be refused or ignored even though it supplies a fake key and consent:

```bash
H=(-H 'Content-Type: application/json' -H 'X-AI-Provider: gemini' -H 'X-AI-Key: fake-not-a-key' -H 'X-AI-Consent: granted')
curl -s -o /dev/null -w '%{http_code}\n' -X POST "$URL/api/ai/test" "${H[@]}" -d '{}'         # 403
curl -s -o /dev/null -w '%{http_code}\n' -X POST "$URL/api/ai/models" "${H[@]}" -d '{}'       # 403
curl -s -X POST "$URL/api/chat" "${H[@]}" \
  -d '{"document_id":"sample-mutual-nda","question":"What is the governing law?"}' | grep -o '"mode_label":"[^"]*"'   # extractive
printf 'x' > /tmp/smoke.txt
curl -s -o /dev/null -w '%{http_code}\n' -X DELETE "$URL/api/documents/smoke-nonexistent-id"       # 403
curl -s -o /dev/null -w '%{http_code}\n' -X POST "$URL/api/documents/smoke-nonexistent-id/index"   # 403
curl -s -o /dev/null -w '%{http_code}\n' -X POST "$URL/api/documents/upload" -F 'file=@/tmp/smoke.txt'   # 403
```

The hosted guard runs before any document lookup, so a made-up ID and a one-byte file still get 403. This keeps the check non-destructive on production even if the lockdown ever regressed.

Then confirm in the Vercel dashboard that the project has no API-key variables, no storage, and no database integration.

## 8. Rollback and takedown

- **Bad deployment:** open **Deployments**, choose the last good production deployment, and use **Instant Rollback** (or **Promote to Production**). This needs no new build.
- **Bad commit:** `git revert <commit>` locally, rerun the checks in step 1, and push. Vercel deploys the revert.
- **Exposed secret:** there should be none to expose. If a key is ever committed, revoke it at the provider first, then remove it from history and force-push only with the owner's decision.
- **Take the demo offline:** in project settings, remove the production domain or delete the project. The GitHub repository is unaffected.

## Before turning on anything more

Public uploads and operator-funded cloud AI stay off. Each would need authentication, rate limits, abuse controls, a retention policy, and a provider data agreement first. Hosted bring-your-own-key is the one exception, built in v1.1 behind a flag that is off by default (next section).

## Hosted bring-your-own-key (v1.1)

### What the flag changes

`HOSTED_BYOK_ENABLED=true` in a hosted deployment turns on AI Model Studio and the General Legal Knowledge mode for keys that visitors enter themselves. Everything else in "Why hosted mode is safe to publish" still holds, with these exceptions:

- Requests that carry the user's provider, key, and consent headers reach Gemini or OpenRouter. Requests without them stay extractive.
- The operator's keys are never used. In hosted mode `GEMINI_API_KEY` and `OPENROUTER_API_KEY` are not loaded, and a Studio request without a user key is refused with 400.
- Retrieval is lexical only. The hosted bundle has no vector index, and embedding every chunk on every question would be slow and would spend the user's quota. Semantic retrieval is refused with 400.
- Free-only OpenRouter, consent, the key format check, provider endpoint allowlists (the gateways only call `generativelanguage.googleapis.com` and `openrouter.ai`), secret redaction, and the extractive fallback are unchanged.
- AI requests are limited per client IP, per serverless instance (`HOSTED_AI_REQUESTS_PER_MINUTE`, default 10). Responses carry `Strict-Transport-Security` and, for `/api/`, `Cache-Control: no-store`.
- Uploads, deletion, and indexing still return 403.

### Security evaluation and blockers

| Requirement | Status |
| --- | --- |
| Operator keys never exposed or used as a fallback | Met. Enforced in `config.py` and `services/ai_session.py`, covered by `tests/test_hosted_byok.py` |
| User keys never persisted | Met for this code: memory-only in the tab, header per request, never logged, stored, or echoed by the app. **To verify:** whether Vercel's platform logs or any log drain capture request headers. Check Vercel's current logging documentation before enabling. |
| Transport | HTTPS is enforced by Vercel. HSTS and `no-store` are added by the app. The CSP allows only same-origin scripts, styles, and requests. |
| Cross-site use of a visitor's key | Low. Keys are sent in custom headers that another site cannot add without a CORS preflight, and the app sends no CORS headers. |
| Rate limiting | **Blocker for public use.** The built-in limit lives in process memory, so it is per instance and resets when an instance recycles. It is not distributed protection. A distributed limit needs either Vercel Firewall rate-limit rules (check availability on your plan) or an external store, which this project does not add. |
| Authentication | **Open decision.** There are no accounts. Because each visitor pays for their own provider calls, the main abuse risk is the deployment being used as a relay, which spends the project's Vercel function quota. Options: accept that risk for a portfolio demo, add a Vercel Firewall rule, or use Vercel Deployment Protection to restrict who can open the site. |
| Function duration | Provider calls have a 60 s client timeout with up to two retries. A slow free model can exceed a short function limit and return a platform timeout instead of the labeled fallback. |
| Provider data terms | Visitors accept their own provider's terms. Free tiers may log or train on submitted text; the consent text says so. |

Recommendation: keep `HOSTED_BYOK_ENABLED` unset on production until the rate-limit and authentication decisions above are made. It can be enabled on a Preview deployment to review the experience.

### Exact Vercel configuration changes

Only when the owner approves enabling it:

1. **Settings → Environment Variables:** add `HOSTED_BYOK_ENABLED` = `true` (Preview only at first, Production later if approved).
2. Optional: add `HOSTED_AI_REQUESTS_PER_MINUTE` with a value lower than 10 to tighten the per-instance limit.
3. Keep `APP_MODE=hosted` and `AI_ENABLED=false`. Add no `GEMINI_API_KEY` or `OPENROUTER_API_KEY`; they are ignored in hosted mode, so they could only leak through dashboard access.
4. Optional but recommended for public use: a Vercel Firewall rate-limit rule on `/api/chat`, `/api/knowledge`, `/api/ai/*`, and `/api/documents/*/analyze`.
5. Redeploy, because environment variable changes apply only to new deployments.

To turn it off, remove `HOSTED_BYOK_ENABLED` and redeploy, or roll back.

### Smoke tests with the flag on (no live AI call)

```bash
curl -s "$URL/api/config" | grep -o '"hosted_byok":[a-z]*'      # true
curl -s "$URL/api/ai/providers" | grep -o '"admin_key_configured":[a-z]*'   # false, twice
curl -s -o /dev/null -w '%{http_code}\n' -X POST "$URL/api/ai/test" \
  -H 'X-AI-Provider: openrouter' -H 'X-AI-Consent: granted'       # 400: needs the user's key
curl -s -X POST "$URL/api/knowledge" -H 'Content-Type: application/json' \
  -d '{"question":"What is litigation?"}' | grep -o '"mode_label":"[^"]*"'   # knowledge_unavailable
```

A live check with a real key is a separate, explicitly approved step.

## Protected workspace (v1.1 sprint)

`WORKSPACE_ACCESS_TOKEN` (24+ random characters) turns the hosted site into a protected workspace. Visitors without the code get the public experience: bundled examples, extractive answers, rule-based review, no uploads, and no cloud AI. Visitors who enter the code in AI Settings get:

- **Temporary uploads.** `POST /api/session/documents/parse` validates and parses PDF, DOCX, or TXT (4 MB cap, under Vercel's 4.5 MB body limit) and returns the text and chunks to the browser. Nothing is written to disk or shared memory. Chat, analysis, and risk requests carry the chunks back (`/api/session/chat|analyze|risks`), where they are bounds-checked and hashed again. Refreshing the tab discards them.
- **Their own key** for Talk to Agent, Talk to Document, and contract review.
- **The operator's key**, only if `HOSTED_ADMIN_AI_ENABLED=true`. Without both variables the operator keys are not loaded in hosted mode. With them, a request without the correct code is refused before any provider call.

The code is held in tab memory, sent as `X-Workspace-Token`, compared in constant time, and never stored or logged by the app. Wrong codes are limited to 10 per minute per client per instance.

Limits to accept before enabling: anyone holding the code can spend the operator key's quota, and the per-minute limits are per instance, not global. Use a dedicated, spend-capped provider key (an OpenRouter key credit limit, or a Google Cloud API-key quota), rotate the code by changing the variable and redeploying, and add a Vercel Firewall rate-limit rule on `/api/` if your plan includes one.
