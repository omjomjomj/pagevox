"""Stream speech to FFmpeg and publish a book only when encoding succeeds."""
from functools import partial
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import threading
import time
import uuid

from books import MAX_CHAPTERS, MAX_CHARS, clean, chunks, title_of
from voices import Cancelled, RenderError, SPEAKERS, find_ffmpeg, qwen_voice, stop_child
from audio_sources import decode_reference, edge_voice
from voice_library import VoiceLibrary
from dialogue import prepare_cast

FORMATS = {
    "mp3": ["-c:a", "libmp3lame", "-b:a", "96k"],
    "m4b": ["-c:a", "aac", "-b:a", "80k", "-f", "ipod"],
    "wav": ["-c:a", "pcm_s16le", "-rf64", "auto"],
}


def validate(payload, engines):
    if not isinstance(payload, dict):
        raise RenderError("請檢查朗讀設定。")
    engine = next((e for e in engines if e["id"] == payload.get("engine")), None)
    if not engine:
        raise RenderError("找不到指定的朗讀引擎，請重新掃描。")
    voice = next((v for v in engine["voices"] if v["id"] == payload.get("voice")), None)
    speed = payload.get("speed")
    fmt = payload.get("format")
    if (not voice or type(speed) not in (float, int) or not 0.6 <= speed <= 1.5
            or not isinstance(fmt, str) or fmt not in FORMATS):
        raise RenderError("請確認聲音、語速與輸出格式。")
    if engine.get("mode") == "edge" and payload.get("allowOnline") is not True:
        raise RenderError("請先確認允許將選取的文字傳送至 Microsoft Edge 語音服務。")
    if engine.get("mode") == "clone" and payload.get("ownVoice") is not True:
        raise RenderError("請先確認錄音是自己的聲音或已取得使用授權。")
    if "cast" in payload and engine.get("mode") != "clone":
        raise RenderError("多角色配音只接受本機 Qwen3-TTS Base 聲音庫。")
    preview = payload.get("preview") is True
    parts = payload.get("chapters")
    if not isinstance(parts, list) or not 1 <= len(parts) <= MAX_CHAPTERS:
        raise RenderError("請選擇 1 到 3,000 個章節。")
    chapters = []
    count = 0
    for part in parts:
        if not isinstance(part, dict) or not all(isinstance(part.get(k), str) for k in ("title", "text")):
            raise RenderError("章節資料不完整。")
        body = clean(part["text"])
        if not body or not re.search(r"\w", body):
            raise RenderError("已選章節含有空白或僅有標點，請先校訂或取消勾選。")
        if preview and "cast" not in payload:
            lines = (line for line in body.splitlines() if re.search(r"\w", line))
            body = ""
            for line in lines:
                body += (" " if body else "") + line
                if len(body) >= 48:
                    break
            body = body[:48]
        count += len(body)
        if count > MAX_CHARS:
            raise RenderError("選取內容超過 200 萬字，請分冊生成。")
        chapters.append((title_of(part["title"]) or "正文", body))
        if preview and "cast" not in payload:
            break
    title = payload.get("title")
    meta = dict(id=uuid.uuid4().hex, title=title_of(title) if isinstance(title, str) else "有聲書",
                engine=engine["id"], model=engine["name"], voice=voice["id"], speaker=voice["name"],
                speed=speed, format="mp3" if preview else fmt, preview=preview,
                created=int(time.time()), total=len(chapters), chars=count,
                status="running", progress=0, mode=engine.get("mode", "local"),
                message="正在連線到 Edge TTS" if engine.get("mode") == "edge" else "正在載入本機模型")
    return meta, chapters


def ff_escape(text):
    return re.sub(r"([\\=;#])", r"\\\1", title_of(text))


