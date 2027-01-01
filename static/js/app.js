const titles = {
  dashboard: "Dashboard",
  copilot: "Legal Copilot",
  library: "Document Library",
  contract: "Contract Intelligence",
  risk: "Risk Assessment",
  analytics: "Analytics and Evaluation",
  studio: "AI Model Studio",
};

// AI Model Studio session. Memory only: never written to sessionStorage, localStorage, cookies, or URLs.
const ai = { session: null, testedFingerprint: null, providers: null, extractiveOnly: false };

const PROVIDER_NAME = { gemini: "Google Gemini", openrouter: "OpenRouter" };

const state = {
  config: null,
  documents: [],
  selectedId: "",
  messages: [],
  conversationId: null,
  latestAnswer: "",
  answerMeta: {},
};

const MODE_TEXT = {
  cloud_ai: "Cloud AI answer",
  extractive: "Extractive quote · not LLM-generated",
  extractive_fallback: "Extractive fallback · cloud AI did not produce a verified answer",
  guardrail: "Local guardrail · not sent to a model",
};

const statusNode = document.querySelector("#status");

function emptySession() {
  return {
    questions: 0,
    answered: 0,
    insufficient: 0,
    latencies: [],
    positive: 0,
    negative: 0,
    contracts: 0,
    risks: 0,
    severity: { High: 0, Medium: 0, Low: 0 },
    activity: [],
  };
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

function setStatus(message, isError = false) {
  statusNode.textContent = message || "";
  statusNode.className = message ? (isError ? "error" : "loading") : "hidden";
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

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text != null) node.textContent = text;
  return node;
}

function clear(node) {
  node.replaceChildren();
}

function show(screen) {
  document.querySelectorAll(".screen").forEach((section) => {
    section.classList.toggle("active", section.id === screen);
  });
  document.querySelectorAll(".nav button").forEach((button) => {
    if (button.dataset.screen === screen) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  });
  document.querySelector("#screen-title").textContent = titles[screen];
  if (screen === "dashboard") renderDashboard();
  if (screen === "analytics") renderAnalytics();
  if (screen === "library") {
    renderLibrary();
    renderIndex();
  }
  if (screen === "copilot") renderChat();
  if (screen === "studio") renderStudio();
}

function modeLabel(config) {
  if (config.mode === "hosted") return "Hosted demo · session metrics only";
  if (ai.extractiveOnly) return "Local · extractive mode chosen for this tab";
  if (ai.session) return `Local · Studio session · ${PROVIDER_NAME[ai.session.provider]} ${ai.session.model} · ${ai.session.retrieval} retrieval`;
  if (config.ai_enabled) return `Local · cloud AI (${PROVIDER_NAME[config.ai_provider] || config.ai_provider} ${config.model}${config.embedding_model ? `, ${config.embedding_model}` : ""})`;
  return "Local · extractive retrieval";
}

function refreshModeText() {
  document.querySelector("#mode-pill").textContent = modeLabel(state.config);
  const cloud = !ai.extractiveOnly && (ai.session || state.config.ai_enabled);
  const who = ai.session ? `${PROVIDER_NAME[ai.session.provider]} (${ai.session.model})` : PROVIDER_NAME[state.config.ai_provider] || "The cloud model";
  document.querySelector("#copilot-lead").textContent = cloud
    ? `Cloud AI mode: ${who} answers from chunks of the selected document. Every answer is checked against its quoted sources. If the check or the call fails, you get a labeled extractive quote instead, never another provider. Each answer shows which mode produced it.`
    : "Answers quote the selected document. This mode is extractive retrieval, not an LLM summary. The copilot will not mix text from another contract.";
}

function aiHeaders() {
  if (ai.extractiveOnly) return { "X-AI-Mode": "extractive" };
  return ai.session ? headersFor(ai.session) : {};
}

const RECOVERY = {
  change_provider: () => {
    show("studio");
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
    if ($("#studio-key")) $("#studio-key").value = "";
    refreshModeText();
    renderStudioActive();
    setStatus("Extractive mode for this tab. No cloud provider is called until you allow cloud AI again in AI Model Studio.");
  },
};

function failureCard(failure) {
  const card = el("div", `failure ${failure.class}`);
  const classText = { connection: "Connection problem, not a model-quality result", quality: "Model-quality problem", policy: "Blocked by policy" };
  card.append(el("p", "meta", `${failure.title} · ${classText[failure.class] || failure.class}`));
  card.append(el("p", "muted", failure.detail));
  const row = el("div", "actions");
  (failure.recovery || []).forEach((action) => {
    if (!RECOVERY[action.id] || (action.id !== "continue_extractive" && !state.config.studio_enabled)) return;
    const button = el("button", "ghost", action.label);
    button.type = "button";
    button.addEventListener("click", RECOVERY[action.id]);
    row.append(button);
  });
  if (row.childElementCount) card.append(row);
  return card;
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

function formatWhen(value) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString();
}

function formatNumber(value, suffix = "") {
  if (value == null || Number.isNaN(value)) return "Not enough data";
  if (typeof value === "number") return `${Math.round(value)}${suffix}`;
  return String(value);
}

async function refreshDocuments() {
  const payload = await api("/api/documents");
  state.documents = payload.documents;
  if (!state.documents.some((document) => document.id === state.selectedId)) {
    state.selectedId = state.documents[0] ? state.documents[0].id : "";
  }
  document.querySelectorAll(".document-select").forEach((select) => {
    const current = state.selectedId;
    clear(select);
    if (!state.documents.length) {
      select.append(new Option("No documents", ""));
      return;
    }
    state.documents.forEach((document) => {
      const label = document.synthetic ? `${document.filename} (sample)` : document.filename;
      select.append(new Option(label, document.id));
    });
    select.value = current;
  });
  renderLibrary();
}

function selectedDocument() {
  return state.documents.find((document) => document.id === state.selectedId) || null;
}

