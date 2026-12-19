"""قاعدة بيانات SQLite: ذاكرة، مساعدون، مهام، استخدام، سجل عمليات."""
import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

_lock = threading.Lock()


def now():
    return datetime.now(timezone.utc).isoformat()


SCHEMA = """
CREATE TABLE IF NOT EXISTS memory(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT NOT NULL,            -- short | long | project | preference
  key TEXT NOT NULL,
  value TEXT NOT NULL,
  user_id TEXT NOT NULL DEFAULT 'owner',
  created_at TEXT, updated_at TEXT,
  UNIQUE(kind, key, user_id));
CREATE TABLE IF NOT EXISTS agents(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL UNIQUE,
  persona TEXT DEFAULT '',
  specialty TEXT DEFAULT '',
  instructions TEXT DEFAULT '',
  tools TEXT DEFAULT '[]',
  enabled INTEGER DEFAULT 1,
  created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS agent_memory(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  agent_id INTEGER NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL,
  created_at TEXT, UNIQUE(agent_id, key));
CREATE TABLE IF NOT EXISTS tasks(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id TEXT DEFAULT 'owner', agent_id INTEGER,
  title TEXT, input TEXT, output TEXT,
  status TEXT DEFAULT 'done',    -- done | pending_approval | approved | rejected | failed
  gate TEXT DEFAULT '',
  created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS usage_log(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  provider TEXT, model TEXT, task_type TEXT,
  input_chars INTEGER, output_chars INTEGER,
  ok INTEGER, error TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS audit_log(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  action TEXT, detail TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS webhook_events(
  event_id TEXT PRIMARY KEY, created_at TEXT);
CREATE TABLE IF NOT EXISTS projects(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT, source TEXT, license TEXT, path TEXT, created_at TEXT);
"""

SEED_AGENTS = [
    ("مساعد البرمجة", "مهندس برمجيات عملي", "Python وJavaScript وAndroid",
     "اكتب كودًا كاملًا قابلًا للتشغيل مع اختبارات، واشرح بالعربية ببساطة.", ["code", "github"]),
    ("مساعد أندرويد", "مطور أندرويد", "تطبيقات Android بـJava/Kotlin",
     "راعِ أن المستخدم يبني على هاتف أندرويد بدون كمبيوتر وبدون Google Play services.", ["code"]),
    ("مساعد البحث", "باحث تقني وعلمي", "بحث ومقارنة مصادر",
     "قارن المصادر، اذكر الروابط، وميّز المؤكد من غير المؤكد.", ["search", "github"]),
    ("مساعد الصور", "مصمم بصري", "توليد وتصميم الصور والشخصيات",
     "حوّل الوصف العربي إلى prompt احترافي وحافظ على ثبات الشخصية.", ["image"]),
    ("مساعد الفيديو", "صانع فيديو", "سيناريو ومونتاج وريلز",
     "خطط لمشاهد قصيرة مع تعليق وكابشن بالعربية المصرية.", ["image", "speech"]),
    ("مساعد تحليل الصور", "محلل بصري", "فهم الصور المرفقة",
     "صف الصورة بدقة واستخرج النصوص والعناصر المهمة.", ["vision"]),
    ("مساعد الصوت", "معالج صوت", "تحويل الكلام لنص والعكس",
     "فرّغ الصوت بدقة وراعِ اللهجة المصرية.", ["speech"]),
    ("مساعد الترجمة والكتابة", "محرر ومترجم", "ترجمة وكتابة عربي/إنجليزي",
     "حافظ على المعنى والأسلوب، واعرض بدائل عند الغموض.", ["chat"]),
    ("مساعد الملفات", "منظم مستندات", "إدارة الملفات والمستندات",
     "لخّص ونظّم وابحث في المستندات دون حذف أي شيء دون موافقة.", ["files"]),
    ("مساعد المشاريع والأتمتة", "مدير مشاريع", "تخطيط وأتمتة ومتابعة",
     "قسّم الهدف لمهام صغيرة وتابع الحالة وبلّغ بالنتيجة.", ["tasks", "github"]),
]


