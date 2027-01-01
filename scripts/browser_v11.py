"""v1.2 browser verification in headless Chrome, reusing the DevTools helpers in browser_acceptance.py.

Scenarios: the public hosted workspace (uploads, synchronized dropdowns, Talk to Document,
Talk to Agent, provider connection and switching, browser memory, desktop and mobile) and local mode.
The server runs with its outbound proxy pointed at a closed local port, so no provider is reachable.
AI responses are mocked at the page's API boundary; the server-side AI path is covered by pytest.

    python scripts/browser_v11.py
"""

from __future__ import annotations

import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from browser_acceptance import CHROME, OVERFLOW, ROOT, Browser, start_server  # noqa: E402

TOKEN = "browser-test-workspace-code-0123456789"
FAKE_KEY = "fake-ui-test-key-0123456789abcdef"
SHOTS = ROOT / "docs" / "screenshots"
NO_EGRESS = {"HTTPS_PROXY": "http://127.0.0.1:9", "HTTP_PROXY": "http://127.0.0.1:9", "NO_PROXY": "127.0.0.1,localhost"}
SYNTHETIC = (
    "SYNTHETIC TEST DOCUMENT. FICTIONAL PARTIES ONLY.\\n"
    "Contract title: Courier Services Agreement\\n"
    "Contracting parties: Lark Couriers LLC and Maple Bakery Co.\\n"
    "Payment terms: The Customer shall pay each invoice within thirty (30) days of receipt.\\n"
    "Governing law: This Agreement is governed by the laws of the State of Vermont.\\n"
    "Limitation of liability: Neither party limits its liability under this Agreement.\\n"
    "Termination: Either party may terminate this Agreement on sixty (60) days written notice.\\n"
)
UPLOAD_JS = """(() => {
  const dt = new DataTransfer();
  dt.items.add(new File(["%s"], "courier-agreement.txt", {type: "text/plain"}));
  const input = document.querySelector("%s");
  input.files = dt.files;
  input.dispatchEvent(new Event("change"));
  return true;
})()"""
SPY = """(() => { if (window.__sent) return true; window.__sent = []; const real = window.fetch;
  window.fetch = (url, options = {}) => { window.__sent.push({url: String(url), headers: options.headers || {}, body: typeof options.body === "string" ? options.body : null}); return real(url, options); };
  return true; })()"""
SCREENS = ["overview", "copilot", "library", "contract", "risk", "studio", "responsible"]
NAV = ["Overview", "Legal Copilot", "Document Library", "Contract Intelligence", "Risk Intelligence", "AI Settings", "Responsible AI"]


def session_id(b: Browser) -> str:
    return b.js("Object.keys(state.sessionDocs)[0] || ''")


def nav(b: Browser, screen: str) -> None:
    b.js(f"show('{screen}')")
    b.cdp.pump(0.3)


def layout_checks(b: Browser, check, label: str) -> None:
    for width, height, mobile in ((1440, 900, False), (390, 844, True)):
        b.viewport(width, height, mobile)
        bad = []
        for screen in SCREENS:
            nav(b, screen)
            if b.js(OVERFLOW) > 1:
                bad.append(screen)
        check(f"{label}: no horizontal overflow at {width}px", not bad, ", ".join(bad))
    b.js("openNav()")
    check(f"{label}: mobile navigation opens", b.wait("document.querySelector('#sidebar').classList.contains('is-open')"))
    b.js("closeNav()")
    b.viewport(1440, 900)


