# Product experience

This is the Phase 5B and 6 interface: one page, nine screens, no framework. Screenshots in `docs/screenshots/` come from `scripts/browser_acceptance.py` (headless Chrome, a temporary database with the three bundled fictional contracts, no API key). The failure-recovery screenshot uses a mocked provider response.

## Design system

| Token | Value | Use |
| --- | --- | --- |
| Navy | `#0F172A` | Sidebar, primary buttons, body text |
| Slate | `#1E293B` | Active navigation, walkthrough bar |
| Gold | `#C9A96E` | Accents, focus, selected states. Gold text uses a darker shade (`#765826`) to meet contrast. |
| Background / surface | `#F8FAFC` / `#FFFFFF` | Page and cards |
| Secondary text | `#64748B` | Captions and metadata |
| Success / warning / critical | `#15803D` / `#B45309` / `#B91C1C` | Status. Warning text on pale backgrounds uses `#92400E` to meet contrast. |

System fonts only. Components are plain CSS classes in `static/css/app.css`: buttons, badges, tags for each answer source, severity chips, cards, tables, citation cards (`<details>`), bar charts, and a confirmation dialog. Breakpoints are 1100, 900 (the sidebar becomes a menu), and 560 px (the mode label moves under the title). A reduced-motion setting turns off the spinner and menu animation.

## Navigation

- **Workspace:** Overview, Legal Copilot, Document Library, Contract Intelligence, Risk Intelligence
- **AI Intelligence:** AI Analytics, Model Benchmarking, AI Model Studio (local mode only), Responsible AI

The top bar shows the group, the screen title, a mode label, and Guide. Hosted mode adds Reset demo and hides Studio, upload, and Configure AI. Below the disclaimer, hosted mode shows a "Portfolio demonstration" banner: answers are quoted extracts and rule-based review, not live LLM output, and cloud AI and semantic RAG are available locally. A skip link leads to the content, the screen title takes focus on navigation, and Escape closes the mobile menu.

The mode label has one source (`currentRoute()` in `app.js`) and is repeated in the top bar, the Overview hero, and above the conversation: Local · extractive, Extractive · chosen for this tab, Studio · provider and model, Administrator cloud AI, or Hosted demo.

## Screens

**Overview.** Welcome text with the current mode, a five-step guide that can be dismissed (only a "dismissed" flag is stored), and a sample walkthrough that needs no credentials. Quick actions: upload, explore samples, ask Copilot, review a contract, configure AI. Counts and recent activity come from the local database (session-only in hosted mode). Provider readiness and evaluation report links show dataset, date, and evaluation mode.

![Overview](screenshots/overview-desktop.png)

**Legal Copilot.** Document selector, suggested questions, conversation history with Clear, a composer (Ctrl/⌘+Enter), loading state, copy and feedback. Each answer is tagged Semantic RAG, Lexical RAG + cloud generation, Extractive answer, Extractive fallback, or Guardrail, plus Insufficient evidence when it abstains. Citation cards expand to the quote with section, paragraph, and page. Provider, model, retrieval method, and latency sit under each answer. Failures show a named card with Change provider, Test connection, and Continue in extractive mode, never a raw provider error.

![Legal Copilot](screenshots/copilot-desktop.png)
![Failure recovery (mocked response)](screenshots/copilot-failure-recovery.png)

**Document Library.** Drag-and-drop or browse, with types and size limit stated and checked in the browser before upload. Duplicate uploads are reported and nothing new is stored. Search, filter (samples or uploads), and sort. Preview shows the extracted text. The index panel shows semantic index status with Build and Re-index (confirmation first). Delete asks for confirmation. Samples and uploads are labeled. Hosted mode explains why upload, delete, and indexing are off.

![Library](screenshots/library-desktop.png)

**Contract Intelligence.** Summary, then provisions grouped as Overview, Key dates and term, Payment and termination, Risk allocation, Confidentiality and intellectual property, and Law and disputes. Each reads "Provision detected", "Provision not detected", or "Uncertain — requires review". Selecting one shows its excerpts in the evidence panel. The screen says keyword detection is not proof of completeness.

![Contract Intelligence](screenshots/contract-desktop.png)

**Risk Intelligence.** Summary, severity distribution, severity and category filters. Each finding has evidence, an explanation, a question for legal review, and "Needs human review". Conflicts show Clause A and Clause B. Provision checks and editorial notes are listed separately. Severity is a review priority; there is no overall safety score.

![Risk Intelligence](screenshots/risk-desktop.png)

**AI Analytics.** Cloud requests by kind (generation, embedding), provider and model usage, success, failure, and fallbacks by class, latency percentiles, tokens, and estimated, provider-reported, and billed cost kept apart. Billed cost is "Unknown — not reported by the provider API". Cost per successful generation appears only when it can be measured. Quality lives on the benchmarking screen, not here.

![AI Analytics](screenshots/analytics-desktop.png)

**Model Benchmarking.** Saved results only. Filters by dataset, provider, model, and result type. Groups by dataset, split, and size, so scores are compared within a group only. Each card lists requested and actual model, date, dataset version, mode, passed, answer, citation, faithfulness, abstention, risk precision and recall, latency, tokens, costs, fallbacks, connection failures, and quality failures. OpenRouter reads "Not measured — network restricted". The human-reviewed slot is empty and says so. The runner preview shows cases, requests, cost when known, limitations, and the commands; it cannot start a run.

![Model Benchmarking](screenshots/benchmarks-desktop.png)

**AI Model Studio.** Provider cards: Extractive (available without cloud AI), Gemini (previously live validated), OpenRouter (implemented and mock-tested; current network restricted). Nothing is tested on page load. Keys are masked, kept in tab memory, and sent per request only after consent.

![AI Model Studio](screenshots/studio-desktop.png)

**Responsible AI.** The disclaimer, eleven principles (document-grounded answers, semantic and lexical retrieval, evidence verification, citation validation, abstention, prompt injection limits, provider data sharing, temporary API credentials, human legal oversight, synthetic documents only, evaluation limits), and a hosted-versus-local capability table. No accuracy or compliance claim.

![Responsible AI](screenshots/responsible-desktop.png)

## Mobile

![Overview on a phone](screenshots/overview-mobile.png)
![Navigation menu](screenshots/navigation-mobile.png)
![Copilot on a phone](screenshots/copilot-mobile.png)

## Hosted demo

![Hosted library](screenshots/hosted-library.png)

## Accessibility checks that run automatically

- Text contrast against WCAG AA on every screen with content loaded
- First Tab reaches the skip link; Enter on a navigation item opens the screen; buttons show a focus ring
- No horizontal overflow at 390 px on any screen
- Dialogs use the native `<dialog>` element with Cancel focused first

Not covered automatically: screen-reader announcement order, zoom to 200%, and Windows high-contrast mode. These are in the manual checklist in `docs/RELEASE_CHECKLIST.md`.