function renderDashboardFromUsage(usage, note, scopeLabel) {
  document.querySelector("#dashboard-note").textContent = note;
  const cards = [
    ["Documents processed", usage.documents_processed],
    ["Contracts reviewed", usage.contracts_reviewed],
    ["Potential risks", usage.risks_identified],
    ["Questions asked", usage.questions_asked],
    ["Average latency", formatNumber(usage.average_latency_ms, " ms")],
    ["Helpful feedback", usage.positive_feedback],
  ];
  const grid = document.querySelector("#kpi-grid");
  clear(grid);
  cards.forEach(([label, value]) => {
    const card = el("article", "card");
    card.append(el("span", null, label), el("strong", null, value == null ? "Not enough data" : String(value)));
    grid.append(card);
  });
  const activity = document.querySelector("#activity");
  clear(activity);
  const items = usage.recent_activity || [];
  if (!items.length) {
    activity.append(el("p", "empty", "No activity yet. Process a document or ask a question and the count will appear here."));
    return;
  }
  items.forEach((item) => {
    const row = el("p");
    row.append(el("strong", null, item.label), el("span", "muted", ` · ${item.detail || ""} · ${formatWhen(item.created_at)}`));
    activity.append(row);
  });
  const scope = el("p", "muted", scopeLabel);
  activity.prepend(scope);
}

function renderSessionDashboard(sampleCount) {
  const session = loadSession();
  const average = session.latencies.length
    ? session.latencies.reduce((sum, value) => sum + value, 0) / session.latencies.length
    : null;
  renderDashboardFromUsage(
    {
      documents_processed: sampleCount,
      contracts_reviewed: session.contracts,
      risks_identified: session.risks,
      questions_asked: session.questions,
      average_latency_ms: average,
      positive_feedback: session.positive,
      recent_activity: session.activity,
    },
    "These figures combine the three bundled contracts with activity stored only in this browser tab. They are not customer analytics.",
    "Session-only activity. Reset demo clears this tab.",
  );
}

async function renderDashboard() {
  setStatus("Loading dashboard.");
  try {
    const payload = await api("/api/dashboard");
    if (payload.metrics_scope === "session") renderSessionDashboard(payload.sample_documents);
    else renderDashboardFromUsage(payload.usage, payload.note, "Counted from the local database.");
    setStatus("");
  } catch (error) {
    setStatus(error.message, true);
  }
}

function renderChat() {
  const log = document.querySelector("#chat-log");
  clear(log);
  if (!state.messages.length) {
    log.append(el("p", "empty", "Ask a question about the selected document. If the text does not support an answer, the copilot will say so."));
    return;
  }
  state.messages.forEach((message) => {
    const bubble = el("article", `message ${message.role}`);
    const meta = message.role === "assistant" ? state.answerMeta[message.id] : null;
    const mode = message.mode_label || (meta && meta.mode_label) || (message.retrieval === "semantic" ? "cloud_ai" : "extractive");
    const label = message.role === "assistant" ? MODE_TEXT[mode] || mode : "You";
    const header = el("p", "meta", label);
    if (message.role === "assistant") header.append(el("span", `mode-tag ${mode}`, mode.replace("_", " ")));
    bubble.append(header);
    bubble.append(el("p", null, message.content));
    if (meta) bubble.append(answerDetails(meta));
    if (message.role === "assistant" && message.citations) {
      message.citations.forEach((citation) => bubble.append(citationCard(citation)));
      if (message.id) bubble.append(feedbackRow(message.id));
    }
    log.append(bubble);
  });
}

function answerDetails(meta) {
  const box = el("div", "answer-details");
  const lines = [];
  const provider = PROVIDER_NAME[meta.generation_provider] || meta.generation_provider || "The cloud model";
  if (meta.mode_label === "cloud_ai") {
    const retrieval = meta.retrieval === "semantic"
      ? `${meta.retrieved_chunks.length} chunks retrieved by ${meta.embedding_model} cosine similarity`
      : `${meta.retrieved_chunks.length} chunks ranked by local lexical overlap (no embeddings)`;
    lines.push(`Generated by ${provider}. Requested model: ${meta.requested_model || "default"}. Served by: ${meta.generation_model || "not reported"}.`);
    lines.push(`Evidence: ${retrieval}.`);
    lines.push(`Retrieved: ${meta.retrieved_chunks.map((item) => `${item.chunk_id.split("_").pop()} (${item.score})`).join(", ")}`);
    if (meta.key_source) lines.push(`Key: ${meta.key_source === "user" ? "your key, held in this tab only" : "administrator key from .env"}.`);
    if (meta.retrieval_fallback_reason) lines.push(meta.retrieval_fallback_reason);
  } else if (meta.mode_label === "extractive_fallback") {
    lines.push(`${provider} did not produce a verified answer, and no other provider was tried: ${meta.fallback_reason}`);
  } else if (meta.mode_label === "guardrail") {
    lines.push("The question tried to override the assistant's instructions, so it was refused locally.");
  } else {
    lines.push("Lexical retrieval quoted matching sentences. No model generated this text.");
  }
  const usage = meta.ai_usage || {};
  if (usage.cloud_calls) {
    const tokens = usage.input_tokens == null ? "not reported" : `${usage.input_tokens} in / ${usage.output_tokens} out`;
    const cost = meta.estimated_cost_usd == null ? "unknown" : `$${meta.estimated_cost_usd.toFixed(6)}`;
    lines.push(`${usage.cloud_calls} cloud calls (${usage.embedding_calls} embedding, ${usage.generation_calls} generation). Tokens: ${tokens}. Estimated cost: ${cost}. ${meta.estimated_cost_note || ""}`);
  }
  lines.push(`Latency ${meta.latency_ms} ms.`);
  lines.forEach((line) => box.append(el("p", "muted", line)));
  if (meta.mode_label === "extractive_fallback" && meta.failure) box.append(failureCard(meta.failure));
  return box;
}

