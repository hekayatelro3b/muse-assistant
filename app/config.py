"""إعدادات النظام — كل الأسرار من متغيرات البيئة فقط."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load_dotenv(path=None):
    """قراءة .env بسيطة بدون مكتبات خارجية. لا تطغى على متغيرات موجودة."""
    p = Path(path) if path else ROOT / ".env"
    if not p.exists():
        return
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


load_dotenv()


def env(name, default=""):
    return os.environ.get(name, default)


class Config:
    HOST = env("HOST", "0.0.0.0")
    PORT = int(env("PORT", "8080"))
    DB_PATH = env("DB_PATH", str(ROOT / "data" / "assistant.db"))
    API_TOKEN = env("API_TOKEN", "")  # إن وُضع، يُطلب في ترويسة X-API-Token
    DAILY_REQUEST_LIMIT = int(env("DAILY_REQUEST_LIMIT", "500"))
    RATE_LIMIT_PER_MINUTE = int(env("RATE_LIMIT_PER_MINUTE", "60"))
    DEFAULT_PROVIDER = env("DEFAULT_PROVIDER", "mock")
    # الحماية: مسار سري + كود دخول
    APP_PATH = env("APP_PATH", "")       # مثال: p/7f5bd9b1...  — أي مسار تاني يرجّع 404
    PASSCODE = env("PASSCODE", "")       # كود الدخول
    FORCE_HTTPS = env("FORCE_HTTPS", "1") == "1"

    # مفاتيح المزودين (فارغة = المزود غير مفعّل، ويعمل Mock)
    GEMINI_API_KEY = env("GEMINI_API_KEY")
    GEMINI_MODEL = env("GEMINI_MODEL", "gemini-2.5-flash")
    OPENAI_API_KEY = env("OPENAI_API_KEY")
    OPENAI_MODEL = env("OPENAI_MODEL", "gpt-4o-mini")
    ANTHROPIC_API_KEY = env("ANTHROPIC_API_KEY")
    ANTHROPIC_MODEL = env("ANTHROPIC_MODEL", "claude-3-5-sonnet-latest")
    GROQ_API_KEY = env("GROQ_API_KEY")
    GROQ_MODEL = env("GROQ_MODEL", "openai/gpt-oss-20b")
    HF_API_KEY = env("HF_API_KEY")
    HF_MODEL = env("HF_MODEL", "")  # ضع اسم نموذج من حسابك
    OLLAMA_HOST = env("OLLAMA_HOST", "http://127.0.0.1:11434")
    OLLAMA_MODEL = env("OLLAMA_MODEL", "llama3.1")

    GITHUB_TOKEN = env("GITHUB_TOKEN", "")  # اختياري لرفع حد البحث

    IMAGE_ENGINE = env("IMAGE_ENGINE", "mock")  # mock | huggingface | comfyui
    HF_IMAGE_MODEL = env("HF_IMAGE_MODEL", "")
    COMFYUI_URL = env("COMFYUI_URL", "http://127.0.0.1:8188")

    STT_URL = env("STT_URL", "")   # endpoint خارجي اختياري
    TTS_URL = env("TTS_URL", "")

    # WhatsApp Cloud API الرسمية
    WHATSAPP_TOKEN = env("WHATSAPP_TOKEN", "")
    WHATSAPP_PHONE_NUMBER_ID = env("WHATSAPP_PHONE_NUMBER_ID", "")
    WHATSAPP_VERIFY_TOKEN = env("WHATSAPP_VERIFY_TOKEN", "change-me-verify-token")
    WHATSAPP_APP_SECRET = env("WHATSAPP_APP_SECRET", "")
    WHATSAPP_API_VERSION = env("WHATSAPP_API_VERSION", "v21.0")
    # أرقام مسموح لها (بصيغة دولية بدون +) مفصولة بفواصل. فارغ = الكل (للتجربة فقط)
    WHATSAPP_ALLOWLIST = [x.strip() for x in env("WHATSAPP_ALLOWLIST", "").split(",") if x.strip()]
