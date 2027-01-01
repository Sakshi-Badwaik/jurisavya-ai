"""Browser acceptance checks driven through the Chrome DevTools Protocol, with no extra dependencies.

It starts its own app server on a free port with a temporary database (the bundled fictional samples
only), launches the locally installed Google Chrome headless with a throwaway profile, clicks through
every screen, and records console errors, failed requests, layout overflow, keyboard focus, contrast,
and screenshots. Provider failures are simulated by intercepting the page's own API requests with
mocked responses, so no provider is contacted. Nothing else on the machine is stopped or changed.

    python scripts/browser_acceptance.py [--chrome PATH] [--screenshots docs/screenshots]
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
FAKE_KEY = "fake-ui-test-key-0123456789abcdef"
SYNTHETIC_TXT = (
    "SYNTHETIC EVALUATION DOCUMENT. NOT A REAL CONTRACT. FICTIONAL PARTIES ONLY.\n"
    "Contract title: Courier Services Agreement\n"
    "Contracting parties: Lark Couriers LLC and Maple Bakery Co.\n"
    "The Customer shall pay each invoice within thirty (30) days of receipt.\n"
    "The governing law is the State of Vermont.\n"
)


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class CDP:
    """A minimal WebSocket client for one DevTools page target."""

    def __init__(self, ws_url: str) -> None:
        host_port, path = ws_url[len("ws://"):].split("/", 1)
        host, port = host_port.split(":")
        self.sock = socket.create_connection((host, int(port)), timeout=60)
        key = base64.b64encode(os.urandom(16)).decode()
        request = (
            f"GET /{path} HTTP/1.1\r\nHost: {host_port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
        )
        self.sock.sendall(request.encode())
        response = b""
        while b"\r\n\r\n" not in response:
            response += self.sock.recv(4096)
        if b" 101 " not in response.split(b"\r\n", 1)[0]:
            raise RuntimeError("DevTools WebSocket handshake failed.")
        self.buffer = response.split(b"\r\n\r\n", 1)[1]
        self.next_id = 0
        self.events: list[dict] = []
        self.responses: dict[int, dict] = {}
        self.handlers = []

    def _read(self, count: int) -> bytes:
        while len(self.buffer) < count:
            chunk = self.sock.recv(1 << 20)
            if not chunk:
                raise RuntimeError("DevTools connection closed.")
            self.buffer += chunk
        data, self.buffer = self.buffer[:count], self.buffer[count:]
        return data

    def _frame(self) -> tuple[int, bytes]:
        first, second = self._read(2)
        length = second & 0x7F
        if length == 126:
            length = struct.unpack(">H", self._read(2))[0]
        elif length == 127:
            length = struct.unpack(">Q", self._read(8))[0]
        mask = self._read(4) if second & 0x80 else None
        payload = self._read(length)
        if mask:
            payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        return first, payload

    def _message(self) -> dict:
        parts = []
        while True:
            first, payload = self._frame()
            opcode = first & 0x0F
            if opcode == 0x9:
                continue
            parts.append(payload)
            if first & 0x80:
                return json.loads(b"".join(parts))

    def post(self, method: str, params: dict | None = None) -> int:
        """Send a command without waiting; its response is stored when it arrives."""
        self.next_id += 1
        message_id = self.next_id
        data = json.dumps({"id": message_id, "method": method, "params": params or {}}).encode()
        header = bytearray([0x81])
        if len(data) < 126:
            header.append(0x80 | len(data))
        elif len(data) < 1 << 16:
            header.append(0x80 | 126)
            header += struct.pack(">H", len(data))
        else:
            header.append(0x80 | 127)
            header += struct.pack(">Q", len(data))
        mask = os.urandom(4)
        self.sock.sendall(bytes(header) + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))
        return message_id

    def send(self, method: str, params: dict | None = None, timeout: float = 60) -> dict:
        message_id = self.post(method, params)
        deadline = time.time() + timeout
        while time.time() < deadline:
            if message_id in self.responses:
                message = self.responses.pop(message_id)
                if "error" in message:
                    raise RuntimeError(f"{method}: {message['error']}")
                return message.get("result", {})
            self._dispatch(self._message())
        raise TimeoutError(method)

    def _dispatch(self, message: dict) -> None:
        if "id" in message:
            self.responses[message["id"]] = message
            return
        self.events.append(message)
        for handler in self.handlers:
            handler(self, message)

    def pump(self, seconds: float) -> None:
        self.sock.settimeout(0.2)
        end = time.time() + seconds
        try:
            while time.time() < end:
                try:
                    self._dispatch(self._message())
                except (socket.timeout, TimeoutError):
                    continue
        finally:
            self.sock.settimeout(60)


class Browser:
    def __init__(self, chrome: str, base: str, shots: Path) -> None:
        self.base = base
        self.shots = shots
        self.port = free_port()
        self.profile = tempfile.mkdtemp(prefix="jurisavya-chrome-")
        self.proc = subprocess.Popen(
            [chrome, "--headless=new", f"--remote-debugging-port={self.port}", f"--user-data-dir={self.profile}",
             "--no-first-run", "--no-default-browser-check", "--disable-extensions", "--hide-scrollbars",
             "--disable-background-networking", "--window-size=1440,900", "about:blank"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        for _ in range(100):
            try:
                targets = json.load(urllib.request.urlopen(f"http://127.0.0.1:{self.port}/json/list", timeout=1))
                page = next(t for t in targets if t["type"] == "page")
                break
            except Exception:
                time.sleep(0.2)
        else:
            raise RuntimeError("Chrome did not start.")
        self.cdp = CDP(page["webSocketDebuggerUrl"])
        self.console: list[str] = []
        self.failed_requests: list[str] = []
        self.requests: list[dict] = []
        self.mocks: dict[str, dict] = {}
        self.cdp.handlers.append(self._on_event)
        for domain in ("Page", "Runtime", "Log", "Network"):
            self.cdp.send(f"{domain}.enable")

    def _on_event(self, cdp: CDP, message: dict) -> None:
        method, params = message.get("method"), message.get("params", {})
        if method == "Runtime.consoleAPICalled" and params.get("type") in ("error", "assert"):
            self.console.append(" ".join(str(arg.get("value", arg.get("description", ""))) for arg in params.get("args", [])))
        elif method == "Runtime.exceptionThrown":
            details = params.get("exceptionDetails", {})
            self.console.append(f"Uncaught: {details.get('exception', {}).get('description') or details.get('text')}")
        elif method == "Log.entryAdded" and params.get("entry", {}).get("level") == "error":
            self.console.append(f"{params['entry'].get('source')}: {params['entry'].get('text')}")
        elif method == "Network.requestWillBeSent":
            request = params.get("request", {})
            frames = params.get("initiator", {}).get("stack", {}).get("callFrames", [])
            self.requests.append({"id": params.get("requestId"), "url": request.get("url"), "headers": request.get("headers", {}),
                                  "method": request.get("method"), "caller": " < ".join(f["functionName"] or "anonymous" for f in frames[:4])})
        elif method == "Network.responseReceived":
            response = params.get("response", {})
            if response.get("status", 200) >= 400 and not response.get("url", "").endswith("/api/documents/upload"):
                origin = next((r for r in self.requests if r["id"] == params.get("requestId")), {})
                self.failed_requests.append(f"{response.get('status')} {origin.get('method', '')} {response.get('url')} (from {origin.get('caller') or 'page'})")
        elif method == "Network.loadingFailed" and not params.get("canceled"):
            self.failed_requests.append(f"failed {params.get('errorText')} {params.get('type')}")
        elif method == "Fetch.requestPaused":
            url = params["request"]["url"]
            mock = next((body for pattern, body in self.mocks.items() if pattern in url), None)
            if mock is None:
                cdp.post("Fetch.continueRequest", {"requestId": params["requestId"]})
            else:
                body = base64.b64encode(json.dumps(mock).encode()).decode()
                cdp.post("Fetch.fulfillRequest", {
                    "requestId": params["requestId"], "responseCode": 200,
                    "responseHeaders": [{"name": "Content-Type", "value": "application/json"}], "body": body,
                })

    def mock(self, patterns: dict[str, dict]) -> None:
        self.mocks = patterns
        self.cdp.send("Fetch.enable", {"patterns": [{"urlPattern": f"*{pattern}*"} for pattern in patterns]})

    def unmock(self) -> None:
        self.mocks = {}
        self.cdp.send("Fetch.disable")

    def js(self, expression: str, timeout: float = 30):
        result = self.cdp.send("Runtime.evaluate", {"expression": expression, "awaitPromise": True, "returnByValue": True}, timeout)
        if "exceptionDetails" in result:
            raise RuntimeError(f"JS failed: {result['exceptionDetails'].get('exception', {}).get('description')}")
        return result.get("result", {}).get("value")

    def wait(self, expression: str, timeout: float = 15) -> bool:
        end = time.time() + timeout
        while time.time() < end:
            if self.js(f"Boolean({expression})"):
                return True
            self.cdp.pump(0.15)
        return False

    def open(self, path: str = "/") -> None:
        self.cdp.send("Page.navigate", {"url": self.base + path})
        self.wait("document.readyState === 'complete' && document.querySelector('#mode-pill') && !document.querySelector('#mode-pill').textContent.includes('Loading')", 20)

    def viewport(self, width: int, height: int, mobile: bool = False) -> None:
        self.cdp.send("Emulation.setDeviceMetricsOverride", {"width": width, "height": height, "deviceScaleFactor": 1, "mobile": mobile})

    def shot(self, name: str, full: bool = True) -> str:
        self.cdp.pump(0.4)
        params = {"format": "png", "captureBeyondViewport": full}
        if full:
            size = self.js("({w: document.documentElement.clientWidth, h: Math.min(document.documentElement.scrollHeight, 4200)})")
            params["clip"] = {"x": 0, "y": 0, "width": size["w"], "height": size["h"], "scale": 1}
        data = self.cdp.send("Page.captureScreenshot", params)["data"]
        path = self.shots / f"{name}.png"
        path.write_bytes(base64.b64decode(data))
        return str(path.relative_to(ROOT))

    def key(self, key: str, code: str, key_code: int, shift: bool = False) -> None:
        modifiers = 8 if shift else 0
        for kind in ("rawKeyDown", "keyUp"):
            self.cdp.send("Input.dispatchKeyEvent", {"type": kind, "key": key, "code": code, "windowsVirtualKeyCode": key_code, "modifiers": modifiers})

    def close(self) -> None:
        try:
            self.cdp.sock.close()
        finally:
            self.proc.terminate()
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
            shutil.rmtree(self.profile, ignore_errors=True)


def start_server(env_overrides: dict, tmp: Path) -> tuple[subprocess.Popen, str]:
    port = free_port()
    env = {**os.environ, "APP_MODE": "local", "VERCEL": "", "AI_ENABLED": "false", "HOSTED_BYOK_ENABLED": "", "SEED_SAMPLES": "true",
           "DATABASE_PATH": str(tmp / f"browser-{port}.db"), **env_overrides}
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app:app", "--port", str(port), "--log-level", "warning"],
        cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    base = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            urllib.request.urlopen(base + "/api/health", timeout=1)
            return proc, base
        except Exception:
            time.sleep(0.2)
    proc.terminate()
    raise RuntimeError("The app server did not start.")


OVERFLOW = "document.documentElement.scrollWidth - document.documentElement.clientWidth"
WIDEST = ("[...document.querySelectorAll('.screen.active *')].filter((n) => n.getBoundingClientRect().right > innerWidth + 1 && !n.closest('.table-wrap'))"
          ".slice(-3).map((n) => `${n.tagName.toLowerCase()}.${n.className}#${n.id} ${Math.round(n.getBoundingClientRect().width)}px`)")
CONTRAST = r"""
(() => {
  const parse = (c) => (c.match(/[\d.]+/g) || []).map(Number);
  const lum = ([r, g, b]) => { const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }; return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b); };
  const bg = (node) => { while (node) { const c = parse(getComputedStyle(node).backgroundColor); if (c.length === 3 || (c.length === 4 && c[3] > 0.9)) return c.slice(0, 3); node = node.parentElement; } return [255, 255, 255]; };
  const bad = [];
  document.querySelectorAll('.screen.active *, .topbar *, .sidebar *, .disclaimer, .walkthrough *').forEach((node) => {
    const text = [...node.childNodes].filter((n) => n.nodeType === 3 && n.textContent.trim()).map((n) => n.textContent.trim()).join(' ');
    if (!text || !node.offsetParent) return;
    const style = getComputedStyle(node);
    const fg = parse(style.color).slice(0, 3);
    const a = lum(fg), b = lum(bg(node));
    const ratio = (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
    const large = parseFloat(style.fontSize) >= 24 || (parseFloat(style.fontSize) >= 18.66 && Number(style.fontWeight) >= 700);
    if (ratio < (large ? 3 : 4.5)) bad.push(`${ratio.toFixed(2)} ${node.tagName.toLowerCase()}.${node.className}: ${text.slice(0, 40)}`);
  });
  return bad.slice(0, 20);
})()
"""


def run_local(browser: Browser, results: list, shots: dict) -> None:
    def check(name: str, ok: bool, detail: str = "") -> None:
        results.append({"check": name, "passed": bool(ok), "detail": detail})

    b = browser
    b.viewport(1440, 900)
    b.open()
    check("Overview loads with KPIs", b.wait("document.querySelectorAll('#kpi-grid .kpi').length >= 6"))
    check("Navigation has two groups and nine items", b.js("document.querySelectorAll('.nav-group').length === 2 && document.querySelectorAll('.nav-item').length === 9"))
    check("Mode label is consistent", b.js("document.querySelector('#mode-pill').title === document.querySelector('#overview-mode').textContent"),
          b.js("document.querySelector('#overview-mode').textContent"))
    check("Onboarding shown on first visit", b.js("!document.querySelector('#onboarding').classList.contains('hidden')"))
    check("Readiness lists Gemini and OpenRouter", b.wait("document.querySelector('#readiness').textContent.includes('OpenRouter') && document.querySelector('#readiness').textContent.includes('Previously live validated')"))
    check("Report links labeled with dataset and date", b.wait("document.querySelectorAll('#report-links li').length >= 4"))
    shots["overview_desktop"] = b.shot("overview-desktop")

    for screen in ("overview", "copilot", "library", "contract", "risk", "analytics", "benchmarks", "studio", "responsible"):
        b.js(f"document.querySelector('.nav-item[data-screen={screen}]').click()")
        b.cdp.pump(0.3)
        ok = b.js(f"document.getElementById('{screen}').classList.contains('active') && document.querySelector('.nav-item[data-screen={screen}]').getAttribute('aria-current') === 'page'")
        check(f"Navigation opens {screen}", ok)
    contrast = []
    for screen in ("overview", "copilot", "library", "benchmarks", "studio", "responsible"):
        b.js(f"document.querySelector('.nav-item[data-screen={screen}]').click()")
        b.cdp.pump(0.6)
        contrast += b.js(CONTRAST) or []
    check("Text contrast meets WCAG AA on sampled screens", not contrast, "; ".join(contrast[:5]))

    b.js("document.querySelector('.nav-item[data-screen=overview]').click()")
    b.js("document.querySelector('#onboarding-dismiss').click()")
    stored = b.js("JSON.stringify(Object.assign({}, localStorage))")
    check("Onboarding dismissal stores only a flag", stored == json.dumps({"jurisavya.onboarding.v1": "dismissed"}).replace(" ", ""), stored)
    b.open()
    check("Dismissal persists after reload", b.js("document.querySelector('#onboarding').classList.contains('hidden')"))
    b.js("document.querySelector('#guide-button').click()")
    check("Guide reopens onboarding", b.js("!document.querySelector('#onboarding').classList.contains('hidden')"))

    b.js("document.querySelector('#walkthrough-start').click()")
    check("Walkthrough step 1 previews the sample", b.wait("document.querySelector('#library').classList.contains('active') && document.querySelector('#preview pre') && document.querySelector('#walkthrough').textContent.includes('Step 1 of 5')"))
    b.js("[...document.querySelectorAll('#walkthrough button')].find((n) => n.textContent === 'Next').click()")
    check("Walkthrough step 2 fills a question", b.wait("document.querySelector('#copilot').classList.contains('active') && document.querySelector('#question').value.length > 5"))
    b.js("document.querySelector('#ask-button').click()")
    check("Walkthrough advances after the answer", b.wait("document.querySelector('#walkthrough').textContent.includes('Step 3 of 5')", 20))
    check("Answer shows citations", b.wait("document.querySelectorAll('#chat-log details.citation').length >= 1"))
    toggled = b.js("(() => { const d = document.querySelector('#chat-log details.citation'); const before = d.open;"
                   " d.querySelector('summary').click(); const after = d.open; d.querySelector('summary').click(); return before !== after && d.open === before; })()")
    check("Citation card expands and collapses", toggled)
    check("Answer labeled Extractive answer", b.js("document.querySelector('#chat-log').textContent.includes('Extractive answer')"))
    shots["copilot_desktop"] = b.shot("copilot-desktop")
    b.js("[...document.querySelectorAll('#walkthrough button')].find((n) => n.textContent === 'Exit walkthrough').click()")

    b.js("document.querySelector('#question').value = 'What is the favourite colour of the chief executive?'; document.querySelector('#chat-form').requestSubmit()")
    check("Unsupported question shows Insufficient evidence", b.wait("document.querySelector('#chat-log').textContent.includes('Insufficient evidence')", 20))
    check("Suggested questions are present", b.js("document.querySelectorAll('#suggestions .chip').length >= 3"))

    # Library: drag-and-drop upload, duplicate, search, delete with confirmation
    b.js("document.querySelector('.nav-item[data-screen=library]').click()")
    drop = (
        "(() => { const dt = new DataTransfer(); dt.items.add(new File([%s], 'courier-services.txt', {type: 'text/plain'}));"
        " document.querySelector('#dropzone').dispatchEvent(new DragEvent('drop', {dataTransfer: dt, bubbles: true, cancelable: true})); })()"
        % json.dumps(SYNTHETIC_TXT)
    )
    b.js(drop)
    check("Drag-and-drop upload processes a synthetic file", b.wait("document.querySelector('#upload-status').textContent.includes('processed')", 20),
          b.js("document.querySelector('#upload-status').textContent"))
    check("Uploaded document is labeled Uploaded", b.wait("[...document.querySelectorAll('#document-rows tr')].some((r) => r.textContent.includes('courier-services.txt') && r.textContent.includes('Uploaded'))"))
    b.js(drop)
    check("Duplicate upload is reported", b.wait("document.querySelector('#upload-status').textContent.includes('matches a document already')", 20))
    b.js("{ const s = document.querySelector('#doc-search'); s.value = 'courier'; s.dispatchEvent(new Event('input')) }")
    check("Search filters the table", b.js("document.querySelectorAll('#document-rows tr').length === 1"))
    shots["library_desktop"] = b.shot("library-desktop")
    b.js("{ const s = document.querySelector('#doc-search'); s.value = ''; s.dispatchEvent(new Event('input')) }")
    b.js("{ const f = document.querySelector('#doc-sort'); f.value = 'name'; f.dispatchEvent(new Event('input')) }")
    check("Sort by name works", b.js("(() => { const names = [...document.querySelectorAll('#document-rows strong')].map((n) => n.textContent); return names.join() === [...names].sort((a, b) => a.localeCompare(b)).join(); })()"))
    b.js("[...document.querySelectorAll('#document-rows tr')].find((r) => r.textContent.includes('courier-services.txt')).querySelector('[aria-label^=Delete]').click()")
    check("Delete asks for confirmation", b.wait("document.querySelector('#confirm-dialog').open"))
    b.js("document.querySelector('#confirm-cancel').click()")
    check("Cancel keeps the document", b.wait("!document.querySelector('#confirm-dialog').open") and b.js("document.querySelector('#document-rows').textContent.includes('courier-services.txt')"))
    b.js("[...document.querySelectorAll('#document-rows tr')].find((r) => r.textContent.includes('courier-services.txt')).querySelector('[aria-label^=Delete]').click()")
    b.wait("document.querySelector('#confirm-dialog').open")
    b.js("document.querySelector('#confirm-ok').click()")
    check("Confirmed delete removes the document", b.wait("!document.querySelector('#document-rows').textContent.includes('courier-services.txt')", 15))

    # Contract Intelligence
    b.js("document.querySelector('.nav-item[data-screen=contract]').click()")
    b.js("{ const s = document.querySelector('#contract-document'); s.value = 'sample-vendor-services'; s.dispatchEvent(new Event('change')) }")
    b.js("document.querySelector('#analyze-button').click()")
    check("Contract review lists provisions", b.wait("document.querySelectorAll('.field-row').length >= 17", 20))
    check("Three-state labels are used", b.js("document.querySelector('#contract-results').textContent.includes('Provision detected')"))
    b.js("[...document.querySelectorAll('.field-row')].find((r) => r.textContent.includes('Payment terms')).click()")
    check("Selecting a provision shows its excerpt", b.wait("document.querySelector('#evidence-panel').textContent.includes('Payment terms') && document.querySelectorAll('#evidence-panel details.citation').length >= 1"))
    shots["contract_desktop"] = b.shot("contract-desktop")

    # Risk Intelligence
    b.js("document.querySelector('.nav-item[data-screen=risk]').click()")
    b.js("document.querySelector('#risk-button').click()")
    check("Risk review renders findings", b.wait("document.querySelectorAll('#risk-results article.finding').length >= 2", 20))
    b.js("[...document.querySelectorAll('#risk-results .segmented button')].find((n) => n.textContent === 'High').click()")
    check("Severity filter shows only High", b.js("[...document.querySelectorAll('#risk-results article.finding')].every((n) => n.classList.contains('High'))"))
    b.js("[...document.querySelectorAll('#risk-results .segmented button')].find((n) => n.textContent === 'All').click()")
    check("Conflicts quote both clauses", b.js("[...document.querySelectorAll('#risk-results article.finding')].filter((n) => n.textContent.includes('Clause B')).length >= 1"))
    check("No overall safety score", not b.js("/safety score|legally safe\\b(?! or)/i.test(document.querySelector('#risk-results').textContent.replace('is not a statement that the contract is legally safe', ''))"))
    shots["risk_desktop"] = b.shot("risk-desktop")
    b.js("{ const s = document.querySelector('#risk-document'); s.value = 'sample-mutual-nda'; s.dispatchEvent(new Event('change')) }")
    b.js("document.querySelector('#risk-button').click()")
    check("Editorial notes are listed separately", b.wait("document.querySelector('#risk-results').textContent.includes('not treated as contract terms')", 20))

    # AI Model Studio: consent gate, masked key
    b.js("document.querySelector('.nav-item[data-screen=studio]').click()")
    check("Studio shows three provider cards", b.wait("document.querySelectorAll('#provider-status .card').length === 3"))
    check("Studio labels Gemini and OpenRouter status", b.js("document.querySelector('#provider-status').textContent.includes('Previously live validated') && document.querySelector('#provider-status').textContent.includes('Network restricted')"))
    check("Key field is masked", b.js("document.querySelector('#studio-key').type === 'password'"))
    before = len([r for r in b.requests if "/api/ai/test" in (r["url"] or "")])
    b.js("document.querySelector('#studio-test').click()")
    b.cdp.pump(0.5)
    after = len([r for r in b.requests if "/api/ai/test" in (r["url"] or "")])
    check("No request is sent without consent", before == after and "consent" in b.js("document.querySelector('#status').textContent").lower())
    shots["studio_desktop"] = b.shot("studio-desktop")

    # Provider failure recovery with mocked responses
    failure = {"kind": "tls_interception", "class": "connection", "title": "TLS certificate could not be verified",
               "detail": "The connection presented a certificate that is not publicly trusted.",
               "recovery": [{"id": "change_provider", "label": "Change provider"}, {"id": "continue_extractive", "label": "Continue in extractive mode"}, {"id": "test_connection", "label": "Test connection"}]}
    b.mock({"/api/ai/test": {"ok": False, "error": "OpenRouter could not be reached.", "failure": failure, "provider": "openrouter"}})
    b.js(f"document.querySelector('#studio-provider').value = 'openrouter'; document.querySelector('#studio-provider').dispatchEvent(new Event('change'));"
         f"document.querySelector('#studio-key').value = '{FAKE_KEY}'; document.querySelector('#studio-consent').checked = true; document.querySelector('#studio-test').click()")
    check("Studio test failure shows recovery actions", b.wait("document.querySelectorAll('#studio-results .failure button').length === 3"))
    b.unmock()
    check("Failure card hides raw provider errors", not b.js("document.querySelector('#studio-results').textContent.includes('could not be reached')"))
    fallback = {
        "answer": "The Customer must pay undisputed invoices within forty-five (45) days.", "abstained": False, "retrieval": "lexical",
        "mode_label": "extractive_fallback", "citations": [], "fallback_reason": "OpenRouter could not be reached.", "failure": failure,
        "generation_provider": "openrouter", "requested_model": "openrouter/free", "latency_ms": 42, "message_id": "mock-1",
        "conversation_id": None, "persisted": False, "ai_usage": {},
        "messages": [{"id": "u-mock", "role": "user", "content": "What are the payment terms?"},
                     {"id": "mock-1", "role": "assistant", "content": "The Customer must pay undisputed invoices within forty-five (45) days.", "mode_label": "extractive_fallback", "retrieval": "lexical", "citations": []}],
    }
    b.mock({"/api/chat": fallback})
    b.js("document.querySelector('.nav-item[data-screen=copilot]').click()")
    b.js("document.querySelector('#question').value = 'What are the payment terms?'; document.querySelector('#chat-form').requestSubmit()")
    check("Chat fallback shows failure and three recovery buttons", b.wait("document.querySelectorAll('#chat-log .failure button').length === 3", 15))
    check("Fallback is labeled, not presented as cloud AI", b.js("document.querySelector('#chat-log').textContent.includes('Extractive fallback') && document.querySelector('#chat-log').textContent.includes('No other provider was tried')"))
    shots["failure_recovery"] = b.shot("copilot-failure-recovery", full=False)
    b.unmock()
    b.js("[...document.querySelectorAll('#chat-log .failure button')].find((n) => n.textContent === 'Continue in extractive mode').click()")
    check("Continue in extractive mode updates the mode label", b.js("document.querySelector('#mode-pill').textContent.includes('chosen for this tab')"))
    b.js("document.querySelector('#question').value = 'What is the governing law?'; document.querySelector('#chat-form').requestSubmit()")
    b.wait("document.querySelectorAll('#chat-log article.assistant').length >= 2", 15)
    chat_requests = [r for r in b.requests if (r["url"] or "").endswith("/api/chat")]
    check("Extractive choice is sent as X-AI-Mode", bool(chat_requests) and chat_requests[-1]["headers"].get("X-AI-Mode") == "extractive")
    storage = b.js("JSON.stringify([Object.assign({}, localStorage), Object.assign({}, sessionStorage), document.cookie, location.href])")
    check("No API key in browser storage, cookies, or URL", FAKE_KEY not in storage)
    check("No API key in any request URL", not any(FAKE_KEY in (r["url"] or "") for r in b.requests))

    # v1.1 Copilot modes. The tab is in extractive mode here, so General Legal Knowledge has no provider.
    check("Copilot offers three modes", b.js("[...document.querySelectorAll('[data-copilot-mode]')].filter((n) => !n.classList.contains('hidden')).length === 3"))
    b.js("document.querySelector('input[name=copilot-mode][value=knowledge]').click()")
    check("Knowledge mode hides the document picker", b.wait("document.querySelector('#copilot-document-block').classList.contains('hidden') && document.querySelectorAll('#knowledge-suggestions .chip').length >= 3"))
    b.js("document.querySelector('#question').value = 'What is litigation?'; document.querySelector('#chat-form').requestSubmit()")
    check("Knowledge without a provider says so instead of answering", b.wait("document.querySelector('#chat-log').textContent.includes('No AI answer') && document.querySelector('#chat-log').textContent.includes('needs a connected AI provider')", 15))
    knowledge = {
        "answer": "Litigation is the process of resolving a dispute through the courts.", "abstained": False, "mode_label": "general_knowledge",
        "scope_label": "General legal information. Not derived from your selected contract. Not legal advice.", "grounding": "none",
        "retrieval": "none", "citations": [], "generation_provider": "openrouter", "requested_model": "openrouter/free",
        "generation_model": "example/free-model", "latency_ms": 12, "message_id": "k-1", "conversation_id": None, "persisted": False, "ai_usage": {},
        "messages": [{"role": "user", "content": "What is litigation?"},
                     {"id": "k-1", "role": "assistant", "content": "Litigation is the process of resolving a dispute through the courts.", "mode_label": "general_knowledge", "retrieval": "none", "citations": []}],
    }
    b.mock({"/api/knowledge": knowledge})
    b.js("document.querySelector('#question').value = 'What is litigation?'; document.querySelector('#chat-form').requestSubmit()")
    check("General answer is labeled and carries no citations", b.wait("document.querySelector('#chat-log').textContent.includes('General legal information') && document.querySelector('#chat-log').textContent.includes('Not legal advice')", 15)
          and b.js("document.querySelectorAll('#chat-log article.assistant:last-of-type details.citation').length === 0"))
    b.unmock()
    b.js("document.querySelector('input[name=copilot-mode][value=document]').click()")
    check("Switching back restores the document picker", b.wait("!document.querySelector('#copilot-document-block').classList.contains('hidden')"))

    # Analytics, benchmarking, responsible AI
    b.js("document.querySelector('.nav-item[data-screen=analytics]').click()")
    check("AI Analytics renders usage and cost", b.wait("document.querySelector('#analytics-body').textContent.includes('Actual billed cost')"))
    shots["analytics_desktop"] = b.shot("analytics-desktop")
    b.js("document.querySelector('.nav-item[data-screen=benchmarks]').click()")
    check("Benchmarking renders saved results", b.wait("document.querySelectorAll('.bench-card').length >= 8"))
    check("OpenRouter shown as not measured", b.js("document.querySelector('#benchmark-body').textContent.includes('Not measured — network restricted')"))
    zero = b.js("[...document.querySelectorAll('.bench-card')].filter((c) => c.textContent.includes('OpenRouter') && /\\b0%/.test(c.textContent.replace('This is not 0% accuracy.', ''))).map((c) => c.textContent.slice(0, 400))")
    check("OpenRouter never shown as 0% accuracy", not zero, json.dumps(zero))
    check("Human-reviewed empty state shown", b.js("document.querySelector('#benchmark-body').textContent.includes('No human-reviewed evaluation has been recorded')"))
    shots["benchmarks_desktop"] = b.shot("benchmarks-desktop")
    b.js("{ const s = document.querySelector('#bench-provider'); s.value = 'openrouter'; s.dispatchEvent(new Event('change')) }")
    check("Provider filter narrows results", b.wait("document.querySelectorAll('.bench-card').length === 1"))
    b.js("{ const s = document.querySelector('#bench-provider'); s.value = 'all'; s.dispatchEvent(new Event('change')) }")
    b.js("document.querySelector('#runner-form').requestSubmit()")
    check("Runner preview shows a plan and approval note", b.wait("document.querySelector('#runner-result').textContent.includes('only after explicit approval')"))
    live_calls = [r for r in b.requests if any(p in (r["url"] or "") for p in ("generativelanguage", "openrouter.ai"))]
    check("No provider endpoint was contacted", not live_calls)
    b.js("document.querySelector('#golden-button').click()")
    check("Golden set runs offline", b.wait("document.querySelector('#evaluation-body').textContent.includes('31 of 31')", 30),
          b.js("document.querySelector('#evaluation-body').textContent.slice(0, 80)"))
    b.js("document.querySelector('.nav-item[data-screen=responsible]').click()")
    check("Responsible AI shows capabilities", b.wait("document.querySelectorAll('#capabilities tr').length >= 6"))
    shots["responsible_desktop"] = b.shot("responsible-desktop")

    # Keyboard
    b.open()
    b.key("Tab", "Tab", 9)
    check("First Tab focuses the skip link", b.js("document.activeElement.classList.contains('skip')"))
    b.key("Enter", "Enter", 13)
    b.cdp.pump(0.2)
    check("Skip link moves focus to main content", b.js("location.hash === '#main'"))
    b.js("document.querySelector('.nav-item[data-screen=copilot]').focus()")
    b.cdp.send("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13, "text": "\r"})
    b.cdp.send("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13})
    check("Keyboard Enter on a nav item opens the screen", b.wait("document.querySelector('#copilot').classList.contains('active')"))
    b.js("document.querySelector('#question').focus()")
    b.key("Tab", "Tab", 9)
    check("Focus ring is visible on buttons", b.js("getComputedStyle(document.activeElement).boxShadow !== 'none'"), b.js("document.activeElement.id || document.activeElement.textContent"))

    # Mobile
    b.viewport(390, 844, mobile=True)
    b.open()
    check("Mobile menu button is visible", b.js("getComputedStyle(document.querySelector('#menu-toggle')).display !== 'none'"))
    check("Sidebar is hidden on mobile until opened", b.js("getComputedStyle(document.querySelector('#sidebar')).visibility === 'hidden'"))
    shots["overview_mobile"] = b.shot("overview-mobile", full=False)
    b.js("document.querySelector('#menu-toggle').click()")
    b.cdp.pump(0.4)
    check("Mobile menu opens", b.js("document.querySelector('#sidebar').classList.contains('is-open') && document.querySelector('#menu-toggle').getAttribute('aria-expanded') === 'true'"))
    shots["nav_mobile"] = b.shot("navigation-mobile", full=False)
    b.key("Escape", "Escape", 27)
    check("Escape closes the mobile menu", b.js("!document.querySelector('#sidebar').classList.contains('is-open')"))
    overflow = {}
    for screen in ("overview", "copilot", "library", "contract", "risk", "analytics", "benchmarks", "studio", "responsible"):
        b.js(f"document.querySelector('.nav-item[data-screen={screen}]').click()")
        b.cdp.pump(0.6)
        if screen == "contract":
            b.js("document.querySelector('#analyze-button').click()")
            b.wait("document.querySelectorAll('.field-row').length > 0", 15)
        if screen == "risk":
            b.js("document.querySelector('#risk-button').click()")
            b.wait("document.querySelectorAll('#risk-results article.finding').length > 0", 15)
        value = b.js(OVERFLOW)
        if value > 1:
            overflow[screen] = {"px": value, "widest": b.js(WIDEST)}
        if screen in ("copilot", "benchmarks", "contract"):
            shots[f"{screen}_mobile"] = b.shot(f"{screen}-mobile", full=False)
    check("No horizontal overflow on mobile screens", not overflow, json.dumps(overflow))
    b.viewport(1440, 900)
    contrast = []
    for screen in ("contract", "risk", "analytics"):
        b.js(f"document.querySelector('.nav-item[data-screen={screen}]').click()")
        b.cdp.pump(0.6)
        contrast += b.js(CONTRAST) or []
    check("Text contrast meets WCAG AA on review and analytics screens", not contrast, "; ".join(contrast[:5]))


def run_hosted(browser: Browser, results: list, shots: dict) -> None:
    def check(name: str, ok: bool, detail: str = "") -> None:
        results.append({"check": f"Hosted: {name}", "passed": bool(ok), "detail": detail})

    b = browser
    b.viewport(1440, 900)
    b.open()
    check("Mode label says hosted demo", b.js("document.querySelector('#mode-pill').textContent.startsWith('Hosted demo')"))
    check("Portfolio banner explains extractive-only answers and the local version",
          b.js("(() => { const n = document.querySelector('#portfolio-banner'); return !n.classList.contains('hidden') && n.textContent.includes('not live LLM output') && n.textContent.includes('available when the project runs locally'); })()"))
    studio = b.js("fetch('/api/ai/test', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-AI-Provider': 'gemini', 'X-AI-Key': 'fake-hosted-header-key', 'X-AI-Consent': 'granted'}, body: '{}'}).then((r) => r.status)")
    check("Studio API is refused even with override headers", studio == 403, str(studio))
    chat = b.js("fetch('/api/chat', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-AI-Provider': 'gemini', 'X-AI-Key': 'fake-hosted-header-key', 'X-AI-Consent': 'granted'}, body: JSON.stringify({document_id: 'sample-mutual-nda', question: 'What is the governing law?'})}).then((r) => r.json()).then((p) => p.mode_label)")
    check("Chat ignores AI override headers and stays extractive", chat == "extractive", str(chat))
    check("AI Model Studio is hidden", b.js("document.querySelector('#studio-nav').classList.contains('hidden')"))
    check("Upload and Configure AI actions are hidden", b.js("[...document.querySelectorAll('[data-local-only], [data-studio-only]')].every((n) => n.classList.contains('hidden'))"))
    status = b.js("(() => { const form = new FormData(); form.append('file', new File(['SYNTHETIC test text'], 'hosted.txt', {type: 'text/plain'})); return fetch('/api/documents/upload', {method: 'POST', body: form}).then((r) => r.status); })()")
    check("Upload API is refused", status == 403, str(status))
    delete = b.js("fetch('/api/documents/sample-mutual-nda', {method: 'DELETE'}).then((r) => r.status)")
    check("Delete API is refused", delete >= 400, str(delete))
    index = b.js("fetch('/api/documents/sample-mutual-nda/index', {method: 'POST'}).then((r) => r.status)")
    check("Index API is refused", index >= 400, str(index))
    b.js("document.querySelector('.nav-item[data-screen=copilot]').click()")
    b.js("document.querySelector('#question').value = 'What is the governing law?'; document.querySelector('#chat-form').requestSubmit()")
    check("Questions get extractive answers", b.wait("document.querySelector('#chat-log').textContent.includes('Extractive answer')", 20))
    b.js("document.querySelector('.nav-item[data-screen=library]').click()")
    check("Library explains hosted limits", b.js("!document.querySelector('#hosted-library-note').classList.contains('hidden')"))
    check("Index panel does not offer Studio embeddings", b.wait("document.querySelector('#index-panel').textContent.includes('builds no semantic index')")
          and not b.js("document.querySelector('#index-panel').textContent.includes('Studio')"))
    shots["hosted_library"] = b.shot("hosted-library")


def run_hosted_byok(browser: Browser, results: list, shots: dict) -> None:
    def check(name: str, ok: bool, detail: str = "") -> None:
        results.append({"check": f"Hosted BYOK: {name}", "passed": bool(ok), "detail": detail})

    b = browser
    b.viewport(1440, 900)
    b.open()
    check("Mode label invites your own key", b.wait("document.querySelector('#mode-pill').textContent.includes('bring your own key')"))
    check("Banner says the operator's keys are never used", b.js("(() => { const n = document.querySelector('#portfolio-banner'); return !n.classList.contains('hidden') && n.textContent.includes(\"operator's keys are never used\"); })()"))
    check("AI Model Studio is visible", b.js("!document.querySelector('#studio-nav').classList.contains('hidden')"))
    check("Upload action stays hidden", b.js("[...document.querySelectorAll('[data-local-only]')].every((n) => n.classList.contains('hidden'))"))
    b.js("document.querySelector('.nav-item[data-screen=studio]').click()")
    check("Studio hides the administrator key option", b.wait("document.querySelector('#studio-admin-option').classList.contains('hidden') && !document.querySelector('#studio-hosted-note').classList.contains('hidden')"))
    check("Studio offers lexical retrieval only", b.js("document.querySelector('#studio-retrieval option[value=semantic]').disabled && document.querySelector('#studio-retrieval').value === 'lexical'"))
    no_key = b.js("fetch('/api/ai/test', {method: 'POST', headers: {'X-AI-Provider': 'openrouter', 'X-AI-Consent': 'granted', 'X-AI-Retrieval': 'lexical'}}).then((r) => r.status)")
    check("Studio API refuses a request without the user's key", no_key == 400, str(no_key))
    chat = b.js("fetch('/api/chat', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({document_id: 'sample-mutual-nda', question: 'What is the governing law?'})}).then((r) => r.json()).then((p) => p.mode_label)")
    check("Without a key, chat stays extractive", chat == "extractive", str(chat))
    status = b.js("(() => { const form = new FormData(); form.append('file', new File(['SYNTHETIC test text'], 'hosted.txt', {type: 'text/plain'})); return fetch('/api/documents/upload', {method: 'POST', body: form}).then((r) => r.status); })()")
    check("Upload API is still refused", status == 403, str(status))
    b.js("document.querySelector('.nav-item[data-screen=copilot]').click()")
    check("Copilot offers three modes", b.wait("[...document.querySelectorAll('[data-copilot-mode]')].filter((n) => !n.classList.contains('hidden')).length === 3"))
    b.js("document.querySelector('input[name=copilot-mode][value=knowledge]').click()")
    b.js("document.querySelector('#question').value = 'What is litigation?'; document.querySelector('#chat-form').requestSubmit()")
    check("Knowledge without a key points to AI Model Studio", b.wait("document.querySelector('#chat-log').textContent.includes('No AI answer') && [...document.querySelectorAll('#chat-log button')].some((n) => n.textContent === 'Open AI Model Studio')", 15))
    shots["hosted_byok_copilot"] = b.shot("hosted-byok-copilot", full=False)
    storage = b.js("JSON.stringify([Object.assign({}, localStorage), Object.assign({}, sessionStorage), document.cookie, location.href])")
    check("No key material in browser storage", "fake-operator" not in storage)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--chrome", default=CHROME)
    parser.add_argument("--screenshots", default=str(ROOT / "docs" / "screenshots"))
    args = parser.parse_args()
    if not Path(args.chrome).exists():
        print(f"Chrome not found at {args.chrome}. Use the manual checklist in docs/RELEASE_CHECKLIST.md.")
        return 2
    shots_dir = Path(args.screenshots)
    shots_dir.mkdir(parents=True, exist_ok=True)
    results: list[dict] = []
    shots: dict[str, str] = {}
    console: list[str] = []
    failed: list[str] = []
    with tempfile.TemporaryDirectory(prefix="jurisavya-browser-") as tmp:
        for mode, overrides, runner in (
            ("local", {}, run_local),
            ("hosted", {"VERCEL": "1", "AI_ENABLED": "true", "GEMINI_API_KEY": "fake-hosted-key-should-be-ignored"}, run_hosted),
            ("hosted-byok", {"VERCEL": "1", "HOSTED_BYOK_ENABLED": "true", "AI_ENABLED": "true",
                             "OPENROUTER_API_KEY": "fake-operator-key-never-used", "GEMINI_API_KEY": "fake-operator-gemini-key"}, run_hosted_byok),
        ):
            server, base = start_server(overrides, Path(tmp))
            browser = Browser(args.chrome, base, shots_dir)
            browser.shots = shots_dir
            try:
                runner(browser, results, shots)
            except Exception as exc:  # noqa: BLE001 - report the failure as a check
                results.append({"check": f"{mode}: scenario completed", "passed": False, "detail": repr(exc)})
            finally:
                console += [f"[{mode}] {line}" for line in browser.console]
                failed += [f"[{mode}] {line}" for line in browser.failed_requests]
                browser.close()
                server.terminate()
                server.wait(10)
    # The hosted scenario deliberately calls refused write endpoints; Chrome logs those 403s as resource errors.
    # The BYOK scenario also calls the Studio API without a key on purpose, which returns 400.
    console = [line for line in console if not (line.startswith("[hosted") and ("status of 403" in line or "status of 400" in line))]
    results.append({"check": "No JavaScript console errors or CSP violations", "passed": not console, "detail": "; ".join(console[:10])})
    unexpected = [line for line in failed if "/api/documents/upload" not in line and not (line.startswith("[hosted") and any(code in line for code in ("403", "405", "400")))]
    results.append({"check": "No broken links, assets, or failed requests", "passed": not unexpected, "detail": "; ".join(unexpected[:10])})
    passed = sum(item["passed"] for item in results)
    report = {
        "finished_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "browser": "Google Chrome (headless, local install) via the DevTools Protocol",
        "passed": passed,
        "total": len(results),
        "checks": results,
        "screenshots": shots,
        "console_errors": console,
        "failed_requests": failed,
    }
    out = ROOT / "evaluation" / "results" / "browser_acceptance_latest.json"
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    for item in results:
        print(f"{'PASS' if item['passed'] else 'FAIL'}  {item['check']}{('  — ' + item['detail']) if item['detail'] and not item['passed'] else ''}")
    print(f"\n{passed}/{len(results)} checks passed. Screenshots in {shots_dir.relative_to(ROOT)}. Report: {out.relative_to(ROOT)}")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
