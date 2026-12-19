"""Master Agent: فهم عربي مصري/فصحى/إنجليزي، توجيه للمساعدين والأدوات،
تقسيم مهام، وبوابات موافقة قبل أي فعل حساس."""
import re

from . import github_engine, image_engine

# بوابات الموافقة: دفع/نشر/حذف/مراسلة آخرين/بيانات حساسة/أوامر خطيرة
GATES = [
    ("payment", r"(ادفع|اشتري|اشترك|فعّل.*مدفوع|بطاقة|pay|buy|subscribe)"),
    ("publish", r"(انشر|نشر للعامة|publish|deploy.*public)"),
    ("delete", r"(احذف|امسح|delete|remove.*all)"),
    ("message_others", r"(ابعت|أرسل|ارسل).*(ل|إلى|الى)\s+\S+|send.*message.*to"),
    ("sensitive", r"(كلمة السر|باسورد|رقم.*بطاقة|بيانات.*حساسة|password|secret)"),
    ("dangerous", r"(rm\s+-rf|format|sudo|chmod\s+777|drop\s+table)"),
]

INTENTS = [
    ("create_agent", r"(اعمل|أنشئ|انشئ|اصنع|create).*(مساعد|agent)"),
    ("list_agents", r"(المساعدين|مساعدين|agents)"),
    ("remember", r"^(افتكر|تذكّر|تذكر|احفظ|remember)[:\s]"),
    ("recall", r"(فاكر|تتذكر|إيه اللي|what did i)"),
    ("github", r"(github|جيت ?هب|مشروع.*مفتوح|ابحث.*مشروع|دور.*مشروع)"),
    ("image", r"(صورة|صور|ارسم|صمّم|صمم|image|draw|generate.*image)"),
    ("code", r"(كود|برنامج|تطبيق|اكتب.*(دالة|برنامج)|code|app|function|script)"),
    ("translate", r"(ترجم|translate)"),
    ("plan", r"(خطة|خطط|قسّم|قسم.*مهام|plan)"),
]

SPECIALIST_BY_INTENT = {
    "code": "مساعد البرمجة", "image": "مساعد الصور", "github": "مساعد البحث",
    "translate": "مساعد الترجمة والكتابة", "plan": "مساعد المشاريع والأتمتة",
}


def detect_gate(text):
    for name, pat in GATES:
        if re.search(pat, text, re.IGNORECASE):
            return name
    return None


def detect_intent(text):
    for name, pat in INTENTS:
        if re.search(pat, text, re.IGNORECASE):
            return name
    return "chat"


def parse_create_agent(text):
    """«اعمل مساعد اسمه كذا متخصص في كذا» بأشكال عربية مرنة."""
    name = None
    m = re.search(r"(?:اسمه|اسمها|named|called)\s+([^\s،,]+(?:\s+[^\s،,]+){0,2})", text)
    if m:
        name = m.group(1).strip()
        name = re.split(r"\s+(?:متخصص|متخصصة|لـ|في)\b", name)[0].strip()
    spec = ""
    m2 = re.search(r"(?:متخصص(?:ة)?\s+في|speciali[sz]ed in)\s+(.+)", text)
    if m2:
        spec = m2.group(1).strip(" .،")
    if not name:
        name = f"مساعد {spec}" if spec else "مساعد جديد"
    return name, spec


def split_plan(goal):
    return [
        f"1) فهم المطلوب: {goal}",
        "2) البحث عن مكتبات/مشاريع مناسبة وفحص تراخيصها",
        "3) اختيار التقنية الأبسط والأقل تكلفة",
        "4) بناء الملفات كاملة",
        "5) تشغيل الاختبارات وإصلاح الأخطاء وإعادة الاختبار",
        "6) تجهيز نسخة قابلة للتشغيل ودليل استخدام",
        "7) إرسال النتيجة إليك (وأي خطوة دفع/نشر/حذف تحتاج موافقتك أولًا)",
    ]


