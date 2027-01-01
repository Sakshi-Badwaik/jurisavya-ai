"use strict";

// AI Model Studio session. Memory only: never written to sessionStorage, localStorage, cookies, or URLs.
const ai = { session: null, testedFingerprint: null, providers: null, extractiveOnly: false };

const PROVIDER_NAME = { gemini: "Google Gemini", openrouter: "OpenRouter", extractive: "Extractive (no model)" };
const ONBOARDING_KEY = "jurisavya.onboarding.v1";
const SAMPLE_ID = "sample-vendor-services";

const state = {
  config: null,
  documents: [],
  index: {},
  indexInfo: null,
  details: {},
  selectedId: "",
  messages: [],
  conversationId: null,
  latestAnswer: "",
  answerMeta: {},
  feedback: {},
  contract: null,
  selectedField: null,
  risk: null,
  riskFilter: { severity: "all", category: "all" },
  summary: null,
  bench: null,
  walkthrough: null,
};

const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => Array.from(document.querySelectorAll(selector));

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text != null) node.textContent = text;
  return node;
}

function button(label, className, onClick) {
  const node = el("button", className || "btn btn-secondary btn-sm", label);
  node.type = "button";
  if (onClick) node.addEventListener("click", onClick);
  return node;
}

function clear(node) {
  node.replaceChildren();
}

function setStatus(message, kind) {
  const node = $("#status");
  node.textContent = message || "";
  node.className = `status${kind === true || kind === "error" ? " is-error" : kind === "ok" ? " is-ok" : ""}`;
}

async function api(path, options) {
  const response = await fetch(path, options);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = data.detail;
    throw new Error(typeof detail === "string" ? detail : "The request could not be completed.");
  }
  return data;
}

function formatWhen(value) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString();
}

function formatDate(value) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
}

function formatNumber(value, suffix = "") {
  if (value == null || Number.isNaN(value)) return "Not enough data";
  if (typeof value === "number") return `${Math.round(value).toLocaleString()}${suffix}`;
  return String(value);
}

function pct(metric) {
  if (!metric || metric.rate == null || !metric.total) return null;
  return `${Math.round(metric.rate * 100)}% (${metric.passed}/${metric.total})`;
}

function money(value) {
  return value == null ? null : `$${Number(value).toFixed(6)}`;
}

function bytes(value) {
  if (value == null) return "—";
  return value < 1024 ? `${value} B` : `${(value / 1024).toFixed(1)} KB`;
}

function badge(text, variant) {
  return el("span", `badge ${variant || "badge-neutral"}`, text);
}

function emptyState(text) {
  return el("p", "empty", text);
}

function loadingLine(text) {
  return el("p", "loading-line", text);
}

function bar(share, variant) {
  const track = el("div", `bar ${variant || ""}`);
  const fill = el("span");
  fill.style.width = `${Math.max(0, Math.min(100, Math.round(share * 100)))}%`;
  track.append(fill);
  return track;
}

let pendingConfirm = null;

function confirmDialog(title, body, okLabel) {
  const dialog = $("#confirm-dialog");
  if (pendingConfirm) pendingConfirm(false);
  $("#confirm-title").textContent = title;
  $("#confirm-body").textContent = body;
  $("#confirm-ok").textContent = okLabel || "Confirm";
  return new Promise((resolve) => {
    pendingConfirm = resolve;
    dialog.returnValue = "cancel";
    if (!dialog.open) dialog.showModal();
    $("#confirm-cancel").focus();
  });
}

function settleConfirm() {
  const resolve = pendingConfirm;
  pendingConfirm = null;
  if (resolve) resolve($("#confirm-dialog").returnValue === "confirm");
}

// Session-only figures for the hosted demo. They never hold keys or document text.
function emptySession() {
  return { questions: 0, answered: 0, insufficient: 0, latencies: [], positive: 0, negative: 0, contracts: 0, risks: 0, severity: { High: 0, Medium: 0, Low: 0 }, activity: [] };
}

function loadSession() {
  try {
    return { ...emptySession(), ...JSON.parse(sessionStorage.getItem("jurisavya.session.v1") || "{}") };
  } catch (_error) {
    return emptySession();
  }
}

function saveSession(session) {
  sessionStorage.setItem("jurisavya.session.v1", JSON.stringify(session));
}

function hosted() {
  return state.config && state.config.mode === "hosted";
}

// Operating mode, described the same way everywhere.
function currentRoute() {
  const config = state.config;
  if (!config) return { kind: "loading", label: "Loading mode", short: "Loading mode" };
  if (config.mode === "hosted") {
    return { kind: "hosted", label: "Hosted demo · extractive answers and rule-based review · no cloud AI", short: "Hosted demo · extractive" };
  }
  if (ai.extractiveOnly) {
    return { kind: "extractive", label: "Extractive mode chosen for this tab · no cloud AI calls", short: "Extractive · chosen for this tab" };
  }
  if (ai.session) {
    const retrieval = ai.session.retrieval === "semantic" ? "Gemini semantic retrieval" : "local lexical retrieval";
    return {
      kind: "studio",
      provider: ai.session.provider,
      label: `Studio session · ${PROVIDER_NAME[ai.session.provider]} ${ai.session.model || "default model"} · ${retrieval}`,
      short: `${PROVIDER_NAME[ai.session.provider]} · Studio session`,
    };
  }
  if (config.ai_enabled) {
    const retrieval = config.semantic_retrieval_available ? "Gemini semantic retrieval" : "local lexical retrieval";
    const provider = PROVIDER_NAME[config.ai_provider] || config.ai_provider;
    return { kind: "admin", provider: config.ai_provider, label: `Cloud AI from .env · ${provider} ${config.model || ""} · ${retrieval}`, short: `${provider} · cloud AI` };
  }
  return { kind: "extractive", label: "Local · extractive answers and rule-based review · no cloud AI", short: "Local · extractive" };
}

function refreshModeText() {
  const route = currentRoute();
  const pill = $("#mode-pill");
  pill.textContent = route.short;
  pill.title = route.label;
  $("#overview-mode").textContent = route.label;
  $("#copilot-route").textContent = `Answers from: ${route.label}`;
}

function aiHeaders() {
  if (ai.extractiveOnly) return { "X-AI-Mode": "extractive" };
  return ai.session ? headersFor(ai.session) : {};
}

function headersFor(draft, { withModel = true } = {}) {
  const headers = {
    "X-AI-Provider": draft.provider,
    "X-AI-Consent": draft.consent ? "granted" : "",
    "X-AI-Retrieval": draft.retrieval,
  };
  if (withModel && draft.model) headers["X-AI-Model"] = draft.model;
  if (draft.lexicalFallback) headers["X-AI-Lexical-Fallback"] = "allowed";
  if (draft.keySource === "user" && draft.key) headers["X-AI-Key"] = draft.key;
  return headers;
}

// Navigation
const RENDERERS = {
  overview: () => renderOverview(),
  copilot: () => renderCopilot(),
  library: () => { renderLibrary(); renderIndex(); },
  contract: () => syncSelects(),
  risk: () => syncSelects(),
  analytics: () => renderAnalytics(),
  benchmarks: () => renderBenchmarks(),
  studio: () => renderStudio(),
  responsible: () => renderCapabilities(),
};

function show(screen, { focus = false } = {}) {
  const section = document.getElementById(screen);
  if (!section || !section.classList.contains("screen")) return;
  $$(".screen").forEach((node) => node.classList.toggle("active", node === section));
  $$(".nav-item").forEach((node) => {
    if (node.dataset.screen === screen) node.setAttribute("aria-current", "page");
    else node.removeAttribute("aria-current");
  });
  $("#screen-title").textContent = section.dataset.title;
  $("#screen-group").textContent = section.dataset.group;
  document.title = `${section.dataset.title} · Jurisavya AI`;
  state.screen = screen;
  closeNav();
  setStatus("");
  if (RENDERERS[screen]) RENDERERS[screen]();
  if (focus) $("#screen-title").focus();
  renderWalkthrough();
}

function openNav() {
  $("#sidebar").classList.add("is-open");
  $("#scrim").classList.add("is-open");
  $("#scrim").classList.remove("hidden");
  $("#menu-toggle").setAttribute("aria-expanded", "true");
  const current = $(".nav-item[aria-current='page']") || $(".nav-item");
  current.focus();
}

function closeNav() {
  $("#sidebar").classList.remove("is-open");
  $("#scrim").classList.remove("is-open");
  $("#scrim").classList.add("hidden");
  $("#menu-toggle").setAttribute("aria-expanded", "false");
}

// Recovery actions for provider failures. None of them switches provider on its own.
const RECOVERY = {
  change_provider: () => {
    show("studio", { focus: true });
    showStudioNote("Choose another provider or model, tick consent, and test it before activating. Nothing is switched for you.");
  },
  test_connection: () => {
    show("studio");
    $("#studio-test").focus();
    showStudioNote("Check the settings, tick consent, then press Test connection. Nothing is sent until you press it.");
  },
  continue_extractive: () => {
    ai.session = null;
    ai.extractiveOnly = true;
    $("#studio-key").value = "";
    refreshModeText();
    renderStudioActive();
    setStatus("Extractive mode for this tab. No cloud provider is called until you allow cloud AI again in AI Model Studio.", "ok");
  },
};

function failureCard(failure) {
  const card = el("div", `failure ${failure.class}`);
  const classText = {
    connection: "Connection problem, not a model-quality result",
    quality: "The model's output did not pass verification",
    policy: "Blocked by policy",
  };
  card.append(el("p", "failure-title", `${failure.title} · ${classText[failure.class] || failure.class}`));
  card.append(el("p", "muted", failure.detail));
  const row = el("div", "row");
  (failure.recovery || []).forEach((action) => {
    if (!RECOVERY[action.id] || (action.id !== "continue_extractive" && !state.config.studio_enabled)) return;
    row.append(button(action.label, "btn btn-secondary btn-sm", RECOVERY[action.id]));
  });
  if (row.childElementCount) card.append(row);
  return card;
}

// Documents
function isSample(documentItem) {
  return documentItem.id.startsWith("sample-") || documentItem.source === "bundle" || documentItem.source === "sample";
}

function selectedDocument() {
  return state.documents.find((item) => item.id === state.selectedId) || null;
}

function syncSelects() {
  $$(".document-select").forEach((select) => {
    clear(select);
    if (!state.documents.length) {
      select.append(new Option("No documents", ""));
      return;
    }
    state.documents.forEach((item) => {
      select.append(new Option(isSample(item) ? `${item.filename} (sample)` : item.filename, item.id));
    });
    select.value = state.selectedId;
  });
}

function selectDocument(id) {
  if (id === state.selectedId) return;
  state.selectedId = id;
  state.messages = [];
  state.conversationId = null;
  state.contract = null;
  state.risk = null;
  $$(".document-select").forEach((select) => { select.value = id; });
  $("#contract-results").replaceChildren(emptyState("Press Review contract to extract provisions from this document."));
  $("#risk-results").replaceChildren(emptyState("Press Assess potential risks to review this document."));
}

async function refreshDocuments() {
  const payload = await api("/api/documents");
  state.documents = payload.documents;
  if (!state.documents.some((item) => item.id === state.selectedId)) {
    const sample = state.documents.find((item) => item.id === SAMPLE_ID);
    state.selectedId = sample ? sample.id : state.documents[0] ? state.documents[0].id : "";
  }
  syncSelects();
  renderLibrary();
}

async function documentDetail(id) {
  if (!state.details[id]) state.details[id] = await api(`/api/documents/${id}`);
  return state.details[id];
}

