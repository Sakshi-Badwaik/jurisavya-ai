"use strict";

// AI Settings session. API keys stay in this object only: never IndexedDB, localStorage, sessionStorage, cookies, or URLs.
const ai = { session: null, connections: {}, testedFingerprint: null, providers: null, extractiveOnly: false };
const memory = { consent: null, preference: { provider: "gemini", model: "", retrieval: "lexical", lexicalFallback: false } };

const PROVIDER_NAME = {
  gemini: "Google Gemini",
  openrouter: "OpenRouter",
  openai: "OpenAI",
  anthropic: "Anthropic Claude",
  groq: "Groq",
  deepseek: "DeepSeek",
  mistral: "Mistral AI",
  together: "Together AI",
  xai: "xAI Grok",
  cerebras: "Cerebras",
  huggingface: "Hugging Face",
  extractive: "Extractive (no model)",
};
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

  walkthrough: null,
  copilotMode: "document",
  threads: { knowledge: [] },
  docThreads: {},
  sessionDocs: {},
};

const MAX_AGENT_HISTORY = 12;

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

async function api(path, options = {}) {
  const response = await fetch(path, options);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = data.detail;
    throw new Error(typeof detail === "string" ? detail : "The request could not be completed.");
  }
  return data;
}

const MEMORY_DB = "jurisavya";
const MEMORY_VERSION = 1;

