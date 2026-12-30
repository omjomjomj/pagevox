"""Persistent voice profiles. Tests use a private temporary folder and no model weights."""
from contextlib import contextmanager
import io
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from app import create_app
from voice_library import check_prompt
from voices import Cancelled, RenderError, find_ffmpeg

HEADERS = {"X-PageVox": "1"}
BASE = {"id": "base", "name": "Qwen3-TTS 1.7B Base", "mode": "clone",
        "voices": [{"id": "reference", "name": "我的聲音"}], "family": "qwen3-12hz-1.7B",
        "_runtime": {"python": "/local/runtime"}}
EDGE = {"id": "edge", "name": "Edge", "mode": "edge", "voices": [{"id": "public", "name": "Edge"}]}
PROMPT = dict(version=1, embedding=[0.125] * 2048, codes=[[25] * 16], text="private transcript")
BOOK = dict(title="旅程", chapters=[{"title": "旅程", "text": "走過一座橋。"}],
            format="wav", speed=1, engine="base", voice="reference", ownVoice=True)


class LibraryTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.data = Path(directory.name)
        self.reload()

    def reload(self):
        with patch("app.engines", return_value=([BASE, EDGE], [])):
            app = create_app(self.data)
            self.api = app.test_client()
            self.store = app.extensions["studio"].library

    def upload(self, **overrides):
        body = {"name": "晨光", "ownVoice": True, "engine": "base", "transcript": PROMPT["text"], **overrides}
        with patch("render.decode_reference", return_value=b"local-pcm"):
            return self.api.post("/api/voices", headers=HEADERS, data={
                "payload": (io.BytesIO(json.dumps(body).encode()), "request.json"),
                "reference": (io.BytesIO(b"private recording"), "original.wav")})

    def finish(self, res, expected="done"):
        self.assertEqual(res.status_code, 202, res.json)
        for _ in range(150):
            status = self.api.get("/api/jobs/" + res.json["id"]).json
            if status["status"] != "running":
                self.assertEqual(status["status"], expected, status)
                return status
            time.sleep(.03)
        self.fail("Job timed out")

    def test_explicit_save_reopen_and_private_metadata(self):
        @contextmanager
        def fake(voice, folder, cancel, *, config, reference, transcript, extract):
            self.assertTrue(extract)
            self.assertEqual(reference, b"local-pcm")
            self.assertEqual(transcript, PROMPT["text"])
            yield json.dumps(PROMPT)
            self.assertFalse(self.store.path.exists())  # Commit only after successful worker cleanup.

        with patch("render.qwen_voice", fake):
            status = self.finish(self.upload())
        self.assertEqual(self.api.get("/api/jobs/" + status["id"] + "/audio").status_code, 404)
        self.assertEqual(self.api.get("/api/history").json, [])
        self.reload()
        items = self.api.get("/api/voices").json
        self.assertEqual(items, [status["profile"]])
        self.assertEqual(set(items[0]), {"id", "name", "model", "family", "created"})
        for secret in ("original.wav", "local-pcm", "private transcript", "embedding", "/local/runtime"):
            self.assertNotIn(secret, str(status) + str(items))
        self.assertNotIn(b"private recording", self.store.path.read_bytes())
        self.assertEqual(self.store.load(items[0]["id"], BASE), ("晨光", PROMPT))

    def test_reject_invalid_saves_and_foreign_writes(self):
        for update in (dict(name=" "), dict(name="a" * 41), dict(name="x\ny"), dict(name=5),
                       dict(engine="edge"), dict(ownVoice=False), dict(profileId="test")):
            self.assertEqual(self.upload(**update).status_code, 400)
        self.assertEqual(self.api.post("/api/voices", json={}).status_code, 403)
        self.assertEqual(self.api.post("/api/voices", headers=HEADERS, json={}).status_code, 400)
        self.assertFalse(self.store.path.exists())

    def test_rename_duplicate_and_remove(self):
        first = self.store.add("晨光", BASE, json.dumps(PROMPT))
        other = self.store.add("Evening", BASE, json.dumps(PROMPT))
        path = "/api/voices/" + first["id"]
        self.assertEqual(self.api.patch(path, headers=HEADERS, json={"name": "evening"}).status_code, 400)
        self.assertEqual(self.upload(name=" 晨光 ").status_code, 400)
        self.assertEqual(self.api.patch(path, json={"name": "晨間"}).status_code, 403)
        self.assertEqual(self.api.patch(path, headers=HEADERS, json={"name": " 晨間 "}).status_code, 200)
        self.reload()
        self.assertEqual(self.store.load(first["id"], BASE)[0], "晨間")
        self.assertEqual(self.api.delete(path, headers={**HEADERS, "Origin": "https://example.org"}).status_code, 403)
        self.assertEqual(self.api.delete(path, headers=HEADERS).json, [other])
        self.assertEqual(self.api.post("/api/jobs", headers=HEADERS,
                                      json={**BOOK, "profileId": first["id"]}).status_code, 400)

    @unittest.skipUnless(find_ffmpeg(), "FFmpeg required")
    def test_generate_and_preview_by_id_without_an_upload(self):
        item = self.store.add("旁白", BASE, json.dumps(PROMPT))
        self.reload()
        calls = []

        @contextmanager
        def model(voice, folder, cancel, *, config, profile):
            calls.append(profile)
            yield 24000, lambda text: b"\x00\x01" * 24000

        with patch("render.qwen_voice", model), patch("render.edge_voice") as edge, \
             patch("render.decode_reference") as decode:
            for preview in (True, False):
                job = self.finish(self.api.post("/api/jobs", headers=HEADERS,
                    json={**BOOK, "profileId": item["id"], "preview": preview}))
                self.assertEqual(job["speaker"], "旁白")
                self.assertNotIn("private transcript", str(job))
            edge.assert_not_called()
            decode.assert_not_called()
            self.assertEqual(calls, [PROMPT, PROMPT])
        self.store.remove(item["id"])
        self.assertEqual(len(self.api.get("/api/history").json), 1)
        with self.api.get("/api/jobs/" + job["id"] + "/audio") as res:
            self.assertEqual(res.status_code, 200)

    def test_cross_engine_and_mixed_inputs_are_rejected(self):
        key = self.store.add("旁白", BASE, json.dumps(PROMPT))["id"]
        with self.assertRaises(RenderError):
            self.store.load(key, {**BASE, "family": "other"})
        with patch("render.edge_voice") as network:
            for update in (dict(engine="edge", allowOnline=True, voice="public", ownVoice=False),
                           dict(transcript="extra"), dict(profileId="../secret"), dict(profileId=[])):
                self.assertEqual(self.api.post("/api/jobs", headers=HEADERS,
                    json={**BOOK, "profileId": key, **update}).status_code, 400)
            network.assert_not_called()

    def test_cancelled_save_does_not_persist(self):
        started = threading.Event()

        @contextmanager
        def hold(voice, folder, cancel, **kw):
            started.set()
            if cancel.wait(4):
                raise Cancelled
            yield json.dumps(PROMPT)

        with patch("render.qwen_voice", hold):
            job = self.upload()
            self.assertTrue(started.wait(2))
            self.assertEqual(self.upload().status_code, 400)
            url = "/api/jobs/" + job.json["id"] + "/cancel"
            self.assertEqual(self.api.post(url, headers=HEADERS).status_code, 200)
            self.finish(job, "cancelled")
        self.assertEqual(self.store.list(), [])

    def test_invalid_prompt_and_worker_failures_leave_no_profile(self):
        for bad in (dict(version=2), dict(embedding=[float("nan")] * 128), dict(codes=[[123]]),
                    dict(codes=[[-1] * 16]), dict(text=None), dict(extra=True)):
            with self.assertRaises(RenderError):
                check_prompt(json.dumps({**PROMPT, **bad}))
        minimal = {**PROMPT, "codes": None, "text": None}
        self.assertEqual(check_prompt(json.dumps(minimal)), minimal)

        @contextmanager
        def failed(*args, **kwargs):
            yield json.dumps(PROMPT)
            raise RenderError("failed")

        with patch("render.qwen_voice", failed):
            self.finish(self.upload(), "failed")
        self.assertEqual(self.store.list(), [])


if __name__ == "__main__":
    unittest.main()