def remux(ffmpeg, source, output, marks, title, cancel):
    meta = source.with_suffix(".ffmeta")
    sections = [";FFMETADATA1", "title=" + ff_escape(title)]
    for label, start, end in marks:
        sections += ["[CHAPTER]", "TIMEBASE=1/1000", f"START={start}", f"END={end}",
                     "title=" + ff_escape(label)]
    meta.write_text("\n".join(sections) + "\n", encoding="utf-8")
    cmd = [ffmpeg, "-v", "error", "-nostdin", "-i", str(source), "-f", "ffmetadata",
           "-i", str(meta), "-map", "0:a:0", "-map_metadata", "1", "-map_chapters", "1",
           "-c:a", "copy", "-movflags", "+faststart", "-f", "ipod", str(output)]
    proc = subprocess.Popen(cmd, stderr=subprocess.DEVNULL)
    try:
        while proc.poll() is None:
            if cancel.wait(.1):
                raise Cancelled
        if proc.returncode:
            raise RenderError("無法寫入 M4B 章節標記，請檢查 FFmpeg 和磁碟空間。")
    finally:
        stop_child(proc)


def speech_segments(text, driver):
    if driver != "edge":
        yield from chunks(text, 110 if driver == "qwen" else 700)
        return
    # Bundle short lines to avoid a separate network round trip per paragraph.
    block = ""
    for piece in chunks(text, 780):
        if block and len(block) + len(piece) + 1 > 780:
            yield block
            block = ""
        block += ("\n" if block else "") + piece
    if block:
        yield block


def voice_segments(text, driver):
    if driver == "cast":
        for slot, turn in text:
            for piece in speech_segments(turn, "qwen"):
                yield slot, piece
    else:
        for piece in speech_segments(text, driver):
            yield None, piece


def encode(job, chapters, folder, output, cancel, update, driver, speaker):
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RenderError("找不到 FFmpeg，請完成安裝再試。")
    fmt, speed = job["format"], job["speed"]
    encoded = folder / "speech.m4b" if fmt == "m4b" else output
    marks, frames, done = [], 0, 0
    with speaker(job["voice"], folder, cancel) as (rate, speak):
        cmd = [ffmpeg, "-v", "error", "-nostdin", "-f", "s16le", "-ac", "1",
               "-ar", str(rate), "-i", "pipe:0", "-af", f"atempo={speed}",
               "-metadata", "title=" + job["title"], *FORMATS[fmt], str(encoded)]
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.DEVNULL)
        try:
            for index, (label, text) in enumerate(chapters, 1):
                start = round(frames * 1000 / (rate * speed))
                last_slot = None
                for slot, piece in voice_segments(text, driver):
                    if cancel.is_set():
                        raise Cancelled
                    update(progress=min(96, int(done * 96 / job["chars"])),
                           message=f"正在朗讀第 {index} / {len(chapters)} 章")
                    done += len(piece)
                    if not re.search(r"\w", piece):
                        continue
                    pcm = speak(piece) if slot is None else speak(piece, slot)
                    if cancel.is_set():
                        raise Cancelled
                    if not pcm:
                        raise RenderError("模型未產生聲音，請確認所選語音支援書稿語言。")
                    if last_slot is not None and slot != last_slot:
                        gap = round(rate * .12)
                        proc.stdin.write(b"\x00\x00" * gap)
                        frames += gap
                    last_slot = slot
                    proc.stdin.write(pcm)
                    frames += len(pcm) // 2
                if index < len(chapters):
                    silence = round(rate * .65)
                    proc.stdin.write(b"\x00\x00" * silence)
                    frames += silence
                marks.append((label, start, round(frames * 1000 / (rate * speed))))
            if not frames:
                raise RenderError("未產生語音，請檢查章節內容。")
            update(progress=97, message="正在封裝音檔")
            proc.stdin.close()
            deadline = time.monotonic() + 120
            while proc.poll() is None:
                if cancel.wait(.1):
                    raise Cancelled
                if time.monotonic() > deadline:
                    raise RenderError("音檔封裝逾時，請確認磁碟的可用空間。")
            if proc.returncode:
                raise RenderError("音檔編碼失敗，請檢查 FFmpeg 和磁碟空間。")
        finally:
            stop_child(proc)
    if cancel.is_set():
        raise Cancelled
    if fmt == "m4b":
        remux(ffmpeg, encoded, output, marks, job["title"], cancel)
    if output.stat().st_size < 128:
        raise RenderError("音檔不完整，請重新生成。")