// Overview
async function renderOverview() {
  refreshModeText();
  renderOnboarding();
  renderRecentDocuments();
  const kpis = $("#kpi-grid");
  if (!kpis.childElementCount) kpis.replaceChildren(loadingLine("Loading workspace activity."));
  try {
    const payload = await api("/api/dashboard");
    if (payload.metrics_scope === "session") renderSessionKpis();
    else renderKpis(payload.usage, payload.note);
  } catch (error) {
    kpis.replaceChildren(el("p", "error", error.message));
  }
  renderReadiness();
  renderReportLinks();
}

function kpi(label, value, detail) {
  const card = el("article", "kpi");
  card.append(el("span", null, label), el("strong", null, value == null ? "—" : String(value)));
  if (detail) card.append(el("small", null, detail));
  return card;
}

function documentCounts() {
  const samples = state.documents.filter(isSample).length;
  return { total: state.documents.length, samples, uploaded: state.documents.length - samples };
}

function renderKpis(usage, note) {
  const counts = documentCounts();
  const severity = usage.severity || {};
  $("#kpi-grid").replaceChildren(
    kpi("Documents", counts.total, `${counts.samples} bundled samples · ${counts.uploaded} uploaded`),
    kpi("Contracts reviewed", usage.contracts_reviewed),
    kpi("Potential risks flagged", usage.risks_identified, `High ${severity.High || 0} · Medium ${severity.Medium || 0} · Low ${severity.Low || 0}`),
    kpi("Questions asked", usage.questions_asked, `${usage.answers_returned} answered · ${usage.insufficient_responses} insufficient evidence`),
    kpi("Median answer time", usage.median_latency_ms == null ? "No data yet" : formatNumber(usage.median_latency_ms, " ms")),
    kpi("Feedback", `${usage.positive_feedback} / ${usage.negative_feedback}`, "helpful / not helpful"),
  );
  $("#dashboard-note").textContent = note || "Counted from the local database for this workspace.";
  renderActivity(usage.recent_activity || [], "No activity yet. Upload a document or ask a question.");
}

function renderSessionKpis() {
  const session = loadSession();
  const latency = session.latencies.length ? [...session.latencies].sort((a, b) => a - b)[Math.floor(session.latencies.length / 2)] : null;
  $("#kpi-grid").replaceChildren(
    kpi("Documents", state.documents.length, "Bundled fictional samples"),
    kpi("Contracts reviewed", session.contracts, "This browser tab"),
    kpi("Potential risks flagged", session.risks, `High ${session.severity.High} · Medium ${session.severity.Medium} · Low ${session.severity.Low}`),
    kpi("Questions asked", session.questions, `${session.answered} answered · ${session.insufficient} insufficient evidence`),
    kpi("Median answer time", latency == null ? "No data yet" : formatNumber(latency, " ms")),
    kpi("Feedback", `${session.positive} / ${session.negative}`, "helpful / not helpful"),
  );
  $("#dashboard-note").textContent = "Hosted demo: these figures come only from this browser tab and are not stored on the server. Reset demo clears them.";
  renderActivity(session.activity, "No activity in this tab yet.");
}

function renderActivity(items, emptyText) {
  const host = $("#activity");
  if (!items.length) {
    host.replaceChildren(emptyState(emptyText));
    return;
  }
  const list = el("ul", "list");
  items.slice(0, 8).forEach((item) => {
    const row = el("li");
    const left = el("div");
    left.append(el("div", null, item.label), el("div", "meta", item.detail || ""));
    row.append(left, el("span", "meta", formatWhen(item.created_at)));
    list.append(row);
  });
  host.replaceChildren(list);
}

function renderRecentDocuments() {
  const host = $("#recent-documents");
  if (!state.documents.length) {
    host.replaceChildren(emptyState("No documents yet."));
    return;
  }
  const list = el("ul", "list");
  [...state.documents]
    .sort((a, b) => String(b.created_at || "").localeCompare(String(a.created_at || "")))
    .slice(0, 5)
    .forEach((item) => {
      const row = el("li");
      const left = el("div");
      const name = el("div");
      name.append(el("span", null, `${item.filename} `), badge(isSample(item) ? "Sample" : "Uploaded", isSample(item) ? "badge-sample" : "badge-upload"));
      left.append(name, el("div", "meta", `${bytes(item.byte_size)} · added ${formatDate(item.created_at)}`));
      row.append(left, button("Open", "btn btn-ghost btn-sm", () => { selectDocument(item.id); show("library"); previewDocument(item.id); }));
      list.append(row);
    });
  host.replaceChildren(list);
}

async function loadSummary() {
  if (!state.summary) state.summary = await api("/api/evaluation/summary");
  return state.summary;
}

async function loadProviders() {
  if (!state.config.studio_enabled) return null;
  if (!ai.providers) ai.providers = await api("/api/ai/providers");
  return ai.providers;
}

function readinessItem(title, badgeNode, lines) {
  const item = el("div", "readiness-item");
  const body = el("div");
  const head = el("div", "row");
  head.append(el("strong", null, title), badgeNode);
  body.append(head);
  lines.filter(Boolean).forEach((line) => body.append(el("p", null, line)));
  item.append(body);
  return item;
}

function providerHistory(summary) {
  const comparison = (summary && summary.provider_comparison && summary.provider_comparison.providers) || [];
  const gemini = comparison.find((item) => item.provider === "gemini");
  const openrouter = comparison.find((item) => item.provider === "openrouter");
  const live = summary && summary.live_phase3 && summary.live_phase3.available ? summary.live_phase3 : null;
  const mocked = summary && summary.offline_tests && summary.offline_tests.available ? summary.offline_tests.tests.categories.mocked_provider : null;
  return {
    gemini: [
      gemini ? `Provider comparison, ${formatDate(summary.provider_comparison.finished_at)}: ${gemini.quality} on 5 core questions (${(gemini.returned_models || []).join(", ") || gemini.requested_model}).` : null,
      live ? `Live evaluation, ${formatDate(live.finished_at)}: ${live.live.passed}/${live.live.cases} on the original 25-question dataset.` : null,
    ],
    openrouter: [
      mocked ? `Implemented and covered by ${mocked.passed} mocked provider tests.` : "Implemented and mock-tested.",
      openrouter ? `Live quality: ${openrouter.quality}. Certificate checks stay on; the app does not bypass network controls.` : "Live quality: not measured.",
    ],
  };
}

async function renderReadiness() {
  const host = $("#readiness");
  const summary = await loadSummary().catch(() => null);
  const history = providerHistory(summary);
  const items = [readinessItem("Extractive mode", badge("Available", "badge-ok"), ["Quotes and rule-based review. No key, no network."])];
  if (hosted()) {
    items.push(readinessItem("Cloud AI", badge("Off in hosted demo", "badge-neutral"), ["The public demo never calls a model. Run locally to try Gemini or OpenRouter."]));
  } else {
    const providers = await loadProviders().catch(() => null);
    const info = (id) => ((providers && providers.providers) || []).find((item) => item.id === id) || {};
    const keyBadge = (id) => (info(id).admin_key_configured ? badge("Administrator key ready", "badge-ok") : badge("No administrator key", "badge-neutral"));
    items.push(readinessItem("Google Gemini", keyBadge("gemini"), ["Previously live validated.", ...history.gemini]));
    items.push(readinessItem("OpenRouter", badge("Network restricted", "badge-warn"), [...history.openrouter, info("openrouter").free_only ? "Free-only mode is on." : null]));
  }
  host.replaceChildren(...items);
}

async function renderReportLinks() {
  const host = $("#report-links");
  const summary = await loadSummary().catch(() => null);
  if (!summary) {
    host.replaceChildren(emptyState("Saved evaluation results are not available."));
    return;
  }
  const list = el("ul", "list");
  const add = (title, detail, value, filter) => {
    const row = el("li");
    const left = el("div");
    left.append(el("div", null, title), el("div", "meta", detail));
    const right = el("div", "row");
    right.append(el("strong", "small", value), button("View", "btn btn-ghost btn-sm", () => openBenchmarks(filter)));
    row.append(left, right);
    list.append(row);
  };
  const live = summary.live_phase3;
  if (live.available) add("Gemini live evaluation", `Original live dataset · ${formatDate(live.finished_at)} · live cloud AI`, `${live.live.passed}/${live.live.cases} passed`, { dataset: "live_dataset.json", type: "live" });
  const comparison = summary.provider_comparison;
  if (comparison.available) {
    const text = comparison.providers.map((item) => `${PROVIDER_NAME[item.provider]}: ${item.quality}`).join(" · ");
    add("Provider comparison", `Original dataset, 5 core questions · ${formatDate(comparison.finished_at)} · live`, text, { dataset: "live_dataset.json", type: "live" });
  }
  summary.offline_datasets.filter((item) => item.available).forEach((item) => {
    add(item.label, `${formatDate(item.finished_at)} · offline extractive`, `${item.current.passed}/${item.current.cases} passed`, { type: "offline_extractive" });
  });
  const tests = summary.offline_tests;
  if (tests.available) {
    const categories = tests.tests.categories;
    add("Automated tests", `${formatDate(tests.finished_at)} · offline and mocked`, `${categories.offline_deterministic.passed + categories.mocked_provider.passed} passed · golden ${tests.golden_set.cases_passed}/${tests.golden_set.cases_run}`, { type: "mocked" });
  }
  host.replaceChildren(list);
}

// Onboarding and walkthrough. Only a dismissal flag is stored; never a key or document text.
function renderOnboarding() {
  let dismissed = false;
  try { dismissed = localStorage.getItem(ONBOARDING_KEY) === "dismissed"; } catch (_error) { dismissed = false; }
  $("#onboarding").classList.toggle("hidden", dismissed);
}

function dismissOnboarding() {
  try { localStorage.setItem(ONBOARDING_KEY, "dismissed"); } catch (_error) { /* storage unavailable */ }
  $("#onboarding").classList.add("hidden");
  $("#guide-button").focus();
}

function walkSteps() {
  const studio = state.config.studio_enabled;
  return [
    { screen: "library", title: "Choose a synthetic contract", text: "The fictional Vendor Services sample is selected and its extracted text is shown." },
    { screen: "copilot", title: "Ask a question", text: "A suggested question is filled in. Press Ask to get an answer that quotes the contract." },
    { screen: "copilot", title: "Inspect evidence and citations", text: "Open a citation under the answer to read the exact quote and where it appears. Contract Intelligence and Risk Intelligence work the same way." },
    {
      screen: studio ? "studio" : "responsible",
      title: "Connect an optional AI provider",
      text: studio
        ? "Cloud AI is optional. Nothing is sent until you consent and test a connection. Extractive mode keeps working without a key."
        : "Cloud AI is turned off in the hosted demo. Run the app locally to try Gemini or OpenRouter.",
    },
    { screen: "responsible", title: "Understand AI limitations and human review", text: "Results are review aids, not legal advice. A qualified person must review them before use." },
  ];
}

async function startWalkthrough() {
  const sample = state.documents.find((item) => item.id === SAMPLE_ID) || state.documents.find(isSample);
  if (!sample) {
    setStatus("No sample document is available for the walkthrough.", "error");
    return;
  }
  selectDocument(sample.id);
  state.walkthrough = 0;
  show("library");
  await previewDocument(sample.id);
}

function goWalk(step) {
  const steps = walkSteps();
  if (step < 0) return;
  if (step >= steps.length) {
    endWalkthrough();
    setStatus("Walkthrough complete. You can reopen it from Guide at any time.", "ok");
    return;
  }
  state.walkthrough = step;
  show(steps[step].screen);
  if (step === 1) {
    $("#question").value = "What are the payment terms?";
    $("#question").focus();
  }
}

function endWalkthrough() {
  state.walkthrough = null;
  renderWalkthrough();
}