function citationCard(citation) {
  const card = el("aside", "evidence");
  card.append(el("p", "meta", citation.location || "Source"));
  card.append(el("p", null, citation.excerpt || ""));
  card.append(el("p", "muted", citation.filename || ""));
  if (citation.note) card.append(el("p", "muted", citation.note));
  return card;
}

function feedbackRow(messageId) {
  const row = el("div", "actions");
  ["positive", "negative"].forEach((rating) => {
    const button = el("button", "ghost", rating === "positive" ? "Helpful" : "Not helpful");
    button.type = "button";
    button.addEventListener("click", () => sendFeedback(messageId, rating));
    row.append(button);
  });
  return row;
}

async function sendFeedback(messageId, rating) {
  try {
    await api("/api/feedback", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ rating, message_id: messageId, document_id: state.selectedId }),
    });
    if (state.config.mode === "hosted") {
      const session = loadSession();
      session[rating] += 1;
      saveSession(session);
    }
    setStatus(rating === "positive" ? "Recorded helpful feedback." : "Recorded feedback that this answer was not helpful.");
  } catch (error) {
    setStatus(error.message, true);
  }
}

async function askQuestion(question) {
  if (!state.selectedId) {
    setStatus("Select a document before asking a question.", true);
    return;
  }
  setStatus("Looking through the selected document.");
  const button = document.querySelector("#chat-form button[type=submit]");
  button.disabled = true;
  try {
    const payload = await api("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json", ...aiHeaders() },
      body: JSON.stringify({
        question,
        document_id: state.selectedId,
        conversation_id: state.conversationId,
      }),
    });
    state.latestAnswer = payload.answer;
    state.conversationId = payload.conversation_id;
    state.answerMeta[payload.message_id] = payload;
    if (payload.persisted && payload.messages) state.messages = payload.messages;
    else state.messages = state.messages.concat(payload.messages || []);
    if (state.config.mode === "hosted") {
      const session = loadSession();
      session.questions += 1;
      session[payload.abstained ? "insufficient" : "answered"] += 1;
      session.latencies.push(payload.latency_ms || 0);
      session.activity.unshift({ label: question, detail: payload.abstained ? "insufficient" : "answered", created_at: new Date().toISOString() });
      session.activity = session.activity.slice(0, 8);
      saveSession(session);
    }
    const fallback = payload.fallback_reason ? ` Cloud AI did not produce a verified answer (${payload.fallback_reason}). Showing the extractive answer instead.` : "";
    setStatus(`${MODE_TEXT[payload.mode_label] || payload.mode_label} in ${payload.latency_ms} ms.${fallback}`, Boolean(payload.fallback_reason));
    renderChat();
  } catch (error) {
    setStatus(error.message, true);
  } finally {
    button.disabled = false;
  }
}

function renderLibrary() {
  const body = document.querySelector("#document-rows");
  clear(body);
  if (!state.documents.length) {
    const row = document.createElement("tr");
    const cell = el("td", null, "No documents yet. Upload a fictional PDF, DOCX, or TXT file.");
    cell.colSpan = 4;
    row.append(cell);
    body.append(row);
    return;
  }
  state.documents.forEach((item) => {
    const row = document.createElement("tr");
    const name = el("td");
    name.append(el("strong", null, item.filename));
    if (item.synthetic) name.append(el("span", "badge sample", " Sample"));
    const status = el("td");
    status.append(el("span", "badge", item.status || "processed"));
    const when = el("td", null, item.source === "bundle" ? "Bundled sample" : formatWhen(item.created_at));
    const actions = el("td");
    const view = el("button", "text-button", "Preview");
    view.type = "button";
    view.addEventListener("click", () => previewDocument(item.id));
    actions.append(view);
    if (state.config.uploads_enabled) {
      const remove = el("button", "text-button", "Delete");
      remove.type = "button";
      remove.addEventListener("click", () => deleteDocument(item.id, item.filename));
      actions.append(remove);
    }
    row.append(name, status, when, actions);
    body.append(row);
  });
}

const INDEX_TEXT = {
  indexed: "Indexed",
  partial: "Partly indexed",
  not_indexed: "Not indexed",
  disabled: "Cloud AI off",
};

async function renderIndex() {
  const host = document.querySelector("#index-panel");
  if (!host) return;
  clear(host);
  host.append(el("h3", null, "Semantic index"));
  try {
    const payload = await api("/api/index");
    const profile = payload.profile;
    host.append(el("p", "muted", payload.ai_enabled
      ? `${profile.model}, ${profile.dimensions} dimensions, input format ${profile.input_format}. ${payload.note}`
      : "Cloud AI is off, so questions use lexical extractive retrieval and nothing is embedded."));
    const table = document.createElement("table");
    const head = document.createElement("thead");
    const headRow = document.createElement("tr");
    ["Document", "Index", "Chunks", ""].forEach((label) => headRow.append(el("th", null, label)));
    head.append(headRow);
    const body = document.createElement("tbody");
    payload.documents.forEach((item) => {
      const row = document.createElement("tr");
      const status = el("td");
      status.append(el("span", `badge index-${item.status}`, INDEX_TEXT[item.status] || item.status));
      if (item.stale_vectors) status.append(el("span", "muted", ` ${item.stale_vectors} stale vectors`));
      const actions = el("td");
      if (payload.ai_enabled && state.config.uploads_enabled) {
        const build = el("button", "text-button", item.status === "indexed" ? "Re-index" : "Build index");
        build.type = "button";
        build.addEventListener("click", () => indexDocument(item.document_id, item.status === "indexed"));
        actions.append(build);
      }
      row.append(el("td", null, item.filename), status, el("td", null, `${item.indexed_chunks} of ${item.chunks}`), actions);
      body.append(row);
    });
    table.append(head, body);
    host.append(table);
  } catch (error) {
    host.append(el("p", "error", error.message));
  }
}

