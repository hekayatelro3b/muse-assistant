"""WhatsApp Business Platform / Cloud API الرسمية فقط.

- تحقق webhook بـverify token، وتوقيع X-Hub-Signature-256 إن وُضع APP_SECRET.
- dedup للأحداث، قائمة سماح للأرقام، تمييز مستخدمين.
- الإرسال عبر Graph API بمفاتيح env؛ بدون مفاتيح يعمل dry-run ولا يُرسل شيئًا.
"""
import hashlib
import hmac
import json
import urllib.request

from .config import Config


def verify_webhook(params):
    """GET من Meta: يرجع challenge إن طابق التوكن، وإلا None."""
    if (params.get("hub.mode") == ["subscribe"]
            and params.get("hub.verify_token") == [Config.WHATSAPP_VERIFY_TOKEN]):
        return params.get("hub.challenge", [""])[0]
    return None


def valid_signature(body_bytes, signature_header):
    if not Config.WHATSAPP_APP_SECRET:
        return True  # لم يُضبط سر بعد — وثّق ذلك ولا تدّعِ حماية
    if not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = hmac.new(Config.WHATSAPP_APP_SECRET.encode(),
                        body_bytes, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature_header[7:])


def parse_events(payload):
    """استخراج الرسائل من بنية webhook الرسمية. يرجع قائمة dicts."""
    out = []
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            contacts = {c.get("wa_id"): c.get("profile", {}).get("name", "")
                        for c in value.get("contacts", [])}
            for msg in value.get("messages", []):
                mtype = msg.get("type", "unknown")
                item = {"id": msg.get("id"), "from": msg.get("from"),
                        "name": contacts.get(msg.get("from"), ""), "type": mtype,
                        "timestamp": msg.get("timestamp")}
                if mtype == "text":
                    item["text"] = msg.get("text", {}).get("body", "")
                elif mtype in ("audio", "voice"):
                    item["media_id"] = msg.get(mtype, {}).get("id")
                    item["text"] = "[رسالة صوتية — تحتاج STT مضبوطًا للتفريغ]"
                elif mtype == "image":
                    item["media_id"] = msg.get("image", {}).get("id")
                    item["text"] = msg.get("image", {}).get("caption", "[صورة مرفقة]")
                elif mtype == "document":
                    item["media_id"] = msg.get("document", {}).get("id")
                    item["text"] = msg.get("document", {}).get("caption", "[مستند مرفق]")
                else:
                    item["text"] = f"[رسالة من نوع {mtype}]"
                out.append(item)
    return out


def send_text(to, text):
    """إرسال نص عبر Graph API. بدون token/phone_id: dry-run صريح."""
    if not Config.WHATSAPP_TOKEN or not Config.WHATSAPP_PHONE_NUMBER_ID:
        return {"sent": False, "dry_run": True,
                "note": "لم يُرسل شيء: WHATSAPP_TOKEN/WHATSAPP_PHONE_NUMBER_ID غير مضبوطة."}
    url = (f"https://graph.facebook.com/{Config.WHATSAPP_API_VERSION}"
           f"/{Config.WHATSAPP_PHONE_NUMBER_ID}/messages")
    payload = {"messaging_product": "whatsapp", "to": to,
               "type": "text", "text": {"body": text[:4096]}}
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode(),
        headers={"Authorization": f"Bearer {Config.WHATSAPP_TOKEN}",
                 "Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=30) as r:
        return {"sent": True, "response": json.loads(r.read().decode())}


def handle_webhook(payload, db, master):
    """معالجة حدث وارد: dedup + سماح + رد عبر Master. يرجع ملخصًا."""
    results = []
    for ev in parse_events(payload):
        if ev["id"] and db.webhook_seen(ev["id"]):
            results.append({"id": ev["id"], "status": "duplicate_ignored"})
            continue
        if Config.WHATSAPP_ALLOWLIST and ev["from"] not in Config.WHATSAPP_ALLOWLIST:
            db.audit("whatsapp_rejected", f"from={ev['from']}")
            results.append({"id": ev["id"], "status": "not_in_allowlist"})
            continue
        answer = master.handle(ev["text"], user_id=f"wa:{ev['from']}")
        sent = send_text(ev["from"], answer["reply"])
        db.audit("whatsapp_message", f"from={ev['from']} type={ev['type']} sent={sent.get('sent')}")
        results.append({"id": ev["id"], "status": "handled",
                        "reply_preview": answer["reply"][:200], "send": sent})
    return results