function renderWalkthrough() {
  const host = $("#walkthrough");
  if (state.walkthrough == null) {
    host.classList.add("hidden");
    clear(host);
    return;
  }
  const steps = walkSteps();
  const step = steps[state.walkthrough];
  const text = el("p", "grow");
  text.append(el("strong", null, `Step ${state.walkthrough + 1} of ${steps.length}: ${step.title}. `), document.createTextNode(step.text));
  const controls = el("div", "row");
  if (state.walkthrough > 0) controls.append(button("Back", "btn btn-ghost btn-sm", () => goWalk(state.walkthrough - 1)));
  const next = button(state.walkthrough === steps.length - 1 ? "Finish" : "Next", "btn btn-secondary btn-sm", () => goWalk(state.walkthrough + 1));
  controls.append(next, button("Exit walkthrough", "btn btn-ghost btn-sm", endWalkthrough));
  host.replaceChildren(text, controls);
  host.classList.remove("hidden");
}

// Legal Copilot
async function renderCopilot() {
  syncSelects();
  refreshModeText();
  const meta = $("#copilot-doc-meta");
  const chips = $("#suggestions");
  const current = selectedDocument();
  if (!current) {
    meta.textContent = "No document selected.";
    clear(chips);
  } else {
    meta.textContent = `${isSample(current) ? "Bundled fictional sample" : "Uploaded synthetic document"} · ${bytes(current.byte_size)}`;
    try {
      const detail = await documentDetail(current.id);
      clear(chips);
      (detail.suggested_questions || []).forEach((question) => {
        chips.append(button(question, "chip", () => {
          $("#question").value = question;
          $("#question").focus();
        }));
      });
      if (!chips.childElementCount) chips.append(el("p", "muted small", "No suggestions for this document. Ask about parties, dates, payment, or termination."));
    } catch (error) {
      chips.replaceChildren(el("p", "error", error.message));
    }
  }
  renderChat();
}

function answerTags(message, meta) {
  const mode = message.mode_label || (meta && meta.mode_label) || "extractive";
  const abstained = meta ? meta.abstained : message.abstained;
  const retrieval = (meta && meta.retrieval) || message.retrieval;
  const tags = [];
  if (mode === "guardrail") tags.push(["tag-guardrail", "Guardrail · not sent to a model"]);
  else if (mode === "extractive_fallback") tags.push(["tag-fallback", "Extractive fallback"]);
  else if (mode === "cloud_ai") tags.push(retrieval === "semantic" ? ["tag-semantic", "Semantic RAG"] : ["tag-lexical", "Lexical RAG + cloud generation"]);
  else tags.push(["tag-extractive", "Extractive answer"]);
  if (abstained && mode !== "guardrail") tags.push(["tag-insufficient", "Insufficient evidence"]);
  return { mode, abstained, tags };
}

function citationCard(citation, { open = false } = {}) {
  const details = el("details", "citation");
  details.open = open;
  const summary = el("summary");
  const excerpt = citation.excerpt || "";
  summary.append(el("span", "loc", `${citation.location || "Source"} `), el("span", "snippet", excerpt.length > 110 ? `“${excerpt.slice(0, 110)}…”` : `“${excerpt}”`));
  const body = el("div", "citation-body");
  body.append(el("blockquote", null, excerpt));
  const where = [citation.filename, citation.section, citation.page ? `Page ${citation.page}` : null, citation.paragraph ? `Paragraph ${citation.paragraph}` : null].filter(Boolean);
  body.append(el("p", "muted small", where.join(" · ")));
  if (citation.added_by === "verifier") body.append(el("p", "citation-note", "Added by the citation verifier: the model quoted only one side of a conflict."));
  if (citation.note) body.append(el("p", "citation-note", citation.note));
  details.append(summary, body);
  return details;
}

function renderChat() {
  const log = $("#chat-log");
  clear(log);
  if (!state.messages.length) {
    log.append(emptyState("Ask a question about the selected document. Answers quote the document. If it does not support an answer, the copilot says so."));
    return;
  }
  state.messages.forEach((message) => log.append(message.role === "assistant" ? assistantMessage(message) : userMessage(message)));
}

function userMessage(message) {
  const bubble = el("article", "message user");
  bubble.append(el("div", "message-head", "You"), el("p", "answer-text", message.content));
  return bubble;
}

function assistantMessage(message) {
  const meta = state.answerMeta[message.id] || null;
  const { mode, abstained, tags } = answerTags(message, meta);
  const bubble = el("article", "message assistant");
  const head = el("div", "message-head");
  tags.forEach(([variant, text]) => head.append(el("span", `tag ${variant}`, text)));
  bubble.append(head);
  bubble.append(el("p", "answer-text", message.content));

  if (meta) {
    const line = el("div", "answer-meta");
    const provider = PROVIDER_NAME[meta.generation_provider] || meta.generation_provider;
    if (mode === "cloud_ai") {
      line.append(el("span", null, `${provider} · requested ${meta.requested_model || "default"} · served by ${meta.generation_model || "not reported"}`));
      line.append(el("span", null, meta.retrieval === "semantic" ? `Semantic retrieval (${meta.embedding_model || "Gemini embeddings"})` : "Lexical retrieval (local)"));
    } else if (mode === "extractive_fallback") {
      line.append(el("span", null, `Requested ${provider || "cloud AI"} ${meta.requested_model || ""}`.trim()));
      line.append(el("span", null, "Quoted by lexical retrieval"));
    } else if (mode === "extractive") {
      line.append(el("span", null, "No model · lexical retrieval quoted the document"));
    }
    line.append(el("span", null, `${formatNumber(meta.latency_ms, " ms")}`));
    const usage = meta.ai_usage || {};
    if (usage.cloud_calls) {
      line.append(el("span", null, `Tokens ${usage.input_tokens ?? "n/a"} in / ${usage.output_tokens ?? "n/a"} out`));
      line.append(el("span", null, `Estimated cost ${meta.estimated_cost_usd == null ? "unknown" : money(meta.estimated_cost_usd)}`));
    }
    bubble.append(line);
    if (mode === "extractive_fallback") {
      bubble.append(el("p", "explain", `${provider || "The cloud model"} did not produce a verified answer, so matching quotes are shown instead. No other provider was tried.`));
      if (meta.failure) bubble.append(failureCard(meta.failure));
    }
    if (meta.retrieval_fallback_reason) bubble.append(el("p", "explain", meta.retrieval_fallback_reason));
  }
  if (mode === "guardrail") bubble.append(el("p", "explain", "The question tried to change the assistant's instructions, so it was refused locally and nothing was sent to a model."));
  else if (abstained) bubble.append(el("p", "explain", "The selected document does not contain enough evidence to answer this reliably. Try rephrasing, or choose another document."));

  const citations = message.citations || [];
  if (citations.length) {
    const list = el("div", "evidence-list");
    list.append(el("p", "side-label", `Supporting evidence (${citations.length})`));
    citations.forEach((citation, index) => list.append(citationCard(citation, { open: index === 0 && citations.length === 1 })));
    bubble.append(list);
  }
  if (meta && mode === "cloud_ai" && (meta.retrieved_chunks || []).length) {
    const retrieved = el("details", "citation");
    retrieved.append(el("summary", null, `Retrieved passages (${meta.retrieved_chunks.length})`));
    const body = el("div", "citation-body");
    body.append(el("p", "muted small", meta.retrieved_chunks.map((item) => `${item.chunk_id.split("_").pop()} (score ${item.score})`).join(" · ")));
    retrieved.append(body);
    bubble.append(retrieved);
  }
  const actions = el("div", "message-actions");
  actions.append(button("Copy answer", "btn btn-ghost btn-sm", () => copyText(message.content)));
  if (message.id) {
    ["positive", "negative"].forEach((rating) => {
      const node = button(rating === "positive" ? "Helpful" : "Not helpful", "btn btn-ghost btn-sm", () => sendFeedback(message.id, rating));
      node.setAttribute("aria-pressed", String(state.feedback[message.id] === rating));
      actions.append(node);
    });
  }
  bubble.append(actions);
  return bubble;
}

async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    setStatus("Answer copied.", "ok");
  } catch (_error) {
    setStatus("Copy is unavailable in this browser. Select the answer text instead.", "error");
  }
}

async function sendFeedback(messageId, rating) {
  try {
    await api("/api/feedback", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ rating, message_id: messageId, document_id: state.selectedId }),
    });
    if (hosted()) {
      const session = loadSession();
      session[rating] += 1;
      saveSession(session);
    }
    state.feedback[messageId] = rating;
    renderChat();
    setStatus(rating === "positive" ? "Recorded: helpful." : "Recorded: not helpful.", "ok");
  } catch (error) {
    setStatus(error.message, "error");
  }
}

async function askQuestion(question) {
  if (!state.selectedId) {
    setStatus("Select a document before asking a question.", "error");
    return;
  }
  const submit = $("#ask-button");
  submit.disabled = true;
  const log = $("#chat-log");
  const pending = loadingLine("Searching the selected document.");
  log.append(pending);
  try {
    const payload = await api("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json", ...aiHeaders() },
      body: JSON.stringify({ question, document_id: state.selectedId, conversation_id: state.conversationId }),
    });
    state.latestAnswer = payload.answer;
    state.conversationId = payload.conversation_id;
    state.answerMeta[payload.message_id] = payload;
    if (payload.persisted && payload.messages) state.messages = payload.messages;
    else state.messages = state.messages.concat(payload.messages || []);
    if (hosted()) {
      const session = loadSession();
      session.questions += 1;
      session[payload.abstained ? "insufficient" : "answered"] += 1;
      session.latencies.push(payload.latency_ms || 0);
      session.activity.unshift({ label: "Question asked", detail: payload.abstained ? "Insufficient evidence" : "Answered with citations", created_at: new Date().toISOString() });
      session.activity = session.activity.slice(0, 8);
      saveSession(session);
    }
    $("#question").value = "";
    renderChat();
    const last = log.lastElementChild;
    if (last) last.scrollIntoView({ block: "nearest" });
    setStatus(payload.failure ? "The cloud model did not produce a verified answer. Quotes are shown instead." : "");
    if (state.walkthrough === 1) goWalk(2);
  } catch (error) {
    pending.remove();
    setStatus(error.message, "error");
  } finally {
    submit.disabled = false;
  }
}

// Document Library
const INDEX_TEXT = { indexed: ["Indexed", "badge-ok"], partial: ["Partly indexed", "badge-warn"], not_indexed: ["Not indexed", "badge-warn"], disabled: ["Lexical only", "badge-neutral"] };

function filteredDocuments() {
  const query = $("#doc-search").value.trim().toLowerCase();
  const filter = $("#doc-filter").value;
  const sort = $("#doc-sort").value;
  const items = state.documents.filter((item) => {
    if (query && !item.filename.toLowerCase().includes(query)) return false;
    if (filter === "sample") return isSample(item);
    if (filter === "uploaded") return !isSample(item);
    return true;
  });
  const byDate = (a, b) => String(a.created_at || "").localeCompare(String(b.created_at || ""));
  const sorters = {
    newest: (a, b) => byDate(b, a),
    oldest: byDate,
    name: (a, b) => a.filename.localeCompare(b.filename),
    size: (a, b) => (b.byte_size || 0) - (a.byte_size || 0),
  };
  return items.sort(sorters[sort] || sorters.newest);
}