async function indexDocument(id, force) {
  if (force && !window.confirm("Re-embed every chunk of this document? The current index stays in place until the new one is complete.")) return;
  setStatus(force ? "Re-indexing. Each chunk is sent to the embedding model once." : "Indexing missing chunks.");
  try {
    const result = await api(`/api/documents/${id}/index${force ? "?force=true" : ""}`, { method: "POST" });
    if (result.error) setStatus(`Indexing stopped: ${result.error} ${result.indexed_chunks} of ${result.chunks} chunks are indexed.`, true);
    else setStatus(`Indexed ${result.indexed_chunks} of ${result.chunks} chunks. ${result.embedded_now} embedded now.`);
  } catch (error) {
    setStatus(error.message, true);
  }
  renderIndex();
}

async function previewDocument(id) {
  state.selectedId = id;
  document.querySelectorAll(".document-select").forEach((select) => { select.value = id; });
  setStatus("Loading preview.");
  try {
    const payload = await api(`/api/documents/${id}`);
    const preview = document.querySelector("#preview");
    clear(preview);
    preview.append(el("h3", null, payload.document.filename));
    preview.append(el("p", "muted", `${payload.chunks.length} sections · ${payload.document.byte_size} bytes`));
    preview.append(el("pre", null, payload.document.text || payload.document.preview || ""));
    const suggestions = document.querySelector("#suggestions");
    clear(suggestions);
    (payload.suggested_questions || []).forEach((question) => {
      const button = el("button", "ghost", question);
      button.type = "button";
      button.addEventListener("click", () => {
        document.querySelector("#question").value = question;
        show("copilot");
      });
      suggestions.append(button);
    });
    setStatus("");
  } catch (error) {
    setStatus(error.message, true);
  }
}

async function deleteDocument(id, filename) {
  if (!window.confirm(`Delete ${filename} and its extracted text?`)) return;
  try {
    await api(`/api/documents/${id}`, { method: "DELETE" });
    if (state.selectedId === id) {
      state.selectedId = "";
      state.messages = [];
      state.conversationId = null;
    }
    await refreshDocuments();
    setStatus("Document deleted. Related excerpts can no longer be retrieved.");
  } catch (error) {
    setStatus(error.message, true);
  }
}

const ANALYSIS_MODE = {
  cloud_ai: "Cloud AI review, verified against the source text",
  rule_based: "Rule-based extraction · not LLM-generated",
  rule_based_fallback: "Rule-based fallback · cloud AI did not produce a verified review",
};

function renderFields(analysis) {
  const host = document.querySelector("#contract-results");
  clear(host);
  const mode = el("p", "meta");
  mode.append(el("span", `mode-tag ${analysis.mode}`, ANALYSIS_MODE[analysis.mode] || analysis.mode));
  const provider = PROVIDER_NAME[analysis.generation_provider] || analysis.generation_provider;
  if (analysis.generation_model || provider) {
    mode.append(el("span", "muted", ` ${provider || ""} ${analysis.generation_model || analysis.requested_model || ""}`));
  }
  host.append(mode);
  host.append(el("p", "muted", analysis.limitations || ""));
  if (analysis.fallback_reason) host.append(el("p", "error", `Cloud review failed: ${analysis.fallback_reason}`));
  if (analysis.failure) host.append(failureCard(analysis.failure));
  if (analysis.rejected_count) {
    host.append(el("p", "muted", `${analysis.rejected_count} model items were discarded because their evidence did not check out.`));
  }
  if (analysis.summary && analysis.summary.length) {
    const card = el("article", "field");
    card.append(el("h3", null, "Summary"));
    analysis.summary.forEach((item) => {
      card.append(el("p", null, item.point));
      (item.citations || []).forEach((citation) => card.append(citationCard(citation)));
    });
    card.append(el("p", "muted", "Each point is model-written and tied to quoted text. Human review is required."));
    host.append(card);
  }
  analysis.fields.forEach((field) => {
    const card = el("article", "field");
    const title = el("h3");
    title.append(el("span", null, field.label + " "), el("span", `status ${field.status}`, field.status === "not_found" ? "Not found" : "Extracted"));
    card.append(title);
    card.append(el("p", null, field.value || "Not found in the document."));
    (field.excerpts || []).forEach((excerpt) => card.append(citationCard(excerpt)));
    card.append(el("p", "muted", "Human review is required before this field is relied on."));
    host.append(card);
  });
}

function renderRisks(payload) {
  const rubric = document.querySelector("#rubric");
  clear(rubric);
  (payload.rubric || []).forEach((item) => {
    const card = el("article", "panel");
    card.append(el("span", `severity ${item.severity}`, item.severity), el("p", null, item.meaning));
    rubric.append(card);
  });
  const host = document.querySelector("#risk-results");
  clear(host);
  const mode = el("p", "meta");
  mode.append(el("span", `mode-tag ${payload.mode === "rule_based" ? "extractive" : "cloud_ai"}`,
    payload.mode === "rule_based" ? "Rule-based review · not LLM-generated" : "Rule-based review plus verified cloud AI findings"));
  host.append(mode);
  host.append(el("p", "muted", payload.limitations || ""));
  if (!payload.findings.length) {
    host.append(el("p", "empty", "No potential risks were identified. That is not a statement that the contract is legally safe."));
    return;
  }
  const groups = [
    ["Detected risks", payload.findings.filter((item) => item.evidence_type !== "absence")],
    ["Provisions not detected by keyword search", payload.findings.filter((item) => item.evidence_type === "absence")],
  ];
  groups.forEach(([title, items]) => {
    if (!items.length) return;
    host.append(el("h3", null, `${title} (${items.length})`));
    items.forEach((finding) => host.append(findingCard(finding)));
  });
  (payload.resolved_absences || []).forEach((item) => {
    const card = el("article", "finding");
    card.append(el("span", "badge", "Rule absence withdrawn"));
    card.append(el("h3", null, item.title));
    card.append(el("p", null, "The keyword rule found no matching wording, but the cloud review quoted this provision. The quote below was checked against the source."));
    card.append(citationCard(item.citation));
    host.append(card);
  });
  if ((payload.provision_checks || []).length) {
    const card = el("article", "finding");
    card.append(el("h3", null, "Standard provision checks"));
    card.append(el("p", "muted", "Keyword checks, not legal conclusions. \"Not detected\" means no related wording was found; it does not prove the provision is absent."));
    payload.provision_checks.forEach((check) => {
      const row = el("div", "check-row");
      row.append(el("span", `status ${check.status}`, check.label), el("span", null, ` ${check.provision}`));
      card.append(row);
      card.append(el("p", "muted", check.note));
      if (check.citation) card.append(citationCard(check.citation));
    });
    host.append(card);
  }
  if ((payload.editorial_notes || []).length) {
    const card = el("article", "finding");
    card.append(el("h3", null, "Notes in the document that are not treated as contract terms"));
    card.append(el("p", "muted", "Drafting notes, reviewer comments, and instructions aimed at AI systems are shown for review but are never used as evidence."));
    payload.editorial_notes.forEach((note) => card.append(el("p", null, note)));
    host.append(card);
  }
}

