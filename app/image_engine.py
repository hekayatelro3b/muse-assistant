"""Image Generation Engine — واجهة مفصولة عن المحرك.

المحركات: mock (PNG حقيقي مرسوم بالكود، بدون أي خدمة)،
huggingface (بمفتاح)، comfyui (عنوان خادم ComfyUI عندك).
تغيير المحرك = تغيير IMAGE_ENGINE في .env فقط.
"""
import hashlib
import json
import struct
import time
import urllib.request
import zlib
from pathlib import Path

from .config import ROOT, Config

OUT = ROOT / "generated"


def _png_bytes(width, height, pixel_fn):
    raw = bytearray()
    for y in range(height):
        raw.append(0)
        for x in range(width):
            raw += bytes(pixel_fn(x, y))

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(raw), 6))
            + chunk(b"IEND", b""))


def generate_mock(prompt, width=512, height=512):
    """صورة PNG فعلية مولّدة إجرائيًا من بصمة النص (تدرج + دوائر).
    ليست صورة ذكاء اصطناعي — تثبت خط الأنابيب حتى ربط محرك حقيقي."""
    h = hashlib.sha256(prompt.encode("utf-8")).digest()
    base = (h[0], h[1], h[2])
    accent = (h[3], h[4], h[5])
    circles = [(h[6 + i * 3] / 255 * width, h[7 + i * 3] / 255 * height,
                30 + h[8 + i * 3] % 90) for i in range(6)]

    def px(x, y):
        t = (x + y) / (width + height)
        r = int(base[0] * (1 - t) + accent[0] * t)
        g = int(base[1] * (1 - t) + accent[1] * t)
        b = int(base[2] * (1 - t) + accent[2] * t)
        for cx, cy, rad in circles:
            if (x - cx) ** 2 + (y - cy) ** 2 < rad ** 2:
                return (255 - r // 2, 255 - g // 2, 255 - b // 2)
        return (r, g, b)

    return _png_bytes(width, height, px)


def generate_huggingface(prompt):
    if not Config.HF_API_KEY or not Config.HF_IMAGE_MODEL:
        raise RuntimeError("اضبط HF_API_KEY وHF_IMAGE_MODEL في .env أولًا")
    url = f"https://api-inference.huggingface.co/models/{Config.HF_IMAGE_MODEL}"
    req = urllib.request.Request(
        url, data=json.dumps({"inputs": prompt}).encode(),
        headers={"Authorization": f"Bearer {Config.HF_API_KEY}",
                 "Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=180) as r:
        return r.read()


def generate_comfyui(prompt, workflow=None):
    """يرسل workflow إلى ComfyUI المحلي/السحابي عندك وينتظر الصورة.
    مرّر workflow JSON جاهزًا من ComfyUI (API format) وفيه __PROMPT__ مكان النص."""
    if workflow is None:
        raise RuntimeError(
            "ComfyUI يحتاج workflow بصيغة API: صدّره من واجهة ComfyUI "
            "(Save API Format) وضع __PROMPT__ مكان نص الوصف، ثم مرّره في الطلب.")
    wf = json.loads(json.dumps(workflow).replace("__PROMPT__", prompt.replace('"', "'")))
    req = urllib.request.Request(
        f"{Config.COMFYUI_URL}/prompt",
        data=json.dumps({"prompt": wf}).encode(),
        headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=30) as r:
        prompt_id = json.loads(r.read())["prompt_id"]
    for _ in range(120):
        time.sleep(2)
        with urllib.request.urlopen(f"{Config.COMFYUI_URL}/history/{prompt_id}", timeout=30) as r:
            hist = json.loads(r.read())
        if prompt_id in hist:
            for node in hist[prompt_id].get("outputs", {}).values():
                for img in node.get("images", []):
                    q = f"filename={img['filename']}&subfolder={img.get('subfolder','')}&type={img.get('type','output')}"
                    with urllib.request.urlopen(f"{Config.COMFYUI_URL}/view?{q}", timeout=60) as r:
                        return r.read()
    raise RuntimeError("ComfyUI لم يكمل خلال المهلة")


ENGINES = {"mock": lambda p, **kw: generate_mock(p, kw.get("width", 512), kw.get("height", 512)),
           "huggingface": lambda p, **kw: generate_huggingface(p),
           "comfyui": lambda p, **kw: generate_comfyui(p, kw.get("workflow"))}


def generate(prompt, engine=None, **kw):
    engine = engine or Config.IMAGE_ENGINE
    if engine not in ENGINES:
        raise RuntimeError(f"محرك صور غير معروف: {engine} (المتاح: {', '.join(ENGINES)})")
    data = ENGINES[engine](prompt, **kw)
    OUT.mkdir(parents=True, exist_ok=True)
    name = f"img-{int(time.time())}-{hashlib.md5(prompt.encode()).hexdigest()[:8]}.png"
    path = OUT / name
    path.write_bytes(data)
    return {"engine": engine, "file": name, "path": str(path),
            "bytes": len(data), "url": f"/api/image/file/{name}",
            "note": "صورة إجرائية تجريبية (Mock) وليست توليد ذكاء اصطناعي"
                    if engine == "mock" else ""}