function renderLibrary() {
  const body = $("#document-rows");
  clear(body);
  const items = filteredDocuments();
  if (!items.length) {
    const row = document.createElement("tr");
    const cell = el("td", null, state.documents.length ? "No documents match this search." : "No documents yet. Upload a fictional PDF, DOCX, or TXT file.");
    cell.colSpan = 6;
    row.append(cell);
    body.append(row);
    return;
  }
  const canIndex = state.indexInfo && state.indexInfo.ai_enabled && state.config.uploads_enabled;
  items.forEach((item) => {
    const row = document.createElement("tr");
    if (item.id === state.selectedId) row.className = "is-selected";
    const name = el("td");
    name.append(el("strong", null, item.filename), el("div", "muted small", `${(item.file_ext || "").replace(".", "").toUpperCase()} · ${bytes(item.byte_size)}`));
    const source = el("td");
    source.append(isSample(item) ? badge("Bundled sample", "badge-sample") : badge("Uploaded", "badge-upload"));
    const status = el("td");
    status.append(badge(item.status === "processed" ? "Processed" : item.status || "Processed", "badge-ok"));
    const index = el("td");
    const info = state.index[item.id];
    if (info) {
      const [text, variant] = INDEX_TEXT[info.status] || [info.status, "badge-neutral"];
      index.append(badge(text, variant));
      if (info.status !== "disabled") index.append(el("div", "muted small", `${info.indexed_chunks} of ${info.chunks} chunks`));
    } else {
      index.append(el("span", "muted small", "—"));
    }
    const when = el("td", "small", isSample(item) && item.source === "bundle" ? "Bundled" : formatWhen(item.created_at));
    const actions = el("td");
    const group = el("div", "row");
    group.append(button("Preview", "btn btn-ghost btn-sm", () => { selectDocument(item.id); previewDocument(item.id); }));
    if (canIndex && info) {
      group.append(button(info.status === "indexed" ? "Re-index" : "Build index", "btn btn-ghost btn-sm", () => indexDocument(item.id, info.status === "indexed", item.filename)));
    }
    if (state.config.uploads_enabled) {
      const remove = button("Delete", "btn btn-ghost btn-sm", () => deleteDocument(item.id, item.filename));
      remove.setAttribute("aria-label", `Delete ${item.filename}`);
      group.append(remove);
    }
    actions.append(group);
    row.append(name, source, status, index, when, actions);
    body.append(row);
  });
}

async function renderIndex() {
  const host = $("#index-panel");
  try {
    const payload = await api("/api/index");
    state.indexInfo = payload;
    state.index = Object.fromEntries(payload.documents.map((item) => [item.document_id, item]));
    const heading = el("h3", null, "Semantic index");
    const text = hosted()
      ? "The hosted demo builds no semantic index and calls no embedding model. Questions use local lexical retrieval over the bundled contracts. Semantic RAG with Gemini embeddings is available in the local version."
      : payload.ai_enabled
        ? `${payload.profile.model}, ${payload.profile.dimensions} dimensions. ${payload.note || ""}`
        : "Cloud AI is off in .env, so nothing is embedded. Questions use local lexical retrieval. A Studio session can still use Gemini embeddings for questions in this tab.";
    host.replaceChildren(heading, el("p", "muted small", text));
    renderLibrary();
  } catch (error) {
    host.replaceChildren(el("h3", null, "Semantic index"), el("p", "error", error.message));
  }
}

async function indexDocument(id, force, filename) {
  if (force) {
    const ok = await confirmDialog("Re-index this document?", `Every chunk of ${filename} is sent to the embedding model again. The current index stays in place until the new one is complete.`, "Re-index");
    if (!ok) return;
  }
  setStatus(force ? "Re-indexing. Each chunk is sent to the embedding model once." : "Indexing missing chunks.");
  try {
    const result = await api(`/api/documents/${id}/index${force ? "?force=true" : ""}`, { method: "POST" });
    if (result.error) setStatus(`Indexing stopped: ${result.error} ${result.indexed_chunks} of ${result.chunks} chunks are indexed.`, "error");
    else setStatus(`Indexed ${result.indexed_chunks} of ${result.chunks} chunks. ${result.embedded_now} embedded now.`, "ok");
  } catch (error) {
    setStatus(error.message, "error");
  }
  renderIndex();
}

async function previewDocument(id) {
  const preview = $("#preview");
  preview.replaceChildren(el("h3", null, "Preview"), loadingLine("Loading the extracted text."));
  try {
    const payload = await documentDetail(id);
    const item = payload.document;
    const head = el("div", "card-head");
    const title = el("div");
    title.append(el("h3", null, item.filename), el("p", "muted small", `${payload.chunks.length} sections · ${bytes(item.byte_size)}${item.page_count ? ` · ${item.page_count} pages` : ""}`));
    head.append(title, isSample(item) ? badge("Bundled sample", "badge-sample") : badge("Uploaded", "badge-upload"));
    const actions = el("div", "row");
    actions.append(
      button("Ask Legal Copilot", "btn btn-secondary btn-sm", () => show("copilot")),
      button("Review contract", "btn btn-secondary btn-sm", () => show("contract")),
    );
    preview.replaceChildren(head, actions, el("h4", null, "Extracted text"), el("pre", null, item.text || item.preview || ""));
    renderLibrary();
  } catch (error) {
    preview.replaceChildren(el("h3", null, "Preview"), el("p", "error", error.message));
  }
}

const ACCEPTED = [".pdf", ".docx", ".txt"];

async function uploadFile(file) {
  const statusNode = $("#upload-status");
  const ext = file.name.slice(file.name.lastIndexOf(".")).toLowerCase();
  const limit = (state.config.max_upload_mb || 4) * 1024 * 1024;
  if (!ACCEPTED.includes(ext)) {
    statusNode.className = "small error";
    statusNode.textContent = `${file.name} is not a PDF, DOCX, or TXT file.`;
    return;
  }
  if (file.size > limit) {
    statusNode.className = "small error";
    statusNode.textContent = `${file.name} is larger than ${state.config.max_upload_mb} MB.`;
    return;
  }
  statusNode.className = "small loading-line";
  statusNode.textContent = `Processing ${file.name}.`;
  const body = new FormData();
  body.append("file", file);
  try {
    const payload = await api("/api/documents/upload", { method: "POST", body });
    await refreshDocuments();
    selectDocument(payload.document.id);
    delete state.details[payload.document.id];
    statusNode.className = "small";
    statusNode.textContent = payload.duplicate
      ? `${file.name} matches a document already in the library (same content). The existing copy is shown; nothing new was stored.`
      : `${file.name} processed. Its extracted text is shown on the right.`;
    await previewDocument(payload.document.id);
    renderIndex();
  } catch (error) {
    statusNode.className = "small error";
    statusNode.textContent = error.message;
  } finally {
    $("#file").value = "";
  }
}

const deleting = new Set();

async function deleteDocument(id, filename) {
  if (deleting.has(id)) return;
  const ok = await confirmDialog("Delete this document?", `${filename} and its extracted text, chunks, and index entries will be removed from the local database. This cannot be undone.`, "Delete");
  if (!ok || deleting.has(id)) return;
  deleting.add(id);
  try {
    await api(`/api/documents/${id}`, { method: "DELETE" });
    delete state.details[id];
    if (state.selectedId === id) {
      state.selectedId = "";
      state.messages = [];
      state.conversationId = null;
      $("#preview").replaceChildren(el("h3", null, "Preview"), emptyState("Select a document to read its extracted text."));
    }
    await refreshDocuments();
    renderIndex();
    setStatus(`${filename} was deleted. Its excerpts can no longer be retrieved.`, "ok");
  } catch (error) {
    setStatus(error.message, "error");
  } finally {
    deleting.delete(id);
  }
}

// Contract Intelligence
const ANALYSIS_MODE = {
  cloud_ai: ["tag-cloud", "Cloud AI review, verified against the source text"],
  rule_based: ["tag-extractive", "Rule-based extraction · not LLM-generated"],
  rule_based_fallback: ["tag-fallback", "Rule-based fallback · cloud AI did not produce a verified review"],
};
const FIELD_SECTIONS = [
  ["Overview", ["contract_title", "contract_type", "parties", "obligations"]],
  ["Key dates and term", ["effective_date", "expiry_date", "duration", "notice_period", "renewal"]],
  ["Payment and termination", ["payment_terms", "termination"]],
  ["Risk allocation", ["liability", "indemnification"]],
  ["Confidentiality and intellectual property", ["confidentiality", "intellectual_property"]],
  ["Law and disputes", ["governing_law", "dispute_resolution"]],
];
const CHECK_FOR_FIELD = {
  confidentiality: "missing_confidentiality",
  governing_law: "unclear_governing_law",
  dispute_resolution: "unclear_dispute_resolution",
  intellectual_property: "unclear_ip",
};
const STATUS_LABEL = { detected: "Provision detected", not_detected: "Provision not detected", uncertain: "Uncertain — requires review" };

function fieldStatus(field, checks) {
  const check = checks[CHECK_FOR_FIELD[field.key]];
  if (field.status === "extracted") {
    return { status: "detected", citations: field.excerpts || [], note: "Quoted from the document. Human review is required before relying on it." };
  }
  if (check && check.status !== "not_detected") {
    return {
      status: check.status,
      citations: check.citation ? [check.citation] : [],
      note: check.status === "detected" ? "The field extractor found no labeled line, but the provision check found this wording." : check.note,
    };
  }
  return { status: "not_detected", citations: [], note: "Keyword search found no matching wording. That does not prove the provision is absent; a person should read the document." };
}

async function analyzeContract() {
  if (!state.selectedId) return;
  const host = $("#contract-results");
  host.replaceChildren(loadingLine("Reviewing the contract."));
  const buttonNode = $("#analyze-button");
  buttonNode.disabled = true;
  try {
    const payload = await api(`/api/documents/${state.selectedId}/analyze`, { method: "POST", headers: aiHeaders() });
    state.contract = payload;
    state.risk = payload.risks;
    state.selectedField = null;
    renderContract();
    if (hosted()) {
      const session = loadSession();
      session.contracts += 1;
      session.risks += payload.risks.findings.length;
      payload.risks.findings.forEach((finding) => { session.severity[finding.severity] += 1; });
      session.activity.unshift({ label: "Contract reviewed", detail: selectedDocument()?.filename || "", created_at: new Date().toISOString() });
      saveSession(session);
    }
    setStatus(payload.stored ? "Review saved in the local database." : "Review computed for this request and not stored on the server.", "ok");
  } catch (error) {
    host.replaceChildren(el("p", "error", error.message));
  } finally {
    buttonNode.disabled = false;
  }
}

