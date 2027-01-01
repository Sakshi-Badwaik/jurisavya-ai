# Roadmap

The current product is the review prototype: upload, quote, cite, and flag potential risks on one document. The items below are later bets, not commitments and not part of this build.

## In progress: v1.1 hosted AI copilot

Built on the `v1.1-hosted-ai-copilot` branch, not released: three Copilot modes (document intelligence, general legal knowledge, extractive), and optional hosted bring-your-own-key behind `HOSTED_BYOK_ENABLED` (off by default). Before enabling it in production:

- Decide on access control: accept relay risk for a portfolio demo, add a Vercel Firewall rule, or restrict access with Vercel Deployment Protection
- Add a distributed rate limit (Vercel Firewall) if the demo is public; the built-in limit is per instance
- Confirm that Vercel platform logs and any log drains do not record request headers
- Run an approved live check with the owner's own key on a Preview deployment
- Write a small evaluation set for general legal concept questions, reviewed by a person, before claiming any quality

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

Operator-funded public cloud AI stays off until access control and abuse limits are designed and tested. Hosted bring-your-own-key is built but off by default (see above). The hosted demo should keep refusing uploads until that work exists.

## Release status

`v1.0.0` is the portfolio release: the local product with optional Gemini and OpenRouter, and a hosted extractive demo at [jurisavya-ai.vercel.app](https://jurisavya-ai.vercel.app/), verified on 1 January 2027. It is a demonstration, not a production legal service.

## Commercial roadmap (hypotheses)

These stages are gated on evidence that does not exist yet. Details and kill criteria are in [BUSINESS_CASE.md](BUSINESS_CASE.md).

1. **Discovery:** problem interviews and demo sessions with reviewers in the first target segments. No new features.
2. **Design-partner pilot:** authentication, a retention policy, a partner-specific evaluation set reviewed by a lawyer, and a task-complete control.
3. **Paid pilot:** team workspaces, durable storage, managed AI with rate limits, and an audit log, only if partners measure a real time saving.
4. **Broader availability:** contract comparison, playbook checks, and integrations, only after paid pilots renew.
