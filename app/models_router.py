"""Model Router: طبقة موحدة لكل المزودين + Mock محلي + fallback + سجل استخدام.

إضافة مزود جديد: اكتب دالة chat(messages)->str وسجّلها في PROVIDERS.
المفاتيح من متغيرات البيئة فقط (انظر config.py و.env.example).
"""
import json
import urllib.error
import urllib.request

from .config import Config


class ProviderError(Exception):
    pass


def _post(url, payload, headers=None, timeout=60):
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "User-Agent": "muse-pa/1.0",
                 "Accept": "application/json", **(headers or {})}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise ProviderError(f"HTTP {e.code}: {e.read().decode('utf-8', 'replace')[:300]}")
    except Exception as e:
        raise ProviderError(str(e))


def _openai_style(url, key, model, messages):
    data = _post(url, {"model": model, "messages": messages},
                 {"Authorization": f"Bearer {key}"})
    return data["choices"][0]["message"]["content"]


def chat_mock(messages, model="mock-local"):
    """نموذج محلي تجريبي يعمل بدون أي مفتاح — ليس ذكاءً حقيقيًا،
    وظيفته إثبات أن النظام كله يعمل قبل ربط أي مزود."""
    user = [m["content"] for m in messages if m["role"] == "user"]
    last = user[-1] if user else ""
    system = " ".join(m["content"] for m in messages if m["role"] == "system")
    who = ""
    if "أنت " in system:
        who = system.split("أنت ", 1)[1].split(".")[0].split("\n")[0]
    return (f"[وضع تجريبي محلي — بدون نموذج حقيقي] "
            f"{('أنا ' + who + '. ') if who else ''}"
            f"فهمت طلبك: «{last[:200]}». "
            f"عشان أرد بذكاء حقيقي، حط مفتاح مزود واحد على الأقل في ملف .env "
            f"(Gemini أو Groq عندهما طبقة مجانية) وبعدين أعد التشغيل.")


def chat_gemini(messages, model=None):
    if not Config.GEMINI_API_KEY:
        raise ProviderError("GEMINI_API_KEY غير مضبوط")
    model = model or Config.GEMINI_MODEL
    system = "\n".join(m["content"] for m in messages if m["role"] == "system")
    contents = [{"role": "model" if m["role"] == "assistant" else "user",
                 "parts": [{"text": m["content"]}]}
                for m in messages if m["role"] != "system"]
    payload = {"contents": contents}
    if system:
        payload["systemInstruction"] = {"parts": [{"text": system}]}
    url = (f"https://generativelanguage.googleapis.com/v1beta/models/{model}"
           f":generateContent?key={Config.GEMINI_API_KEY}")
    data = _post(url, payload)
    return data["candidates"][0]["content"]["parts"][0]["text"]


def chat_openai(messages, model=None):
    if not Config.OPENAI_API_KEY:
        raise ProviderError("OPENAI_API_KEY غير مضبوط")
    return _openai_style("https://api.openai.com/v1/chat/completions",
                         Config.OPENAI_API_KEY, model or Config.OPENAI_MODEL, messages)


def chat_anthropic(messages, model=None):
    if not Config.ANTHROPIC_API_KEY:
        raise ProviderError("ANTHROPIC_API_KEY غير مضبوط")
    system = "\n".join(m["content"] for m in messages if m["role"] == "system")
    msgs = [{"role": m["role"], "content": m["content"]}
            for m in messages if m["role"] in ("user", "assistant")]
    data = _post("https://api.anthropic.com/v1/messages",
                 {"model": model or Config.ANTHROPIC_MODEL, "max_tokens": 2048,
                  "system": system, "messages": msgs},
                 {"x-api-key": Config.ANTHROPIC_API_KEY,
                  "anthropic-version": "2023-06-01"})
    return "".join(b.get("text", "") for b in data.get("content", []))


def chat_groq(messages, model=None):
    if not Config.GROQ_API_KEY:
        raise ProviderError("GROQ_API_KEY غير مضبوط")
    return _openai_style("https://api.groq.com/openai/v1/chat/completions",
                         Config.GROQ_API_KEY, model or Config.GROQ_MODEL, messages)