function renderContract() {
  const host = $("#contract-results");
  const { analysis, risks } = state.contract;
  const checks = Object.fromEntries((risks.provision_checks || []).map((item) => [item.category, item]));
  const fields = Object.fromEntries(analysis.fields.map((field) => [field.key, field]));
  const nodes = [];

  const modeCard = el("div", "card");
  const modeRow = el("div", "row");
  const [variant, text] = ANALYSIS_MODE[analysis.mode] || ["tag-extractive", analysis.mode];
  modeRow.append(el("span", `tag ${variant}`, text));
  const provider = PROVIDER_NAME[analysis.generation_provider] || analysis.generation_provider;
  if (provider) modeRow.append(el("span", "muted small", `${provider} · ${analysis.generation_model || analysis.requested_model || ""}`));
  modeCard.append(modeRow, el("p", "muted small", analysis.limitations || ""));
  if (analysis.failure) modeCard.append(failureCard(analysis.failure));
  if (analysis.rejected_count) modeCard.append(el("p", "muted small", `${analysis.rejected_count} model items were discarded because their evidence did not check out.`));
  nodes.push(modeCard);

  const summary = el("div", "card");
  summary.append(el("h3", null, "Document summary"));
  if (analysis.summary && analysis.summary.length) {
    const list = el("ul", "summary-list");
    analysis.summary.forEach((item) => {
      const li = el("li");
      li.append(el("p", null, item.point));
      (item.citations || []).forEach((citation) => li.append(citationCard(citation)));
      list.append(li);
    });
    summary.append(list, el("p", "muted small", "Model-written points, each tied to a verified quote. Human review is required."));
  } else {
    const facts = ["contract_type", "parties", "effective_date", "governing_law"]
      .map((key) => fields[key])
      .filter((field) => field && field.status === "extracted");
    if (facts.length) {
      const list = el("ul", "summary-list");
      facts.forEach((field) => list.append(el("li", null, `${field.label}: ${field.value}`)));
      summary.append(list, el("p", "muted small", "Assembled from quoted fields. No model wrote this summary."));
    } else {
      summary.append(emptyState("No labeled overview lines were found. Use the provisions below and the document preview."));
    }
  }
  nodes.push(summary);

  const legend = el("div", "legend-row");
  legend.append(el("span", "muted", "Status:"));
  Object.entries(STATUS_LABEL).forEach(([key, label]) => legend.append(el("span", `badge status-label ${key}`, label)));
  legend.append(el("span", "muted small", "Keyword detection is not proof that a contract is complete."));

  const grid = el("div", "review-grid");
  const left = el("div", "card");
  left.append(el("h3", null, "Contract provisions"), legend);
  let first = null;
  FIELD_SECTIONS.forEach(([title, keys]) => {
    const section = el("div", "review-section");
    section.append(el("h4", null, title));
    keys.forEach((key) => {
      const field = fields[key];
      if (!field) return;
      const info = fieldStatus(field, checks);
      const row = el("button", "field-row");
      row.type = "button";
      row.dataset.key = key;
      row.setAttribute("aria-pressed", String(state.selectedField === key));
      row.setAttribute("aria-controls", "evidence-panel");
      row.append(el("span", "field-name", field.label), el("span", `badge status-label ${info.status}`, STATUS_LABEL[info.status]));
      const value = field.status === "extracted" ? field.value : info.citations[0] ? info.citations[0].excerpt : "Not detected in the text.";
      row.append(el("span", "field-value", value.length > 160 ? `${value.slice(0, 160)}…` : value));
      row.addEventListener("click", () => selectField(key));
      section.append(row);
      if (!first && info.status === "detected") first = key;
    });
    left.append(section);
  });
  const right = el("aside", "card evidence-panel");
  right.id = "evidence-panel";
  right.setAttribute("aria-live", "polite");
  grid.append(left, right);
  nodes.push(grid);
  host.replaceChildren(...nodes);
  selectField(state.selectedField || first, { scroll: false });
}

function selectField(key, { scroll = true } = {}) {
  const panel = $("#evidence-panel");
  if (!panel || !state.contract) return;
  state.selectedField = key;
  $$(".field-row").forEach((row) => row.setAttribute("aria-pressed", String(row.dataset.key === key)));
  if (!key) {
    panel.replaceChildren(el("h3", null, "Supporting excerpts"), emptyState("Select a provision to see its supporting text."));
    return;
  }
  const { analysis, risks } = state.contract;
  const checks = Object.fromEntries((risks.provision_checks || []).map((item) => [item.category, item]));
  const field = analysis.fields.find((item) => item.key === key);
  const info = fieldStatus(field, checks);
  const nodes = [el("h3", null, "Supporting excerpts"), el("p", "side-label", field.label)];
  const status = el("p");
  status.append(el("span", `badge status-label ${info.status}`, STATUS_LABEL[info.status]));
  nodes.push(status);
  if (field.status === "extracted" && field.value) nodes.push(el("p", null, field.value));
  if (info.citations.length) info.citations.forEach((citation) => nodes.push(citationCard(citation, { open: true })));
  else nodes.push(emptyState("No excerpt. Nothing was filled in from general knowledge."));
  nodes.push(el("p", "muted small", info.note));
  panel.replaceChildren(...nodes);
  if (scroll && window.matchMedia("(max-width: 1100px)").matches) panel.scrollIntoView({ block: "start", behavior: "smooth" });
}

// Risk Intelligence
const CATEGORY_LABEL = {
  unlimited_liability: "Unlimited liability",
  broad_indemnification: "Broad indemnification",
  one_sided_termination: "One-sided termination",
  automatic_renewal: "Automatic renewal",
  ambiguous_payment: "Ambiguous payment",
  missing_confidentiality: "Confidentiality",
  unclear_ip: "Intellectual property",
  unclear_governing_law: "Governing law",
  unclear_dispute_resolution: "Dispute resolution",
  conflicting_clauses: "Conflicting clauses",
  broad_obligations: "Broad obligations",
};

async function assessRisks() {
  if (!state.selectedId) return;
  const host = $("#risk-results");
  host.replaceChildren(loadingLine("Assessing potential risks."));
  try {
    state.risk = await api(`/api/documents/${state.selectedId}/risks`);
    state.riskFilter = { severity: "all", category: "all" };
    renderRisks();
    setStatus("Risk review lists priorities for a person. It is not a legal conclusion.", "ok");
  } catch (error) {
    host.replaceChildren(el("p", "error", error.message));
  }
}

function renderRisks() {
  const payload = state.risk;
  const host = $("#risk-results");
  if (!payload) return;
  const findings = payload.findings || [];
  const counts = { High: 0, Medium: 0, Low: 0 };
  findings.forEach((item) => { counts[item.severity] = (counts[item.severity] || 0) + 1; });
  const nodes = [];

  const summary = el("div", "card");
  const head = el("div", "card-head");
  const mode = payload.mode === "rule_based" ? ["tag-extractive", "Rule-based review · not LLM-generated"] : ["tag-cloud", "Rule-based review plus verified cloud AI findings"];
  head.append(el("h3", null, "Risk summary"), el("span", `tag ${mode[0]}`, mode[1]));
  summary.append(head);
  const cards = el("div", "risk-summary");
  cards.append(
    kpi("Review flags", findings.length),
    kpi("High priority", counts.High),
    kpi("Medium priority", counts.Medium),
    kpi("Low priority", counts.Low),
  );
  summary.append(cards);
  if (findings.length) {
    const distribution = el("div", "distribution");
    distribution.setAttribute("role", "img");
    distribution.setAttribute("aria-label", `Severity distribution: ${counts.High} high, ${counts.Medium} medium, ${counts.Low} low`);
    ["High", "Medium", "Low"].forEach((level) => {
      if (!counts[level]) return;
      const part = el("span", level);
      part.style.width = `${(counts[level] / findings.length) * 100}%`;
      distribution.append(part);
    });
    summary.append(distribution);
  }
  summary.append(el("p", "muted small", payload.limitations || ""));
  const rubric = el("details", "legend");
  rubric.append(el("summary", null, "What the priorities mean"));
  (payload.rubric || []).forEach((item) => {
    const row = el("p", "small");
    row.append(el("span", `severity ${item.severity}`, item.severity), document.createTextNode(` ${item.meaning}`));
    rubric.append(row);
  });
  summary.append(rubric);
  nodes.push(summary);

  if (!findings.length) {
    nodes.push(emptyState("No potential risks were flagged. That is not a statement that the contract is legally safe."));
  } else {
    const filters = el("div", "filters");
    const severityGroup = el("div");
    severityGroup.append(el("span", "field-label", "Severity"));
    const segmented = el("div", "segmented");
    segmented.setAttribute("role", "group");
    segmented.setAttribute("aria-label", "Filter by severity");
    ["all", "High", "Medium", "Low"].forEach((level) => {
      const node = button(level === "all" ? "All" : level, "btn btn-ghost btn-sm", () => { state.riskFilter.severity = level; renderRisks(); });
      node.setAttribute("aria-pressed", String(state.riskFilter.severity === level));
      segmented.append(node);
    });
    severityGroup.append(segmented);
    const categoryLabel = el("label");
    categoryLabel.append(el("span", "field-label", "Category"));
    const select = el("select");
    select.append(new Option("All categories", "all"));
    [...new Set(findings.map((item) => item.category))].forEach((category) => select.append(new Option(CATEGORY_LABEL[category] || category, category)));
    select.value = state.riskFilter.category;
    select.addEventListener("change", () => { state.riskFilter.category = select.value; renderRisks(); });
    categoryLabel.append(select);
    filters.append(severityGroup, categoryLabel);
    nodes.push(filters);

    const visible = findings.filter((item) =>
      (state.riskFilter.severity === "all" || item.severity === state.riskFilter.severity)
      && (state.riskFilter.category === "all" || item.category === state.riskFilter.category));
    const groups = [
      ["Detected review flags", visible.filter((item) => item.evidence_type !== "absence")],
      ["Provisions not detected by keyword search", visible.filter((item) => item.evidence_type === "absence")],
    ];
    if (!visible.length) nodes.push(emptyState("No review flags match these filters."));
    groups.forEach(([title, items]) => {
      if (!items.length) return;
      nodes.push(el("h3", "section-title", `${title} (${items.length})`));
      items.forEach((finding) => nodes.push(findingCard(finding)));
    });
  }

  (payload.resolved_absences || []).forEach((item) => {
    const card = el("article", "card finding");
    card.append(badge("Rule absence withdrawn", "badge-ok"), el("h3", null, item.title));
    card.append(el("p", null, "The keyword rule found no matching wording, but the cloud review quoted this provision. The quote was checked against the source."));
    card.append(citationCard(item.citation, { open: true }));
    nodes.push(card);
  });

  if ((payload.provision_checks || []).length) {
    const card = el("div", "card");
    card.append(el("h3", null, "Standard provision checks"));
    card.append(el("p", "muted small", "Keyword checks, not legal conclusions. \"Provision not detected\" means no related wording was found. It does not prove the provision is absent."));
    payload.provision_checks.forEach((check) => {
      const row = el("div", "check-row");
      row.append(el("span", `badge status-label ${check.status}`, check.label), el("strong", "small", check.provision), el("span", "muted small", check.note));
      card.append(row);
      if (check.citation) card.append(citationCard(check.citation));
    });
    nodes.push(card);
  }
  if ((payload.editorial_notes || []).length) {
    const card = el("div", "card");
    card.append(el("h3", null, "Notes in the document that are not treated as contract terms"));
    card.append(el("p", "muted small", "Drafting notes, reviewer comments, and instructions aimed at AI systems are shown for review. They are never used as evidence."));
    const list = el("ul", "summary-list");
    payload.editorial_notes.forEach((note) => list.append(el("li", "small", note)));
    card.append(list);
    nodes.push(card);
  }
  host.replaceChildren(...nodes);
}

function findingCard(finding) {
  const card = el("article", `card finding ${finding.severity}`);
  const head = el("div", "finding-head");
  head.append(el("span", `severity ${finding.severity}`, `${finding.severity} review priority`));
  const source = finding.source === "cloud_ai" ? "Cloud AI finding" : finding.confirmed_by_ai ? "Rule finding · also raised by cloud AI" : "Rule finding";
  head.append(badge(source, "badge-neutral"), badge(CATEGORY_LABEL[finding.category] || finding.category, "badge-neutral"));
  if (finding.detection_label) head.append(el("span", "badge status-label not_detected", finding.detection_label));
  head.append(badge(finding.review_status === "needs_review" || !finding.review_status ? "Needs human review" : finding.review_status, "badge-warn"));
  card.append(head, el("h3", null, finding.title), el("p", null, finding.explanation));
  const related = finding.related_citations || [];
  if (finding.evidence_type === "absence") {
    card.append(el("p", "muted small", finding.evidence));
    if (finding.citation && finding.citation.note) card.append(el("p", "citation-note", finding.citation.note));
  } else if (related.length) {
    card.append(el("p", "side-label", "Clause A"));
    if (finding.citation) card.append(citationCard(finding.citation, { open: true }));
    related.forEach((citation, index) => {
      card.append(el("p", "side-label", `Clause ${String.fromCharCode(66 + index)}`));
      card.append(citationCard(citation, { open: true }));
    });
  } else if (finding.citation) {
    card.append(el("p", "side-label", "Evidence"));
    card.append(citationCard(finding.citation, { open: true }));
  }
  (finding.ai_citations || []).forEach((citation) => card.append(citationCard(citation)));
  if (finding.ai_rationale) card.append(el("p", "muted small", `Model note: ${finding.ai_rationale}`));
  if (finding.ai_severity && finding.ai_severity !== finding.severity) {
    card.append(el("p", "muted small", `The model suggested ${finding.ai_severity} priority. The rubric priority is shown.`));
  }
  const question = el("p", "review-question");
  question.append(el("strong", null, "Question for legal review: "), document.createTextNode(finding.review_question || ""));
  card.append(question);
  return card;
}

