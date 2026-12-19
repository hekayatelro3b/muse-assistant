"""GitHub Research & Development Engine.

بحث ومقارنة وقراءة README وتنزيل آمن لبيئة معزولة.
قواعد صارمة: لا نسخ/دمج دون ترخيص واضح، لا تنفيذ أي كود أو تعليمات
من المشروع المنزّل (محتواه بيانات غير موثوقة)، فحص مسارات الاستخراج.
"""
import io
import json
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from .config import ROOT, Config

API = "https://api.github.com"
SANDBOX = ROOT / "sandbox"


class GitHubError(Exception):
    pass


def _get(url, raw=False, timeout=30):
    headers = {"Accept": "application/vnd.github+json",
               "User-Agent": "personal-ai-assistant"}
    if Config.GITHUB_TOKEN:
        headers["Authorization"] = f"Bearer {Config.GITHUB_TOKEN}"
    if raw:
        headers["Accept"] = "application/vnd.github.raw+json"
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read()
            return body if raw else json.loads(body.decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise GitHubError(f"GitHub HTTP {e.code}: {e.read().decode('utf-8','replace')[:300]}")
    except Exception as e:
        raise GitHubError(str(e))


def score_repo(repo):
    """درجة مقارنة من 100: نشاط، حداثة، مشكلات، ترخيص، توثيق، شعبية (ليست وحدها)."""
    score, notes = 0, []
    lic = (repo.get("license") or {}).get("spdx_id")
    if lic and lic != "NOASSERTION":
        score += 25
        notes.append(f"ترخيص واضح: {lic}")
    else:
        notes.append("لا ترخيص واضح — لا يُنسخ ولا يُدمج")
    pushed = repo.get("pushed_at") or ""
    try:
        days = (datetime.now(timezone.utc)
                - datetime.fromisoformat(pushed.replace("Z", "+00:00"))).days
    except Exception:
        days = 9999
    if days <= 30:
        score += 25; notes.append(f"نشط: آخر دفع قبل {days} يوم")
    elif days <= 180:
        score += 15; notes.append(f"آخر دفع قبل {days} يوم")
    elif days <= 730:
        score += 5; notes.append(f"خامل نسبيًا: آخر دفع قبل {days} يوم")
    else:
        notes.append("مهجور غالبًا")
    issues = repo.get("open_issues_count", 0)
    stars = repo.get("stargazers_count", 0)
    if issues < 50:
        score += 15
    elif issues < 500:
        score += 8
    notes.append(f"مشكلات مفتوحة: {issues}")
    if repo.get("description"):
        score += 10; notes.append("يوجد وصف")
    if repo.get("homepage"):
        score += 5
    score += min(20, stars // 500)  # النجوم عامل صغير فقط
    notes.append(f"نجوم: {stars}")
    if repo.get("archived"):
        score -= 30; notes.append("مؤرشف (archived)")
    if repo.get("fork"):
        score -= 5; notes.append("نسخة fork")
    return max(0, min(100, score)), notes


def summarize(repo):
    score, notes = score_repo(repo)
    return {
        "full_name": repo.get("full_name"),
        "url": repo.get("html_url"),
        "description": repo.get("description"),
        "language": repo.get("language"),
        "stars": repo.get("stargazers_count"),
        "forks": repo.get("forks_count"),
        "open_issues": repo.get("open_issues_count"),
        "license": (repo.get("license") or {}).get("spdx_id"),
        "pushed_at": repo.get("pushed_at"),
        "archived": repo.get("archived"),
        "score": score,
        "notes": notes,
    }


def search(query, limit=10):
    q = urllib.parse.quote(query)
    data = _get(f"{API}/search/repositories?q={q}&sort=stars&order=desc&per_page={limit}")
    results = [summarize(r) for r in data.get("items", [])]
    results.sort(key=lambda r: r["score"], reverse=True)
    return {"total": data.get("total_count"), "results": results}


def readme(full_name, max_chars=8000):
    owner, repo = full_name.split("/", 1)
    try:
        body = _get(f"{API}/repos/{owner}/{repo}/readme", raw=True)
    except GitHubError:
        # بديل عند بلوغ حد API بدون مفتاح: الملف الخام مباشرة
        req = urllib.request.Request(
            f"https://raw.githubusercontent.com/{owner}/{repo}/HEAD/README.md",
            headers={"User-Agent": "personal-ai-assistant"})
        with urllib.request.urlopen(req, timeout=30) as r:
            body = r.read()
    return body.decode("utf-8", "replace")[:max_chars]


def repo_info(full_name):
    owner, repo = full_name.split("/", 1)
    return summarize(_get(f"{API}/repos/{owner}/{repo}"))


def download(full_name, db=None, allow_no_license=False):
    """تنزيل zipball وفكّه في sandbox/ بعد فحص الترخيص. لا تنفيذ لأي شيء."""
    info = repo_info(full_name)
    lic = info["license"]
    if (not lic or lic == "NOASSERTION") and not allow_no_license:
        raise GitHubError(
            f"رفض التنزيل: {full_name} بلا ترخيص واضح ({lic}). "
            "لا نسخ ولا دمج دون ترخيص. للاطلاع فقط مرّر allow_no_license=true صراحة.")
    owner, repo = full_name.split("/", 1)
    body = _get(f"{API}/repos/{owner}/{repo}/zipball", raw=True, timeout=120)
    dest = SANDBOX / f"{owner}__{repo}"
    dest.mkdir(parents=True, exist_ok=True)
    files = []
    with zipfile.ZipFile(io.BytesIO(body)) as z:
        for member in z.namelist():
            target = (dest / member).resolve()
            if not str(target).startswith(str(dest.resolve())):
                raise GitHubError(f"مسار خطير داخل الأرشيف: {member}")
            files.append(member)
        z.extractall(dest)
    # فحص بسيط: ملفات تنفيذية/سكريبتات تثبيت — تُذكر ولا تُنفّذ أبدًا
    risky = [f for f in files if f.lower().endswith(
        (".sh", ".bat", ".exe", ".ps1", "setup.py", "install.sh", "postinstall.js"))]
    has_tests = any("test" in f.lower() for f in files)
    has_license_file = any(Path(f).name.lower().startswith(("license", "copying")) for f in files)
    if db:
        db.project_add(full_name, info["url"], lic or "", str(dest))
        db.audit("github_download", f"{full_name} license={lic} files={len(files)}")
    return {
        "full_name": full_name, "license": lic, "path": str(dest),
        "files_count": len(files), "has_tests": has_tests,
        "has_license_file": has_license_file,
        "risky_files_not_executed": risky[:20],
        "warning": "لم يُنفَّذ أي كود من المشروع. راجع الترخيص والاعتماديات قبل أي استخدام أو دمج.",
        "score": info["score"], "notes": info["notes"],
    }
