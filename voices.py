"""Engine registry and local speech adapters. Never execute a scanned interpreter."""
import base64
from contextlib import contextmanager, suppress
import json
import os
from pathlib import Path
import shutil
import subprocess
import time
import wave


ROOT = Path(__file__).resolve().parent



class RenderError(Exception):
    """A user-facing diagnostic without filenames or manuscript content."""


class Cancelled(Exception):
    pass


def find_ffmpeg():
    binary = shutil.which("ffmpeg")
    if not binary:
        try:
            from imageio_ffmpeg import get_ffmpeg_exe
            binary = get_ffmpeg_exe()
        except (ImportError, RuntimeError):
            pass
    return binary


def engines(extra=None, report=None):
    available, messages = [], []
    if os.name == "nt":
        try:
            import pythoncom
            from win32com.client import Dispatch
            pythoncom.CoInitialize()
            try:
                names = [v.GetDescription() for v in Dispatch("SAPI.SpVoice").GetVoices()]
            finally:
                pythoncom.CoUninitialize()
            voices = [{"id": str(i), "name": "涵涵 · 中文（台灣）" if "Hanhan" in n
                       else n.removeprefix("Microsoft ").replace(" Desktop - ", " · ")}
                      for i, n in enumerate(names)]
            if voices:
                voices.sort(key=lambda item: "涵涵" not in item["name"])
                available.append({"id": "sapi", "name": "Windows SAPI", "voices": voices, "mode": "local"})
        except Exception:
            messages.append("無法載入 Windows SAPI，請確認已安裝桌面語音與 pywin32。")

    from audio_sources import EDGE
    from catalog import qwen_catalog

    qwen, notes, details = qwen_catalog(extra)
    if report is not None:
        report.update(details)
    available.extend(qwen)
    messages.extend(notes)
    available.append({"id": "edge", "name": "Edge TTS", "mode": "edge",
                      "voices": [{"id": key, "name": name} for key, name in EDGE.items()]})
    if not find_ffmpeg():
        messages.append("找不到 FFmpeg，請安裝 FFmpeg 或 imageio-ffmpeg 後再啟動。")
    return available, messages


def read_pcm(path, rate):
    with wave.open(str(path), "rb") as stream:
        if (stream.getframerate(), stream.getnchannels(), stream.getsampwidth()) != (rate, 1, 2):
            raise RenderError("模型輸出的音訊格式不符，請檢查取樣率。")
        frames = stream.readframes(stream.getnframes())
    path.unlink()
    return frames


@contextmanager
def sapi_voice(voice, folder, cancel):
    import pythoncom
    from win32com.client import Dispatch

    pythoncom.CoInitialize()
    try:
        speaker = Dispatch("SAPI.SpVoice")
        speaker.Voice = speaker.GetVoices().Item(int(voice))
        path = folder / "speech.wav"

        def speak(text):
            stream = Dispatch("SAPI.SpFileStream")
            stream.Format.Type = 22  # SAFT22kHz16BitMono
            stream.Open(str(path), 3, False)
            try:
                speaker.AllowAudioOutputFormatChangesOnNextSet = False
                speaker.AudioOutputStream = stream
                speaker.Speak(text, 16 | 1)  # SVSFIsNotXML + SVSFlagsAsync
                while not speaker.WaitUntilDone(100):
                    if cancel.is_set():
                        speaker.Speak("", 2 | 16)  # Purge pending speech.
                        raise Cancelled
            finally:
                stream.Close()
            return read_pcm(path, 22050)

        yield 22050, speak
    finally:
        pythoncom.CoUninitialize()


def stop_child(proc):
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
    if proc.stdin and not proc.stdin.closed:
        with suppress(OSError):
            proc.stdin.close()


@contextmanager
def qwen_voice(voice, folder, cancel, *, config, reference=None, transcript="", profile=None, profiles=None, extract=False):
    # Traditional characters can trigger Cantonese even with language="Chinese".
    # Adapt only the Mandarin model input, never the manuscript or chapter titles.
    from opencc import OpenCC
    convert = OpenCC("t2s").convert if voice in {"reference", "warm", "calm", "Vivian", "Serena", "Uncle_Fu"} else str
    with (folder / "worker.log").open("wb") as logs:
        proc = subprocess.Popen(
            [config["python"], "-I", str(ROOT / "qwen_worker.py"), voice],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE if extract else logs, stderr=logs, cwd=folder,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        def speak(text, slot=None):
            packet = convert(text) if slot is None else {"text": convert(text), "slot": slot}
            try:
                proc.stdin.write(json.dumps(packet).encode("ascii") + b"\n")
                proc.stdin.flush()
            except (BrokenPipeError, OSError) as exc:
                raise RenderError("無法連線到 Qwen3-TTS，請檢查模型環境。") from exc
            path = folder / "part.wav"
            wait_for(path)
            return read_pcm(path, 24000)

        def wait_for(path):
            start = time.monotonic()
            while not path.is_file():
                if cancel.wait(0.1):
                    raise Cancelled
                if proc.poll() is not None and not path.is_file():
                    raise RenderError("Qwen3-TTS 合成失敗，請確認模型、套件及可用記憶體。")
                if time.monotonic() - start > 1800:
                    raise RenderError("單段合成已超過 30 分鐘，請縮短文字或確認 GPU 設定。")

        try:
            # Private inputs travel through the worker pipe, never CLI arguments or job metadata.
            header = {"runtime": config, "extract": extract}
            if profiles is not None:
                header["profiles"] = profiles
            elif profile is not None:
                header["profile"] = profile
            elif voice == "reference":
                header["reference"] = base64.b64encode(reference).decode("ascii")
                header["transcript"] = convert(transcript)
            proc.stdin.write(json.dumps(header).encode("ascii") + b"\n")
            proc.stdin.flush()
            if extract:
                # Drain the output even for large prompts. Do not put transcript or codec data on disk.
                deadline = time.monotonic() + 1800
                while True:
                    if cancel.is_set():
                        raise Cancelled
                    if time.monotonic() > deadline:
                        raise RenderError("建立音色逾時，請檢查模型設定。")
                    try:
                        raw, _ = proc.communicate(timeout=.3)
                        break
                    except subprocess.TimeoutExpired:
                        continue
                _, marker, result = raw.rpartition(b"\nPAGEVOX_PROFILE ")
                if proc.returncode or not marker:
                    raise RenderError("建立音色失敗，請檢查模型、套件及可用記憶體。")
                yield result.partition(b"\n")[0].decode("ascii")
            else:
                yield 24000, speak
        finally:
            stop_child(proc)
            if proc.stdout and not proc.stdout.closed:
                proc.communicate()


SPEAKERS = {"sapi": sapi_voice}
