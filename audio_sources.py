"""Online text synthesis and local reference decoding. No reference data enters Edge."""
import asyncio
from contextlib import contextmanager
import math
from pathlib import Path
import subprocess
import tempfile
from array import array

from voices import Cancelled, RenderError, find_ffmpeg

REFERENCE_LIMIT = 20 * 1024**2
FORMATS = {".mp3": "mp3", ".wav": "wav", ".flac": "flac", ".ogg": "ogg", ".opus": "ogg",
           ".m4a": "mov", ".aac": "aac", ".webm": "matroska"}
EDGE = {
    "zh-TW-HsiaoChenNeural": "曉臻 · 台灣華語（女）",
    "zh-TW-HsiaoYuNeural": "曉雨 · 台灣華語（女）",
    "zh-HK-HiuMaanNeural": "HiuMaan · 香港粵語（女）",
    "zh-HK-WanLungNeural": "WanLung · 香港粵語（男）",
    "zh-CN-XiaoxiaoNeural": "曉曉 · 普通話（女）",
    "zh-CN-YunxiNeural": "雲希 · 普通話（男）",
    "en-US-JennyNeural": "Jenny · 美式英語（女）",
    "en-US-GuyNeural": "Guy · 美式英語（男）",
    "en-GB-HollieNeural": "Hollie · 英式英語（女）",
    "en-GB-OliverNeural": "Oliver · 英式英語（男）",
    "ja-JP-NanamiNeural": "Nanami · 日語（女）",
    "ja-JP-KeitaNeural": "Keita · 日語（男）",
    "ko-KR-SunHiNeural": "SunHi · 韓語（女）",
}


def pcm(data, demuxer, seconds):
    """Force a known demuxer, bound decode length and disallow network protocols."""
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RenderError("找不到 FFmpeg，請重新啟動工作臺。")
    try:
        # Phone recordings may need seeks when the M4A index follows the media.
        with tempfile.TemporaryDirectory() as folder:
            source, protocols = "pipe:0", "pipe"
            if demuxer == "mov":
                source = str(Path(folder) / "sample.m4a")
                Path(source).write_bytes(data)
                data, protocols = None, "file"
            cmd = [ffmpeg, "-v", "error", "-nostdin", "-protocol_whitelist", protocols,
                   "-f", demuxer, "-i", source, "-t", str(seconds), "-map", "0:a:0", "-vn",
                   "-ar", "24000", "-ac", "1", "-f", "s16le", "pipe:1"]
            result = subprocess.run(cmd, input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                    timeout=30, check=True)
            return result.stdout
    except (OSError, subprocess.SubprocessError) as exc:
        raise RenderError("音檔無法解碼，請確認錄音格式或改用 WAV。") from exc


def decode_reference(upload):
    fmt = FORMATS.get(Path(upload.filename or "").suffix.lower())
    if not fmt:
        raise RenderError("請使用 WAV、MP3、M4A、AAC、FLAC、OGG、Opus 或 WebM 錄音。")
    data = upload.read(REFERENCE_LIMIT + 1)
    if not data or len(data) > REFERENCE_LIMIT:
        raise RenderError("請選擇非空白且不超過 20 MB 的錄音。")
    raw = pcm(data, fmt, 31)
    if not 3 * 48000 <= len(raw) <= 30 * 48000:
        raise RenderError("請選擇 3 至 30 秒的錄音，建議在安靜處錄製 5 至 15 秒。")
    samples = array("h", raw)
    mean = sum(samples) / len(samples)
    if math.sqrt(max(0, sum(s * s for s in samples) / len(samples) - mean * mean)) < 32:
        raise RenderError("錄音過小或沒有聲音，請重新錄製。")
    return raw


async def _read_edge(text, voice):
    from edge_tts import Communicate
    result = bytearray()
    client = Communicate(text, voice, connect_timeout=10, receive_timeout=35)
    async for event in client.stream():
        if event["type"] == "audio":
            result.extend(event["data"])
            if len(result) > 8 * 1024**2:
                raise ValueError("Oversized speech response")
    if not result:
        raise ValueError("Empty speech response")
    return bytes(result)


async def _request(text, voice, cancel):
    for attempt in range(3):
        if cancel.is_set():
            raise Cancelled
        task = asyncio.create_task(asyncio.wait_for(_read_edge(text, voice), timeout=65))
        try:
            while not task.done():
                if cancel.is_set():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
                    raise Cancelled
                await asyncio.wait([task], timeout=.15)
            return task.result()
        except Cancelled:
            raise
        except Exception as exc:
            if attempt == 2:
                from edge_tts.exceptions import NoAudioReceived
                if isinstance(exc, NoAudioReceived):
                    raise RenderError("Edge TTS 沒有回傳語音。請選擇符合書稿語言的其他聲音，再試聽一次。") from exc
                raise RenderError("Edge TTS 無法完成朗讀。請檢查網路連線，稍後重試或選擇本機聲音。") from exc
            for _ in range(10 * (attempt + 1)):
                if cancel.is_set():
                    raise Cancelled
                await asyncio.sleep(.1)


@contextmanager
def edge_voice(voice, folder, cancel):
    if voice not in EDGE:
        raise RenderError("找不到指定的 Edge 聲音。")
    with asyncio.Runner() as runner:
        def speak(text):
            data = runner.run(_request(text, voice, cancel))
            if cancel.is_set():
                raise Cancelled
            audio = pcm(data, "mp3", 600)
            if len(audio) >= 600 * 48000:
                raise RenderError("線上語音段落過長，請拆分文字。")
            return audio
        yield 24000, speak
