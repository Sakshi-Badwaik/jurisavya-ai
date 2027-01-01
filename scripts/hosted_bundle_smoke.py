"""Hosted-mode smoke test against a Vercel-like bundle. No network beyond 127.0.0.1, no real keys.

It copies the repository files that vercel.json keeps in the function bundle into a temporary,
read-only directory, starts the app there with VERCEL=1 and decoy keys that must be ignored, and
checks the public screens and API routes. Nothing else on the machine is stopped or changed.

    python scripts/hosted_bundle_smoke.py
"""
import json, os, shutil, socket, stat, subprocess, sys, tempfile, time, urllib.request, urllib.error
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
spec = json.loads((ROOT / "vercel.json").read_text())["functions"]["app.py"]["excludeFiles"][1:-1].split(",")
def excluded(p):
    return any((pat.endswith("/**") and p.startswith(pat[:-2])) or p == pat for pat in spec)
files = subprocess.run(["git", "ls-files", "-co", "--exclude-standard"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split()
tmp = Path(tempfile.mkdtemp(prefix="jurisavya-bundle-"))
bundle = tmp / "task"
kept = 0; size = 0
for f in files:
    if excluded(f) or not (ROOT / f).is_file():
        continue
    dst = bundle / f; dst.parent.mkdir(parents=True, exist_ok=True); shutil.copy2(ROOT / f, dst)
    kept += 1; size += dst.stat().st_size
print(f"bundle files: {kept} of {len(files)}; app bundle size (without dependencies): {size/1024/1024:.2f} MB")
for path in [bundle, *bundle.rglob("*")]:
    path.chmod(path.stat().st_mode & ~(stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))
snapshot = {str(p): (p.stat().st_mtime, p.stat().st_size) for p in bundle.rglob("*")}
s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
env = {"PATH": os.environ["PATH"], "VERCEL": "1", "APP_MODE": "local", "AI_ENABLED": "true",
       "GEMINI_API_KEY": "decoy-gemini-key", "OPENROUTER_API_KEY": "decoy-openrouter-key", "AI_PROVIDER": "openrouter",
       "PYTHONDONTWRITEBYTECODE": "1", "HOME": str(tmp)}
proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app:app", "--port", str(port), "--log-level", "warning"], cwd=bundle, env=env,
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
base = f"http://127.0.0.1:{port}"
def call(method, path, body=None, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base + path, data=data, method=method, headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()
status = 1
try:
    for _ in range(100):
        try: urllib.request.urlopen(base + "/api/health", timeout=1); break
        except Exception: time.sleep(0.2)
    hdr = {}
    no_key = {"X-AI-Provider": "gemini", "X-AI-Consent": "granted", "X-AI-Retrieval": "lexical"}
    results = []
    def check(name, ok, detail=""):
        results.append(bool(ok)); print(("PASS " if ok else "FAIL ") + name + (f" — {detail}" if detail and not ok else ""))
    st, body = call("GET", "/"); check("GET / renders the workspace", st == 200 and "Clear Workspace" not in body and "access-code" not in body and "composer-connect" in body and "portfolio-banner" not in body, st)
    for asset in ("/static/css/app.css", "/static/js/app.js"):
        st, _ = call("GET", asset); check(f"GET {asset}", st == 200, st)
    st, body = call("GET", "/api/health"); check("health reports hosted, operator AI off, BYOK on", st == 200 and '"mode":"hosted"' in body and '"ai_enabled":false' in body and '"hosted_byok":true' in body, body)
    st, body = call("GET", "/api/config"); cfg = json.loads(body)
    check("config opens studio without operator AI or disk uploads", cfg["studio_enabled"] and cfg["session_documents"] and not cfg["ai_enabled"] and not cfg["uploads_enabled"] and not cfg["hosted_admin_ai"] and cfg["metrics_scope"] == "session")
    check("no decoy key in config", "decoy" not in body)
    st, body = call("GET", "/api/documents"); docs = json.loads(body)["documents"]
    check("three synthetic samples", len(docs) == 3 and all(d["synthetic"] for d in docs), [d["filename"] for d in docs])
    st, body = call("GET", "/api/documents/sample-mutual-nda"); check("document detail", st == 200)
    st, body = call("POST", "/api/chat", {"document_id": "sample-mutual-nda", "question": "What is the governing law?"}, hdr); p = json.loads(body)
    check("chat extractive with citations despite AI headers", p.get("mode_label") == "extractive" and p.get("citations") and "Delaware" in p["answer"], p.get("mode_label"))
    check("no decoy key in chat response", "decoy" not in body)
    st, body = call("POST", "/api/knowledge", {"question": "What is litigation?"}, hdr); k = json.loads(body)
    check("knowledge stays unavailable without a connected provider", k.get("mode_label") == "knowledge_unavailable" and k.get("cloud_used") is False, k.get("mode_label"))
    st, body = call("POST", "/api/documents/sample-vendor-services/analyze", None, hdr); a = json.loads(body)
    check("contract review rule-based with risks", a["analysis"]["mode"] == "rule_based" and a["risks"]["findings"], a["analysis"]["mode"])
    for path in ("/api/dashboard", "/api/analytics", "/api/index", "/api/evaluation/summary", "/api/evaluation/benchmarks", "/api/evaluation/live",
                 "/api/evaluation/benchmark-preview?dataset=phase5_dataset.json&split=dev&subset=full&providers=gemini"):
        st, _ = call("GET", path); check(f"GET {path}", st == 200, st)
    st, body = call("GET", "/api/evaluation"); g = json.loads(body); check("golden set offline 31/31", g["cases_passed"] == g["cases_run"] == 31)
    st, body = call("POST", "/api/feedback", {"rating": "positive", "message_id": "x"}); check("feedback stays in session", st == 200 and "session" in body, body[:120])
    st, _ = call("POST", "/api/ai/test", {}, no_key); check("AI test without a key is refused", st == 400, st)
    for method, path, body in (("DELETE", "/api/documents/sample-mutual-nda", None), ("POST", "/api/documents/sample-mutual-nda/index", None)):
        st, _ = call(method, path, body, hdr); check(f"{method} {path} refused", st == 403, st)
    boundary = "X"; payload = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"a.txt\"\r\nContent-Type: text/plain\r\n\r\nSYNTHETIC.\r\n--{boundary}--\r\n").encode()
    req = urllib.request.Request(base + "/api/documents/upload", data=payload, method="POST", headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    try: urllib.request.urlopen(req); st = 200
    except urllib.error.HTTPError as e: st = e.code
    check("upload refused", st == 403, st)
    writable = [str(p) for p in bundle.rglob("*") if snapshot.get(str(p)) != (p.stat().st_mtime, p.stat().st_size)]
    check("no files written in the bundle", not writable, writable[:3])
    check("no database created", not list(bundle.rglob("*.db")))
    print(f"\n{sum(results)}/{len(results)} hosted smoke checks passed")
    status = 0 if all(results) else 1
finally:
    proc.terminate(); out = proc.communicate(timeout=10)[0]
    if "decoy" in out: print("WARNING: decoy key appeared in server output")
    errors = [l for l in out.splitlines() if "Traceback" in l or "ERROR" in l]
    print("server errors:", errors[:5] or "none")
    for path in [bundle, *bundle.rglob("*")]: path.chmod(path.stat().st_mode | stat.S_IWUSR)
    shutil.rmtree(tmp)
sys.exit(status)