function findingCard(finding) {
  const card = el("article", "finding");
  card.append(el("span", `severity ${finding.severity}`, finding.severity));
  const source = finding.source === "cloud_ai"
    ? "Cloud AI finding"
    : finding.confirmed_by_ai ? "Rule finding · also raised by cloud AI" : "Rule finding";
  card.append(el("span", "badge", source));
  card.append(el("h3", null, finding.title));
  card.append(el("p", null, finding.explanation));
  card.append(el("p", null, finding.evidence_type === "absence" ? finding.evidence : `Evidence: ${finding.evidence}`));
  if (finding.detection_label) card.append(el("span", "badge", finding.detection_label));
  if (finding.citation) card.append(citationCard(finding.citation));
  if ((finding.related_citations || []).length) {
    card.append(el("p", "muted", "The other side of the conflict:"));
    finding.related_citations.forEach((citation) => card.append(citationCard(citation)));
  }
  (finding.ai_citations || []).forEach((citation) => card.append(citationCard(citation)));
  if (finding.ai_rationale) card.append(el("p", "muted", `Model note: ${finding.ai_rationale}`));
  if (finding.ai_severity && finding.ai_severity !== finding.severity) {
    card.append(el("p", "muted", `The model suggested ${finding.ai_severity} priority. The rubric severity is shown.`));
  }
  card.append(el("p", null, finding.review_question));
  card.append(el("p", "muted", "Review status: needs human review."));
  return card;
}

async function renderAnalytics() {
  const note = document.querySelector("#analytics-note");
  const body = document.querySelector("#analytics-body");
  clear(body);
  try {
    const payload = await api("/api/analytics");
    note.textContent = `${payload.note} ${payload.measurement_limitations || ""}`;
    const usage = payload.usage;
    if (!usage) {
      const session = loadSession();
      body.append(el("p", "panel", "Server usage is not stored in the hosted demo. The numbers below are from this browser tab only."));
      ["Questions", session.questions, "Answered", session.answered, "Insufficient", session.insufficient, "Helpful", session.positive, "Not helpful", session.negative].forEach((value, index, list) => {
        if (index % 2 === 0) body.append(el("p", null, `${value}: ${list[index + 1]}`));
      });
    } else {
      const lines = [
        `Questions asked: ${usage.questions_asked}`,
        `Answers returned: ${usage.answers_returned}`,
        `Insufficient responses: ${usage.insufficient_responses}`,
        `Retrieval success: ${usage.retrieval_success_rate == null ? "Not enough data" : `${Math.round(usage.retrieval_success_rate * 100)}%`}`,
        `Median latency: ${formatNumber(usage.median_latency_ms, " ms")}`,
        `Positive feedback: ${usage.positive_feedback}`,
        `Negative feedback: ${usage.negative_feedback}`,
        `Cloud requests: ${usage.cloud_requests}`,
        `Input tokens: ${usage.input_tokens == null ? "Not reported" : usage.input_tokens}`,
        `Output tokens: ${usage.output_tokens == null ? "Not reported" : usage.output_tokens}`,
        `Estimated cost: ${usage.estimated_cost_usd == null ? usage.estimated_cost_note : `$${usage.estimated_cost_usd}`}`,
      ];
      lines.forEach((line) => body.append(el("p", "panel", line)));
      const severity = usage.severity || {};
      const total = (severity.High || 0) + (severity.Medium || 0) + (severity.Low || 0);
      ["High", "Medium", "Low"].forEach((level) => {
        const pct = total ? Math.round((((severity[level] || 0) / total) * 100) / 10) * 10 : 0;
        const wrap = el("div", "panel");
        wrap.append(el("p", null, `${level}: ${severity[level] || 0}`));
        const bar = el("div", "bar");
        bar.append(el("span", `w-${pct}`));
        wrap.append(bar);
        body.append(wrap);
      });
    }
    renderObservability(payload.ai_observability);
    renderEvaluationSummary(await api("/api/evaluation/summary"));
    const evaluation = await api("/api/evaluation");
    const host = document.querySelector("#evaluation-body");
    clear(host);
    const rate = (value) => (value == null ? "n/a" : `${Math.round(value * 100)}%`);
    [
      `Cases passed: ${evaluation.cases_passed} of ${evaluation.cases_run}`,
      `Retrieval hit rate: ${rate(evaluation.retrieval_hit_rate)}`,
      `Answer correctness: ${rate(evaluation.answer_correctness)}`,
      `Citation correctness: ${rate(evaluation.citation_correctness)}`,
      `Abstention success: ${rate(evaluation.abstention_success)}`,
      `Risk precision: ${rate(evaluation.risk_precision)}`,
      `Risk recall: ${rate(evaluation.risk_recall)}`,
      evaluation.faithfulness_note,
      evaluation.estimated_cost_note,
    ].forEach((line) => host.append(el("p", null, line)));
    if (evaluation.failed && evaluation.failed.length) {
      host.append(el("p", "error", `Failed cases: ${evaluation.failed.map((item) => item.id).join(", ")}`));
    }
  } catch (error) {
    setStatus(error.message, true);
  }
}