def run_protected(b: Browser, check, shots: dict) -> None:
    b.open()
    html = b.js("document.body.innerHTML")
    labels = b.js("[...document.querySelectorAll('.nav-item')].filter((n) => n.offsetParent).map((n) => n.textContent.trim())")
    check("Sidebar has exactly the seven v1.1 items in order", labels == NAV, str(labels))
    removed = ["portfolio-banner", 'class="disclaimer"', "sidebar-note", "AI Analytics", "Model Benchmarking", "Suggested questions",
               'id="readiness"', 'id="report-links"', "Hosted demo", "Reset demo", "AI Model Studio"]
    removed += ["Clear Workspace", "access-code", "overview-mode", "Workspace access", "Current mode"]
    check("Requested UI items are removed", not [item for item in removed if item in html], str([item for item in removed if item in html]))
    check("Mode pill shows no provider until one is connected", b.js("document.querySelector('#mode-pill').textContent") == "No AI connected")
    check("Upload is available without an access code", b.js("[...document.querySelectorAll('[data-upload-only]')].every((n) => !n.classList.contains('hidden'))"))
    nav(b, "studio")
    check("AI Settings has no access card", b.js("document.querySelector('#access-card') === null && !document.querySelector('#studio-body').classList.contains('hidden')"))
    check("Gemini is the default provider and the operator key is not offered", b.wait("document.querySelector('#studio-provider').value === 'gemini' && document.querySelector('#studio-admin-option').classList.contains('hidden')"))
    check("Charge notice is shown", "charge" in b.js("document.querySelector('#studio-lead').textContent").lower())

    nav(b, "library")
    check("Upload form is visible", b.js("!document.querySelector('#upload-form').classList.contains('hidden')"))
    check("Upload disclosure says the server does not store the file", b.js("document.querySelector('#upload-form .upload-scope').textContent.includes('without being stored on the server')"))
    b.js(UPLOAD_JS % (SYNTHETIC, "#file"))
    check("Synthetic TXT upload is processed", b.wait("Object.keys(state.sessionDocs).length === 1", 20), b.js("document.querySelector('#upload-status').textContent"))
    sid = session_id(b)
    check("Upload is not listed by the server", b.js("fetch('/api/documents').then((r) => r.json()).then((d) => d.documents.every((x) => !x.id.startsWith('session-')))"))
    synced = b.js(f"['#copilot-document', '#contract-document', '#risk-document'].map((s) => document.querySelector(s).value === '{sid}' && [...document.querySelector(s).options].some((o) => o.value === '{sid}'))")
    check("Copilot, Contract, and Risk dropdowns all contain and select the upload", synced == [True, True, True], str(synced))
    check("Library table lists the upload", b.wait("document.querySelector('#document-rows').textContent.includes('courier-agreement.txt')"))
    check("Preview shows the extracted text", b.wait("document.querySelector('#preview pre') && document.querySelector('#preview pre').textContent.includes('Lark Couriers')"))
    shots["v11_library_upload"] = b.shot("v11-library-upload")

    b.js("document.querySelector('#doc-search').value = 'Vermont'; document.querySelector('#doc-search').dispatchEvent(new Event('input'))")
    check("Search matches document text", b.js("document.querySelectorAll('#document-rows tr').length === 1 && document.querySelector('#document-rows').textContent.includes('courier')"))
    b.js("document.querySelector('#doc-search').value = ''; document.querySelector('#doc-filter').value = 'pdf'; document.querySelector('#doc-filter').dispatchEvent(new Event('input'))")
    check("Type filter works", b.js("document.querySelectorAll('#document-rows tr').length === 1 && document.querySelector('#document-rows').textContent.includes('mutual-nda.pdf')"))
    b.js("document.querySelector('#doc-filter').value = 'all'; document.querySelector('#doc-sort').value = 'name'; document.querySelector('#doc-sort').dispatchEvent(new Event('input'))")
    names = b.js("[...document.querySelectorAll('#document-rows tr strong')].map((n) => n.textContent)")
    check("Sort by name works", names == sorted(names, key=str.lower), str(names))

    nav(b, "contract")
    b.js("document.querySelector('#analyze-button').click()")
    check("Contract Intelligence reviews the upload", b.wait("document.querySelector('#contract-results').textContent.includes('Vermont')", 20))
    shots["v11_contract"] = b.shot("v11-contract-upload")
    nav(b, "risk")
    b.js("document.querySelector('#risk-button').click()")
    check("Risk Intelligence assesses the upload", b.wait("document.querySelector('#risk-results').textContent.includes('Risk summary')", 20))

    nav(b, "copilot")
    b.js("setCopilotMode('document')")
    check("Talk to Document and Talk to Agent switches are shown", b.js("[...document.querySelectorAll('[data-copilot-mode]')].every((n) => !n.classList.contains('hidden'))"))
    b.js("document.querySelector('#question').value = 'What are the payment terms?'; document.querySelector('#chat-form').requestSubmit()")
    check("Talk to Document answers from the upload with a citation", b.wait("document.querySelector('#chat-log').textContent.includes('thirty (30) days') && document.querySelectorAll('#chat-log .citation').length > 0", 20))
    check("Extractive answer is labeled", b.js("document.querySelector('#chat-log').textContent.includes('Extractive answer')"))
    b.js("setCopilotMode('knowledge')")
    check("Talk to Agent hides the document selector", b.js("document.querySelector('#copilot-document-block').classList.contains('hidden')"))
    b.js("document.querySelector('#question').value = 'What is indemnification?'; document.querySelector('#chat-form').requestSubmit()")
    check("Talk to Agent without a provider points to AI Settings", b.wait("[...document.querySelectorAll('#chat-log button')].some((n) => n.textContent === 'Open AI Settings')", 15))
    b.js("setCopilotMode('document')")
    check("Document thread is kept when switching modes", b.js("document.querySelector('#chat-log').textContent.includes('thirty (30) days')"))

    # Provider connection. Responses are mocked at the page boundary; nothing reaches a provider.
    b.js(SPY)
    b.mock({"/api/ai/test": {"ok": True, "provider": "openrouter", "key_source": "user", "requested_model": "openrouter/free",
                             "returned_model": "mock/free-model", "input_tokens": 5, "output_tokens": 2, "latency_ms": 12, "note": "Mocked."}})
    nav(b, "studio")
    b.js("document.querySelector('#studio-provider').value = 'openrouter'; syncStudioProvider();")
    b.js(f"document.querySelector('#studio-key-user').checked = true; syncKeyField(); document.querySelector('#studio-key').value = '{FAKE_KEY}';")
    b.js("document.querySelector('#studio-test').click()")
    check("Test connection needs consent first", b.wait("document.querySelector('#status').textContent.includes('consent')"))
    b.js("document.querySelector('#studio-consent').checked = true; document.querySelector('#studio-test').click()")
    check("Connection test succeeds (mocked)", b.wait("!document.querySelector('#studio-activate').disabled", 10))
    b.js("document.querySelector('#studio-activate').click()")
    check("Provider connects and the key field is cleared", b.wait("ai.session && ai.session.provider === 'openrouter' && document.querySelector('#studio-key').value === ''"))
    check("Mode pill shows the connected provider", b.js("document.querySelector('#mode-pill').textContent") == "OpenRouter connected")
    b.js("document.querySelector('#studio-provider').value = 'gemini'; syncStudioProvider();")
    b.js(f"document.querySelector('#studio-key').value = '{FAKE_KEY}'; document.querySelector('#studio-consent').checked = true; document.querySelector('#studio-test').click()")
    check("Gemini connection test succeeds (mocked)", b.wait("!document.querySelector('#studio-activate').disabled", 10))
    b.js("document.querySelector('#studio-activate').click()")
    check("Gemini is connected beside OpenRouter", b.wait("ai.connections.gemini && ai.connections.openrouter"))
    nav(b, "copilot")
    check("Composer lists both connected providers", b.js("[...document.querySelector('#composer-provider').options].map((o) => o.value).sort().join()") == "gemini,openrouter")
    b.js("document.querySelector('#composer-provider').value = 'openrouter'; document.querySelector('#composer-provider').dispatchEvent(new Event('change'))")
    check("Composer switches the active provider", b.wait("ai.session.provider === 'openrouter' && document.querySelector('#mode-pill').textContent === 'OpenRouter connected'"))
    b.js("document.querySelector('#composer-provider').value = 'gemini'; document.querySelector('#composer-provider').dispatchEvent(new Event('change'))")
    check("Composer switches back to Gemini", b.wait("ai.session.provider === 'gemini' && document.querySelector('#mode-pill').textContent === 'Google Gemini connected'"))
    test_call = b.js("window.__sent.find((c) => c.url.includes('/api/ai/test'))")
    check("Connection test sent the key and consent, and no access code", bool(test_call) and test_call["headers"].get("X-AI-Key") == FAKE_KEY
          and test_call["headers"].get("X-AI-Consent") == "granted" and "X-Workspace-Token" not in (test_call["headers"] or {}))
    shots["v11_ai_settings"] = b.shot("v11-ai-settings")

    agent_reply = {"answer": "Indemnification is a promise by one party to cover certain losses of the other.", "abstained": False, "mode_label": "general_knowledge",
                   "scope_label": "General legal information. Not derived from your documents. Not legal advice.", "citations": [], "retrieval": "none",
                   "generation_provider": "openrouter", "requested_model": "openrouter/free", "generation_model": "mock/free-model", "latency_ms": 20,
                   "message_id": "m1", "conversation_id": None, "persisted": False, "ai_usage": {"cloud_calls": 1},
                   "messages": [{"role": "user", "content": "What is indemnification?"}, {"id": "m1", "role": "assistant", "content": "Indemnification is a promise by one party to cover certain losses of the other.", "citations": [], "abstained": False, "mode_label": "general_knowledge"}]}
    b.mock({"/api/knowledge": agent_reply})
    nav(b, "copilot")
    b.js("setCopilotMode('knowledge'); document.querySelector('#clear-chat').click()")
    b.js("document.querySelector('#question').value = 'What is indemnification?'; document.querySelector('#chat-form').requestSubmit()")
    check("Talk to Agent shows the agent reply labeled general information", b.wait("document.querySelector('#chat-log').textContent.includes('General legal information')", 10))
    b.js("document.querySelector('#question').value = 'What about the other party?'; document.querySelector('#chat-form').requestSubmit()")
    b.wait("window.__sent.filter((c) => c.url.includes('/api/knowledge')).length >= 2", 10)
    follow = json.loads(b.js("window.__sent.filter((c) => c.url.includes('/api/knowledge')).pop().body"))
    check("Follow-up sends conversation history", [turn["role"] for turn in follow["history"]] == ["user", "assistant"] and follow["question"] == "What about the other party?", json.dumps(follow)[:200])
    check("Talk to Agent never sends document content", "document" not in follow and "document_id" not in follow and "Lark Couriers" not in json.dumps(follow))
    shots["v11_talk_to_agent"] = b.shot("v11-talk-to-agent")

    fallback = {"answer": "The Customer shall pay each invoice within thirty (30) days of receipt.", "abstained": False, "mode_label": "extractive_fallback",
                "retrieval": "lexical", "generation_provider": "openrouter", "requested_model": "openrouter/free", "latency_ms": 30, "message_id": "m2",
                "citations": [{"location": "Paragraph 4", "excerpt": "The Customer shall pay each invoice within thirty (30) days of receipt."}],
                "failure": {"kind": "provider_unavailable", "class": "connection", "title": "Provider unavailable", "detail": "The provider returned 503.",
                            "recovery": [{"id": "change_provider", "label": "Change provider"}, {"id": "continue_extractive", "label": "Continue with extractive answers"}]},
                "conversation_id": None, "persisted": False, "ai_usage": {"cloud_calls": 1},
                "messages": [{"role": "user", "content": "What are the payment terms?"}, {"id": "m2", "role": "assistant", "content": "The Customer shall pay each invoice within thirty (30) days of receipt.", "mode_label": "extractive_fallback", "citations": [{"location": "Paragraph 4", "excerpt": "The Customer shall pay each invoice within thirty (30) days of receipt."}]}]}
    b.mock({"/api/session/chat": fallback})
    b.js("setCopilotMode('document'); document.querySelector('#clear-chat').click()")
    b.js("document.querySelector('#question').value = 'What are the payment terms?'; document.querySelector('#chat-form').requestSubmit()")
    check("Provider failure shows extractive fallback and recovery actions", b.wait("document.querySelector('#chat-log').textContent.includes('Extractive fallback') && document.querySelector('#chat-log').textContent.includes('Change provider')", 10))
    doc_call = json.loads(b.js("window.__sent.filter((c) => c.url.includes('/api/session/chat')).pop().body"))
    check("Talk to Document sends only the selected upload", doc_call["document"]["id"] == sid and doc_call["document"]["chunks"])
    b.unmock()
    b.js("[...document.querySelectorAll('#chat-log button')].find((n) => n.textContent.startsWith('Continue with extractive')).click()")
    check("Continue with extractive disconnects cloud AI for the tab", b.wait("ai.session === null && ai.extractiveOnly === true"))
    storage = b.js("JSON.stringify(Object.assign({}, localStorage)) + JSON.stringify(Object.assign({}, sessionStorage)) + document.cookie + location.href")
    check("Key and document text are not in web storage, cookies, or the URL", FAKE_KEY not in storage and TOKEN not in storage and "Lark Couriers" not in storage)
    b.js("allowMemory()")
    b.wait("memory.consent === true", 10)
    b.open()
    check("Refresh restores the upload and forgets the API key", b.wait("Object.keys(state.sessionDocs).length === 1 && !ai.session", 15))
    dump = b.js("""new Promise((resolve) => { const req = indexedDB.open('jurisavya'); req.onsuccess = () => { const db = req.result; const tx = db.transaction(['kv','documents','threads'], 'readonly'); const out = {}; let left = 3; for (const name of ['kv','documents','threads']) { const get = tx.objectStore(name).getAll(); get.onsuccess = () => { out[name] = get.result; if (--left === 0) resolve(JSON.stringify(out)); }; } }; })""")
    check("Browser memory keeps the document and not the API key", isinstance(dump, str) and "Lark Couriers" in dump and FAKE_KEY not in dump and "apiKey" not in dump and "X-AI-Key" not in dump)
    nav(b, "copilot")
    b.js("setCopilotMode('document')")
    check("Restored document is selected", b.js("Object.keys(state.sessionDocs).includes(document.querySelector('#copilot-document').value)"))
    check("Restored Talk to Document conversation is shown", "thirty (30) days" in b.js("document.querySelector('#chat-log').textContent"))
    b.js("document.querySelector('#clear-chat').click()")
    check("Delete conversation clears that thread and keeps the document", b.wait("!document.querySelector('#chat-log').textContent.includes('thirty (30) days') && Object.keys(state.sessionDocs).length === 1"))

    layout_checks(b, check, "Hosted workspace")
    b.viewport(390, 844, True)
    nav(b, "copilot")
    shots["v11_copilot_mobile"] = b.shot("v11-copilot-mobile", full=False)
    b.viewport(1440, 900)

    # Isolation: a fresh browser profile sees nothing from this tab.
    other = Browser(CHROME, b.base, SHOTS)
    try:
        other.open()
        check("Second browser does not see this browser's upload", other.js("Object.keys(state.sessionDocs).length === 0 && !document.body.textContent.includes('courier-agreement')"))
        listed = other.js(f"fetch('/api/documents').then((r) => r.json()).then((d) => d.documents.some((x) => x.id === '{sid}'))")
        check("The server does not keep the uploaded document", listed is False, str(listed))
    finally:
        other.close()

    nav(b, "library")
    b.js("document.querySelector('[aria-label=\"Delete courier-agreement.txt\"]').click()")
    b.wait("document.querySelector('#confirm-dialog').open")
    b.js("document.querySelector('#confirm-ok').click()")
    check("Delete document removes that upload and its conversation", b.wait("Object.keys(state.sessionDocs).length === 0", 10))
    nav(b, "studio")
    b.js("document.querySelector('#memory-wipe').click()")
    b.wait("document.querySelector('#confirm-dialog').open")
    b.js("document.querySelector('#confirm-ok').click()")
    check("Remove saved browser data deletes the upload", b.wait("Object.keys(state.sessionDocs).length === 0 && memory.consent === false", 10))
    b.open()
    check("Refresh after removal does not restore the upload or a key", b.js("Object.keys(state.sessionDocs).length === 0 && !ai.session"))
    shots["v11_overview"] = b.shot("v11-overview")