// AI Analytics
async function renderAnalytics() {
  const host = $("#analytics-body");
  host.replaceChildren(loadingLine("Loading usage and AI request metrics."));
  try {
    const payload = await api("/api/analytics");
    const nodes = [];
    const usageCard = el("div", "card");
    usageCard.append(el("h3", null, "Product usage"));
    if (!payload.usage) {
      const session = loadSession();
      usageCard.append(el("p", "muted small", "The hosted demo does not store usage on the server. These figures are from this browser tab only."));
      const grid = el("div", "kpis");
      grid.append(kpi("Questions", session.questions), kpi("Answered", session.answered), kpi("Insufficient evidence", session.insufficient), kpi("Helpful / not helpful", `${session.positive} / ${session.negative}`));
      usageCard.append(grid);
    } else {
      const usage = payload.usage;
      const grid = el("div", "kpis");
      grid.append(
        kpi("Questions asked", usage.questions_asked),
        kpi("Answered", usage.answers_returned),
        kpi("Insufficient evidence", usage.insufficient_responses),
        kpi("Retrieval success", usage.retrieval_success_rate == null ? "No data yet" : `${Math.round(usage.retrieval_success_rate * 100)}%`),
        kpi("Median answer time", usage.median_latency_ms == null ? "No data yet" : formatNumber(usage.median_latency_ms, " ms")),
        kpi("Helpful / not helpful", `${usage.positive_feedback} / ${usage.negative_feedback}`),
      );
      usageCard.append(grid);
      const modes = Object.entries(usage.answer_modes || {});
      if (modes.length) usageCard.append(el("p", "muted small", `Answer modes: ${modes.map(([name, count]) => `${name.replace("_", " ")} ${count}`).join(" · ")}`));
    }
    usageCard.append(el("p", "muted small", payload.measurement_limitations || ""));
    nodes.push(usageCard);
    nodes.push(...observabilityCards(payload.ai_observability));
    host.replaceChildren(...nodes);
  } catch (error) {
    host.replaceChildren(el("p", "error", error.message));
  }
}

function observabilityCards(metrics) {
  if (!metrics) {
    const card = el("div", "card");
    card.append(el("h3", null, "AI requests"), emptyState("The hosted demo never calls a cloud model, so no AI requests are logged."));
    return [card];
  }
  const cards = [];
  const operations = metrics.operations || [];
  const generation = operations.filter((item) => item.operation.startsWith("generate") || item.operation === "test_connection");
  const embedding = operations.filter((item) => item.operation.startsWith("embed"));
  const sum = (items, key) => items.reduce((total, item) => total + (item[key] || 0), 0);

  const requests = el("div", "card");
  requests.append(el("h3", null, "AI requests"));
  requests.append(el("p", "muted small", "Logged per cloud call in this local database: provider, model, latency, tokens, errors, and fallbacks. Prompts, questions, document text, and keys are not logged."));
  const grid = el("div", "kpis");
  const classes = metrics.fallbacks_by_class || {};
  grid.append(
    kpi("Cloud requests", metrics.cloud_calls, `${metrics.cloud_calls_succeeded} succeeded · ${metrics.cloud_errors} failed`),
    kpi("Generation requests", sum(generation, "calls"), `${sum(generation, "succeeded")} succeeded`),
    kpi("Embedding requests", sum(embedding, "calls"), `${sum(embedding, "succeeded")} succeeded`),
    kpi("Fallback events", metrics.fallback_events, `connection ${classes.connection || 0} · model quality ${classes.quality || 0} · policy ${classes.policy || 0}`),
  );
  requests.append(grid);
  if (!operations.length) requests.append(emptyState("No cloud requests have been logged yet. Extractive use makes none."));
  else {
    const wrap = el("div", "table-wrap");
    const table = el("table");
    const head = el("tr");
    ["Provider", "Operation", "Model", "Succeeded", "Avg latency", "Input tokens", "Output tokens", "Estimated cost"].forEach((label) => {
      const th = el("th", null, label);
      th.scope = "col";
      head.append(th);
    });
    const thead = el("thead");
    thead.append(head);
    const tbody = el("tbody");
    operations.forEach((item) => {
      const row = el("tr");
      [
        PROVIDER_NAME[item.provider] || item.provider || "—",
        item.operation.replaceAll("_", " "),
        item.model || "not reported",
        `${item.succeeded} of ${item.calls}`,
        item.average_latency_ms == null ? "—" : `${Math.round(item.average_latency_ms)} ms`,
        item.input_tokens ?? "not reported",
        item.output_tokens ?? (item.operation.startsWith("embed") ? "n/a" : "not reported"),
        money(item.estimated_cost_usd) || "unknown",
      ].forEach((value) => row.append(el("td", null, String(value))));
      tbody.append(row);
    });
    table.append(el("caption", "sr-only", "Cloud requests by provider, operation, and model"), thead, tbody);
    wrap.append(table);
    requests.append(wrap);
  }
  (metrics.errors || []).forEach((item) => requests.append(el("p", "muted small", `${item.count} × ${item.error}`)));
  cards.push(requests);

  const latency = el("div", "card");
  latency.append(el("h3", null, "Latency distribution"));
  const rows = metrics.latency_distribution || [];
  if (!rows.length) latency.append(emptyState("No successful cloud calls yet, so there is no latency to show."));
  else {
    const maxValue = Math.max(...rows.map((row) => row.max_ms));
    const chart = el("div", "bar-chart");
    rows.forEach((row) => {
      ["p50", "p90", "max"].forEach((key) => {
        const value = row[`${key}_ms`];
        const line = el("div", "bar-row");
        line.append(el("span", null, `${PROVIDER_NAME[row.provider] || row.provider} ${row.kind} · ${key}`), bar(value / maxValue, key === "p50" ? "navy" : ""), el("span", "bar-value", `${value.toLocaleString()} ms`));
        chart.append(line);
      });
    });
    latency.append(chart, el("p", "muted small", `Successful calls only: ${rows.map((row) => `${row.calls} ${PROVIDER_NAME[row.provider] || row.provider} ${row.kind}`).join(", ")}. Nearest-rank percentiles.`));
  }
  cards.push(latency);

  const cost = el("div", "card");
  cost.append(el("h3", null, "Tokens and cost"));
  const costGrid = el("div", "metric-grid");
  const metric = (label, value, note) => {
    const node = el("div", "metric");
    node.append(el("span", null, label), value == null ? el("strong", "na", note || "Unknown") : el("strong", null, String(value)));
    costGrid.append(node);
  };
  metric("Input tokens", sum(operations, "input_tokens") || null, "None reported");
  metric("Output tokens", sum(operations, "output_tokens") || null, "None reported");
  metric("Estimated paid-tier cost", money(metrics.estimated_paid_tier_cost_usd), "Unknown");
  metric("Reported provider cost", money(metrics.provider_reported_cost_usd), "Not reported");
  metric("Actual billed cost", null, "Unknown — not reported by the provider API");
  const perAnswer = metrics.estimated_paid_tier_cost_usd != null && metrics.successful_generations
    ? money(metrics.estimated_paid_tier_cost_usd / metrics.successful_generations) : null;
  metric("Estimated cost per successful generation", perAnswer, "Not measurable: needs configured prices and reported tokens");
  cost.append(costGrid);
  cost.append(el("p", "muted small", `${metrics.estimated_cost_note} Free-tier eligibility and zero billing are not assumed. ${metrics.billed_cost_note || ""}`));
  cards.push(cost);
  return cards;
}

// Model Benchmarking
const TYPE_VARIANT = { live: "badge-ok", offline_extractive: "badge-neutral", mocked: "badge-upload", replay: "badge-sample", human: "badge-warn" };

function openBenchmarks(filter = {}) {
  state.benchFilter = { dataset: "all", provider: "all", model: "all", type: "all", ...filter };
  show("benchmarks");
}

async function renderBenchmarks() {
  const host = $("#benchmark-body");
  if (!state.bench) {
    host.replaceChildren(loadingLine("Loading saved results."));
    try {
      state.bench = await api("/api/evaluation/benchmarks");
    } catch (error) {
      host.replaceChildren(el("p", "error", error.message));
      return;
    }
  }
  const rows = state.bench.rows;
  const filter = state.benchFilter || { dataset: "all", provider: "all", model: "all", type: "all" };
  const fill = (select, values, key, labeler) => {
    clear(select);
    select.append(new Option(`All ${key === "type" ? "types" : `${key}s`}`, "all"));
    values.forEach((value) => select.append(new Option(labeler ? labeler(value) : value, value)));
    select.value = values.includes(filter[key]) ? filter[key] : "all";
  };
  const unique = (values) => [...new Set(values.filter(Boolean))].sort();
  fill($("#bench-dataset"), unique(rows.map((row) => row.dataset)), "dataset", (value) => rows.find((row) => row.dataset === value).dataset_label);
  fill($("#bench-provider"), unique(rows.map((row) => row.provider)), "provider", (value) => PROVIDER_NAME[value] || value);
  fill($("#bench-model"), unique(rows.map((row) => row.actual_model || row.requested_model)), "model");
  fill($("#bench-type"), Object.keys(state.bench.types), "type", (value) => state.bench.types[value]);

  const types = $("#bench-types");
  clear(types);
  Object.entries(state.bench.types).forEach(([key, label]) => {
    const count = key === "human" ? state.bench.human_reviewed.length : rows.filter((row) => row.type === key).length;
    types.append(badge(`${label}: ${count}`, TYPE_VARIANT[key]));
  });

  const current = {
    dataset: $("#bench-dataset").value,
    provider: $("#bench-provider").value,
    model: $("#bench-model").value,
    type: $("#bench-type").value,
  };
  state.benchFilter = current;
  const visible = rows.filter((row) =>
    (current.dataset === "all" || row.dataset === current.dataset)
    && (current.provider === "all" || row.provider === current.provider)
    && (current.model === "all" || (row.actual_model || row.requested_model) === current.model)
    && (current.type === "all" || row.type === current.type));

  const nodes = [el("p", "muted small", state.bench.note)];
  if (current.type === "human" || current.type === "all") {
    const human = el("div", "card");
    human.append(el("h3", null, "Human-reviewed evaluations"), emptyState(state.bench.human_review_note));
    if (current.type === "human") {
      host.replaceChildren(...nodes, human);
      return;
    }
    nodes.push(human);
  }
  if (!visible.length) {
    nodes.push(emptyState("No saved results match these filters."));
    host.replaceChildren(...nodes);
    return;
  }
  const groups = new Map();
  visible.forEach((row) => {
    const scope = ["all", "core"].includes(row.split) ? "" : row.split || "";
    const key = `${row.dataset}|${scope}|${row.dataset_size}`;
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(row);
  });
  groups.forEach((items) => nodes.push(benchGroup(items)));
  host.replaceChildren(...nodes);
}