function renderObservability(metrics) {
  const host = document.querySelector("#observability-body");
  clear(host);
  if (!metrics) {
    host.append(el("p", "muted", "The hosted demo does not call a cloud model and does not log AI events."));
    return;
  }
  const money = (value) => (value == null ? "unknown" : `$${value.toFixed(6)}`);
  [
    `Cloud calls: ${metrics.cloud_calls} (${metrics.cloud_calls_succeeded} succeeded, ${metrics.cloud_errors} failed)`,
    `Fallback events: ${metrics.fallback_events}${metrics.fallbacks_by_class ? ` (connection ${metrics.fallbacks_by_class.connection}, model quality ${metrics.fallbacks_by_class.quality}, policy ${metrics.fallbacks_by_class.policy})` : ""}`,
    `Retrieval methods: ${Object.entries(metrics.retrieval_methods || {}).map(([name, count]) => `${name} ${count}`).join(", ") || "none yet"}`,
    `Estimated paid-tier equivalent cost: ${money(metrics.estimated_paid_tier_cost_usd)}. ${metrics.estimated_cost_note}`,
    `Actual billed cost: unknown. ${metrics.billed_cost_note}`,
  ].forEach((line) => host.append(el("p", null, line)));
  if (metrics.operations.length) {
    const table = document.createElement("table");
    const head = document.createElement("tr");
    ["Provider", "Operation", "Model", "Calls", "Avg latency", "Input tokens", "Output tokens", "Estimate"].forEach((label) => head.append(el("th", null, label)));
    table.append(head);
    metrics.operations.forEach((item) => {
      const row = document.createElement("tr");
      [
        PROVIDER_NAME[item.provider] || item.provider || "—",
        item.operation,
        item.model,
        `${item.succeeded} of ${item.calls}`,
        item.average_latency_ms == null ? "—" : `${Math.round(item.average_latency_ms)} ms`,
        item.input_tokens ?? "not reported",
        item.output_tokens ?? (item.operation.startsWith("embed") ? "n/a" : "not reported"),
        money(item.estimated_cost_usd),
      ].forEach((value) => row.append(el("td", null, String(value))));
      table.append(row);
    });
    host.append(table);
  }
  (metrics.errors || []).forEach((item) => host.append(el("p", "error", `${item.count} × ${item.error}`)));
}

const pct = (metric) => (metric == null || metric.rate == null ? "not measured" : `${Math.round(metric.rate * 100)}% (${metric.passed}/${metric.total})`);

function metricLines(metrics) {
  return [
    `Cases passed: ${metrics.passed} of ${metrics.cases}`,
    `Retrieval hit rate: ${pct(metrics.retrieval_hit_rate)}`,
    `Answer correctness: ${pct(metrics.answer_correctness)}`,
    `Citation correctness: ${pct(metrics.citation_correctness)}`,
    `Faithfulness (automated check): ${pct(metrics.faithfulness)}`,
    `Abstention: ${pct(metrics.abstention)}`,
    `Risk precision: ${pct(metrics.risk_precision)} · recall: ${pct(metrics.risk_recall)}`,
  ];
}

function renderEvaluationSummary(summary) {
  const tests = $("#tests-body");
  clear(tests);
  const run = summary.offline_tests;
  if (!run.available) {
    tests.append(el("p", "muted", run.note));
  } else {
    const names = { offline_deterministic: "Offline deterministic tests", mocked_provider: "Mocked provider tests" };
    Object.entries(run.tests.categories).forEach(([key, bucket]) => {
      tests.append(el("p", bucket.failed ? "error" : null, `${names[key] || key}: ${bucket.passed} passed, ${bucket.failed} failed${bucket.skipped ? `, ${bucket.skipped} skipped` : ""}`));
    });
    tests.append(el("p", null, `Golden set: ${run.golden_set.cases_passed} of ${run.golden_set.cases_run}`));
    tests.append(el("p", "muted", `Saved ${formatWhen(run.finished_at)}.`));
  }

  const datasets = $("#datasets-body");
  clear(datasets);
  summary.offline_datasets.forEach((item) => {
    const card = el("div", "panel");
    card.append(el("h3", null, item.label));
    if (!item.available) {
      card.append(el("p", "muted", item.split === "heldout" ? "Not measured yet." : "No saved run."));
    } else {
      metricLines(item.current).forEach((line) => card.append(el("p", null, line)));
      if (item.first_saved) card.append(el("p", "muted", `First saved run (${formatWhen(item.first_saved_at)}): ${item.first_saved.passed} of ${item.first_saved.cases} passed, risk precision ${pct(item.first_saved.risk_precision)}, recall ${pct(item.first_saved.risk_recall)}.`));
      card.append(el("p", "muted", `Saved ${formatWhen(item.finished_at)}. No model generated these answers.`));
    }
    datasets.append(card);
  });

  const live = $("#live-evaluation-body");
  clear(live);
  const phase3 = summary.live_phase3;
  if (!phase3.available) {
    live.append(el("p", "muted", "No live evaluation has been saved."));
  } else {
    live.append(el("p", "muted", `Saved run from ${formatWhen(phase3.finished_at)} · ${phase3.subset} subset · Google Gemini ${phase3.models.generation} + ${phase3.models.embedding}.`));
    [["live", "Live cloud AI"], ["extractive", "Extractive baseline, same questions"]].forEach(([arm, title]) => {
      const metrics = phase3[arm];
      const card = el("div", "panel");
      card.append(el("h3", null, title));
      metricLines(metrics).forEach((line) => card.append(el("p", null, line)));
      if (arm === "live") {
        [
          `Cloud answers: ${metrics.cloud_answers} · fallbacks: ${metrics.fallbacks} · connection failures: ${metrics.connection_failures}`,
          `Median latency: ${formatNumber(metrics.median_latency_ms, " ms")}`,
          `Tokens: ${metrics.input_tokens ?? "n/a"} in / ${metrics.output_tokens ?? "n/a"} out / ${metrics.embedding_tokens ?? "n/a"} embedding`,
          `Estimated paid-tier equivalent: ${metrics.estimated_cost_usd == null ? "unknown" : `$${metrics.estimated_cost_usd.toFixed(6)}`}. ${phase3.cost_note}`,
        ].forEach((line) => card.append(el("p", null, line)));
      }
      live.append(card);
    });
  }

  const comparison = $("#comparison-body");
  clear(comparison);
  const phase4 = summary.provider_comparison;
  if (!phase4.available) {
    comparison.append(el("p", "muted", "No provider comparison has been saved."));
  } else {
    comparison.append(el("p", "muted", `Saved run from ${formatWhen(phase4.finished_at)} · ${phase4.retrieval} retrieval. ${phase4.note}`));
    const table = document.createElement("table");
    const head = document.createElement("tr");
    ["Provider", "Model", "Quality", "Connection failures", "Fallbacks", "Median latency", "Tokens", "Reported cost"].forEach((label) => head.append(el("th", null, label)));
    table.append(head);
    phase4.providers.forEach((item) => {
      const row = document.createElement("tr");
      [
        PROVIDER_NAME[item.provider] || item.provider,
        item.returned_models.length ? item.returned_models.join(", ") : `${item.requested_model} (requested; never served)`,
        item.quality,
        `${item.connection_failures} of ${item.cases}`,
        `${item.fallbacks} of ${item.cases}`,
        item.median_latency_ms == null ? "—" : `${item.median_latency_ms} ms`,
        item.input_tokens == null ? "—" : `${item.input_tokens} in / ${item.output_tokens} out`,
        item.reported_cost_usd == null ? "not reported" : `$${item.reported_cost_usd}`,
      ].forEach((value) => row.append(el("td", null, String(value))));
      table.append(row);
    });
    comparison.append(table);
  }

  const review = $("#review-body");
  clear(review);
  review.append(el("p", null, summary.faithfulness_note));
  review.append(el("p", null, `Human-reviewed results: ${summary.human_review.note}`));
  review.append(el("p", "muted", summary.note));
}

