"""PageVox. Serve the built UI and its private API on loopback only."""
import argparse
import json
from pathlib import Path
import re
import threading
import webbrowser

from flask import Flask, abort, jsonify, request, send_file, send_from_directory
from waitress import serve
from werkzeug.exceptions import HTTPException

from catalog import search_path
from dialogue import analyze
from books import BookError, MAX_FILE, parse_book
from render import Studio
from voices import ROOT, RenderError, engines, find_ffmpeg

MIME = {"mp3": "audio/mpeg", "wav": "audio/wav", "m4b": "audio/mp4"}
WEB = ROOT / "web" / "dist"


def create_app(data=None):
    app = Flask(__name__, static_folder=None)
    app.config.update(TRUSTED_HOSTS=["127.0.0.1", "localhost"],
                      MAX_CONTENT_LENGTH=MAX_FILE + 1024 * 1024, MAX_FORM_PARTS=4)
    app.json.ensure_ascii = False
    available, notes = engines()
    scan_lock = threading.Lock()
    studio = Studio(data or ROOT / ".pagevox-data", available)
    app.extensions["studio"] = studio

    @app.before_request
    def local_requests():
        if request.remote_addr != "127.0.0.1":
            abort(403)
        origin = request.headers.get("Origin")
        if origin and origin != request.host_url.rstrip("/"):
            abort(403)
        if request.method not in ("GET", "HEAD") and request.headers.get("X-PageVox") != "1":
            abort(403)

    @app.after_request
    def headers(response):
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self' 'unsafe-inline'; object-src 'none'; "
            "base-uri 'none'; frame-ancestors 'none'; form-action 'self'; media-src 'self' blob:")
        response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        if request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.errorhandler(BookError)
    @app.errorhandler(RenderError)
    def bad_input(error):
        return jsonify(error=str(error)), 400

    @app.errorhandler(HTTPException)
    def http_error(error):
        messages = {403: "僅接受本機工作臺的請求。", 404: "找不到工作或檔案。",
                    413: "檔案過大，上限為 50 MB。", 409: "工作狀態已變更，請重新整理。"}
        return jsonify(error=messages.get(error.code, "無法處理請求，請再試一次。")), error.code

    @app.get("/")
    def index():
        return send_from_directory(WEB, "index.html")

    @app.get("/assets/<path:asset>")
    def assets(asset):
        return send_from_directory(WEB / "assets", asset)

    @app.get("/books.png")
    def illustration():
        return send_from_directory(WEB, "books.png")

    def capabilities():
        public = [{k: value for k, value in e.items() if not k.startswith("_")} for e in studio.engines]
        return dict(app="PageVox", version="1.3.0", engines=public, notes=notes,
                    ready=bool(public and find_ffmpeg()), active=studio.current())

    @app.get("/api/studio")
    def settings():
        return jsonify(capabilities())

    @app.post("/api/models/scan")
    def scan_models():
        nonlocal notes
        request_data = request.get_json()
        path = request_data.get("path", "") if isinstance(request_data, dict) else None
        if not isinstance(path, str):
            raise RenderError("請提供本機資料夾的完整路徑。")
        try:
            extra = search_path(path.strip()) if path.strip() else None
        except (ValueError, OSError, RuntimeError) as exc:
            raise RenderError("請選擇存在的本機資料夾，不能使用磁碟根目錄、網路路徑或連結。") from exc
        with scan_lock:
            report = {}
            found, notes = engines(extra=extra, report=report)
            with studio.lock:
                studio.engines = found
            return jsonify(**capabilities(), scan=report)

    @app.post("/api/import")
    def upload():
        book = request.files.get("book")
        if not book or not book.filename:
            raise BookError("請先選擇電子書。")
        return jsonify(parse_book(book.filename, book.read(MAX_FILE + 1)))

    @app.post("/api/dialogue")
    def dialogue():
        body = request.get_json()
        return jsonify(analyze(body.get("chapters") if isinstance(body, dict) else None))

    @app.get("/api/voices")
    def voices():
        return jsonify(studio.library.list())

    @app.patch("/api/voices/<key>")
    def rename_voice(key):
        payload = request.get_json()
        studio.library.rename(key, payload.get("name") if isinstance(payload, dict) else None)
        return jsonify(studio.library.list())

    @app.delete("/api/voices/<key>")
    def remove_voice(key):
        studio.library.remove(key)
        return jsonify(studio.library.list())

    @app.post("/api/voices", defaults={"save": True})
    @app.post("/api/jobs", defaults={"save": False})
    def create_job(save):
        if request.mimetype == "multipart/form-data":
            # Keep the original filename and recording out of both metadata and history.
            params = request.files.get("payload")
            audio_file = request.files.get("reference")
            if not params or not audio_file or set(request.files) != {"payload", "reference"}:
                raise RenderError("缺少書稿或參考錄音。")
            try:
                payload = json.loads(params.read().decode("utf-8"))
            except (ValueError, RecursionError) as exc:
                raise RenderError("無法讀取朗讀設定。") from exc
            start = studio.save_voice if save else studio.start
            return jsonify(start(payload, audio_file)), 202
        if save:
            raise RenderError("請先選擇要存入聲音庫的錄音。")
        return jsonify(studio.start(request.get_json())), 202

    @app.get("/api/jobs/<key>")
    def status(key):
        return jsonify(studio.get(key) or abort(404))

    @app.post("/api/jobs/<key>/cancel")
    def cancel(key):
        if not studio.stop(key):
            abort(409)
        return jsonify(ok=True)

    @app.get("/api/jobs/<key>/audio")
    def audio(key):
        job = studio.get(key)
        if not job or job["status"] != "done" or job.get("kind") == "save":
            abort(404)
        fmt = job["format"]
        path = studio.data / key / ("audio." + fmt)
        if not path.is_file():
            abort(404)
        title = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", job["title"]).strip(" .") or "有聲書"
        return send_file(path, mimetype=MIME[fmt], as_attachment="download" in request.args,
                         download_name=title + "." + fmt, conditional=True)

    @app.get("/api/history")
    def history():
        return jsonify(studio.history())

    @app.delete("/api/jobs/<key>")
    def remove(key):
        try:
            if not studio.delete(key):
                abort(404)
        except OSError:
            return jsonify(error="音檔使用中，請先停止播放再試。"), 409
        return jsonify(ok=True)

    return app


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8791)
    parser.add_argument("--data", type=Path, help="Directory for local results")
    parser.add_argument("--open", action="store_true", help="Open the studio in your browser")
    args = parser.parse_args()
    if not (WEB / "index.html").is_file():
        parser.error("Missing web/dist. Run npm ci and npm run build in web first.")
    app = create_app(args.data)
    url = f"http://127.0.0.1:{args.port}/"
    print("PageVox", url, flush=True)
    if args.open:
        threading.Timer(1, webbrowser.open, args=[url]).start()
    serve(app, host="127.0.0.1", port=args.port, threads=6, max_request_body_size=MAX_FILE + 1024**2)


if __name__ == "__main__":
    main()