def run_public(b: Browser, check, shots: dict) -> None:
    b.open()
    check("Public: AI Settings is available", b.js("!document.querySelector('#studio-nav').classList.contains('hidden')"))
    check("Public: uploads are available", b.js("[...document.querySelectorAll('[data-upload-only]')].every((n) => !n.classList.contains('hidden'))"))
    check("Public: Talk to Agent is available", b.js("!document.querySelector('[data-copilot-mode=knowledge]').classList.contains('hidden')"))
    check("Public: mode pill shows no connected provider", b.js("document.querySelector('#mode-pill').textContent") == "No AI connected")
    check("Public: Connect AI is shown before a provider is connected", b.js("document.querySelector('#composer-connect') && !document.querySelector('#composer-connect').classList.contains('hidden')"))
    nav(b, "contract")
    b.js("document.querySelector('#analyze-button').click()")
    check("Public: bundled example can be reviewed", b.wait("document.querySelector('#contract-results').textContent.includes('Contract provisions')", 20))
    layout_checks(b, check, "Public")


def run_local(b: Browser, check, shots: dict) -> None:
    b.open()
    check("Local: mode pill is accurate", b.js("document.querySelector('#mode-pill').textContent") == "No AI connected")
    check("Local: AI Settings visible without an access card", b.js("!document.querySelector('#studio-nav').classList.contains('hidden') && document.querySelector('#access-card') === null"))
    nav(b, "library")
    b.js(UPLOAD_JS % (SYNTHETIC, "#file"))
    check("Local: upload is stored and selected everywhere", b.wait("state.documents.some((d) => d.filename === 'courier-agreement.txt' && d.source === 'upload') && document.querySelector('#risk-document').value === state.selectedId && document.querySelector('#copilot-document').selectedOptions[0].text === 'courier-agreement.txt'", 20))


