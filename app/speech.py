"""واجهات صوت STT/TTS قابلة للضبط.

بدون endpoint خارجي: Mock صريح — TTS يولّد ملف WAV بنغمة (ليس كلامًا)،
وSTT يرجع نصًا توضيحيًا. لربط محرك حقيقي ضع STT_URL/TTS_URL في .env
(أي خدمة تقبل POST وترد JSON/صوت، مثل Whisper عبر Groq أو خادمك الخاص).
"""
import json
import math
import struct
import time
import urllib.request
import wave
from pathlib import Path

from .config import ROOT, Config

OUT = ROOT / "generated"


def tts_mock(text):
    OUT.mkdir(parents=True, exist_ok=True)
    name = f"tts-{int(time.time())}.wav"
    path = OUT / name
    rate, dur = 16000, min(5.0, 0.5 + len(text) / 40)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        frames = b"".join(
            struct.pack("<h", int(6000 * math.sin(2 * math.pi * 440 * i / rate)))
            for i in range(int(rate * dur)))
        w.writeframes(frames)
    return {"engine": "mock", "file": name, "url": f"/api/image/file/{name}",
            "note": "Mock: ملف WAV بنغمة فقط، ليس صوتًا بشريًا. اربط TTS_URL لمحرك حقيقي."}


def tts(text):
    if Config.TTS_URL:
        req = urllib.request.Request(
            Config.TTS_URL, data=json.dumps({"text": text}).encode(),
            headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=120) as r:
            data = r.read()
        OUT.mkdir(parents=True, exist_ok=True)
        name = f"tts-{int(time.time())}.mp3"
        (OUT / name).write_bytes(data)
        return {"engine": "external", "file": name, "url": f"/api/image/file/{name}"}
    return tts_mock(text)


def stt(audio_bytes=None, filename="audio.ogg"):
    if Config.STT_URL:
        req = urllib.request.Request(
            Config.STT_URL, data=audio_bytes or b"",
            headers={"Content-Type": "application/octet-stream",
                     "X-Filename": filename}, method="POST")
        with urllib.request.urlopen(req, timeout=180) as r:
            data = json.loads(r.read().decode("utf-8"))
        return {"engine": "external", "text": data.get("text", "")}
    return {"engine": "mock", "text": "",
            "note": "Mock: لا يوجد محرك تفريغ مضبوط. اربط STT_URL (مثل Whisper) في .env."}
