"""Run from the repository root with python -m unittest discover -s tests -v."""
from contextlib import contextmanager
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch
import wave
import zipfile

from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from app import create_app
from books import BookError, chunks, parse_book
from render import Studio, validate
from voices import Cancelled, RenderError, engines, find_ffmpeg


def epub():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml", '<container><rootfiles><rootfile full-path="OPS/b.opf"/></rootfiles></container>')
        z.writestr("OPS/b.opf", """<package xmlns="http://www.idpf.org/2007/opf">
          <metadata><title>小書</title></metadata><manifest>
          <item id="b" media-type="application/xhtml+xml" href="b.xhtml"/>
          <item id="nav" media-type="application/xhtml+xml" properties="nav" href="nav.xhtml"/>
          <item id="a" media-type="application/xhtml+xml" href="a%201.xhtml"/>
          </manifest><spine><itemref idref="nav"/><itemref idref="a"/><itemref idref="b"/></spine></package>""")
        z.writestr("OPS/a 1.xhtml", "<body><h4>海濱</h4><p>我在<br/>海邊。</p><script>hide()</script></body>")
        z.writestr("OPS/b.xhtml", "<body><h1>車站</h1><p>回家</p></body>".encode("utf-16"))
    return buf.getvalue()


def pdf(blank=False):
    out = io.BytesIO()
    writer = PdfWriter()
    page = writer.add_blank_page(width=300, height=400)
    if not blank:
        font = DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                                 NameObject("/Subtype"): NameObject("/Type1"),
                                 NameObject("/BaseFont"): NameObject("/Helvetica")})
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F0"): font})})
        contents = DecodedStreamObject()
        contents.set_data(b"BT /F0 12 Tf 25 355 Td (A coastal train.) Tj ET")
        page[NameObject("/Contents")] = writer._add_object(contents)
        writer.add_blank_page(width=300, height=400)
    writer.write(out)
    return out.getvalue()


class Books(unittest.TestCase):
    def test_txt_chapters_and_encodings(self):
        for encoding in ("utf-8-sig", "utf-16", "cp950"):
            text = "第一章 旅人\n第一部電影讓他成為明星。\n第二章 小站\n早安。"
            book = parse_book("路上.TXT", text.encode(encoding))
            self.assertEqual(len(book["chapters"]), 2)
            self.assertEqual(book["chapters"][1]["title"], "第二章 小站")

    def test_epub_spine_and_markup(self):
        book = parse_book("demo.epub", epub())
        self.assertEqual(book["title"], "小書")
        self.assertEqual([c["title"] for c in book["chapters"]], ["海濱", "車站"])
        self.assertEqual(book["chapters"][0]["text"], "海濱\n我在\n海邊。")

    def test_pdf_pages(self):
        book = parse_book("train.pdf", pdf())
        self.assertIn("coastal", book["chapters"][0]["text"])
        self.assertEqual(book["skipped"], 1)
        with self.assertRaisesRegex(BookError, "OCR"):
            parse_book("empty.pdf", pdf(True))

    def test_invalid(self):
        for filename, data in [("bad.epub", b"no"), ("x.txt", b""), ("bad.fb2", b"hello")]:
            with self.assertRaises(BookError):
                parse_book(filename, data)

    def test_bounded_chunks(self):
        original = "早安。" * 200 + "書" * 12000
        actual = list(chunks(original, 110))
        self.assertEqual("".join(actual), original)
        self.assertLessEqual(max(map(len, actual)), 110)


FAKE = [{"id": "test", "name": "unit", "voices": [{"id": "0", "name": "unit"}]}]
BOOK = dict(title="海風", engine="test", voice="0", speed=1.1, format="m4b",
            chapters=[{"title": "一=小站", "text": "海風正在吹。"}, {"title": "二#信箱", "text": "回家了。"}])
HEADERS = {"X-PageVox": "1"}


@contextmanager
def fixed_pcm(voice, folder, cancel):
    # Synthetic PCM is used only to check the encoder and container boundaries.
    yield 24000, lambda text: b"\x00\x00" * 12000


def wait_for(studio, key, timeout=15):
    start = time.monotonic()
    while time.monotonic() - start < timeout:
        result = studio.get(key)
        if result["status"] != "running" and not studio.current():
            return result
        time.sleep(.05)
    raise AssertionError("render timeout")