function openMemory() {
  return new Promise((resolve, reject) => {
    if (!window.indexedDB) {
      reject(new Error("This browser cannot store workspace memory."));
      return;
    }
    const request = indexedDB.open(MEMORY_DB, MEMORY_VERSION);
    request.onupgradeneeded = () => {
      const db = request.result;
      if (!db.objectStoreNames.contains("kv")) db.createObjectStore("kv");
      if (!db.objectStoreNames.contains("documents")) db.createObjectStore("documents", { keyPath: "id" });
      if (!db.objectStoreNames.contains("threads")) db.createObjectStore("threads", { keyPath: "id" });
    };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}

function idbDone(request) {
  return new Promise((resolve, reject) => {
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}

async function memoryGet(store, key) {
  const db = await openMemory();
  return idbDone(db.transaction(store).objectStore(store).get(key));
}

async function memoryPut(store, value, key) {
  const db = await openMemory();
  const objectStore = db.transaction(store, "readwrite").objectStore(store);
  return idbDone(key == null ? objectStore.put(value) : objectStore.put(value, key));
}

async function memoryClear(store) {
  const db = await openMemory();
  return idbDone(db.transaction(store, "readwrite").objectStore(store).clear());
}

async function memoryAll(store) {
  const db = await openMemory();
  return idbDone(db.transaction(store).objectStore(store).getAll());
}

function snapshotThreads() {
  if (state.copilotMode === "knowledge") state.threads.knowledge = state.messages;
  else if (state.selectedId) state.docThreads[state.selectedId] = state.messages;
}

function loadThreadForMode() {
  state.messages = state.copilotMode === "knowledge"
    ? (state.threads.knowledge || [])
    : (state.docThreads[state.selectedId] || []);
}

function metaFor(messages) {
  const meta = {};
  (messages || []).forEach((message) => {
    if (message.id && state.answerMeta[message.id]) meta[message.id] = state.answerMeta[message.id];
  });
  return meta;
}

function persistableWorkspace() {
  snapshotThreads();
  const documents = {};
  Object.entries(state.sessionDocs).forEach(([id, held]) => {
    documents[id] = { document: held.document, chunks: held.chunks };
  });
  const threads = {
    knowledge: { messages: state.threads.knowledge || [], answerMeta: metaFor(state.threads.knowledge) },
    documents: {},
  };
  Object.entries(state.docThreads).forEach(([id, messages]) => {
    threads.documents[id] = { messages: messages || [], answerMeta: metaFor(messages) };
  });
  const preference = {
    provider: (ai.session && ai.session.provider) || memory.preference.provider || "gemini",
    model: (ai.session && ai.session.model) || memory.preference.model || "",
    retrieval: (ai.session && ai.session.retrieval) || memory.preference.retrieval || "lexical",
    lexicalFallback: Boolean(ai.session ? ai.session.lexicalFallback : memory.preference.lexicalFallback),
  };
  return { consent: memory.consent === true, preference, selectedId: state.selectedId || "", copilotMode: state.copilotMode, documents, threads };
}

async function persistWorkspace() {
  if (memory.consent !== true) return;
  try {
    const saved = persistableWorkspace();
    await memoryPut("kv", saved.consent, "consent");
    await memoryPut("kv", saved.preference, "preference");
    await memoryPut("kv", { selectedId: saved.selectedId, copilotMode: saved.copilotMode }, "selection");
    await memoryClear("documents");
    for (const held of Object.values(saved.documents)) {
      await memoryPut("documents", { id: held.document.id, document: held.document, chunks: held.chunks });
    }
    await memoryClear("threads");
    await memoryPut("threads", { id: "knowledge", messages: saved.threads.knowledge.messages, answerMeta: saved.threads.knowledge.answerMeta });
    for (const [id, thread] of Object.entries(saved.threads.documents)) {
      await memoryPut("threads", { id: `document:${id}`, messages: thread.messages, answerMeta: thread.answerMeta });
    }
  } catch (_error) {
    setStatus("Browser memory could not be saved on this device.", "error");
  }
}

async function restoreWorkspace() {
  try {
    const consent = await memoryGet("kv", "consent");
    memory.consent = consent === true ? true : consent === false ? false : null;
    if (memory.consent !== true) return;
    const preference = await memoryGet("kv", "preference");
    const selection = (await memoryGet("kv", "selection")) || {};
    const documents = (await memoryAll("documents")) || [];
    const threads = (await memoryAll("threads")) || [];
    if (preference && preference.provider) memory.preference = preference;
    documents.forEach((held) => {
      if (held && held.id && held.document) state.sessionDocs[held.id] = { document: held.document, chunks: held.chunks || [] };
    });
    threads.forEach((thread) => {
      if (!thread || !thread.id) return;
      if (thread.id === "knowledge") state.threads.knowledge = thread.messages || [];
      else if (thread.id.startsWith("document:")) state.docThreads[thread.id.slice("document:".length)] = thread.messages || [];
      Object.assign(state.answerMeta, thread.answerMeta || {});
    });
    if (selection.selectedId) state.selectedId = selection.selectedId;
    if (selection.copilotMode === "knowledge") state.copilotMode = "knowledge";
    loadThreadForMode();
  } catch (_error) {
    memory.consent = null;
  }
}

function renderMemory() {
  const node = $("#memory-text");
  if (!node) return;
  const status = memory.consent === true
    ? "Browser memory is on for this device. Refreshing restores conversations, uploads, and the provider preference. The API key is requested again."
    : memory.consent === false
      ? "Browser memory is off. Refreshing this page forgets conversations and uploads held only in this tab."
      : "Browser memory is off until you allow it.";
  node.textContent = `${status} Saved conversations and parsed documents stay in this browser only. They are not stored on the server and are not synced to the cloud. Do not save confidential legal documents here. API keys are never saved.`;
}

async function allowMemory() {
  memory.consent = true;
  await persistWorkspace();
  renderMemory();
  setStatus("Browser memory is on for this device. API keys are not saved.", "ok");
}

async function declineMemory() {
  memory.consent = false;
  try {
    await memoryClear("documents");
    await memoryClear("threads");
    await memoryPut("kv", false, "consent");
  } catch (_error) { /* storage unavailable */ }
  renderMemory();
  setStatus("Browser memory is off. This tab still shows what is already open.", "ok");
}

async function removeSavedMemory() {
  const ok = await confirmDialog(
    "Remove saved browser data?",
    "This deletes saved conversations, uploaded documents, and the provider preference from this browser. A connected API key stays in this tab until you disconnect or refresh. Documents stored in a local database are not deleted.",
    "Remove saved data",
  );
  if (!ok) return;
  state.sessionDocs = {};
  state.docThreads = {};
  state.threads.knowledge = [];
  state.messages = [];
  state.answerMeta = {};
  state.selectedId = "";
  memory.preference = { provider: "gemini", model: "", retrieval: "lexical", lexicalFallback: false };
  await declineMemory();
  await refreshDocuments();
  if (state.screen === "copilot") renderChat();
  setStatus("Saved browser data was removed.", "ok");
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

// Session-only figures for the hosted workspace. They never hold keys or document text.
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

function uploadMode() {
  if (!state.config) return null;
  if (state.config.uploads_enabled) return "local";
  if (state.config.session_documents) return "session";
  return null;
}

function sessionIsLive(session) {
  if (!session) return false;
  if (session.keySource === "admin") return Boolean(state.config && state.config.ai_enabled);
  return Boolean(session.key);
}

function currentRoute() {
  const config = state.config;
  if (!config) return { kind: "loading", label: "Loading", short: "Loading" };
  if (ai.extractiveOnly) {
    return { kind: "extractive", label: "Extractive answers for this tab. No AI calls.", short: "Extractive" };
  }
  if (sessionIsLive(ai.session)) {
    const name = PROVIDER_NAME[ai.session.provider] || ai.session.provider;
    const model = ai.session.model || "default model";
    return { kind: "studio", provider: ai.session.provider, label: `${name} · ${model} connected`, short: `${name} connected` };
  }
  if (config.ai_enabled) {
    const name = PROVIDER_NAME[config.ai_provider] || config.ai_provider;
    return { kind: "admin", provider: config.ai_provider, label: `${name} from the local environment`, short: `${name} · .env` };
  }
  return { kind: "extractive", label: "No AI connected. Document answers quote the selected document.", short: "No AI connected" };
}

function refreshModeText() {
  const route = currentRoute();
  const pill = $("#mode-pill");
  pill.textContent = route.short;
  pill.title = route.label;
  pill.dataset.kind = route.kind;
  const knowledge = state.copilotMode === "knowledge";
  const live = sessionIsLive(ai.session);
  const agent = live
    ? `${PROVIDER_NAME[ai.session.provider]} ${ai.session.model || "default model"}`
    : state.config && state.config.ai_enabled ? `${PROVIDER_NAME[state.config.ai_provider]} from .env` : null;
  $("#copilot-route").textContent = knowledge
    ? `Agent: ${agent || "no provider connected. Connect AI to ask general legal questions."}`
    : agent
      ? `Answers: ${agent}, grounded in the selected document, with extractive fallback.`
      : "Answers: extractive quotes from the selected document (no AI connected).";
  $("#copilot-scope").textContent = knowledge
    ? "General legal information only. Your documents are not sent. No citations. Not legal advice."
    : "Answers come only from the selected document and cite it. If it does not support an answer, the copilot says so. Not legal advice.";
  renderComposerModels();
}

function copilotHeaders() {
  return aiHeaders();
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
    setStatus("Extractive mode for this tab. No cloud provider is called until you allow cloud AI again in AI Settings.", "ok");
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

function isSession(documentItem) {
  return Boolean(documentItem) && documentItem.source === "session";
}

function sourceBadge(item) {
  if (isSample(item)) return badge("Example", "badge-sample");
  return badge(isSession(item) ? "Uploaded · this browser" : "Uploaded", "badge-upload");
}

function documentLabel(item) {
  return isSample(item) ? `${item.filename} (example)` : item.filename;
}

// Session documents travel with each request; the server keeps nothing between requests.
function sessionPayload(id) {
  const held = state.sessionDocs[id];
  return {
    id,
    filename: held.document.filename,
    chunks: held.chunks.map((chunk) => ({
      chunk_index: chunk.chunk_index,
      text: chunk.text,
      page: chunk.page,
      paragraph: chunk.paragraph,
      section: chunk.section,
      locators: chunk.locators || [],
    })),
  };
}

function jsonPost(path, body, headers = {}) {
  return api(path, { method: "POST", headers: { "Content-Type": "application/json", ...headers }, body: JSON.stringify(body) });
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
    const uploads = state.documents.filter((item) => !isSample(item));
    const examples = state.documents.filter(isSample);
    [["Uploaded", uploads], ["Examples", examples]].forEach(([label, items]) => {
      if (!items.length) return;
      const group = document.createElement("optgroup");
      group.label = label;
      items.forEach((item) => group.append(new Option(documentLabel(item), item.id)));
      select.append(group);
    });
    select.value = state.selectedId;
  });
}

function selectDocument(id) {
  if (id === state.selectedId) return;
  snapshotThreads();
  state.selectedId = id;
  if (state.copilotMode === "document") loadThreadForMode();
  state.conversationId = null;
  state.contract = null;
  state.risk = null;
  $$(".document-select").forEach((select) => { select.value = id; });
  $("#contract-results").replaceChildren(emptyState("Press Review contract to extract provisions from this document."));
  $("#risk-results").replaceChildren(emptyState("Press Assess potential risks to review this document."));
  persistWorkspace();
  if (state.screen === "copilot") renderChat();
}

async function refreshDocuments() {
  if (!state.serverDocuments) state.serverDocuments = (await api("/api/documents")).documents;
  const held = Object.values(state.sessionDocs).map((item) => item.document);
  state.documents = [...held, ...state.serverDocuments];
  if (!state.documents.some((item) => item.id === state.selectedId)) {
    const sample = state.documents.find((item) => item.id === SAMPLE_ID);
    state.selectedId = sample ? sample.id : state.documents[0] ? state.documents[0].id : "";
  }
  syncSelects();
  renderLibrary();
  renderRecentDocuments();
}

async function reloadServerDocuments() {
  state.serverDocuments = null;
  await refreshDocuments();
}

async function documentDetail(id) {
  if (state.sessionDocs[id]) return state.sessionDocs[id];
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
  renderUploadAvailability();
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
    kpi("Documents", counts.total, `${counts.uploaded} uploaded · ${counts.samples} examples`),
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
  const counts = documentCounts();
  $("#kpi-grid").replaceChildren(
    kpi("Documents", counts.total, `${counts.uploaded} uploaded in this tab · ${counts.samples} examples`),
    kpi("Contracts reviewed", session.contracts, "This browser tab"),
    kpi("Potential risks flagged", session.risks, `High ${session.severity.High} · Medium ${session.severity.Medium} · Low ${session.severity.Low}`),
    kpi("Questions asked", session.questions, `${session.answered} answered · ${session.insufficient} insufficient evidence`),
    kpi("Median answer time", latency == null ? "No data yet" : formatNumber(latency, " ms")),
    kpi("Feedback", `${session.positive} / ${session.negative}`, "helpful / not helpful"),
  );
  $("#dashboard-note").textContent = "These figures come only from this browser tab and are not stored on the server.";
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
      name.append(el("span", null, `${item.filename} `), sourceBadge(item));
      left.append(name, el("div", "meta", `${bytes(item.byte_size)} · added ${formatDate(item.created_at)}`));
      row.append(left, button("Open", "btn btn-ghost btn-sm", () => { selectDocument(item.id); show("library"); previewDocument(item.id); }));
      list.append(row);
    });
  host.replaceChildren(list);
}

async function loadProviders() {
  if (!state.config.studio_enabled) return null;
  if (!ai.providers) ai.providers = await api("/api/ai/providers");
  return ai.providers;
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
    { screen: "library", title: "Choose a contract", text: "The Vendor Services example is selected and its extracted text is shown." },
    { screen: "copilot", title: "Talk to the document", text: "A question is filled in. Press Send to get an answer that quotes the contract." },
    { screen: "copilot", title: "Inspect evidence and citations", text: "Open a citation under the answer to read the exact quote and where it appears. Contract Intelligence and Risk Intelligence work the same way." },
    {
      screen: studio ? "studio" : "responsible",
      title: "Connect an AI provider",
      text: studio
        ? "Connect a provider to enable Talk to Agent and AI-written answers. Gemini is the default. Nothing is sent until you consent and test a connection."
        : "AI providers are not available in this public deployment. Answers are extractive quotes and rule-based review.",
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
  if (steps[step].screen === "copilot") setCopilotMode("document");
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
function agentAvailable() {
  return ((state.config && state.config.copilot_modes) || []).includes("knowledge");
}

// Each mode keeps its own thread, so switching back does not lose the conversation.
function setCopilotMode(mode) {
  if (mode === "knowledge" && !agentAvailable()) mode = "document";
  if (mode === state.copilotMode) return;
  snapshotThreads();
  state.copilotMode = mode;
  loadThreadForMode();
  state.conversationId = null;
  if (state.screen === "copilot") renderCopilot();
  else refreshModeText();
  persistWorkspace();
}

function syncCopilotMode() {
  if (state.copilotMode === "knowledge" && !agentAvailable()) state.copilotMode = "document";
  $$("[data-copilot-mode]").forEach((node) => {
    node.classList.toggle("hidden", node.dataset.copilotMode === "knowledge" && !agentAvailable());
    node.setAttribute("aria-checked", String(node.dataset.copilotMode === state.copilotMode));
    node.classList.toggle("is-active", node.dataset.copilotMode === state.copilotMode);
  });
  const knowledge = state.copilotMode === "knowledge";
  $("#copilot-document-block").classList.toggle("hidden", knowledge);
  $("#question-label").textContent = knowledge ? "Message to the agent" : "Question about the selected document";
  $("#question").placeholder = knowledge
    ? "Ask a general legal question, for example: What is indemnification?"
    : "Ask about parties, dates, payment, termination, or liability.";
  $("#question").maxLength = knowledge ? 2000 : 4000;
}

async function renderCopilot() {
  syncSelects();
  syncCopilotMode();
  refreshModeText();
  renderChat();
}

const KNOWLEDGE_MODES = new Set(["general_knowledge", "knowledge_withheld", "knowledge_unavailable"]);

function answerTags(message, meta) {
  const mode = message.mode_label || (meta && meta.mode_label) || "extractive";
  const abstained = meta ? meta.abstained : message.abstained;
  const retrieval = (meta && meta.retrieval) || message.retrieval;
  const tags = [];
  if (mode === "guardrail") tags.push(["tag-guardrail", "Guardrail · not sent to a model"]);
  else if (mode === "general_knowledge") tags.push(abstained ? ["tag-insufficient", "Outside that scope"] : ["tag-knowledge", "General legal information"]);
  else if (mode === "knowledge_withheld") tags.push(["tag-fallback", "Withheld · could not be verified"]);
  else if (mode === "knowledge_unavailable") tags.push(["tag-insufficient", "No AI answer"]);
  else if (mode === "extractive_fallback") tags.push(["tag-fallback", "Extractive fallback"]);
  else if (mode === "cloud_ai") tags.push(retrieval === "semantic" ? ["tag-semantic", "Semantic RAG"] : ["tag-lexical", "Lexical RAG + cloud generation"]);
  else tags.push(["tag-extractive", "Extractive answer"]);
  if (abstained && !KNOWLEDGE_MODES.has(mode) && mode !== "guardrail") tags.push(["tag-insufficient", "Insufficient evidence"]);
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
    const knowledge = state.copilotMode === "knowledge";
    log.append(emptyState(knowledge
      ? "Start a conversation with your connected model. Follow-up questions keep the context of this conversation. No document is sent."
      : "Ask a question about the selected document. Answers quote the document. If it does not support an answer, the copilot says so."));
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
    if (KNOWLEDGE_MODES.has(mode)) {
      if (meta.generation_provider) line.append(el("span", null, `${provider} · requested ${meta.requested_model || "default"} · served by ${meta.generation_model || "not reported"}`));
      line.append(el("span", null, "No document retrieval · no citations"));
    } else if (mode === "cloud_ai") {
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
    if (mode === "general_knowledge" && !abstained) bubble.append(el("p", "scope-label", meta.scope_label));
    if (mode === "knowledge_unavailable" && meta.failure) bubble.append(failureCard(meta.failure));
    if (mode === "knowledge_unavailable" && !meta.failure && state.config.studio_enabled) {
      bubble.append(button("Open AI Settings", "btn btn-secondary btn-sm", () => show("studio", { focus: true })));
    }
  }
  if (mode === "guardrail") bubble.append(el("p", "explain", "The question tried to change the assistant's instructions, so it was refused locally and nothing was sent to a model."));
  else if (abstained && !KNOWLEDGE_MODES.has(mode)) bubble.append(el("p", "explain", "The selected document does not contain enough evidence to answer this reliably. Try rephrasing, or choose another document."));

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
  const knowledge = state.copilotMode === "knowledge";
  if (!knowledge && !state.selectedId) {
    setStatus("Select a document before asking a question.", "error");
    return;
  }
  const submit = $("#ask-button");
  submit.disabled = true;
  const log = $("#chat-log");
  const pending = loadingLine(knowledge ? "Waiting for the agent." : "Searching the selected document.");
  if (!state.messages.length) clear(log);
  log.append(userMessage({ content: question }), pending);
  pending.scrollIntoView({ block: "nearest" });
  const mode = state.copilotMode;
  try {
    let payload;
    const history = state.messages
      .filter((message) => message.content && (!knowledge || !(state.answerMeta[message.id] || message).abstained))
      .slice(-MAX_AGENT_HISTORY)
      .map((message) => ({ role: message.role === "assistant" ? "assistant" : "user", content: message.content.slice(0, 4000) }));
    if (knowledge) {
      // Only this conversation's text is sent. Documents are never attached in Talk to Agent.
      payload = await jsonPost("/api/knowledge", { question, history }, aiHeaders());
    } else if (state.sessionDocs[state.selectedId]) {
      payload = await jsonPost("/api/session/chat", { question, document: sessionPayload(state.selectedId), history }, copilotHeaders());
    } else {
      payload = await jsonPost("/api/chat", { question, document_id: state.selectedId, conversation_id: state.conversationId, history }, copilotHeaders());
    }
    if (state.copilotMode !== mode) return;
    state.latestAnswer = payload.answer;
    state.conversationId = payload.conversation_id;
    state.answerMeta[payload.message_id] = payload;
    if (payload.persisted && payload.messages) state.messages = payload.messages;
    else state.messages = state.messages.concat(payload.messages || []);
    snapshotThreads();
    persistWorkspace();
    if (hosted()) {
      const session = loadSession();
      session.questions += 1;
      session[payload.abstained ? "insufficient" : "answered"] += 1;
      session.latencies.push(payload.latency_ms || 0);
      const detail = knowledge
        ? (payload.abstained ? "General question · no answer shown" : "General legal information")
        : (payload.abstained ? "Insufficient evidence" : "Answered with citations");
      session.activity.unshift({ label: "Question asked", detail, created_at: new Date().toISOString() });
      session.activity = session.activity.slice(0, 8);
      saveSession(session);
    }
    $("#question").value = "";
    renderChat();
    const last = log.lastElementChild;
    if (last) last.scrollIntoView({ block: "nearest" });
    if (knowledge) setStatus(payload.failure ? "The AI provider did not return a usable explanation." : "");
    else setStatus(payload.failure ? "The cloud model did not produce a verified answer. Quotes are shown instead." : "");
    if (state.walkthrough === 1) goWalk(2);
  } catch (error) {
    renderChat();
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
    if (query) {
      const held = state.sessionDocs[item.id];
      const text = `${item.filename} ${held ? held.document.text || "" : item.preview || ""}`.toLowerCase();
      if (!text.includes(query)) return false;
    }
    if (filter === "sample") return isSample(item);
    if (filter === "uploaded") return !isSample(item);
    if (["pdf", "docx", "txt"].includes(filter)) return (item.file_ext || "").replace(".", "") === filter;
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
  body.closest("table").classList.toggle("no-index", hosted());
  clear(body);
  const items = filteredDocuments();
  if (!items.length) {
    const row = document.createElement("tr");
    const cell = el("td", null, state.documents.length ? "No documents match this search." : "No documents yet. Upload a PDF, DOCX, or TXT file.");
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
    source.append(sourceBadge(item));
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
    const when = el("td", "small", isSample(item) && item.source === "bundle" ? "Example" : formatWhen(item.created_at));
    const actions = el("td");
    const group = el("div", "row");
    group.append(button("Preview", "btn btn-ghost btn-sm", () => { selectDocument(item.id); previewDocument(item.id); }));
    if (canIndex && info) {
      group.append(button(info.status === "indexed" ? "Re-index" : "Build index", "btn btn-ghost btn-sm", () => indexDocument(item.id, info.status === "indexed", item.filename)));
    }
    if (state.config.uploads_enabled || isSession(item)) {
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
      ? "The hosted workspace keeps no semantic index. Talk to Document uses lexical retrieval to find passages, then your connected model, if any, writes a cited answer."
      : payload.ai_enabled
        ? `${payload.profile.model}, ${payload.profile.dimensions} dimensions. ${payload.note || ""}`
        : "Cloud AI is off in .env, so nothing is embedded. Questions use local lexical retrieval. A provider connected in AI Settings can still use Gemini embeddings for questions in this tab.";
    heading.textContent = hosted() ? "Retrieval" : "Semantic index";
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
    head.append(title, sourceBadge(item));
    const actions = el("div", "row");
    actions.append(
      button("Talk to Document", "btn btn-secondary btn-sm", () => { setCopilotMode("document"); show("copilot"); }),
      button("Review contract", "btn btn-secondary btn-sm", () => show("contract")),
      button("Assess risks", "btn btn-secondary btn-sm", () => show("risk")),
    );
    preview.replaceChildren(head, actions, el("h4", null, "Extracted text"), el("pre", null, item.text || item.preview || ""));
    renderLibrary();
  } catch (error) {
    preview.replaceChildren(el("h3", null, "Preview"), el("p", "error", error.message));
  }
}

const ACCEPTED = [".pdf", ".docx", ".txt"];

function renderUploadAvailability() {
  if (!state.config) return;
  const mode = uploadMode();
  $$("[data-upload-only]").forEach((node) => node.classList.toggle("hidden", !mode));
  $$(".upload-scope").forEach((node) => {
    node.textContent = mode === "session"
      ? "Processed without being stored on the server. With browser memory on, the parsed text stays in this browser only and is not synced. Do not upload confidential documents."
      : "Uploads are stored in the local database on this computer.";
  });
  const note = $("#hosted-library-note");
  note.classList.toggle("hidden", Boolean(mode));
  if (!mode) note.textContent = "Uploads are turned off in this deployment. The bundled example contracts are available to read, question, and review.";
}

async function uploadFile(file, statusNode = $("#upload-status")) {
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
  const mode = uploadMode();
  try {
    let id;
    let duplicate = false;
    if (mode === "session") {
      const payload = await api("/api/session/documents/parse", { method: "POST", body });
      const existing = Object.values(state.sessionDocs).find((held) => held.document.content_hash === payload.document.content_hash);
      duplicate = Boolean(existing);
      id = existing ? existing.document.id : payload.document.id;
      if (!existing) state.sessionDocs[id] = { document: payload.document, chunks: payload.chunks };
      await refreshDocuments();
      persistWorkspace();
    } else if (mode === "local") {
      const payload = await api("/api/documents/upload", { method: "POST", body });
      id = payload.document.id;
      duplicate = payload.duplicate;
      delete state.details[id];
      await reloadServerDocuments();
    } else {
      throw new Error("Uploads are not available in this deployment.");
    }
    selectDocument(id);
    syncSelects();
    recordActivity("Document uploaded", `${ext.slice(1).toUpperCase()} file`);
    statusNode.className = "small";
    statusNode.textContent = duplicate
      ? `${file.name} matches a document already in the library (same content). The existing copy is selected.`
      : `${file.name} processed and selected in Legal Copilot, Contract Intelligence, and Risk Intelligence.`;
    if (state.screen === "library") await previewDocument(id);
    renderIndex();
    return id;
  } catch (error) {
    statusNode.className = "small error";
    statusNode.textContent = error.message;
    return null;
  } finally {
    $("#file").value = "";
    $("#overview-file").value = "";
  }
}

function recordActivity(label, detail) {
  if (state.config.metrics_scope !== "session") return;
  const session = loadSession();
  session.activity.unshift({ label, detail, created_at: new Date().toISOString() });
  session.activity = session.activity.slice(0, 8);
  saveSession(session);
}

const deleting = new Set();

async function deleteDocument(id, filename) {
  if (deleting.has(id)) return;
  const session = Boolean(state.sessionDocs[id]);
  const ok = await confirmDialog("Delete this document?", session
    ? `${filename} and its conversation will be removed from this browser. The server never stored the file.`
    : `${filename} and its extracted text, chunks, and index entries will be removed from the local database. This cannot be undone.`, "Delete");
  if (!ok || deleting.has(id)) return;
  deleting.add(id);
  try {
    if (session) delete state.sessionDocs[id];
    else await api(`/api/documents/${id}`, { method: "DELETE" });
    delete state.details[id];
    delete state.docThreads[id];
    if (state.selectedId === id) {
      state.selectedId = "";
      if (state.copilotMode === "document") state.messages = [];
      state.conversationId = null;
      state.contract = null;
      state.risk = null;
      $("#preview").replaceChildren(el("h3", null, "Preview"), emptyState("Select a document to read its extracted text."));
      $("#contract-results").replaceChildren(emptyState("Choose a document and press Review contract."));
      $("#risk-results").replaceChildren(emptyState("Choose a document and press Assess potential risks."));
    }
    if (session) await refreshDocuments();
    else await reloadServerDocuments();
    persistWorkspace();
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
    const payload = state.sessionDocs[state.selectedId]
      ? await jsonPost("/api/session/analyze", { document: sessionPayload(state.selectedId) }, aiHeaders())
      : await api(`/api/documents/${state.selectedId}/analyze`, { method: "POST", headers: aiHeaders() });
    state.contract = payload;
    state.risk = payload.risks;
    state.selectedField = null;
    renderContract();
    if (state.config.metrics_scope === "session") {
      const session = loadSession();
      session.contracts += 1;
      session.risks += payload.risks.findings.length;
      payload.risks.findings.forEach((finding) => { session.severity[finding.severity] += 1; });
      session.activity.unshift({ label: "Contract reviewed", detail: isSession(selectedDocument()) ? "Uploaded document" : selectedDocument()?.filename || "", created_at: new Date().toISOString() });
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
    state.risk = state.sessionDocs[state.selectedId]
      ? await jsonPost("/api/session/risks", { document: sessionPayload(state.selectedId) })
      : await api(`/api/documents/${state.selectedId}/risks`);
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

function connectedIds() {
  return Object.keys(ai.connections).filter((id) => sessionIsLive(ai.connections[id]));
}

function preferredConnection(ids) {
  if (ids.includes("gemini")) return "gemini";
  if (ids.includes("openrouter")) return "openrouter";
  return ids[0];
}

function renderComposerModels() {
  const providerSelect = $("#composer-provider");
  const modelSelect = $("#composer-model");
  const connect = $("#composer-connect");
  if (!providerSelect || !modelSelect || !connect) return;
  const charge = $("#composer-charge");
  if (charge) {
    charge.textContent = (ai.providers && ai.providers.charge_notice)
      || "OpenRouter free-only mode is on. Other providers can charge the account that owns the API key.";
  }
  const ids = connectedIds();
  const hide = (select, hidden) => select.closest("label").classList.toggle("hidden", hidden);
  if (ai.extractiveOnly || !ids.length) {
    hide(providerSelect, true);
    hide(modelSelect, true);
    connect.classList.remove("hidden");
    return;
  }
  hide(providerSelect, false);
  hide(modelSelect, false);
  connect.classList.add("hidden");
  const current = sessionIsLive(ai.session) && ids.includes(ai.session.provider) ? ai.session.provider : preferredConnection(ids);
  if (!sessionIsLive(ai.session) || ai.session.provider !== current) ai.session = ai.connections[current];
  clear(providerSelect);
  ids.forEach((id) => providerSelect.append(new Option(PROVIDER_NAME[id] || id, id)));
  providerSelect.value = current;
  const models = (ai.session.models && ai.session.models.length) ? ai.session.models : [ai.session.model].filter(Boolean);
  clear(modelSelect);
  models.forEach((model) => {
    const id = typeof model === "string" ? model : model.id;
    if (id) modelSelect.append(new Option(id, id));
  });
  if (ai.session.model && [...modelSelect.options].some((option) => option.value === ai.session.model)) modelSelect.value = ai.session.model;
}

function openConnect() {
  show("studio", { focus: true });
  const preferred = (memory.preference && memory.preference.provider) || (ai.providers && ai.providers.preferred_provider) || "gemini";
  const select = $("#studio-provider");
  if (select && [...select.options].some((option) => option.value === preferred)) {
    select.value = preferred;
    syncStudioProvider();
  }
}

function byokAllowed() {
  const config = state.config;
  return config.mode === "local" || config.hosted_byok;
}

async function renderStudio() {
  if (!state.config.studio_enabled) return;
  renderMemory();
  const allowed = byokAllowed();
  $("#studio-body").classList.toggle("hidden", !allowed);
  $("#provider-status").classList.toggle("hidden", !allowed);
  if (!allowed) {
    $("#studio-hosted-note").classList.add("hidden");
    return;
  }
  try {
    await loadProviders();
  } catch (error) {
    setStatus(error.message, "error");
    return;
  }
  if (!$("#studio-consent-text").textContent) {
    $("#studio-consent-text").textContent = ai.providers.consent_text;
    $("#studio-key-policy").textContent = ai.providers.key_policy;
    if (ai.providers.hosted) {
      $("#studio-hosted-note").textContent = ai.providers.hosted_note;
      $("#studio-hosted-note").classList.remove("hidden");
      $("#studio-lexical-option").classList.add("hidden");
      $("#studio-lexical-fallback").checked = false;
    }
    $$("#studio-retrieval option").forEach((option) => {
      option.disabled = !(ai.providers.retrieval_options || ["semantic", "lexical"]).includes(option.value);
    });
    fillProviderSelect();
    syncStudioProvider();
  }
  renderProviderStatus();
  renderStudioActive();
}

function fillProviderSelect() {
  const select = $("#studio-provider");
  const current = (memory.preference && memory.preference.provider) || select.value || "gemini";
  const providers = (ai.providers && ai.providers.providers) || [];
  if (!providers.length) return;
  clear(select);
  providers.forEach((item) => {
    PROVIDER_NAME[item.id] = item.label;
    select.append(new Option(item.label, item.id));
  });
  select.value = [...select.options].some((option) => option.value === current) ? current : (providers.some((item) => item.id === "gemini") ? "gemini" : providers[0].id);
}

function renderProviderStatus() {
  const host = $("#provider-status");
  const providers = (ai.providers && ai.providers.providers) || [];
  host.replaceChildren(...providers.map((item) => {
    const node = el("div", "card");
    const head = el("div", "card-head");
    const connected = sessionIsLive(ai.connections[item.id]);
    head.append(el("h3", null, item.label), connected ? badge("Connected", "badge-ok") : badge("Not connected", "badge-neutral"));
    node.append(head);
    const lines = [
      item.admin_key_configured ? "Administrator key available, or use your own." : "Use your own API key for this tab.",
      item.free_only ? "Free-only mode is on." : item.billable ? "Can charge the account that owns this key." : null,
      item.note,
    ];
    lines.filter(Boolean).forEach((line) => node.append(el("p", "small muted", line)));
    return node;
  }));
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
  $("#studio-admin-option").classList.toggle("hidden", !info.admin_key_configured);
  $("#studio-admin-label").textContent = info.admin_key_configured
    ? "Use the administrator key from .env"
    : "Administrator key not available";
  const models = [];
  if (info.default_model) models.push({ id: info.default_model, name: "suggested" });
  if (memory.preference && memory.preference.provider === provider && memory.preference.model && memory.preference.model !== info.default_model) {
    models.push({ id: memory.preference.model, name: "saved preference" });
  }
  setModelOptions(models, memory.preference && memory.preference.provider === provider ? memory.preference.model : info.default_model);
  const semanticAllowed = (ai.providers.retrieval_options || ["semantic"]).includes("semantic");
  const semanticAvailable = semanticAllowed && (provider === "gemini" ? Boolean(ai.providers.embedding_model) : ai.providers.semantic_retrieval_available);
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
    ai.discovered = ai.discovered || {};
    ai.discovered[draft.provider] = result.models;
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
    setStatus("Connection works. Press Connect to use it for this tab.", "ok");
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
  const models = (ai.discovered && ai.discovered[draft.provider]) || [...$("#studio-model").options].map((option) => option.value).filter(Boolean);
  const session = { ...draft, model: draft.model || providerInfo(draft.provider).default_model || "", models };
  ai.connections[session.provider] = session;
  ai.session = session;
  ai.extractiveOnly = false;
  memory.preference = { provider: session.provider, model: session.model, retrieval: session.retrieval, lexicalFallback: session.lexicalFallback };
  // The key now lives only in the session object in memory. Clear the visible field.
  $("#studio-key").value = "";
  invalidateTest();
  refreshModeText();
  renderProviderStatus();
  renderStudioActive();
  persistWorkspace();
  setStatus(`${PROVIDER_NAME[ai.session.provider]} is active for this tab.`, "ok");
}

function disconnectStudio() {
  const id = $("#studio-provider").value;
  delete ai.connections[id];
  if (!ai.session || ai.session.provider === id) {
    const ids = connectedIds();
    ai.session = ids.length ? ai.connections[preferredConnection(ids)] : null;
  }
  $("#studio-key").value = "";
  invalidateTest();
  refreshModeText();
  renderProviderStatus();
  renderStudioActive();
  persistWorkspace();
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
      setStatus("Cloud AI is allowed again for this tab. A connected provider or the .env default applies.", "ok");
    }));
    return;
  }
  if (ai.session) {
    const session = ai.session;
    const keyText = session.keySource === "user" ? "your key, held in this tab's memory" : "administrator key from .env";
    host.append(el("h3", null, "Connected for this tab"));
    host.append(el("p", "small", `${PROVIDER_NAME[session.provider]} · ${session.model || "provider default"} · ${keyText}`));
    host.append(el("p", "small", session.retrieval === "semantic"
      ? `Retrieval: Gemini semantic. Lexical fallback if semantic retrieval fails: ${session.lexicalFallback ? "allowed" : "not allowed"}.`
      : "Retrieval: lexical (no embeddings)."));
    host.append(el("p", "small", "Used by Talk to Agent, Talk to Document, and Contract Intelligence."));
    host.append(el("p", "muted small", "Refreshing the page forgets this key. Switch providers from the message box without leaving the conversation. Other providers are never tried automatically."));
    return;
  }
  host.append(el("h3", null, "No provider connected"));
  const route = ai.providers && ai.providers.default_route;
  host.append(el("p", "small", route && route.enabled
    ? `The .env default applies: ${PROVIDER_NAME[route.provider]} ${route.requested_model || ""}, ${route.retrieval} retrieval.`
    : "Talk to Document answers with extractive quotes, and Talk to Agent is unavailable until you connect a provider."));
}

// Responsible AI
function renderCapabilities() {
  const host = $("#capabilities");
  const config = state.config;
  const table = el("table");
  const head = el("tr");
  ["Capability", "This deployment"].forEach((label) => {
    const th = el("th", null, label);
    th.scope = "col";
    head.append(th);
  });
  const thead = el("thead");
  thead.append(head);
  const tbody = el("tbody");
  const local = config.mode === "local";
  [
    ["Extractive answers and rule-based review", "On"],
    ["Uploads", local ? "On, stored in the local database" : config.session_documents ? "On, parsed in the browser and not stored on the server" : "Off"],
    ["Talk to Agent and AI answers with your own key", "On, with consent. The key stays in this tab only."],
    ["Operator API key", local ? (config.ai_enabled ? "From .env" : "Off") : "Off. Public visitors cannot use it."],
    ["Semantic retrieval", config.semantic_retrieval_available ? "On (Gemini embeddings)" : "Off (lexical retrieval)"],
    ["Browser memory", "Optional, this device only, not synced. API keys are excluded."],
    ["Documents and usage stored on the server", local ? "Local database" : "Nothing"],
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
    upload: () => { $("#overview-file").click(); },
    samples: () => { $("#doc-filter").value = "all"; show("library"); },
    ask: () => { setCopilotMode("document"); show("copilot", { focus: true }); },
    agent: () => { setCopilotMode("knowledge"); show("copilot", { focus: true }); },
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

  $$("[data-copilot-mode]").forEach((node) => node.addEventListener("click", () => setCopilotMode(node.dataset.copilotMode)));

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
    snapshotThreads();
    state.conversationId = null;
    persistWorkspace();
    renderChat();
    setStatus("Conversation deleted from this browser.", "ok");
  });
  $("#composer-connect").addEventListener("click", openConnect);
  $("#composer-provider").addEventListener("change", () => {
    const connection = ai.connections[$("#composer-provider").value];
    if (!sessionIsLive(connection)) return;
    ai.session = connection;
    ai.extractiveOnly = false;
    memory.preference = { ...memory.preference, provider: connection.provider, model: connection.model };
    renderComposerModels();
    refreshModeText();
    persistWorkspace();
  });
  $("#composer-model").addEventListener("change", () => {
    if (!sessionIsLive(ai.session)) return;
    ai.session.model = $("#composer-model").value;
    ai.connections[ai.session.provider].model = ai.session.model;
    memory.preference = { ...memory.preference, provider: ai.session.provider, model: ai.session.model };
    refreshModeText();
    persistWorkspace();
  });
  $("#memory-save").addEventListener("click", allowMemory);
  $("#memory-off").addEventListener("click", declineMemory);
  $("#memory-wipe").addEventListener("click", removeSavedMemory);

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
  $("#overview-upload").addEventListener("submit", (event) => event.preventDefault());
  $("#overview-file").addEventListener("change", async () => {
    const file = $("#overview-file").files[0];
    if (!file) return;
    setStatus(`Processing ${file.name}.`);
    const id = await uploadFile(file, $("#status"));
    if (id) {
      show("library");
      setStatus(`${file.name} is ready. It is selected in Legal Copilot, Contract Intelligence, and Risk Intelligence.`, "ok");
      await previewDocument(id);
    }
  });

  $("#analyze-button").addEventListener("click", analyzeContract);
  $("#risk-button").addEventListener("click", assessRisks);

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

}

async function init() {
  wire();
  try {
    state.config = await api("/api/config");
    await restoreWorkspace();
    renderMemory();
    $("#max-upload").textContent = String(state.config.max_upload_mb);
    $("#studio-nav").classList.toggle("hidden", !state.config.studio_enabled);
    if (!state.config.studio_enabled) $$("[data-studio-only]").forEach((node) => node.classList.add("hidden"));
    renderUploadAvailability();
    syncCopilotMode();
    refreshModeText();
    await refreshDocuments();
    show("overview");
    setStatus("");
  } catch (error) {
    setStatus(error.message, "error");
  }
}

init();