const $ = (selector) => document.querySelector(selector);

async function renderStudio() {
  if (!state.config.studio_enabled) return;
  if (!ai.providers) {
    try {
      ai.providers = await api("/api/ai/providers");
    } catch (error) {
      setStatus(error.message, true);
      return;
    }
    $("#studio-consent-text").textContent = ai.providers.consent_text;
    $("#studio-key-policy").textContent = ai.providers.key_policy;
    syncStudioProvider();
  }
  renderStudioActive();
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
    setStatus("Tick the consent box first. Nothing was sent.", true);
    return false;
  }
  if (draft.keySource === "user" && !draft.key) {
    setStatus("Enter your API key, or choose the administrator key. Nothing was sent.", true);
    return false;
  }
  return true;
}

function showStudioNote(text, isError = false) {
  const host = $("#studio-results");
  clear(host);
  host.append(el("p", isError ? "error" : "muted", text));
}

async function discoverModels() {
  const draft = studioDraft();
  if (!checkDraft(draft)) return;
  setStatus("Asking the provider for its model list.");
  try {
    const result = await api("/api/ai/models", { method: "POST", headers: headersFor(draft, { withModel: false }) });
    if (result.error) {
      showStudioNote(`Model discovery failed: ${result.error}`, true);
      if (result.failure) $("#studio-results").append(failureCard(result.failure));
      setStatus(result.error, true);
      return;
    }
    setModelOptions(result.models, draft.model);
    invalidateTest();
    showStudioNote(`${result.models.length} models found. ${result.note}`);
    setStatus("");
  } catch (error) {
    showStudioNote(error.message, true);
    setStatus(error.message, true);
  }
}

async function testConnection() {
  const draft = studioDraft();
  if (!checkDraft(draft)) return;
  setStatus("Sending one synthetic test prompt.");
  try {
    const result = await api("/api/ai/test", { method: "POST", headers: headersFor(draft) });
    const host = $("#studio-results");
    clear(host);
    if (!result.ok) {
      invalidateTest();
      host.append(el("p", "error", `Connection test failed: ${result.error}`));
      if (result.failure) host.append(failureCard(result.failure));
      setStatus(result.error, true);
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
    ].forEach((line) => card.append(el("p", null, line)));
    host.append(card);
    setStatus("Connection works. Press Activate to use it for this tab.");
  } catch (error) {
    invalidateTest();
    showStudioNote(error.message, true);
    setStatus(error.message, true);
  }
}

function activateStudio() {
  const draft = studioDraft();
  if (!draft.consent) {
    setStatus("Tick the consent box first.", true);
    return;
  }
  if (ai.testedFingerprint !== fingerprint(draft)) {
    setStatus("Test the connection with these exact settings before activating.", true);
    return;
  }
  ai.session = { ...draft, model: draft.model || providerInfo(draft.provider).default_model || "" };
  ai.extractiveOnly = false;
  // The key now lives only in the session object in memory. Clear the visible field.
  $("#studio-key").value = "";
  invalidateTest();
  refreshModeText();
  renderStudioActive();
  setStatus(`${PROVIDER_NAME[ai.session.provider]} is active for this tab.`);
}

function disconnectStudio() {
  ai.session = null;
  $("#studio-key").value = "";
  invalidateTest();
  refreshModeText();
  renderStudioActive();
  setStatus("Disconnected. The key was removed from this tab's memory.");
}