class App(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        with patch("app.engines", return_value=(FAKE, [])):
            self.app = create_app(self.temp.name)
        self.client = self.app.test_client()
        self.studio = self.app.extensions["studio"]

    def test_reject_foreign_requests(self):
        self.assertEqual(self.client.get("/api/studio", base_url="http://other.test").status_code, 400)
        self.assertEqual(self.client.post("/api/jobs", json=BOOK).status_code, 403)
        for origin in ("null", "http://malicious.test", "http://localhost:9999"):
            res = self.client.post("/api/jobs", headers={**HEADERS, "Origin": origin}, json=BOOK)
            self.assertEqual(res.status_code, 403)
        self.assertEqual(self.client.get("/api/jobs/unknown/audio").status_code, 404)

    def test_import_keeps_no_source(self):
        for file, data in (("demo.txt", b"Demo"), ("demo.epub", epub()), ("demo.pdf", pdf())):
            response = self.client.post("/api/import", headers=HEADERS, data={"book": (io.BytesIO(data), file)})
            self.assertEqual(response.status_code, 200, response.json)
            self.assertTrue(response.json["chapters"])
        self.assertFalse(list(Path(self.temp.name).iterdir()))

    def test_invalid_settings(self):
        for invalid in ({"speed": 2}, {"engine": "other"}, {"voice": "file"}, {"chapters": []},
                        {"format": "../../file"}, {"chapters": [{"title": "空白", "text": "。"}]}):
            self.assertEqual(self.client.post("/api/jobs", headers=HEADERS, json={**BOOK, **invalid}).status_code, 400)

    def test_preview_reads_past_heading(self):
        meta, parts = validate({**BOOK, "preview": True, "chapters": [
            {"title": "小站", "text": "***\n第一章\n我來到海邊。" * 20}]}, FAKE)
        self.assertTrue(meta["preview"])
        self.assertIn("我來到海邊", parts[0][1])
        self.assertLessEqual(len(parts[0][1]), 48)

    @unittest.skipUnless(find_ffmpeg(), "FFmpeg required")
    @patch.dict("render.SPEAKERS", {"test": fixed_pcm})
    def test_audio_formats_history_seek_and_remove(self):
        for fmt in ("mp3", "m4b", "wav"):
            response = self.client.post("/api/jobs", headers=HEADERS, json={**BOOK, "format": fmt})
            self.assertEqual(response.status_code, 202)
            key = response.json["id"]
            item = wait_for(self.studio, key)
            self.assertEqual(item["status"], "done", item)
            path = Path(self.temp.name) / key / ("audio." + fmt)
            subprocess.run([find_ffmpeg(), "-v", "error", "-xerror", "-i", str(path), "-f", "null", "-"], check=True)
            if fmt == "m4b" and shutil.which("ffprobe"):
                probe = subprocess.check_output(["ffprobe", "-v", "error", "-show_chapters", "-of", "json", str(path)])
                marks = json.loads(probe)["chapters"]
                self.assertEqual([m["tags"]["title"] for m in marks], ["一=小站", "二#信箱"])
                self.assertAlmostEqual(float(marks[1]["start_time"]), 1.15 / 1.1, places=2)
            with self.client.get(f"/api/jobs/{key}/audio", headers={"Range": "bytes=0-15"}) as res:
                self.assertEqual(res.status_code, 206)
                self.assertEqual(len(res.data), 16)
            self.assertEqual(Studio(self.temp.name, FAKE).history()[0]["id"], key)
            self.assertEqual(self.client.delete(f"/api/jobs/{key}", headers=HEADERS).status_code, 200)
            self.assertEqual(self.client.get("/api/history").json, [])

    @unittest.skipUnless(find_ffmpeg(), "FFmpeg required")
    def test_cancel_and_single_slot(self):
        @contextmanager
        def slow(voice, folder, cancel):
            def speak(text):
                cancel.wait(4)
                raise Cancelled
            yield 24000, speak

        with patch.dict("render.SPEAKERS", {"test": slow}):
            item = self.studio.start(BOOK)
            with self.assertRaises(RenderError):
                self.studio.start(BOOK)
            self.assertTrue(self.studio.stop(item["id"]))
            self.assertEqual(wait_for(self.studio, item["id"])["status"], "cancelled")
            self.assertFalse(self.studio.history())

    @unittest.skipUnless(os.name == "nt" and find_ffmpeg(), "Windows SAPI + FFmpeg required")
    def test_real_system_voice(self):
        installed, _ = engines()
        voices = next((e["voices"] for e in installed if e["id"] == "sapi"), [])
        if not voices:
            self.skipTest("No desktop voice installed")
        studio = Studio(self.temp.name, installed)
        item = studio.start({**BOOK, "engine": "sapi", "voice": voices[0]["id"], "format": "wav",
                             "chapters": [{"title": "Demo", "text": "Hello PageVox. 你好，歡迎收聽。"}]})
        self.assertEqual(wait_for(studio, item["id"])["status"], "done")
        with wave.open(str(Path(self.temp.name) / item["id"] / "audio.wav")) as audio:
            self.assertGreater(audio.getnframes(), 5000)
            self.assertGreater(len(set(audio.readframes(audio.getnframes()))), 20)


if __name__ == "__main__":
    unittest.main()