def chat_huggingface(messages, model=None):
    if not Config.HF_API_KEY:
        raise ProviderError("HF_API_KEY غير مضبوط")
    model = model or Config.HF_MODEL
    if not model:
        raise ProviderError("HF_MODEL غير مضبوط — ضع اسم نموذج متاح في حسابك")
    return _openai_style("https://router.huggingface.co/v1/chat/completions",
                         Config.HF_API_KEY, model, messages)


def chat_ollama(messages, model=None):
    data = _post(f"{Config.OLLAMA_HOST}/api/chat",
                 {"model": model or Config.OLLAMA_MODEL, "messages": messages, "stream": False},
                 timeout=180)
    return data["message"]["content"]


PROVIDERS = {
    "mock": chat_mock,
    "gemini": chat_gemini,
    "openai": chat_openai,
    "anthropic": chat_anthropic,
    "groq": chat_groq,
    "huggingface": chat_huggingface,
    "ollama": chat_ollama,
}

# ترتيب المحاولة حسب نوع المهمة (الأقوى/الأسرع أولًا، وMock دائمًا أخيرًا كشبكة أمان)
CHAINS = {
    "chat": ["gemini", "groq", "openai", "anthropic", "huggingface", "ollama", "mock"],
    "code": ["anthropic", "openai", "gemini", "groq", "ollama", "mock"],
    "reasoning": ["anthropic", "openai", "gemini", "groq", "mock"],
    "fast": ["groq", "gemini", "ollama", "mock"],
    "local": ["ollama", "mock"],
}


def configured_providers():
    return {
        "mock": True,
        "gemini": bool(Config.GEMINI_API_KEY),
        "openai": bool(Config.OPENAI_API_KEY),
        "anthropic": bool(Config.ANTHROPIC_API_KEY),
        "groq": bool(Config.GROQ_API_KEY),
        "huggingface": bool(Config.HF_API_KEY and Config.HF_MODEL),
        "ollama": True,  # محلي؛ يفشل بهدوء إن لم يكن مشغّلًا فينتقل للبديل
    }


class ModelRouter:
    def __init__(self, db=None, providers=None):
        self.db = db
        self.providers = providers or PROVIDERS
        self._custom = providers is not None

    def chat(self, messages, task_type="chat", provider=None):
        """يرجع dict: text, provider, model, attempts. يجرب البدائل عند الفشل."""
        if self.db and self.db.usage_today_count() >= Config.DAILY_REQUEST_LIMIT:
            raise ProviderError("تم بلوغ حد الطلبات اليومي المضبوط في DAILY_REQUEST_LIMIT")
        chain = [provider] if provider else list(CHAINS.get(task_type, CHAINS["chat"]))
        if Config.DEFAULT_PROVIDER != "mock" and not provider:
            chain = [Config.DEFAULT_PROVIDER] + [p for p in chain if p != Config.DEFAULT_PROVIDER]
        # لا تجرب مزودًا بلا مفتاح إلا mock/ollama
        if not self._custom:
            conf = configured_providers()
            chain = [p for p in chain if conf.get(p, False) or p in ("mock", "ollama")]
        if "mock" not in chain:
            chain.append("mock")
        attempts, last_err = [], None
        in_chars = sum(len(m["content"]) for m in messages)
        for name in chain:
            fn = self.providers.get(name)
            if not fn:
                continue
            try:
                text = fn(messages)
                attempts.append({"provider": name, "ok": True})
                if self.db:
                    self.db.usage_add(name, "", task_type, in_chars, len(text), True)
                return {"text": text, "provider": name, "attempts": attempts}
            except Exception as e:
                last_err = str(e)
                attempts.append({"provider": name, "ok": False, "error": last_err[:200]})
                if self.db:
                    self.db.usage_add(name, "", task_type, in_chars, 0, False, last_err[:200])
        raise ProviderError(f"فشل كل المزودين. آخر خطأ: {last_err}")
