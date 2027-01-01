# Roadmap

The current product is the review prototype: upload, quote, cite, and flag potential risks on one document. The items below are later bets, not commitments and not part of this build.

## Next

- A fresh held-out set written by someone other than the rule author, with its provenance recorded. The Phase 5 held-out split is no longer a clean estimate for the lexical path.
- A reviewer control that marks a task done, so the North Star can be computed instead of inferred from raw events
- Human review of a sample of answers and risk findings, recorded in the empty "human-reviewed" benchmark slot
- An OpenRouter comparison from a network that allows `openrouter.ai`, with approval; the benchmark screen already has the slot and the runner preview
- Repeated live runs to report variance, since one run is not a rate
- Persisted review status per risk finding (today it is shown as "Needs human review" and not stored)

## Later, only with an explicit decision

- Authentication and role-based access
- Durable hosted storage, if a database is approved
- Contract comparison across two versions
- Drafting assistance with a separate evaluation set
- Verified legal research that can cite real authorities
- Compliance workflows and enterprise audit logs
- OCR for scanned PDFs

Public cloud AI stays off until access control and abuse limits are designed and tested. The hosted demo should keep refusing uploads until that work exists.

## Release status

`v1.0.0-rc.1` is the portfolio release candidate: the local product with optional Gemini and OpenRouter, and a hosted extractive demo prepared for Vercel. It is a demonstration, not a production legal service. Publishing it needs the owner's push and deploy, following [DEPLOYMENT.md](DEPLOYMENT.md).

## Commercial roadmap (hypotheses)

These stages are gated on evidence that does not exist yet. Details and kill criteria are in [BUSINESS_CASE.md](BUSINESS_CASE.md).

1. **Discovery:** problem interviews and demo sessions with reviewers in the first target segments. No new features.
2. **Design-partner pilot:** authentication, a retention policy, a partner-specific evaluation set reviewed by a lawyer, and a task-complete control.
3. **Paid pilot:** team workspaces, durable storage, managed AI with rate limits, and an audit log, only if partners measure a real time saving.
4. **Broader availability:** contract comparison, playbook checks, and integrations, only after paid pilots renew.