class MasterAgent:
    def __init__(self, db, router):
        self.db = db
        self.router = router

    def handle(self, text, user_id="owner", agent_name=None):
        text = (text or "").strip()
        if not text:
            return {"reply": "اكتب طلبك وأنا أنفّذه.", "intent": "empty"}
        gate = detect_gate(text)
        intent = detect_intent(text)
        if gate:
            task = self.db.task_create(
                f"طلب يحتاج موافقة ({gate})", text, status="pending_approval",
                gate=gate, user_id=user_id)
            self.db.audit("approval_gate", f"{gate}: {text[:120]}")
            return {
                "reply": ("وقفت قبل التنفيذ لأن الطلب فيه خطوة حساسة "
                          f"({gate}). لو موافق، أكّد من زر الموافقة على المهمة رقم {task['id']} "
                          "أو عبر POST /api/tasks/{id}/approve."),
                "intent": intent, "needs_approval": True, "gate": gate, "task_id": task["id"],
            }

        # أفعال محلية حقيقية بدون نموذج
        if intent == "create_agent":
            name, spec = parse_create_agent(text)
            existing = self.db.agent_by_name(name)
            if existing:
                return {"reply": f"المساعد «{name}» موجود أصلًا (رقم {existing['id']}).",
                        "intent": intent, "agent": existing}
            agent = self.db.agent_create(
                name, persona=f"مساعد متخصص في {spec}" if spec else "مساعد متخصص",
                specialty=spec, instructions=f"أنت {name}. تخصصك: {spec or 'عام'}. رد بالعربية المصرية ببساطة.",
                tools=["chat"])
            self.db.task_create("إنشاء مساعد", text, f"أُنشئ {name}", agent_id=agent["id"], user_id=user_id)
            return {"reply": f"تمام، أنشأت المساعد «{name}»" + (f" متخصص في {spec}." if spec else "."),
                    "intent": intent, "agent": agent}

        if intent == "list_agents":
            agents = self.db.agents_list()
            lines = [f"- {a['name']} ({a['specialty'] or 'عام'})"
                     + ("" if a["enabled"] else " [معطّل]") for a in agents]
            return {"reply": "المساعدون المتاحون:\n" + "\n".join(lines),
                    "intent": intent, "agents": agents}

        if intent == "remember":
            value = re.sub(r"^(افتكر|تذكّر|تذكر|احفظ|remember)[:\s]*", "", text, flags=re.I)
            key = value[:40]
            self.db.memory_set("long", key, value, user_id)
            return {"reply": f"حفظت في الذاكرة الطويلة: «{value}». تقدر تعدّلها أو تحذفها من /api/memory.",
                    "intent": intent}

        if intent == "github":
            query = re.sub(r".*(?:ابحث|دور|search)\s+(?:عن\s+)?", "", text, flags=re.I)
            query = query.replace("github", "").replace("جيت هب", "").strip() or text
            try:
                res = github_engine.search(query, limit=5)
            except Exception as e:
                return {"reply": f"بحث GitHub فشل: {e}", "intent": intent}
            lines = [f"أفضل نتائج GitHub عن «{query}» (مرتبة بدرجة الجودة لا النجوم فقط):"]
            for r in res["results"]:
                lines.append(f"- {r['full_name']} — درجة {r['score']}/100، ترخيص {r['license'] or 'غير واضح'}، "
                             f"نجوم {r['stars']}، آخر تحديث {str(r['pushed_at'])[:10]}")
            self.db.task_create("بحث GitHub", text, "\n".join(lines), user_id=user_id)
            return {"reply": "\n".join(lines), "intent": intent, "github": res}

        if intent == "image":
            prompt = re.sub(r"^(اعمل|أنشئ|انشئ|ارسم|صمّم|صمم)\s*(لي\s*)?(صورة|صور)?\s*", "", text)
            try:
                img = image_engine.generate(prompt or text)
            except Exception as e:
                return {"reply": f"توليد الصورة فشل: {e}", "intent": intent}
            self.db.task_create("توليد صورة", text, img["file"], user_id=user_id)
            return {"reply": f"جهزت الصورة بمحرك {img['engine']}: {img['url']}"
                             + (f" ({img['note']})" if img.get("note") else ""),
                    "intent": intent, "image": img}

        if intent == "plan":
            plan = split_plan(text)
            self.db.task_create("خطة", text, "\n".join(plan), user_id=user_id)
            return {"reply": "\n".join(plan), "intent": intent, "plan": plan}

        # محادثة عامة/كود/ترجمة عبر النموذج مع شخصية المساعد المتخصص والذاكرة
        agent = None
        if agent_name:
            agent = self.db.agent_by_name(agent_name)
        if not agent and intent in SPECIALIST_BY_INTENT:
            agent = self.db.agent_by_name(SPECIALIST_BY_INTENT[intent])
        system = ("أنت مساعد شخصي ذكي. افهم العربية المصرية والفصحى والإنجليزية، "
                  "حتى لو الكلام مختصر أو فيه أخطاء إملائية. رد بلغة المستخدم وببساطة.")
        if agent and agent["enabled"]:
            system += f"\nأنت {agent['name']}. {agent['persona']}. {agent['instructions']}"
        prefs = self.db.memory_list("preference", user_id)
        if prefs:
            system += "\nتفضيلات المستخدم: " + "؛ ".join(p["value"] for p in prefs[:10])
        task_type = "code" if intent == "code" else "chat"
        result = self.router.chat(
            [{"role": "system", "content": system},
             {"role": "user", "content": text}], task_type=task_type)
        self.db.memory_set("short", f"last:{user_id}", text, user_id)
        self.db.task_create(intent, text, result["text"][:2000],
                            agent_id=agent["id"] if agent else None, user_id=user_id)
        return {"reply": result["text"], "intent": intent,
                "provider": result["provider"],
                "agent": agent["name"] if agent else "المساعد الرئيسي"}
