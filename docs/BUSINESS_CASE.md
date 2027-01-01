# Business case

This note is a set of product hypotheses. It is not market research. No competitor analysis, market sizing, customer interview, price test, or measured saving stands behind it. Every number below is either measured in this project's own evaluation files (and labeled **Measured**) or an illustration (labeled **Illustrative**).

## Positioning hypotheses

Jurisavya AI would sit as a **first-pass review workspace**: not a legal research engine, not a drafting copilot, and not a contract lifecycle system. The hypotheses to test:

1. Reviewers value a checkable quote more than a fluent summary.
2. An explicit "not found" builds more trust than a guessed answer.
3. Teams will accept AI assistance on contracts only when they control where the text goes (local mode, or their own provider key).
4. A product that labels its own evidence and limits is easier to buy in a risk-averse function than one that claims accuracy.

## Segments

In priority order, all unvalidated:

| Segment | Why it might fit | Why it might not |
| --- | --- | --- |
| Small in-house legal teams | High volume of routine agreements, few reviewers | May already use a contract platform with built-in review |
| Contract managers at mid-sized companies | Repetitive commercial terms to check | May need comparison against a playbook, which is not built |
| Procurement teams reviewing vendor paper | Need a quick risk triage before legal | May need bulk processing |
| Business owners (secondary) | Need a plain reading aid | Low willingness to pay; higher risk of treating output as advice |
| Law firms (later) | Deep expertise, high volume | Confidentiality and accuracy bar far above this prototype |

## Value proposition

For a reviewer doing the first pass: see the clause, the exact quote, and the open question in one place, so reading time goes to the paragraphs that matter. The product refuses to guess when the contract is silent.

## Differentiation hypotheses

These are design choices that could differentiate. They have not been compared against named competitors.

- **Verification before display:** an answer is shown only if its quotes match the contract word for word and its numbers appear in a quote.
- **Labeled provenance:** every answer says whether a model was involved and why a fallback happened.
- **Works without AI:** the extractive baseline runs with no key, no network, and no cost.
- **Provider choice:** Gemini or OpenRouter, with the customer's own key where allowed.
- **Honest measurement:** results grouped by dataset; unmeasured stays "Not measured".

## Hypothetical monetization

Placeholders for a pricing conversation. Nobody has paid them.

| Option | Shape | Main risk |
| --- | --- | --- |
| Reviewer seat | $49 per user per month, with a capped number of managed cloud answers | Seat pricing may not match sporadic usage |
| Team workspace | $149 per month for a shared library, once durable multi-user storage exists | Needs authentication, roles, and retention controls first |
| Usage-based overage | A metered price per cloud answer beyond the included budget | Unpredictable bills deter legal buyers |
| BYOK tier | Lower seat price; the customer pays their provider directly | Support burden when customer keys fail |

## BYOK versus managed AI

| | Bring your own key | Managed AI |
| --- | --- | --- |
| Who pays the provider | Customer | Vendor, recovered in the price |
| Data path | Customer's own provider agreement | Vendor's provider agreement |
| Vendor cost risk | None | Vendor carries token cost and abuse risk |
| Setup friction | Higher: the customer obtains and manages a key | Lower |
| Fits | Security-conscious teams with existing AI contracts | Teams that want it to work immediately |

The prototype implements BYOK for one browser tab in local mode only. Public BYOK is off: it would need authentication, rate limits, and abuse controls before a key could be accepted on a public site.

## Cost drivers

- **Generation tokens** per cloud answer: the largest variable cost.
- **Embedding tokens** when a document is first indexed; cached afterwards, so repeat questions cost only a small query embedding.
- **Risk extraction** calls per contract review.
- **Hosting:** one serverless function with no database in the public demo.
- **Support and evaluation:** human review of answers, which does not scale with tokens.

**Measured:** the full live evaluation (25 questions plus risk extraction on the bundled contracts) used 53 Gemini calls: 19,921 input, 12,580 output, and 433 query-embedding tokens. At paid-tier-equivalent rates that is about $0.0375, or roughly $0.0015 per question including its share of risk extraction. The billed cost is unknown because the key is on the free tier. Provider prices change, so the app shows dollars only when the owner enters verified per-million prices.

Until a real usage log exists, cost per contract reviewed is **unknown**. The app shows "Unknown" rather than $0.

## Illustrative ROI framework

A way to reason about value, not a measured saving:

```
monthly value    = contracts per month × minutes saved per contract × loaded cost per reviewer minute
monthly cost     = seats × seat price + cloud answers × cost per answer
net monthly value = monthly value − monthly cost − minutes spent checking wrong quotes × loaded cost per minute
```

**Illustrative:** if a reviewer spends 45 minutes finding clauses in a 20-page draft, and a quoted first pass saves 15 of those minutes, a team reviewing 40 drafts a month frees about 10 reviewer-hours. Every input there is assumed. A real pilot would time the same reviewers on matched contracts with and without the tool, and count the time spent correcting bad output.

## Adoption metrics

What a pilot would instrument (the local build already records the raw events):

- Activation: share of new users who reach a quoted answer in their first session
- Engagement: questions per contract, contracts reviewed per week per seat
- Trust: citation expansion rate, positive feedback ratio, share of answers copied
- Quality in use: fallback rate by cause, "Insufficient evidence" rate
- Retention: weekly active reviewers after four and eight weeks
- North Star: share of review tasks that finish with a verified supporting excerpt (needs a task-complete control first)

## Customer validation plan

1. **Problem interviews (no product):** 8–10 reviewers across the first three segments. Learn how first-pass review is done today, how long it takes, and what makes an AI answer trustworthy to them.
2. **Demo interviews:** walk 5 of them through the hosted demo using the [demo script](DEMO_SCRIPT.md). Record which behaviors they notice unprompted (quotes, abstention, labels).
3. **Design partners:** 3–5 teams review public or synthetic contracts of their own type locally. Measure time to first pass and corrections made, against their current method.
4. **Willingness to pay:** test the seat and BYOK options in conversation, not as a published price.
5. **Kill criteria:** stop or pivot if reviewers still re-read every clause despite quotes, if abstention reads as a failure rather than a feature, or if no partner will run a pilot without capabilities that are years away.

## Commercial roadmap

Each stage is gated on the evidence from the previous one.

| Stage | Gate to enter | What gets built |
| --- | --- | --- |
| Portfolio demo (now) | — | Hosted extractive demo; local AI version |
| Discovery | Owner decision | Interviews and demo sessions; no new features |
| Design-partner pilot | Interviews confirm the problem | Authentication, retention policy, partner-specific evaluation set, task-complete control |
| Paid pilot | Measured time saved in design-partner sessions | Team workspace, durable storage, managed AI with rate limits, audit log |
| General availability | Paid pilot renewals | Contract comparison, playbook checks, integrations |

No claim of legal accuracy would be made at any stage without a lawyer-reviewed evaluation on the customer's own contract types.
