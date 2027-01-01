# Release checklist

Run this before any local checkpoint, push, or deploy. Pushing and deploying each need the owner's explicit approval.

## Automated (no network, no key)

```bash
source .venv/bin/activate
node --check static/js/app.js
python -m pytest
python -m evaluation.release_checks                       # refreshes the record the dashboard shows
python -m evaluation.evaluation_runner                    # golden set
python -m evaluation.live_evaluation --dataset evaluation/phase5_dataset.json --split dev --subset full
python -m evaluation.replay_recorded
python scripts/hosted_bundle_smoke.py                     # hosted mode from a read-only copy of the Vercel bundle
python scripts/browser_acceptance.py                      # needs local Google Chrome; installs nothing
```

Expected for v1.0.0-rc.1 (2027-01-01): 186 tests passed (95 offline, 91 mocked), golden 31/31, dev 13/13, replay 17/17, hosted bundle smoke 27/27, browser 89/89.

Do not run the Phase 5 held-out split again. It was measured once and is no longer a clean estimate. Do not start any `--live` command without approval.

## Security

- [ ] `git status` shows no `.env`, `data/`, `*.db`, uploads, or `.venv/`
- [ ] `git check-ignore .env data/jurisavya.db` confirms both are ignored
- [ ] A key-pattern scan of tracked files and history finds nothing (print counts, never values; the commands are in `docs/DEPLOYMENT.md`)
- [ ] `vercel.json` excludes no runtime path (`tests/test_release_readiness.py` enforces this)
- [ ] The hosted page shows the portfolio banner, and no doc claims hosted answers come from a live model
- [ ] No `verify=False`, `CERT_NONE`, or `check_hostname=False` anywhere (a test enforces this)
- [ ] `static/js/app.js` has no `innerHTML` and stores only the onboarding flag and hosted session counters (a test enforces this)
- [ ] Hosted mode: `/api/config` reports `mode: hosted`, `ai_enabled: false`, `studio_enabled: false`, `uploads_enabled: false`; upload, delete, and index return 403 (the browser script checks these with a fake key present)
- [ ] OpenRouter free-only is on; no live evaluation runs on page load

## Manual acceptance (about 15 minutes)

Start the app (`python -m uvicorn app:app --reload`; use `--port 8001` if 8000 is taken) and use a private window.

1. **Overview:** guide visible on first visit; Dismiss hides it and survives reload; Guide brings it back. Mode label reads "Local · extractive" in the top bar and the hero.
2. **Walkthrough:** Start the sample walkthrough; step 1 previews the vendor agreement, step 2 fills a question, Ask moves to step 3, Exit works.
3. **Copilot:** ask "What is the governing law?" on the NDA; expand the citation; Copy answer; Helpful. Ask "What is the weather on Mars?" and see Insufficient evidence. Clear conversation.
4. **Library:** drag a synthetic `.txt` in; drop it again (duplicate message); try a `.png` (refused in the browser); search; sort; preview; delete with Cancel, then Delete.
5. **Contract Intelligence:** Review contract; click provisions; read the three labels.
6. **Risk Intelligence:** Assess; filter High, then a category; find a conflict with Clause A and Clause B; switch to the mutual NDA and read the editorial notes listed separately.
7. **Model Benchmarking:** filter provider = OpenRouter (Not measured — network restricted); preview a dev run; read the approval note; run the golden set.
8. **AI Analytics:** billed cost reads Unknown.
9. **AI Model Studio:** press Test connection without consent (nothing is sent); key field is masked. Do not enter a real key unless you intend a live call.
10. **Keyboard only:** Tab to the skip link, Enter, reach every screen, open and close the delete dialog with the keyboard.
11. **Phone width** (browser device mode, 390 px): menu opens and closes (Escape too), no sideways scrolling, mode label visible.
12. **Not automated:** zoom to 200%, a screen reader pass (VoiceOver: Cmd+F5), and forced-colors mode.
13. **Hosted:** `APP_MODE=hosted python -m uvicorn app:app --port 8002`; no Studio, no upload, Reset demo present, answers are extractive.

## Production verification (v1.0.0, 2027-01-01)

Deployment: [https://jurisavya-ai.vercel.app](https://jurisavya-ai.vercel.app/), built from `main` at `ed36048` (`v1.0.0-rc.1`). All checks were read-only; no live AI call was made.

- [x] `/api/health` and `/api/config` report `mode: hosted`, `ai_enabled: false`, `studio_enabled: false`, `uploads_enabled: false`
- [x] Content-Security-Policy, `nosniff`, `no-referrer`, and HSTS on the page, CSS, and JavaScript
- [x] Studio (`/api/ai/test`, `/api/ai/models`, `/api/ai/providers`), upload, delete, and index return 403, even with fake key and consent headers; chat stays extractive with `cloud_used: false`
- [x] No key patterns in the page, assets, or read-only API responses; `/.env`, `/.git/config`, `/data/jurisavya.db`, `/app.py`, and `/docs/` are not served
- [x] Headless Chrome: 52 of 54 scripted checks passed on the first run. The two misses came from test timing and a citation that is already expanded, not from the app; rechecked directly, the citation toggles and the mobile menu opens and closes
- [x] Every screen opens with the banner and disclaimer; AI Model Studio is absent; the library shows three samples with previews and no upload, delete, or index controls
- [x] Copilot quotes the Delaware governing-law clause with a citation; "What is the weather on Mars?" returns Insufficient evidence
- [x] Contract and Risk Intelligence work on all three samples; no safety score appears
- [x] Model Benchmarking shows OpenRouter as "Not measured — network restricted"; the golden set runs 31 of 31
- [x] At 390 px, no screen scrolls sideways
- [x] No console errors, CSP violations, or failed requests
- [x] Production matches a local hosted run (`VERCEL=1` with a decoy key) of the same commit: 11 API endpoints, the HTML, and both static assets are identical. Chat responses differ only in the random message ID.

Not checked from outside the deployment: the Vercel dashboard's environment variables, storage, and integrations. The owner should confirm those in the dashboard, as step 7 of `docs/DEPLOYMENT.md` describes.

## Checkpoint

- [ ] Docs updated (README, PORTFOLIO_CASE_STUDY, PRD, BUSINESS_CASE, ARCHITECTURE, DECISIONS, EVALUATION, RESPONSIBLE_AI, HANDOVER, DEMO_SCRIPT, DEPLOYMENT, ROADMAP, PRODUCT_EXPERIENCE)
- [ ] `git add` specific paths; review `git diff --cached --stat`
- [ ] Commit locally. No push, no deploy without approval.
