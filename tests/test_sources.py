"""Model discovery and voice source boundaries. No network or user recordings."""
from contextlib import contextmanager
import asyncio
import io
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import AsyncMock, patch
import wave

from werkzeug.datastructures import FileStorage

from app import create_app
from audio_sources import EDGE, _request, decode_reference
from catalog import discover, qwen_catalog, search_path
from render import speech_segments
from voices import Cancelled, RenderError, find_ffmpeg

HEADERS = {"X-PageVox": "1"}
BOOK = dict(title="海風", engine="edge", voice=next(iter(EDGE)), speed=1, format="mp3",
            chapters=[{"title": "車站", "text": "旅人正在等車。"}])


def fixture_model(root, kind="base"):
    root.mkdir(parents=True, exist_ok=True)
    (root / "config.json").write_text(json.dumps({
        "model_type": "qwen3_tts", "tts_model_type": kind, "tts_model_size": "1b7"}))
    (root / "speech_tokenizer").mkdir()
    for filename in ("tokenizer_config.json", "vocab.json", "merges.txt", "speech_tokenizer/config.json"):
        (root / filename).write_text("{}")
    for filename in ("model.safetensors", "speech_tokenizer/model.safetensors"):
        (root / filename).write_bytes((2).to_bytes(8, "little") + b"{}\0")


def audio_bytes(seconds=4, sample=b"\x00\x10\x00\xf0"):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setparams((1, 2, 24000, 0, "NONE", "NONE"))
        wav.writeframes(sample * int(seconds * 12000))
    return buf.getvalue()


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()

    def test_dedup_spots_invalid_lfs_and_bad_parent(self):
        (self.root / "config.json").write_text("broken")
        model = self.root / "speech" / "qwen"
        fixture_model(model)
        results, scan = discover([self.root, self.root])
        self.assertEqual(len(results), 1)
        self.assertTrue(results[0]["complete"])
        self.assertEqual(scan["skipped"], 1)
        (model / "model.safetensors").write_text("version https://git-lfs.github.com/spec/v1")
        self.assertFalse(discover([self.root])[0][0]["complete"])

    def test_base_with_no_designer_provides_clone(self):
        fixture_model(self.root / "base")
        with patch("catalog.settings", return_value=({}, {"python": sys.executable})), \
             patch("catalog.search_roots", return_value=[self.root]):
            engines, _, report = qwen_catalog()
            self.assertEqual([e["mode"] for e in engines], ["clone"])
            self.assertEqual(report["models"][0]["engine"], engines[0]["id"])
            fixture_model(self.root / "studio", "voice_design")
            fixture_model(self.root / "custom", "custom_voice")
            engines, _, _ = qwen_catalog()
            self.assertEqual(len(engines), 3)
            style = next(e for e in engines if "VoiceDesign" in e["name"])
            self.assertEqual(style["_runtime"]["base"], str(self.root / "base"))

    def test_limits_and_untrusted_roots(self):
        for folder in ("one", "two", "three"):
            (self.root / folder).mkdir()
        self.assertTrue(discover([self.root], budget=2)[1]["truncated"])
        for bad in (str(self.root.anchor), "//host/share", r"\\host\share", "../models", "https://example.org"):
            with self.assertRaises(ValueError):
                search_path(bad)

    def test_scanning_does_not_expose_interpreter_or_invent_an_engine(self):
        fixture_model(self.root / "model")
        with patch("catalog.settings", return_value=({}, None)), \
             patch("catalog.search_roots", return_value=[self.root]), \
             patch.dict(sys.modules, {"win32com.client": None}):
            client = create_app(self.root / "data").test_client()
            self.assertEqual([e["id"] for e in client.get("/api/studio").json["engines"]], ["edge"])
            result = client.post("/api/models/scan", headers=HEADERS, json={"path": str(self.root)})
            self.assertFalse(result.json["scan"]["runtime"])
            self.assertTrue(result.json["scan"]["models"][0]["complete"])
            self.assertNotIn("engine", result.json["scan"]["models"][0])
            self.assertEqual(client.post("/api/models/scan", headers=HEADERS, json={"path": "//remote/dir"}).status_code, 400)
            self.assertEqual(client.post("/api/models/scan", json={}).status_code, 403)


class SpeechTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.data = Path(self.temp.name)
        self.clone = {**BOOK, "engine": "model", "voice": "reference", "ownVoice": True}
        registry = [{"id": "model", "name": "Base", "mode": "clone",
                     "voices": [{"id": "reference", "name": "我的聲音"}],
                     "_runtime": {"python": "/example/bin/python"}},
                    {"id": "edge", "mode": "edge", "name": "Edge TTS",
                     "voices": [{"id": BOOK["voice"], "name": "Edge"}]}]
        with patch("app.engines", return_value=(registry, [])):
            self.client = create_app(self.data).test_client()

    def send(self, payload, clip=None):
        if clip is None:
            return self.client.post("/api/jobs", headers=HEADERS, json=payload)
        form = {"payload": (io.BytesIO(json.dumps(payload).encode()), "book.json"),
                "reference": (io.BytesIO(clip), "private.wav")}
        return self.client.post("/api/jobs", headers=HEADERS, data=form)

    def finish(self, job):
        self.assertEqual(job.status_code, 202, job.json)
        for _ in range(150):
            state = self.client.get("/api/jobs/" + job.json["id"]).json
            if state["status"] != "running":
                self.assertEqual(state["status"], "done", state)
                return state
            time.sleep(.05)
        self.fail("Render timed out")

    @patch("audio_sources._read_edge", new_callable=AsyncMock)
    def test_edge_requires_explicit_consent_rejects_recordings(self, network):
        self.assertEqual(self.send(BOOK).status_code, 400)
        self.assertEqual(self.send({**BOOK, "allowOnline": "true"}).status_code, 400)
        self.assertEqual(self.send({**BOOK, "allowOnline": True, "transcript": "private"}).status_code, 400)
        self.assertEqual(self.send({**BOOK, "allowOnline": True}, audio_bytes()).status_code, 400)
        network.assert_not_called()

    @unittest.skipUnless(find_ffmpeg(), "FFmpeg required")
    def test_edge_sends_only_selected_text_and_voice(self):
        with patch("audio_sources._read_edge", new_callable=AsyncMock, return_value=b"speech") as network, \
             patch("audio_sources.pcm", return_value=b"\x00\x01" * 24000):
            self.finish(self.send({**BOOK, "allowOnline": True}))
            network.assert_awaited_once_with(BOOK["chapters"][0]["text"], BOOK["voice"])

    def test_edge_retries_same_voice_and_reports_no_audio(self):
        from edge_tts.exceptions import NoAudioReceived
        failure = NoAudioReceived("No audio")
        with patch("audio_sources._read_edge", new_callable=AsyncMock, side_effect=failure) as network, \
             patch("audio_sources.asyncio.sleep", new_callable=AsyncMock):
            with self.assertRaisesRegex(RenderError, "其他聲音"):
                asyncio.run(_request("早安", BOOK["voice"], threading.Event()))
            self.assertEqual(network.await_count, 3)
            self.assertTrue(all(c.args == ("早安", BOOK["voice"]) for c in network.await_args_list))

    def test_edge_cancellation_and_bounded_segments(self):
        stop = threading.Event()
        stop.set()
        with self.assertRaises(Cancelled):
            asyncio.run(_request("test", BOOK["voice"], stop))
        segments = list(speech_segments("一行\n兩行\n" + "海" * 5500, "edge"))
        self.assertLessEqual(max(map(len, segments)), 780)
        self.assertEqual("".join(segments).count("海"), 5500)

    def test_voice_requires_audio_and_authorization(self):
        self.assertNotIn("_runtime", self.client.get("/api/studio").get_data(as_text=True))
        self.assertEqual(self.send(self.clone).status_code, 400)
        self.assertEqual(self.send({**self.clone, "ownVoice": False}, audio_bytes()).status_code, 400)
        self.assertEqual(self.send({**self.clone, "transcript": "a" * 801}, audio_bytes()).status_code, 400)

    @unittest.skipUnless(find_ffmpeg(), "FFmpeg required")
    def test_duration_format_and_silence(self):
        for raw in (b"not audio", audio_bytes(1), audio_bytes(31), audio_bytes(5, b"\0" * 4),
                    audio_bytes(5, b"\x00\x10" * 2)):
            with self.assertRaises(RenderError):
                decode_reference(FileStorage(stream=io.BytesIO(raw), filename="clip.wav"))
        for duration in (3, 30):
            file = FileStorage(stream=io.BytesIO(audio_bytes(duration)), filename="clip.wav")
            self.assertEqual(len(decode_reference(file)), duration * 48000)

    @unittest.skipUnless(find_ffmpeg(), "FFmpeg required")
    def test_same_local_voice_for_book_and_no_raw_history(self):
        called, spoken = [], []
        @contextmanager
        def model(voice, folder, cancel, *, config, reference, transcript):
            called.append((voice, len(reference), transcript))
            def speak(text):
                spoken.append(text)
                return b"\x00\x01" * 24000
            yield 24000, speak

        parts = BOOK["chapters"] + [{"title": "第二章", "text": "火車來了。"}]
        with patch("render.qwen_voice", model), patch("render.edge_voice") as online:
            state = self.finish(self.send({**self.clone, "transcript": "錄音私密內容", "chapters": parts}, audio_bytes()))
            online.assert_not_called()
        self.assertEqual(called, [("reference", 4 * 48000, "錄音私密內容")])
        self.assertEqual(spoken, [c["text"] for c in parts])
        folder = self.data / state["id"]
        self.assertEqual(sorted(f.name for f in folder.iterdir()), ["audio.mp3", "info.json"])
        info = (folder / "info.json").read_text(encoding="utf-8")
        for value in ("錄音私密內容", "private.wav", "_runtime", "bin/python", "transcript"):
            self.assertNotIn(value, info)


if __name__ == "__main__":
    unittest.main()