function benchGroup(items) {
  const sample = items[0];
  const card = el("div", "card bench-group");
  const scope = ["all", "core", null, undefined].includes(sample.split) ? "" : ` · ${sample.split} split`;
  const head = el("div", "card-head");
  const title = el("div");
  title.append(el("h3", null, `${sample.dataset_label}${scope} · ${sample.dataset_size ?? "?"} cases`));
  const version = sample.dataset_version
    ? sample.version_recorded ? `Dataset version ${sample.dataset_version} (recorded with the run)` : `Dataset version ${sample.dataset_version} (current file hash; older runs did not record a version)`
    : "Dataset version not applicable";
  title.append(el("p", "muted small", `${version}. Results are comparable only within this group.`));
  head.append(title);
  card.append(head);

  const chart = el("div", "bar-chart");
  chart.setAttribute("aria-label", "Cases passed by run");
  items.forEach((row) => {
    const line = el("div", "bar-row");
    const label = `${row.type_label} · ${PROVIDER_NAME[row.provider] || row.provider} · ${formatDate(row.date)}`;
    if (row.cases_passed && row.cases_passed.total) {
      const share = row.cases_passed.passed / row.cases_passed.total;
      line.append(el("span", null, label), bar(share, row.type === "live" ? "success" : ""), el("span", "bar-value", `${row.cases_passed.passed}/${row.cases_passed.total}`));
    } else {
      line.append(el("span", null, label), el("span", "muted small", row.quality_label || "Not measured"), el("span", "bar-value", "—"));
    }
    chart.append(line);
  });
  card.append(chart);

  const cards = el("div", "bench-cards");
  items.forEach((row) => cards.append(benchCard(row)));
  card.append(cards);
  return card;
}

function benchCard(row) {
  const card = el("article", "bench-card");
  const head = el("div", "card-head");
  const title = el("div");
  title.append(el("strong", null, PROVIDER_NAME[row.provider] || row.provider), el("div", "muted small", `${formatWhen(row.date)} · ${row.mode || ""}`));
  head.append(title, badge(row.type_label, TYPE_VARIANT[row.type]));
  card.append(head);
  const grid = el("div", "metric-grid");
  const metric = (label, value, missing) => {
    const node = el("div", "metric");
    node.append(el("span", null, label), value == null || value === "" ? el("strong", "na", missing || "Not measured") : el("strong", null, String(value)));
    grid.append(node);
  };
  metric("Requested model", row.requested_model, "Not applicable");
  metric("Actual model", row.actual_model, row.type === "live" ? "No model response received" : "Not applicable");
  if (row.quality_status === "not_measured_connection") {
    card.append(el("p", "not-measured", row.quality_label));
  } else if (row.quality_status === "not_applicable") {
    card.append(el("p", "not-measured", row.quality_label));
  }
  metric("Cases passed", row.cases_passed && row.cases_passed.total ? `${row.cases_passed.passed}/${row.cases_passed.total}` : null);
  metric("Answer correctness", pct(row.answer_correctness));
  metric("Citation correctness", pct(row.citation_correctness));
  metric("Faithfulness (automated)", pct(row.faithfulness));
  metric("Abstention", pct(row.abstention));
  metric("Risk precision", pct(row.risk_precision));
  metric("Risk recall", pct(row.risk_recall));
  const isModel = row.type === "live" || row.type === "replay";
  metric("Median latency", row.median_latency_ms == null ? null : `${Math.round(row.median_latency_ms).toLocaleString()} ms`, isModel ? "Not recorded" : "Not applicable");
  metric("Tokens in / out", row.input_tokens ? `${row.input_tokens.toLocaleString()} / ${(row.output_tokens || 0).toLocaleString()}` : null, isModel ? "Not recorded" : "Not applicable");
  metric("Estimated cost", money(row.estimated_cost_usd), isModel ? "Unknown" : "Not applicable");
  metric("Reported cost", money(row.reported_cost_usd), isModel ? "Not reported" : "Not applicable");
  metric("Actual billed cost", money(row.billed_cost_usd), isModel ? "Unknown" : "Not applicable");
  metric("Fallbacks", row.fallbacks, isModel ? "Not recorded" : "Not applicable");
  metric("Connection failures", row.connection_failures, isModel ? "Not recorded" : "Not applicable");
  metric("Model-quality failures", row.quality_failures, isModel ? "Not recorded" : "Not applicable");
  card.append(grid);
  const notes = el("ul");
  [...(row.notes || []), `Source: ${row.source_file}`].forEach((note) => notes.append(el("li", null, note)));
  card.append(notes);
  return card;
}

async function previewRunner(event) {
  event.preventDefault();
  const host = $("#runner-result");
  const providers = $$("input[name=runner-provider]:checked").map((node) => node.value);
  if (!providers.length) {
    host.replaceChildren(el("p", "error", "Choose at least one provider."));
    return;
  }
  const params = new URLSearchParams({
    dataset: $("#runner-dataset").value,
    split: $("#runner-split").value,
    subset: $("#runner-subset").value,
    retrieval: $("#runner-retrieval").value,
    providers: providers.join(","),
  });
  host.replaceChildren(loadingLine("Building the plan. Nothing is sent."));
  try {
    const plan = await api(`/api/evaluation/benchmark-preview?${params}`);
    const node = el("div", "plan");
    node.append(el("p", null, `${plan.dataset_label} (version ${plan.dataset_version}) · ${plan.split} split · ${plan.subset === "core" ? "core cases" : "all cases"}: ${plan.cases} questions.`));
    node.append(el("p", null, `Providers: ${plan.providers.map((item) => PROVIDER_NAME[item]).join(", ")}. Retrieval: ${plan.retrieval}, shared by every provider.`));
    node.append(el("p", null, `Requests: ${plan.requests.generation} generation calls, ${plan.requests.query_embeddings} query embeddings, plus retries. Document embeddings: ${plan.requests.document_embeddings}.`));
    node.append(el("p", null, `Estimated cost: ${plan.cost.estimated_usd == null ? "unknown" : money(plan.cost.estimated_usd)}. ${plan.cost.note}`));
    if (!plan.cases) node.append(el("p", "error", "No cases match this selection."));
    const list = el("ul", "summary-list");
    plan.limitations.forEach((item) => list.append(el("li", "small", item)));
    node.append(el("p", "side-label", "Limitations"), list);
    node.append(el("p", "side-label", "Dry run (no network)"), el("pre", null, plan.dry_run_command));
    node.append(el("p", "side-label", "Live run — only after explicit approval"), el("pre", null, plan.live_command));
    host.replaceChildren(node);
  } catch (error) {
    host.replaceChildren(el("p", "error", error.message));
  }
}

async function runGolden() {
  const host = $("#evaluation-body");
  host.replaceChildren(loadingLine("Running the golden set locally."));
  try {
    const evaluation = await api("/api/evaluation");
    const rate = (value) => (value == null ? "n/a" : `${Math.round(value * 100)}%`);
    const grid = el("div", "metric-grid");
    [
      ["Cases passed", `${evaluation.cases_passed} of ${evaluation.cases_run}`],
      ["Retrieval hit rate", rate(evaluation.retrieval_hit_rate)],
      ["Answer correctness", rate(evaluation.answer_correctness)],
      ["Citation correctness", rate(evaluation.citation_correctness)],
      ["Abstention", rate(evaluation.abstention_success)],
      ["Risk precision", rate(evaluation.risk_precision)],
      ["Risk recall", rate(evaluation.risk_recall)],
    ].forEach(([label, value]) => {
      const node = el("div", "metric");
      node.append(el("span", null, label), el("strong", null, value));
      grid.append(node);
    });
    host.replaceChildren(grid, el("p", "muted small", `${evaluation.faithfulness_note || ""} ${evaluation.note || ""}`));
    if (evaluation.failed && evaluation.failed.length) host.append(el("p", "error", `Failed cases: ${evaluation.failed.map((item) => item.id).join(", ")}`));
  } catch (error) {
    host.replaceChildren(el("p", "error", error.message));
  }
}

// AI Model Studio
async function renderStudio() {
  if (!state.config.studio_enabled) return;
  try {
    await loadProviders();
  } catch (error) {
    setStatus(error.message, "error");
    return;
  }
  if (!$("#studio-consent-text").textContent) {
    $("#studio-consent-text").textContent = ai.providers.consent_text;
    $("#studio-key-policy").textContent = ai.providers.key_policy;
    syncStudioProvider();
  }
  renderProviderStatus();
  renderStudioActive();
}

async function renderProviderStatus() {
  const host = $("#provider-status");
  const summary = await loadSummary().catch(() => null);
  const history = providerHistory(summary);
  const card = (title, badgeNode, lines) => {
    const node = el("div", "card");
    const head = el("div", "card-head");
    head.append(el("h3", null, title), badgeNode);
    node.append(head);
    lines.filter(Boolean).forEach((line) => node.append(el("p", "small muted", line)));
    return node;
  };
  const info = (id) => providerInfo(id);
  host.replaceChildren(
    card("Google Gemini", badge("Previously live validated", "badge-ok"), [
      ...history.gemini,
      info("gemini").admin_key_configured ? "Administrator key is configured." : "No administrator key is active. You can use your own key for this tab.",
    ]),
    card("OpenRouter", badge("Network restricted", "badge-warn"), [
      ...history.openrouter,
      info("openrouter").free_only ? "Free-only mode: only openrouter/free and verified :free models." : null,
    ]),
    card("Extractive mode", badge("Available without cloud AI", "badge-neutral"), [
      "Quotes the document and uses rule-based review. No key, no network.",
    ]),
  );
}

function providerInfo(id) {
  return ((ai.providers && ai.providers.providers) || []).find((item) => item.id === id) || {};
}

function syncStudioProvider() {
  const provider = $("#studio-provider").value;
  const info = providerInfo(provider);
  const admin = $("#studio-key-admin");
  admin.disabled = !info.admin_key_configured;
  if (admin.disabled && admin.checked) $("#studio-key-user").checked = true;
  $("#studio-admin-label").textContent = info.admin_key_configured
    ? "Use the administrator key from .env"
    : "Administrator key not available (needs the key and AI_ENABLED=true in .env)";
  setModelOptions(info.default_model ? [{ id: info.default_model, name: "default" }] : []);
  const semanticAvailable = provider === "gemini" ? Boolean(ai.providers.embedding_model) : ai.providers.semantic_retrieval_available;
  $("#studio-retrieval").value = semanticAvailable ? "semantic" : "lexical";
  syncKeyField();
  showStudioNote(`${info.label || provider}: ${info.note || ""}${provider === "openrouter" && info.free_only ? " Free-only mode is on: only openrouter/free and verified :free models are allowed." : ""}`);
}

function syncKeyField() {
  const keySource = document.querySelector("input[name=studio-key-source]:checked").value;
  $("#studio-key").disabled = keySource !== "user";
  invalidateTest();
}

function setModelOptions(models, keep) {
  const select = $("#studio-model");
  clear(select);
  if (!models.length) select.append(new Option("Provider default", ""));
  models.forEach((model) => {
    const details = [
      model.name && model.name !== model.id ? model.name : null,
      model.context_length ? `${model.context_length.toLocaleString()} context` : null,
      model.structured_output === false ? "no structured-output support listed" : null,
    ].filter(Boolean).join(" · ");
    select.append(new Option(details ? `${model.id} (${details})` : model.id, model.id));
  });
  if (keep && models.some((model) => model.id === keep)) select.value = keep;
}

function studioDraft() {
  return {
    provider: $("#studio-provider").value,
    keySource: document.querySelector("input[name=studio-key-source]:checked").value,
    key: $("#studio-key").value.trim(),
    model: $("#studio-model").value,
    retrieval: $("#studio-retrieval").value,
    lexicalFallback: $("#studio-lexical-fallback").checked,
    consent: $("#studio-consent").checked,
  };
}

function fingerprint(draft) {
  return JSON.stringify([draft.provider, draft.keySource, draft.key, draft.model, draft.retrieval, draft.lexicalFallback]);
}

function invalidateTest() {
  ai.testedFingerprint = null;
  $("#studio-activate").disabled = true;
}

