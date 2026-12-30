"""Local engines only. Model paths and interpreter come from the operator, never HTTP."""
from contextlib import contextmanager, suppress
import json
import os
from pathlib import Path
import shutil
import subprocess
import time
import wave


ROOT = Path(__file__).resolve().parent
CONFIG = ROOT / ".pagevox.json"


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


def engines():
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
                available.append({"id": "sapi", "name": "Windows SAPI", "voices": voices})
        except Exception:
            messages.append("無法載入 Windows SAPI，請確認已安裝桌面語音與 pywin32。")

    if CONFIG.is_file():
        try:
            config = json.loads(CONFIG.read_text(encoding="utf-8-sig"))
            if not Path(config["python"]).is_file():
                raise ValueError
            def model_type(key):
                path = Path(config[key])
                if not path.is_absolute() or not list(path.glob("*.safetensors")):
                    raise ValueError
                return json.loads((path / "config.json").read_text(encoding="utf-8"))["tts_model_type"]
            kind = model_type("model")
            if kind == "voice_design" and model_type("base") == "base":
                voices = [{"id": "warm", "name": "溫暖女聲 · 華語"},
                          {"id": "calm", "name": "沉穩男聲 · 華語"}]
                label = "Qwen3-TTS · VoiceDesign + Base"
            elif kind == "custom_voice":
                voices = [{"id": name, "name": name} for name in
                          ("Vivian", "Serena", "Dylan", "Eric", "Ryan", "Aiden", "Ono_Anna", "Sohee", "Uncle_Fu")]
                label = "Qwen3-TTS · CustomVoice"
            else:
                raise ValueError
            available.append({"id": "qwen", "name": label, "voices": voices})
        except (OSError, KeyError, TypeError, ValueError):
            messages.append("找不到完整的 Qwen3-TTS 模型或 Python，請檢查 .pagevox.json。")
    if not available:
        messages.append("尚無可用語音，請安裝 SAPI 桌面語音或設定本機 Qwen3-TTS。")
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
def qwen_voice(voice, folder, cancel):
    config = json.loads(CONFIG.read_text(encoding="utf-8-sig"))
    # Traditional characters can trigger Cantonese even with language="Chinese".
    # Adapt only the Mandarin model input, never the manuscript or chapter titles.
    from opencc import OpenCC
    convert = OpenCC("t2s").convert if voice in {"warm", "calm", "Vivian", "Serena", "Uncle_Fu"} else str
    with (folder / "worker.log").open("wb") as logs:
        proc = subprocess.Popen(
            [config["python"], "-I", str(ROOT / "qwen_worker.py"), str(CONFIG), voice],
            stdin=subprocess.PIPE, stdout=logs, stderr=logs, cwd=folder,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        path = folder / "part.wav"

        def speak(text):
            try:
                proc.stdin.write(json.dumps(convert(text)).encode("ascii") + b"\n")
                proc.stdin.flush()
            except (BrokenPipeError, OSError) as exc:
                raise RenderError("無法連線到 Qwen3-TTS，請檢查模型環境。") from exc
            start = time.monotonic()
            while not path.is_file():
                if cancel.wait(0.1):
                    raise Cancelled
                if proc.poll() is not None:
                    raise RenderError("Qwen3-TTS 合成失敗，請確認模型、套件及可用記憶體。")
                if time.monotonic() - start > 1800:
                    raise RenderError("單段合成已超過 30 分鐘，請縮短文字或確認 GPU 設定。")
            return read_pcm(path, 24000)

        try:
            yield 24000, speak
        finally:
            stop_child(proc)


SPEAKERS = {"sapi": sapi_voice, "qwen": qwen_voice}
