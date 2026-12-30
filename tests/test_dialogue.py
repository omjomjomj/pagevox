"""Local cast identification, rendering and privacy checks. No network or weights required."""
from contextlib import contextmanager
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from app import create_app
from dialogue import NARRATOR, UNKNOWN, analyze, identify, prepare_cast, spoken
from voices import RenderError, find_ffmpeg


class DialogueTests(unittest.TestCase):
    def parse(self, body):
        lines = identify(body)
        self.assertEqual("".join(line["text"] for line in lines), body)
        return lines

    def test_before_after_and_split_quote(self):
        lines = self.parse("天亮了。小晴輕聲問道：「誰在那裡？」\n「是我。」阿明答道。")
        self.assertEqual([line["role"] for line in lines], [NARRATOR, "小晴", "阿明", NARRATOR])
        lines = self.parse("「明天，」小華說，「我們出發。」")
        self.assertEqual([item["role"] for item in lines], ["小華", NARRATOR, "小華"])
        self.assertEqual(spoken(lines[0]), "明天，")
        self.assertEqual(spoken(lines[-1]), "我們出發。")
        self.assertEqual([item["role"] for item in self.parse("「好。」小明說。「晚安。」小美答。")],
                         ["小明", NARRATOR, "小美", NARRATOR])

    def test_script_labels_multiline_and_manual_narration(self):
        lines = self.parse("旁白：出發了。\n甲：「早安。」乙：「你好。」甲：「再見。」\n【小明】我來了。\n小雪：\n「走吧。」")
        self.assertEqual([line["role"] for line in lines], [NARRATOR, "甲", "乙", "甲", "小明", "小雪"])
        self.assertEqual([spoken(line) for line in lines], ["出發了。", "早安。", "你好。", "再見。", "我來了。", "走吧。"])
        self.assertEqual(spoken({**lines[4], "role": NARRATOR}), "【小明】我來了。")
        self.assertEqual(self.parse("時間：傍晚。")[0]["role"], NARRATOR)

    def test_multiple_scripts_and_attributions(self):
        for body, name in [
            ("王小明看著林小美，笑著說：「你好！」", "王小明"),
            ("小美停下腳步，說：「等等！」", "小美"),
            ("「別怕。」媽媽安慰道。", "媽媽"),
            ("小王对小林说：“我们出发吧。”", "小王"),
            ("阿明說：\n「出發吧！」", "阿明"),
            ("小晴問：你來了嗎？", "小晴"),
            ('Alice asked, "Hello?"', "Alice"),
            ('"Hello!" said Bob.', "Bob"),
        ]:
            with self.subTest(body=body):
                self.assertIn(name, [item["role"] for item in self.parse(body)])

    def test_nested_quotes_and_unit_marks(self):
        text = '螢幕是 15" 的。\n小華說：「他說，\n『我會回來。』\n你信嗎？」\n小明說：「信。」'
        quotes = [line for line in self.parse(text) if line["role"] != NARRATOR]
        self.assertEqual([q["role"] for q in quotes], ["小華", "小明"])
        self.assertIn("『我會回來。』", quotes[0]["text"])

    def test_uncertain_lines_do_not_leak_across_chapters(self):
        body = "小明說：「走吧。」\n小美說：「好。」\n「等等！」\n「怎麼了？」"
        first, second = analyze([{"text": body}, {"text": "「是誰？」她問。\n「嗨！」"}])
        inferred = [item["role"] for item in first if item["source"] == "inferred"]
        self.assertEqual(inferred, ["小明", "小美"])
        self.assertEqual([v["role"] for v in second if v["source"] == "unknown"], [UNKNOWN, UNKNOWN])

    def test_invalid_limits_and_punctuation(self):
        for data in ([], [{}], [{"text": True}], [{"text": "x" * 2_000_001}]):
            with self.assertRaises(RenderError):
                analyze(data)
        with patch("dialogue.MAX_LINES", 3), self.assertRaises(RenderError):
            analyze([{"text": "甲\n乙"}, {"text": "丙\n丁"}])
        self.parse("「\n「你好。」\n……\n# 標記\n天暗了。")


HEADERS = {"X-PageVox": "1"}
MODEL = {"id": "base", "name": "Base", "mode": "clone", "family": "qwen3-12hz-1.7B",
         "voices": [{"id": "reference", "name": "我的聲音"}], "_runtime": {"python": "/local/python"}}
EDGE = {"id": "edge", "name": "Edge", "mode": "edge", "voices": [{"id": "public", "name": "Edge"}]}


class CastTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        with patch("app.engines", return_value=([MODEL, EDGE], [])):
            app = create_app(Path(directory.name))
        self.api = app.test_client()
        self.store = app.extensions["studio"].library
        self.mapping = {}
        for i, role in enumerate([NARRATOR, "阿明", "小晴", "船長", "旅客"]):
            prompt = dict(version=1, embedding=[i * .1] * 2048, codes=None, text=None)
            self.mapping[role] = self.store.add("音色" + str(i), MODEL, json.dumps(prompt))["id"]
        chapters = [{"title": "車站", "text": "天亮了。\n小晴：早安。\n阿明：早！"},
                    {"title": "出發", "text": "車來了。\n阿明：走吧。\n小晴：好。"}]
        result = self.api.post("/api/dialogue", headers=HEADERS, json={"chapters": chapters})
        self.assertEqual(result.status_code, 200)
        for chapter, lines in zip(chapters, result.json):
            chapter["lines"] = lines
        self.book = dict(engine="base", voice="reference", ownVoice=True, cast=self.mapping,
                         chapters=chapters, title="小旅行", format="wav", speed=1)

    def post(self, payload):
        return self.api.post("/api/jobs", headers=HEADERS, json=payload)

    def test_only_local_and_complete_assignments(self):
        self.assertEqual(self.api.post("/api/dialogue", json=self.book).status_code, 403)
        self.assertEqual(self.api.post("/api/dialogue", headers=HEADERS, json={}).status_code, 400)
        with patch("render.edge_voice") as remote, patch("render.qwen_voice") as qwen:
            for change in (dict(engine="edge", voice="public", allowOnline=True, ownVoice=False),
                           dict(ownVoice=False), dict(allowOnline=True), dict(profileId="other"),
                           dict(transcript="private"), dict(cast={}), dict(cast=[]),
                           dict(cast={NARRATOR: self.mapping[NARRATOR]})):
                self.assertEqual(self.post({**self.book, **change}).status_code, 400)
            self.store.remove(self.mapping["阿明"])
            self.assertEqual(self.post(self.book).status_code, 400)
            qwen.assert_not_called()
            remote.assert_not_called()

    def test_mismatched_or_incomplete_script_rejected(self):
        for field, value in (("role", []), ("text", "別的內容"), ("text", "")):
            bad = deepcopy(self.book)
            bad["chapters"][1]["lines"][1][field] = value
            self.assertEqual(self.post(bad).status_code, 400)
        self.book["chapters"][0]["lines"].pop()
        self.assertEqual(self.post(self.book).status_code, 400)

    def test_manual_corrections_and_shared_voices(self):
        self.book["chapters"][0]["lines"][1]["role"] = "阿明"
        self.book["cast"]["小晴"] = self.mapping["阿明"]
        chapters = [(c["title"], c["text"]) for c in self.book["chapters"]]
        parts, profiles, count = prepare_cast(self.book, chapters, self.store, MODEL)
        self.assertEqual(count, 3)
        self.assertEqual(len(profiles), 2)
        self.assertEqual([slot for _, items in parts for slot, _ in items], [0, 1, 1, 0, 1, 1])

    def test_preview_only_loads_four_voices(self):
        body = "旁白：清晨。\n阿明：好。\n小晴：來。\n船長：上船。\n旅客：謝謝。"
        self.book.update(preview=True, chapters=[{"title": "早晨", "text": body, "lines": identify(body)}])
        parts, profiles, count = prepare_cast(self.book, [("早晨", body)], self.store, MODEL)
        self.assertEqual((len(profiles), count, len(parts[0][1])), (4, 4, 4))

    @unittest.skipUnless(find_ffmpeg(), "FFmpeg required")
    def test_a_single_worker_switches_in_order_without_persisting_cast(self):
        calls, loaded = [], []

        @contextmanager
        def fake(voice, folder, cancel, *, config, profiles):
            loaded.append([round(p["embedding"][0], 1) for p in profiles])
            def speak(text, slot):
                calls.append((text, slot))
                return b"\x00\x03" * 4800
            yield 24000, speak

        with patch("render.qwen_voice", fake), patch("render.edge_voice") as edge:
            response = self.post(self.book)
            self.assertEqual(response.status_code, 202, response.json)
            for _ in range(200):
                job = self.api.get("/api/jobs/" + response.json["id"]).json
                if job["status"] != "running":
                    break
                time.sleep(.035)
            self.assertEqual(job["status"], "done", job)
            self.assertEqual(job["mode"], "cast")
            self.assertEqual(loaded, [[0.0, .2, .1]])
            self.assertEqual(calls, [("天亮了。", 0), ("早安。", 1), ("早！", 2),
                                     ("車來了。", 0), ("走吧。", 2), ("好。", 1)])
            edge.assert_not_called()
        self.assertEqual(self.api.get("/api/history").json, [job])
        for token in ("阿明", "小晴", "天亮了", "embedding", *self.mapping.values()):
            self.assertNotIn(token, str(job))