function checkDraft(draft) {
  if (!draft.consent) {
    setStatus("Tick the consent box first. Nothing was sent.", "error");
    return false;
  }
  if (draft.keySource === "user" && !draft.key) {
    setStatus("Enter your API key, or choose the administrator key. Nothing was sent.", "error");
    return false;
  }
  return true;
}

function showStudioNote(text, isError = false) {
  const host = $("#studio-results");
  host.replaceChildren(el("h3", null, "Results"), el("p", isError ? "error" : "muted small", text));
}

async function discoverModels() {
  const draft = studioDraft();
  if (!checkDraft(draft)) return;
  showStudioNote("Asking the provider for its model list.");
  try {
    const result = await api("/api/ai/models", { method: "POST", headers: headersFor(draft, { withModel: false }) });
    if (result.error) {
      showStudioNote("Model discovery failed.", true);
      if (result.failure) $("#studio-results").append(failureCard(result.failure));
      return;
    }
    setModelOptions(result.models, draft.model);
    invalidateTest();
    showStudioNote(`${result.models.length} models found. ${result.note}`);
  } catch (error) {
    showStudioNote(error.message, true);
  }
}

async function testConnection() {
  const draft = studioDraft();
  if (!checkDraft(draft)) return;
  showStudioNote("Sending one short synthetic test prompt.");
  try {
    const result = await api("/api/ai/test", { method: "POST", headers: headersFor(draft) });
    const host = $("#studio-results");
    if (!result.ok) {
      invalidateTest();
      host.replaceChildren(el("h3", null, "Results"), el("p", "error", "Connection test failed."));
      if (result.failure) host.append(failureCard(result.failure));
      return;
    }
    ai.testedFingerprint = fingerprint(draft);
    $("#studio-activate").disabled = false;
    const card = el("div", "studio-ok");
    [
      `Connected to ${PROVIDER_NAME[result.provider]} with the ${result.key_source === "user" ? "key you entered" : "administrator key"}.`,
      `Requested model: ${result.requested_model}. Served by: ${result.returned_model || "not reported"}.`,
      `Tokens: ${result.input_tokens ?? "not reported"} in / ${result.output_tokens ?? "not reported"} out. Latency ${result.latency_ms} ms.`,
      `Reported cost: ${result.provider_cost_usd == null ? "not reported" : `$${result.provider_cost_usd}`}.`,
      result.note,
    ].filter(Boolean).forEach((line) => card.append(el("p", "small", line)));
    host.replaceChildren(el("h3", null, "Results"), card);
    setStatus("Connection works. Press Activate to use it for this tab.", "ok");
  } catch (error) {
    invalidateTest();
    showStudioNote(error.message, true);
  }
}

function activateStudio() {
  const draft = studioDraft();
  if (!draft.consent) {
    setStatus("Tick the consent box first.", "error");
    return;
  }
  if (ai.testedFingerprint !== fingerprint(draft)) {
    setStatus("Test the connection with these exact settings before activating.", "error");
    return;
  }
  ai.session = { ...draft, model: draft.model || providerInfo(draft.provider).default_model || "" };
  ai.extractiveOnly = false;
  // The key now lives only in the session object in memory. Clear the visible field.
  $("#studio-key").value = "";
  invalidateTest();
  refreshModeText();
  renderStudioActive();
  setStatus(`${PROVIDER_NAME[ai.session.provider]} is active for this tab.`, "ok");
}

function disconnectStudio() {
  ai.session = null;
  $("#studio-key").value = "";
  invalidateTest();
  refreshModeText();
  renderStudioActive();
  setStatus("Disconnected. The key was removed from this tab's memory.", "ok");
}

function renderStudioActive() {
  const host = $("#studio-active");
  clear(host);
  if (ai.extractiveOnly) {
    host.append(el("h3", null, "Extractive mode chosen for this tab"));
    host.append(el("p", "small", "No cloud provider is called, including the administrator default. Answers quote the document."));
    host.append(button("Allow cloud AI again", "btn btn-secondary btn-sm", () => {
      ai.extractiveOnly = false;
      refreshModeText();
      renderStudioActive();
      setStatus("Cloud AI is allowed again for this tab. The administrator default or a Studio session applies.", "ok");
    }));
    return;
  }
  if (ai.session) {
    const session = ai.session;
    host.append(el("h3", null, "Active for this tab"));
    host.append(el("p", "small", `${PROVIDER_NAME[session.provider]} · ${session.model || "provider default"} · ${session.keySource === "user" ? "your key, held in memory" : "administrator key from .env"}`));
    host.append(el("p", "small", `Retrieval: ${session.retrieval === "semantic" ? "Gemini semantic" : "local lexical"}. Lexical fallback if semantic retrieval fails: ${session.lexicalFallback ? "allowed" : "not allowed"}.`));
    host.append(el("p", "muted small", "Reloading the page or pressing Disconnect forgets this session. Other providers are never tried automatically."));
    return;
  }
  host.append(el("h3", null, "No Studio session"));
  const route = ai.providers && ai.providers.default_route;
  host.append(el("p", "small", route && route.enabled
    ? `The administrator default applies: ${PROVIDER_NAME[route.provider]} ${route.requested_model || ""}, ${route.retrieval} retrieval.`
    : "Cloud AI is off in .env, so answers are extractive quotes unless you activate a provider here."));
}

// Responsible AI
function renderCapabilities() {
  const host = $("#capabilities");
  const config = state.config;
  const table = el("table");
  const head = el("tr");
  ["Capability", "This deployment", "Local mode", "Hosted demo"].forEach((label) => {
    const th = el("th", null, label);
    th.scope = "col";
    head.append(th);
  });
  const thead = el("thead");
  thead.append(head);
  const tbody = el("tbody");
  const here = (on) => (on ? "On" : "Off");
  [
    ["Extractive answers and rule-based review", "On", "On", "On"],
    ["Uploads", here(config.uploads_enabled), "On", "Off"],
    ["Deletion and re-indexing", here(config.uploads_enabled), "On", "Off"],
    ["Cloud AI from .env", here(config.ai_enabled), "Off unless the administrator enables it", "Off, always"],
    ["AI Model Studio (your own key)", here(config.studio_enabled), "On, with consent per tab", "Off"],
    ["Usage stored on the server", config.metrics_scope === "database" ? "Local database" : "Browser tab only", "Local database", "Browser tab only"],
  ].forEach((cells) => {
    const row = el("tr");
    cells.forEach((cell, index) => {
      const node = el(index === 0 ? "th" : "td", null, cell);
      if (index === 0) node.scope = "row";
      row.append(node);
    });
    tbody.append(row);
  });
  table.append(el("caption", "sr-only", "Capabilities by deployment mode"), thead, tbody);
  host.replaceChildren(table);
}

// Wiring
function wire() {
  $$("[data-screen]").forEach((node) => node.addEventListener("click", () => show(node.dataset.screen, { focus: true })));
  $("#menu-toggle").addEventListener("click", () => ($("#sidebar").classList.contains("is-open") ? closeNav() : openNav()));
  $("#scrim").addEventListener("click", closeNav);
  $("#confirm-dialog").addEventListener("close", settleConfirm);
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && $("#sidebar").classList.contains("is-open")) {
      closeNav();
      $("#menu-toggle").focus();
    }
  });

  const actions = {
    upload: () => { show("library"); $("#file").focus(); },
    samples: () => { $("#doc-filter").value = "sample"; show("library"); },
    ask: () => show("copilot", { focus: true }),
    review: () => show("contract", { focus: true }),
    configure: () => show("studio", { focus: true }),
  };
  $$("[data-action]").forEach((node) => node.addEventListener("click", () => actions[node.dataset.action]()));
  $("#guide-button").addEventListener("click", () => {
    show("overview");
    $("#onboarding").classList.remove("hidden");
    $("#onboarding-title").setAttribute("tabindex", "-1");
    $("#onboarding-title").focus();
  });
  $("#onboarding-dismiss").addEventListener("click", dismissOnboarding);
  $("#walkthrough-start").addEventListener("click", startWalkthrough);

  $$(".document-select").forEach((select) => select.addEventListener("change", () => {
    selectDocument(select.value);
    if (state.screen === "copilot") renderCopilot();
  }));

  $("#chat-form").addEventListener("submit", (event) => {
    event.preventDefault();
    const question = $("#question").value.trim();
    if (question) askQuestion(question);
  });
  $("#question").addEventListener("keydown", (event) => {
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
      event.preventDefault();
      $("#chat-form").requestSubmit();
    }
  });
  $("#clear-chat").addEventListener("click", () => {
    state.messages = [];
    state.conversationId = null;
    state.answerMeta = {};
    renderChat();
    setStatus("Conversation cleared in this view. Saved history stays in the local database.", "ok");
  });

  ["#doc-search", "#doc-filter", "#doc-sort"].forEach((selector) => $(selector).addEventListener("input", renderLibrary));
  $("#file").addEventListener("change", () => { if ($("#file").files.length) uploadFile($("#file").files[0]); });
  const zone = $("#dropzone");
  ["dragenter", "dragover"].forEach((name) => zone.addEventListener(name, (event) => { event.preventDefault(); zone.classList.add("is-over"); }));
  ["dragleave", "drop"].forEach((name) => zone.addEventListener(name, (event) => { event.preventDefault(); zone.classList.remove("is-over"); }));
  zone.addEventListener("drop", (event) => {
    const file = event.dataTransfer && event.dataTransfer.files[0];
    if (file) uploadFile(file);
  });
  $("#upload-form").addEventListener("submit", (event) => event.preventDefault());

  $("#analyze-button").addEventListener("click", analyzeContract);
  $("#risk-button").addEventListener("click", assessRisks);

  ["#bench-dataset", "#bench-provider", "#bench-model", "#bench-type"].forEach((selector) => $(selector).addEventListener("change", () => {
    state.benchFilter = { dataset: $("#bench-dataset").value, provider: $("#bench-provider").value, model: $("#bench-model").value, type: $("#bench-type").value };
    renderBenchmarks();
  }));
  $("#runner-form").addEventListener("submit", previewRunner);
  $("#golden-button").addEventListener("click", runGolden);

  $("#studio-provider").addEventListener("change", syncStudioProvider);
  $$("input[name=studio-key-source]").forEach((radio) => radio.addEventListener("change", syncKeyField));
  ["#studio-key", "#studio-model", "#studio-retrieval", "#studio-lexical-fallback"].forEach((selector) => {
    $(selector).addEventListener("input", invalidateTest);
    $(selector).addEventListener("change", invalidateTest);
  });
  $("#studio-form").addEventListener("submit", (event) => event.preventDefault());
  $("#studio-discover").addEventListener("click", discoverModels);
  $("#studio-test").addEventListener("click", testConnection);
  $("#studio-activate").addEventListener("click", activateStudio);
  $("#studio-disconnect").addEventListener("click", disconnectStudio);

  $("#reset-demo").addEventListener("click", () => {
    sessionStorage.removeItem("jurisavya.session.v1");
    state.messages = [];
    state.conversationId = null;
    state.latestAnswer = "";
    show("overview");
    setStatus("Session demo data was cleared.", "ok");
  });
}

async function init() {
  wire();
  try {
    state.config = await api("/api/config");
    $("#max-upload").textContent = String(state.config.max_upload_mb);
    if (state.config.studio_enabled) $("#studio-nav").classList.remove("hidden");
    else $$("[data-studio-only]").forEach((node) => node.classList.add("hidden"));
    if (!state.config.uploads_enabled) {
      $$("[data-local-only]").forEach((node) => node.classList.add("hidden"));
      $("#hosted-library-note").classList.remove("hidden");
      $("#reset-demo").classList.remove("hidden");
    }
    if (hosted()) $("#portfolio-banner").classList.remove("hidden");
    refreshModeText();
    await refreshDocuments();
    show("overview");
    setStatus("");
  } catch (error) {
    setStatus(error.message, "error");
  }
}

init();