class Studio:
    """A single local render slot prevents concurrent model loads on one GPU."""
    def __init__(self, data, engines):
        self.data = Path(data).resolve()
        self.data.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.engines = engines
        self.library = VoiceLibrary(self.data)
        self.lock = threading.Lock()
        self.active = None
        self.cancel = None
        self.recent = {}
        self.history()  # Expire old previews even if the history tab is never opened.

    @staticmethod
    def _recording(payload, upload):
        if upload is None:
            raise RenderError("請先選擇一段自己的錄音。")
        transcript = payload.get("transcript", "")
        if not isinstance(transcript, str) or len(transcript) > 800:
            raise RenderError("錄音逐字稿最多 800 字。")
        return dict(reference=decode_reference(upload), transcript=clean(transcript))

    def save_voice(self, payload, upload):
        if not isinstance(payload, dict) or payload.get("ownVoice") is not True:
            raise RenderError("請先確認錄音是自己的聲音或已取得使用授權。")
        engine = next((e for e in self.engines if e["id"] == payload.get("engine")
                       and e.get("mode") == "clone"), None)
        if not engine or "profileId" in payload:
            raise RenderError("請選擇本機 Qwen3-TTS Base 模型及新錄音。")
        name = self.library.available_name(payload.get("name"))
        recording = self._recording(payload, upload)
        job = dict(id=uuid.uuid4().hex, kind="save", engine=engine["id"], title=name,
                   status="running", progress=0, message="正在建立音色特徵")
        speaker = partial(qwen_voice, config=engine["_runtime"], extract=True, **recording)
        return self._enqueue(job, None, None, speaker, engine)

    def start(self, payload, upload=None):
        registry = self.engines
        job, chapters = validate(payload, registry)
        engine = next(e for e in registry if e["id"] == job["engine"])
        mode = job["mode"]
        if mode != "clone" and (upload is not None or payload.get("transcript")
                                or payload.get("ownVoice") or "profileId" in payload):
            raise RenderError("個人錄音及聲音庫只能用於本機聲音複製。")
        if "cast" in payload:
            if upload is not None or any(k in payload for k in ("transcript", "profileId", "allowOnline")):
                raise RenderError("多角色配音只能使用已儲存的本機音色。")
            chapters, profiles, roles = prepare_cast(payload, chapters, self.library, engine)
            job.update(mode="cast", total=len(chapters), speaker=f"多角色配音 · {roles} 個聲部 · {len(profiles)} 種音色",
                       chars=sum(len(text) for _, turns in chapters for _, text in turns))
            driver = "cast"
            speaker = partial(qwen_voice, config=engine["_runtime"], profiles=profiles)
        elif mode == "clone":
            driver = "qwen"
            if "profileId" in payload:
                if upload is not None or "transcript" in payload:
                    raise RenderError("請選擇聲音庫中的聲音或一段新錄音，不能同時使用。")
                job["speaker"], profile = self.library.load(payload["profileId"], engine)
                speaker = partial(qwen_voice, config=engine["_runtime"], profile=profile)
            else:
                speaker = partial(qwen_voice, config=engine["_runtime"], **self._recording(payload, upload))
        elif mode == "edge":
            driver, speaker = "edge", edge_voice
        elif "_runtime" in engine:
            driver, speaker = "qwen", partial(qwen_voice, config=engine["_runtime"])
        else:
            driver, speaker = job["engine"], SPEAKERS[job["engine"]]
        return self._enqueue(job, chapters, driver, speaker)

    def _enqueue(self, job, chapters, driver, speaker, save_engine=None):
        with self.lock:
            if self.active:
                raise RenderError("已有工作進行中，請稍候或先取消。")
            self.active, self.cancel = job, threading.Event()
            threading.Thread(target=self._run, args=(job, chapters, self.cancel, driver, speaker, save_engine),
                             daemon=True, name="pagevox-render").start()
            return dict(job)

    def _run(self, job, chapters, cancel, driver, speaker, save_engine):
        def update(**values):
            with self.lock:
                job.update(values)
        try:
            with tempfile.TemporaryDirectory(prefix=".render-", dir=self.data, ignore_cleanup_errors=True) as temp:
                folder = Path(temp)
                if save_engine is not None:
                    with speaker("reference", folder, cancel) as prompt:
                        update(progress=90, message="正在儲存聲音")
                    with self.lock:
                        if cancel.is_set():
                            raise Cancelled
                        item = self.library.add(job["title"], save_engine, prompt)
                        job.update(status="done", progress=100, message="已存入聲音庫", profile=item)
                        self.recent[job["id"]] = dict(job)
                        self.active = self.cancel = None
                    return
                ready = folder / "ready"
                ready.mkdir()
                output = ready / ("audio." + job["format"])
                encode(job, chapters, folder, output, cancel, update, driver, speaker)
                finished = dict(job, status="done", progress=100, size=output.stat().st_size,
                                message="試聽已就緒" if job["preview"] else "有聲書已完成")
                (ready / "info.json").write_text(json.dumps(finished, ensure_ascii=False), encoding="utf-8")
                with self.lock:
                    if cancel.is_set():
                        raise Cancelled
                    os.replace(ready, self.data / job["id"])
                    job.update(finished)
                    self.active = self.cancel = None
        except Cancelled:
            update(status="cancelled", message="已取消儲存" if save_engine else "已取消生成")
        except RenderError as exc:
            update(status="failed", message=str(exc))
        except Exception as exc:
            print("Render failed:", type(exc).__name__, flush=True)
            update(status="failed", message="合成失敗，請檢查語音引擎與可用磁碟空間。")
        finally:
            with self.lock:
                if job["status"] != "done":
                    self.recent[job["id"]] = dict(job)
                while len(self.recent) > 50:
                    self.recent.pop(next(iter(self.recent)))
                if self.active is job:
                    self.active = self.cancel = None

    def current(self):
        with self.lock:
            return dict(self.active) if self.active else None

    def stop(self, key):
        with self.lock:
            if self.active and self.active["id"] == key and self.active["status"] == "running":
                self.cancel.set()
                self.active["message"] = "正在取消"
                return True
            return False

    def get(self, key):
        if not re.fullmatch("[0-9a-f]{32}", key):
            return None
        with self.lock:
            if self.active and self.active["id"] == key:
                return dict(self.active)
            if key in self.recent:
                return self.recent[key]
        try:
            info = json.loads((self.data / key / "info.json").read_text(encoding="utf-8"))
            if info["id"] == key and info["format"] in FORMATS:
                return info
        except (OSError, KeyError, ValueError, TypeError):
            pass
        return None

    def delete(self, key):
        item = self.get(key)
        if not item or item["status"] != "done" or item.get("kind") == "save":
            return False
        with self.lock:
            folder = self.data / key
            (folder / ("audio." + item["format"])).unlink(missing_ok=True)
            (folder / "info.json").unlink(missing_ok=True)
            folder.rmdir()
            self.recent.pop(key, None)
            return True

    def history(self):
        items = []
        for path in self.data.glob("*/info.json"):
            item = self.get(path.parent.name)
            if item and item["status"] == "done":
                if not item["preview"]:
                    items.append(item)
                elif time.time() - item["created"] > 86400:
                    try:
                        self.delete(item["id"])
                    except OSError:
                        pass
        return sorted(items, key=lambda x: x["created"], reverse=True)