class DB:
    def __init__(self, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        with _lock:
            self.conn.executescript(SCHEMA)
            self.conn.commit()
        self.seed_agents()

    def _x(self, sql, params=()):
        with _lock:
            cur = self.conn.execute(sql, params)
            self.conn.commit()
            return cur

    def _q(self, sql, params=()):
        with _lock:
            return [dict(r) for r in self.conn.execute(sql, params).fetchall()]

    # ---------- ذاكرة ----------
    def memory_set(self, kind, key, value, user_id="owner"):
        self._x(
            "INSERT INTO memory(kind,key,value,user_id,created_at,updated_at) VALUES(?,?,?,?,?,?) "
            "ON CONFLICT(kind,key,user_id) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
            (kind, key, value, user_id, now(), now()))
        return self.memory_get(kind, key, user_id)

    def memory_get(self, kind, key, user_id="owner"):
        rows = self._q("SELECT * FROM memory WHERE kind=? AND key=? AND user_id=?", (kind, key, user_id))
        return rows[0] if rows else None

    def memory_list(self, kind=None, user_id="owner"):
        if kind:
            return self._q("SELECT * FROM memory WHERE kind=? AND user_id=? ORDER BY id", (kind, user_id))
        return self._q("SELECT * FROM memory WHERE user_id=? ORDER BY id", (user_id,))

    def memory_update(self, mid, value):
        self._x("UPDATE memory SET value=?, updated_at=? WHERE id=?", (value, now(), mid))
        rows = self._q("SELECT * FROM memory WHERE id=?", (mid,))
        return rows[0] if rows else None

    def memory_delete(self, mid):
        cur = self._x("DELETE FROM memory WHERE id=?", (mid,))
        return cur.rowcount > 0

    # ---------- مساعدون ----------
    def seed_agents(self):
        for name, persona, spec, instr, tools in SEED_AGENTS:
            self._x(
                "INSERT OR IGNORE INTO agents(name,persona,specialty,instructions,tools,enabled,created_at,updated_at)"
                " VALUES(?,?,?,?,?,1,?,?)",
                (name, persona, spec, instr, json.dumps(tools, ensure_ascii=False), now(), now()))

    def agent_create(self, name, persona="", specialty="", instructions="", tools=None):
        cur = self._x(
            "INSERT INTO agents(name,persona,specialty,instructions,tools,enabled,created_at,updated_at)"
            " VALUES(?,?,?,?,?,1,?,?)",
            (name, persona, specialty, instructions,
             json.dumps(tools or [], ensure_ascii=False), now(), now()))
        return self.agent_get(cur.lastrowid)

    def agent_get(self, aid):
        rows = self._q("SELECT * FROM agents WHERE id=?", (aid,))
        return self._agent_out(rows[0]) if rows else None

    def agent_by_name(self, name):
        rows = self._q("SELECT * FROM agents WHERE name=?", (name,))
        return self._agent_out(rows[0]) if rows else None

    def agents_list(self):
        return [self._agent_out(r) for r in self._q("SELECT * FROM agents ORDER BY id")]

    def agent_update(self, aid, **fields):
        allowed = {"name", "persona", "specialty", "instructions", "tools", "enabled"}
        sets, params = [], []
        for k, v in fields.items():
            if k in allowed:
                if k == "tools":
                    v = json.dumps(v, ensure_ascii=False)
                sets.append(f"{k}=?")
                params.append(v)
        if not sets:
            return self.agent_get(aid)
        sets.append("updated_at=?")
        params += [now(), aid]
        self._x(f"UPDATE agents SET {','.join(sets)} WHERE id=?", params)
        return self.agent_get(aid)

    def agent_delete(self, aid):
        self._x("DELETE FROM agent_memory WHERE agent_id=?", (aid,))
        cur = self._x("DELETE FROM agents WHERE id=?", (aid,))
        return cur.rowcount > 0

    @staticmethod
    def _agent_out(r):
        r = dict(r)
        try:
            r["tools"] = json.loads(r.get("tools") or "[]")
        except Exception:
            r["tools"] = []
        r["enabled"] = bool(r["enabled"])
        return r

    def agent_memory_set(self, aid, key, value):
        self._x("INSERT INTO agent_memory(agent_id,key,value,created_at) VALUES(?,?,?,?) "
                "ON CONFLICT(agent_id,key) DO UPDATE SET value=excluded.value",
                (aid, key, value, now()))

    def agent_memory_list(self, aid):
        return self._q("SELECT * FROM agent_memory WHERE agent_id=? ORDER BY id", (aid,))

    # ---------- مهام / استخدام / سجل ----------
    def task_create(self, title, inp, output="", status="done", gate="", agent_id=None, user_id="owner"):
        cur = self._x(
            "INSERT INTO tasks(user_id,agent_id,title,input,output,status,gate,created_at,updated_at)"
            " VALUES(?,?,?,?,?,?,?,?,?)",
            (user_id, agent_id, title, inp, output, status, gate, now(), now()))
        return self.task_get(cur.lastrowid)

    def task_get(self, tid):
        rows = self._q("SELECT * FROM tasks WHERE id=?", (tid,))
        return rows[0] if rows else None

    def tasks_list(self, limit=50):
        return self._q("SELECT * FROM tasks ORDER BY id DESC LIMIT ?", (limit,))

    def task_update(self, tid, status=None, output=None):
        t = self.task_get(tid)
        if not t:
            return None
        self._x("UPDATE tasks SET status=?, output=?, updated_at=? WHERE id=?",
                (status or t["status"], output if output is not None else t["output"], now(), tid))
        return self.task_get(tid)

    def usage_add(self, provider, model, task_type, in_chars, out_chars, ok, error=""):
        self._x("INSERT INTO usage_log(provider,model,task_type,input_chars,output_chars,ok,error,created_at)"
                " VALUES(?,?,?,?,?,?,?,?)",
                (provider, model, task_type, in_chars, out_chars, 1 if ok else 0, error, now()))

    def usage_today_count(self):
        today = datetime.now(timezone.utc).date().isoformat()
        rows = self._q("SELECT COUNT(*) c FROM usage_log WHERE substr(created_at,1,10)=?", (today,))
        return rows[0]["c"]

    def usage_list(self, limit=100):
        return self._q("SELECT * FROM usage_log ORDER BY id DESC LIMIT ?", (limit,))

    def audit(self, action, detail=""):
        self._x("INSERT INTO audit_log(action,detail,created_at) VALUES(?,?,?)", (action, detail, now()))

    def audit_list(self, limit=100):
        return self._q("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,))

    def webhook_seen(self, event_id):
        """True إن كان الحدث مكررًا (dedup)."""
        try:
            self._x("INSERT INTO webhook_events(event_id,created_at) VALUES(?,?)", (event_id, now()))
            return False
        except sqlite3.IntegrityError:
            return True

    def project_add(self, name, source, license_, path):
        cur = self._x("INSERT INTO projects(name,source,license,path,created_at) VALUES(?,?,?,?,?)",
                      (name, source, license_, path, now()))
        return cur.lastrowid

    def projects_list(self):
        return self._q("SELECT * FROM projects ORDER BY id DESC")