def main() -> int:
    results: list[dict] = []
    shots: dict[str, str] = {}
    console: list[str] = []
    with tempfile.TemporaryDirectory(prefix="jurisavya-v11-") as tmp:
        for mode, overrides, runner in (
            ("protected", {"VERCEL": "1", "WORKSPACE_ACCESS_TOKEN": TOKEN, "HOSTED_ADMIN_AI_ENABLED": "true",
                           "OPENROUTER_API_KEY": "fake-operator-key-never-called", "GEMINI_API_KEY": "fake-operator-gemini-key"}, run_protected),
            ("public", {"VERCEL": "1", "WORKSPACE_ACCESS_TOKEN": "", "OPENROUTER_API_KEY": "fake-operator-key"}, run_public),
            ("local", {"WORKSPACE_ACCESS_TOKEN": "", "SEED_SAMPLES": "true"}, run_local),
        ):
            server, base = start_server({**NO_EGRESS, **overrides}, Path(tmp))
            browser = Browser(CHROME, base, SHOTS)

            def check(name: str, ok: bool, detail: str = "", mode=mode) -> None:
                results.append({"check": f"{mode}: {name}", "passed": bool(ok), "detail": detail})

            try:
                runner(browser, check, shots)
            except Exception as exc:  # noqa: BLE001
                results.append({"check": f"{mode}: scenario completed", "passed": False, "detail": repr(exc)})
            finally:
                console += [f"[{mode}] {line}" for line in browser.console]
                browser.close()
                server.terminate()
                server.wait(10)
    # The wrong-code and no-provider steps return 401/400 on purpose; Chrome logs them as resource errors.
    console = [line for line in console if "status of 401" not in line and "status of 400" not in line and "status of 404" not in line]
    results.append({"check": "No JavaScript errors or CSP violations", "passed": not console, "detail": "; ".join(console[:8])})
    passed = sum(item["passed"] for item in results)
    out = ROOT / "evaluation" / "results" / "browser_v11_latest.json"
    out.write_text(json.dumps({"finished_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "passed": passed,
                               "total": len(results), "checks": results, "screenshots": shots, "console_errors": console}, indent=2))
    for item in results:
        print(f"{'PASS' if item['passed'] else 'FAIL'}  {item['check']}{('  — ' + item['detail']) if item['detail'] and not item['passed'] else ''}")
    print(f"\n{passed}/{len(results)} checks passed.")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
