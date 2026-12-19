"""اختبارات حقيقية بـunittest (بدون pytest). شغّل: python3 -m unittest discover -s tests -v"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DB_PATH", tempfile.mktemp(suffix=".db"))

from app import github_engine, image_engine, speech, whatsapp
from app.db import DB
from app.master import MasterAgent, detect_gate, detect_intent, parse_create_agent
from app.models_router import ModelRouter, ProviderError, chat_mock


def fresh_db():
    return DB(tempfile.mktemp(suffix=".db"))


class TestRouter(unittest.TestCase):
    def test_mock_works_without_key(self):
        out = chat_mock([{"role": "user", "content": "سلام"}])
        self.assertIn("تجريبي", out)

    def test_fallback_to_mock(self):
        def boom(messages):
            raise ProviderError("down")
        r = ModelRouter(db=fresh_db(), providers={"gemini": boom, "mock": chat_mock})
        res = r.chat([{"role": "user", "content": "هلا"}], task_type="chat")
        self.assertEqual(res["provider"], "mock")
        self.assertFalse(res["attempts"][0]["ok"])

    def test_usage_logged(self):
        db = fresh_db()
        ModelRouter(db=db).chat([{"role": "user", "content": "هلا"}])
        self.assertGreaterEqual(len(db.usage_list()), 1)


class TestMemoryAndAgents(unittest.TestCase):
    def setUp(self):
        self.db = fresh_db()

    def test_seed_ten_agents(self):
        self.assertEqual(len(self.db.agents_list()), 10)

    def test_agent_crud(self):
        a = self.db.agent_create("اختبار", specialty="تجربة", tools=["chat"])
        self.assertEqual(self.db.agent_get(a["id"])["name"], "اختبار")
        a = self.db.agent_update(a["id"], enabled=0, specialty="جديد")
        self.assertFalse(a["enabled"])
        self.assertEqual(a["specialty"], "جديد")
        self.assertTrue(self.db.agent_delete(a["id"]))
        self.assertIsNone(self.db.agent_get(a["id"]))

    def test_memory_crud(self):
        m = self.db.memory_set("long", "لون", "أزرق")
        self.assertEqual(self.db.memory_get("long", "لون")["value"], "أزرق")
        self.db.memory_update(m["id"], "أخضر")
        self.assertEqual(self.db.memory_get("long", "لون")["value"], "أخضر")
        self.assertTrue(self.db.memory_delete(m["id"]))


class TestMaster(unittest.TestCase):
    def setUp(self):
        self.db = fresh_db()
        self.master = MasterAgent(self.db, ModelRouter(db=self.db))

    def test_approval_gates(self):
        for text, gate in [("ادفع الاشتراك", "payment"), ("انشر التطبيق للعامة", "publish"),
                           ("احذف كل البيانات", "delete"), ("rm -rf /", "dangerous")]:
            self.assertEqual(detect_gate(text), gate, text)
        res = self.master.handle("ادفع ١٠٠ جنيه")
        self.assertTrue(res["needs_approval"])
        self.assertEqual(self.db.task_get(res["task_id"])["status"], "pending_approval")

    def test_intents(self):
        self.assertEqual(detect_intent("اعمل صورة قطة"), "image")
        self.assertEqual(detect_intent("ترجم دي"), "translate")

    def test_create_agent_arabic(self):
        name, spec = parse_create_agent("اعمل مساعد اسمه نور متخصص في الأكل المصري")
        self.assertEqual(name, "نور")
        self.assertIn("الأكل", spec)
        res = self.master.handle("اعمل مساعد اسمه نور متخصص في الأكل المصري")
        self.assertIsNotNone(self.db.agent_by_name("نور"))

    def test_remember_and_list(self):
        self.master.handle("افتكر إني بحب الردود المختصرة")
        self.assertTrue(self.db.memory_list("long"))
        res = self.master.handle("المساعدين")
        self.assertIn("مساعد البرمجة", res["reply"])

    def test_chat_mock_reply(self):
        res = self.master.handle("إزيك عامل إيه؟")
        self.assertIn("reply", res)


class TestWhatsApp(unittest.TestCase):
    def test_verify(self):
        os.environ["WHATSAPP_VERIFY_TOKEN"] = "tok123"
        from app.config import Config
        Config.WHATSAPP_VERIFY_TOKEN = "tok123"
        ok = whatsapp.verify_webhook({"hub.mode": ["subscribe"],
                                      "hub.verify_token": ["tok123"],
                                      "hub.challenge": ["42"]})
        self.assertEqual(ok, "42")
        bad = whatsapp.verify_webhook({"hub.mode": ["subscribe"],
                                       "hub.verify_token": ["wrong"],
                                       "hub.challenge": ["42"]})
        self.assertIsNone(bad)

    def test_parse_and_dedup(self):
        payload = {"entry": [{"changes": [{"value": {
            "contacts": [{"wa_id": "20100", "profile": {"name": "Test"}}],
            "messages": [{"id": "wamid.1", "from": "20100", "type": "text",
                          "text": {"body": "سلام"}}]}}]}]}
        events = whatsapp.parse_events(payload)
        self.assertEqual(events[0]["text"], "سلام")
        db = fresh_db()
        master = MasterAgent(db, ModelRouter(db=db))
        first = whatsapp.handle_webhook(payload, db, master)
        second = whatsapp.handle_webhook(payload, db, master)
        self.assertEqual(first[0]["status"], "handled")
        self.assertTrue(first[0]["send"]["dry_run"])  # لا إرسال فعلي بدون مفاتيح
        self.assertEqual(second[0]["status"], "duplicate_ignored")


class TestGitHubParsing(unittest.TestCase):
    def test_score_license_and_activity(self):
        from datetime import datetime, timezone
        repo = {"license": {"spdx_id": "MIT"}, "pushed_at": datetime.now(timezone.utc).isoformat(),
                "open_issues_count": 3, "stargazers_count": 2000,
                "description": "x", "homepage": "https://example.com"}
        score, notes = github_engine.score_repo(repo)
        self.assertGreater(score, 70)
        repo2 = dict(repo, license=None, archived=True)
        score2, _ = github_engine.score_repo(repo2)
        self.assertLess(score2, score)

    def test_summarize(self):
        s = github_engine.summarize({"full_name": "a/b", "license": {"spdx_id": "Apache-2.0"}})
        self.assertEqual(s["license"], "Apache-2.0")


class TestImageSpeech(unittest.TestCase):
    def test_mock_png_is_real_png(self):
        data = image_engine.generate_mock("قطة برتقالية", 64, 64)
        self.assertTrue(data.startswith(b"\x89PNG"))
        res = image_engine.generate("اختبار", engine="mock", width=32, height=32)
        self.assertTrue(Path(res["path"]).exists())
        self.assertGreater(res["bytes"], 100)

    def test_speech_mock_labeled(self):
        self.assertIn("Mock", speech.tts("سلام")["note"])
        self.assertIn("Mock", speech.stt()["note"])


if __name__ == "__main__":
    unittest.main()