function renderStudioActive() {
  const host = $("#studio-active");
  clear(host);
  if (ai.session) {
    const session = ai.session;
    host.append(el("h3", null, "Active for this tab"));
    host.append(el("p", null, `${PROVIDER_NAME[session.provider]} · ${session.model || "provider default"} · ${session.keySource === "user" ? "your key, held in memory" : "administrator key from .env"}`));
    host.append(el("p", null, `Retrieval: ${session.retrieval === "semantic" ? "Gemini semantic" : "local lexical"}. Lexical fallback if semantic retrieval fails: ${session.lexicalFallback ? "allowed" : "not allowed"}.`));
    host.append(el("p", "muted", "Reloading the page or pressing Disconnect forgets this session. Other providers are never tried automatically."));
    return;
  }
  if (ai.extractiveOnly) {
    host.append(el("h3", null, "Extractive mode chosen for this tab"));
    host.append(el("p", null, "No cloud provider is called, including the administrator default. Answers are quoted from the document."));
    const resume = el("button", "ghost", "Allow cloud AI again");
    resume.type = "button";
    resume.addEventListener("click", () => {
      ai.extractiveOnly = false;
      refreshModeText();
      renderStudioActive();
      setStatus("Cloud AI is allowed again for this tab. The administrator default or a Studio session applies.");
    });
    host.append(resume);
    return;
  }
  host.append(el("h3", null, "No Studio session"));
  const route = ai.providers && ai.providers.default_route;
  host.append(el("p", null, route && route.enabled
    ? `The administrator default applies: ${PROVIDER_NAME[route.provider]} ${route.requested_model || ""}, ${route.retrieval} retrieval.`
    : "Cloud AI is off in .env, so answers are extractive quotes unless you activate a provider here."));
}

$("#studio-provider").addEventListener("change", syncStudioProvider);
document.querySelectorAll("input[name=studio-key-source]").forEach((radio) => radio.addEventListener("change", syncKeyField));
["#studio-key", "#studio-model", "#studio-retrieval", "#studio-lexical-fallback"].forEach((selector) => {
  $(selector).addEventListener("input", invalidateTest);
  $(selector).addEventListener("change", invalidateTest);
});
$("#studio-form").addEventListener("submit", (event) => event.preventDefault());
$("#studio-discover").addEventListener("click", discoverModels);
$("#studio-test").addEventListener("click", testConnection);
$("#studio-activate").addEventListener("click", activateStudio);
$("#studio-disconnect").addEventListener("click", disconnectStudio);

document.querySelectorAll("[data-screen]").forEach((button) => {
  button.addEventListener("click", () => show(button.dataset.screen));
});

document.querySelectorAll(".document-select").forEach((select) => {
  select.addEventListener("change", () => {
    state.selectedId = select.value;
    state.messages = [];
    state.conversationId = null;
    document.querySelectorAll(".document-select").forEach((other) => { other.value = select.value; });
    if (document.querySelector("#copilot").classList.contains("active")) renderChat();
  });
});

document.querySelector("#chat-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const question = document.querySelector("#question").value.trim();
  if (!question) return;
  askQuestion(question);
});

document.querySelector("#copy-answer").addEventListener("click", async () => {
  if (!state.latestAnswer) {
    setStatus("Ask a question before copying an answer.", true);
    return;
  }
  try {
    await navigator.clipboard.writeText(state.latestAnswer);
    setStatus("Answer copied.");
  } catch (_error) {
    setStatus("Copy is unavailable in this browser. Select the answer text instead.", true);
  }
});

document.querySelector("#upload-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const input = document.querySelector("#file");
  if (!input.files.length) return;
  const body = new FormData();
  body.append("file", input.files[0]);
  setStatus("Processing document.");
  try {
    const payload = await api("/api/documents/upload", { method: "POST", body });
    await refreshDocuments();
    state.selectedId = payload.document.id;
    await previewDocument(payload.document.id);
    setStatus(payload.duplicate ? "This file was already processed. Opened the existing copy." : "Document processed.");
    input.value = "";
  } catch (error) {
    setStatus(error.message, true);
  }
});

document.querySelector("#analyze-button").addEventListener("click", async () => {
  if (!state.selectedId) return;
  setStatus("Extracting clauses.");
  try {
    const payload = await api(`/api/documents/${state.selectedId}/analyze`, { method: "POST", headers: aiHeaders() });
    renderFields(payload.analysis);
    renderRisks(payload.risks);
    if (state.config.mode === "hosted") {
      const session = loadSession();
      session.contracts += 1;
      session.risks += payload.risks.findings.length;
      payload.risks.findings.forEach((finding) => { session.severity[finding.severity] += 1; });
      session.activity.unshift({ label: "Contract review", detail: selectedDocument()?.filename || "", created_at: new Date().toISOString() });
      saveSession(session);
    }
    setStatus(payload.stored ? "Analysis saved in the local database." : "Analysis computed for this request and not stored on the server.");
  } catch (error) {
    setStatus(error.message, true);
  }
});

document.querySelector("#risk-button").addEventListener("click", async () => {
  if (!state.selectedId) return;
  setStatus("Assessing potential risks.");
  try {
    const payload = await api(`/api/documents/${state.selectedId}/risks`);
    renderRisks(payload);
    setStatus("Risk review is a priority list for a person, not a legal conclusion.");
  } catch (error) {
    setStatus(error.message, true);
  }
});

document.querySelector("#reset-demo").addEventListener("click", () => {
  sessionStorage.removeItem("jurisavya.session.v1");
  state.messages = [];
  state.conversationId = null;
  state.latestAnswer = "";
  setStatus("Session demo data was cleared.");
  show("dashboard");
});

async function init() {
  try {
    state.config = await api("/api/config");
    refreshModeText();
    if (state.config.studio_enabled) document.querySelector("#studio-nav").classList.remove("hidden");
    if (!state.config.uploads_enabled) {
      document.querySelectorAll("[data-local-only]").forEach((node) => node.classList.add("hidden"));
      document.querySelector("#hosted-library-note").classList.remove("hidden");
      document.querySelector("#reset-demo").classList.remove("hidden");
    }
    await refreshDocuments();
    if (state.selectedId) previewDocument(state.selectedId);
    show("dashboard");
    setStatus("");
  } catch (error) {
    setStatus(error.message, true);
  }
}

init();
