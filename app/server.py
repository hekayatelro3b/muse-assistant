"""Backend HTTP (REST) بمكتبة Python القياسية فقط — بدون أي اعتماديات."""
import base64
import hashlib
import hmac
import json
import re
import shutil
import time
from collections import defaultdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import github_engine, image_engine, speech, whatsapp
from .config import ROOT, Config
from .db import DB
from .master import MasterAgent, parse_create_agent
from .models_router import ModelRouter, configured_providers

db = DB(Config.DB_PATH)
router = ModelRouter(db)
master = MasterAgent(db, router)
_hits = defaultdict(list)


def rate_limited(ip):
    now = time.time()
    _hits[ip] = [t for t in _hits[ip] if now - t < 60]
    _hits[ip].append(now)
    return len(_hits[ip]) > Config.RATE_LIMIT_PER_MINUTE


GATE_PATH = Config.APP_PATH.strip("/")
PASSCODE = Config.PASSCODE
COOKIE = "pa_sid"


def session_sid():
    return hmac.new((PASSCODE or "no-passcode").encode(),
                    b"pa-session-v1", hashlib.sha256).hexdigest()[:32]


GATE_HTML = """<!DOCTYPE html><html lang="ar" dir="rtl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>مساعدي الشخصي</title>
<style>body{font-family:system-ui,sans-serif;background:#111;color:#eee;margin:0;display:flex;
align-items:center;justify-content:center;min-height:100vh}form{background:#1d1d1d;padding:24px;
border-radius:16px;width:min(90vw,340px)}h1{font-size:18px;margin:0 0 14px}
input{width:100%;padding:13px;border-radius:12px;border:1px solid #444;background:#111;color:#eee;
font-size:16px;box-sizing:border-box}button{margin-top:12px;width:100%;padding:13px;border:0;
border-radius:12px;background:#0b5;color:#fff;font-size:16px}.err{color:#f77;font-size:14px;margin-top:10px}</style>
</head><body><form method="POST" action="gate"><h1>🔒 ادخل كود الدخول</h1>
<input name="passcode" type="password" inputmode="numeric" autocomplete="off" autofocus placeholder="الكود">
<button>دخول</button>__ERR__</form></body></html>"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    # ---------- أدوات ----------
    def send_json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def body_json(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        self._raw = raw
        try:
            return json.loads(raw.decode("utf-8")) if raw else {}
        except Exception:
            try:
                return {k: v[0] for k, v in parse_qs(raw.decode("utf-8")).items()}
            except Exception:
                return {}

    def cookie_ok(self):
        raw = self.headers.get("Cookie") or ""
        for part in raw.split(";"):
            k, _, v = part.strip().partition("=")
            if k == COOKIE and v and hmac.compare_digest(v, session_sid()):
                return True
        return False

    def authorized(self):
        tok = self.headers.get("X-API-Token")
        if Config.API_TOKEN and tok and hmac.compare_digest(tok, Config.API_TOKEN):
            return True
        return self.cookie_ok()

    def gate_path(self):
        """يرجع المسار بعد شريط الحماية، أو None لو الطلب خارج المسار السري."""
        path = urlparse(self.path).path
        if GATE_PATH:
            if not path.startswith("/" + GATE_PATH):
                return None
            path = path[len(GATE_PATH) + 1:] or "/"
        return path

    def send_html(self, html, code=200):
        body = html.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    # ---------- GET ----------
    def do_GET(self):
        path = self.gate_path()
        if path is None:
            return self.send_json({"error": "not found"}, 404)
        qs = parse_qs(urlparse(self.path).query)
        try:
            if path in ("/", "/index.html"):
                if PASSCODE and not self.cookie_ok():
                    return self.send_html(GATE_HTML.replace("__ERR__", ""), 200)
                return self.send_html((ROOT / "static" / "index.html").read_text(encoding="utf-8"))
            if path == "/gate":
                return self.send_html(GATE_HTML.replace("__ERR__", ""), 200)
            if path == "/webhook/whatsapp":
                challenge = whatsapp.verify_webhook(qs)
                if challenge is None:
                    return self.send_json({"error": "verify token mismatch"}, 403)
                body = challenge.encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if not self.authorized():
                return self.send_json({"error": "unauthorized"}, 401)
            if path == "/api/health":
                return self.send_json({"ok": True, "service": "personal-ai-assistant"})
            if path == "/api/status":
                return self.send_json({
                    "providers_configured": configured_providers(),
                    "image_engine": Config.IMAGE_ENGINE,
                    "whatsapp_configured": bool(Config.WHATSAPP_TOKEN and Config.WHATSAPP_PHONE_NUMBER_ID),
                    "agents": len(db.agents_list()),
                    "usage_today": db.usage_today_count(),
                    "daily_limit": Config.DAILY_REQUEST_LIMIT,
                })
            if path == "/api/agents":
                return self.send_json({"agents": db.agents_list()})
            m = re.match(r"^/api/agents/(\d+)$", path)
            if m:
                a = db.agent_get(int(m.group(1)))
                return self.send_json(a or {"error": "not found"}, 200 if a else 404)
            if path == "/api/memory":
                return self.send_json({"memory": db.memory_list(qs.get("kind", [None])[0])})
            if path == "/api/tasks":
                return self.send_json({"tasks": db.tasks_list()})
            if path == "/api/usage":
                return self.send_json({"usage": db.usage_list()})
            if path == "/api/audit":
                return self.send_json({"audit": db.audit_list()})
            if path == "/api/projects":
                return self.send_json({"projects": db.projects_list()})
            if path == "/api/github/search":
                q = qs.get("q", [""])[0]
                if not q:
                    return self.send_json({"error": "q مطلوب"}, 400)
                return self.send_json(github_engine.search(q, int(qs.get("limit", ["10"])[0])))
            if path == "/api/github/readme":
                return self.send_json({"readme": github_engine.readme(qs.get("repo", [""])[0])})
            m = re.match(r"^/api/image/file/([\w.\-]+)$", path)
            if m:
                f = ROOT / "generated" / m.group(1)
                if not f.exists():
                    return self.send_json({"error": "not found"}, 404)
                data = f.read_bytes()
                ctype = "image/png" if f.suffix == ".png" else "audio/wav"
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            return self.send_json({"error": "not found", "path": path}, 404)
        except Exception as e:
            return self.send_json({"error": str(e)}, 500)

    # ---------- POST/PUT/DELETE ----------
    def do_POST(self):
        path = self.gate_path()
        if path is None:
            return self.send_json({"error": "not found"}, 404)
        if rate_limited(self.client_address[0]):
            return self.send_json({"error": "rate limit"}, 429)
        data = self.body_json()
        if path == "/gate":
            given = str(data.get("passcode", "")).strip()
            if not PASSCODE:
                return self.send_json({"error": "no passcode configured"}, 500)
            if not hmac.compare_digest(given, PASSCODE):
                time.sleep(0.6)
                return self.send_html(GATE_HTML.replace("__ERR__", '<div class="err">كود غلط، جرب تاني.</div>'), 401)
            body = b"ok"
            self.send_response(303)
            self.send_header("Location", "/" + (GATE_PATH + "/" if GATE_PATH else ""))
            self.send_header("Set-Cookie",
                             f"{COOKIE}={session_sid()}; Path=/; HttpOnly; SameSite=Lax; Max-Age=2592000"
                             + ("; Secure" if Config.FORCE_HTTPS else ""))
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        try:
            if path == "/webhook/whatsapp":
                if not whatsapp.valid_signature(self._raw, self.headers.get("X-Hub-Signature-256")):
                    return self.send_json({"error": "bad signature"}, 403)
                results = whatsapp.handle_webhook(data, db, master)
                return self.send_json({"ok": True, "results": results})
            if not self.authorized():
                return self.send_json({"error": "unauthorized"}, 401)
            if path == "/api/chat":
                return self.send_json(master.handle(
                    data.get("message", ""), data.get("user_id", "owner"),
                    data.get("agent")))
            if path == "/api/agents":
                a = db.agent_create(data["name"], data.get("persona", ""),
                                    data.get("specialty", ""), data.get("instructions", ""),
                                    data.get("tools", []))
                db.audit("agent_create", a["name"])
                return self.send_json(a, 201)
            if path == "/api/agents/from-text":
                name, spec = parse_create_agent(data.get("text", ""))
                a = db.agent_by_name(name) or db.agent_create(
                    name, specialty=spec,
                    instructions=f"أنت {name}. تخصصك: {spec}. رد بالعربية المصرية.")
                return self.send_json(a, 201)
            if path == "/api/memory":
                return self.send_json(db.memory_set(
                    data.get("kind", "long"), data["key"], data["value"],
                    data.get("user_id", "owner")), 201)
            m = re.match(r"^/api/tasks/(\d+)/(approve|reject)$", path)
            if m:
                tid, action = int(m.group(1)), m.group(2)
                t = db.task_get(tid)
                if not t:
                    return self.send_json({"error": "not found"}, 404)
                if action == "reject":
                    return self.send_json(db.task_update(tid, status="rejected"))
                # الموافقة تسجّل القرار فقط؛ التنفيذ الحساس نفسه يبقى يدويًا/بأداة مخصصة
                db.audit("task_approved", f"task={tid} gate={t['gate']}")
                return self.send_json(db.task_update(
                    tid, status="approved",
                    output="وافق المستخدم. التنفيذ الفعلي للخطوة الحساسة يتم يدويًا أو بأداة مخصصة مضبوطة."))
            if path == "/api/github/download":
                return self.send_json(github_engine.download(
                    data["repo"], db=db,
                    allow_no_license=bool(data.get("allow_no_license"))))
            if path == "/api/image":
                return self.send_json(image_engine.generate(
                    data.get("prompt", ""), data.get("engine"),
                    workflow=data.get("workflow")))
            if path == "/api/speech/tts":
                return self.send_json(speech.tts(data.get("text", "")))
            if path == "/api/speech/stt":
                audio = base64.b64decode(data["audio_base64"]) if data.get("audio_base64") else None
                return self.send_json(speech.stt(audio, data.get("filename", "audio.ogg")))
            if path == "/api/backup":
                dest = ROOT / "data" / f"backup-{int(time.time())}.db"
                shutil.copyfile(Config.DB_PATH, dest)
                db.audit("backup", str(dest))
                return self.send_json({"backup": str(dest)})
            return self.send_json({"error": "not found", "path": path}, 404)
        except KeyError as e:
            return self.send_json({"error": f"حقل مطلوب ناقص: {e}"}, 400)
        except Exception as e:
            return self.send_json({"error": str(e)}, 500)

    def do_PUT(self):
        path = self.gate_path()
        if path is None:
            return self.send_json({"error": "not found"}, 404)
        if not self.authorized():
            return self.send_json({"error": "unauthorized"}, 401)
        data = self.body_json()
        m = re.match(r"^/api/agents/(\d+)$", path)
        if m:
            a = db.agent_update(int(m.group(1)), **data)
            return self.send_json(a or {"error": "not found"}, 200 if a else 404)
        m = re.match(r"^/api/memory/(\d+)$", path)
        if m:
            mem = db.memory_update(int(m.group(1)), data.get("value", ""))
            return self.send_json(mem or {"error": "not found"}, 200 if mem else 404)
        return self.send_json({"error": "not found"}, 404)

    def do_DELETE(self):
        path = self.gate_path()
        if path is None:
            return self.send_json({"error": "not found"}, 404)
        if not self.authorized():
            return self.send_json({"error": "unauthorized"}, 401)
        m = re.match(r"^/api/agents/(\d+)$", path)
        if m:
            ok = db.agent_delete(int(m.group(1)))
            db.audit("agent_delete", m.group(1))
            return self.send_json({"deleted": ok}, 200 if ok else 404)
        m = re.match(r"^/api/memory/(\d+)$", path)
        if m:
            ok = db.memory_delete(int(m.group(1)))
            return self.send_json({"deleted": ok}, 200 if ok else 404)
        return self.send_json({"error": "not found"}, 404)


def main():
    server = ThreadingHTTPServer((Config.HOST, Config.PORT), Handler)
    print(f"مساعدك الشخصي شغال على http://{Config.HOST}:{Config.PORT} "
          f"(المزود الافتراضي: {Config.DEFAULT_PROVIDER})", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
