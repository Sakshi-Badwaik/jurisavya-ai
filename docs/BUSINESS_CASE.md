# Business case

This note is a product hypothesis. It is not market research and it does not claim a validated price, conversion rate, or customer saving.

## Segments

The first plausible buyers are small in-house legal teams, contract managers at mid-sized companies, and procurement teams that review vendor paper. Solo business owners are a secondary audience for a simpler reading aid. Law firms are a later segment because their confidentiality bar is higher than this prototype can meet.

## Value proposition

Show the clause, the quote, and the open question in one pass so a person spends reading time on the paragraphs that matter. The product refuses to guess when the document is silent.

## Positioning

Jurisavya AI would sit as a review workspace, not as a legal research engine and not as a drafting copilot. The difference from a generic chatbot is document isolation, visible quotes, and an abstention path.

## Hypothetical pricing

A plausible experiment, not an offer:

- Reviewer seat: $49 per user per month, including a capped number of cloud answers
- Team: $149 per month for a shared library once durable multi-user storage exists
- Overage: a metered cloud answer once the included token budget is spent

These numbers are placeholders for a pricing conversation. Nobody has paid them.

## Cost drivers

The local mode costs the reviewer's machine time. Cloud mode costs embedding tokens when a document is first indexed and generation tokens on each semantic answer. Prices move, so the app reports a dollar figure only when the owner pastes verified per-million rates and the provider returns token counts. Embedding calls that do not report tokens leave the cost unknown.

## Cost per contract reviewed

Until a real token log exists, cost per contract is unknown. A later model can divide recorded generation and embedding cost by the number of stored contract analyses. Showing zero today would hide that the measurement is missing.

## Productivity hypothesis

If a reviewer spends 45 minutes finding clauses in a 20-page draft, and a quoted first pass saves 15 of those minutes, a team that reviews 40 drafts a month would free about 10 reviewer-hours. That arithmetic is an illustration. It is not a measured saving. It also ignores the time spent checking bad quotes.

## Adoption hypotheses

- Teams start on one contract type, such as NDAs, where the fields are repetitive.
- Trust grows only if reviewers can see the quote and a not-found state.
- Adoption stalls if the tool sends client files to a public model without a retention agreement.

## Go to market

A portfolio demo, then five design-partner reviews on synthetic or public contracts. No outbound claim of legal accuracy. A paid pilot would wait on authentication, a retention policy, and an evaluation set built from the partner's own clause library.
