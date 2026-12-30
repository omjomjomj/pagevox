"""Bootstrap an isolated local studio. No package or model downloads on normal launches."""
import argparse
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import sys
import venv

ROOT = Path(__file__).resolve().parent
ENV = ROOT / ".venv"
PYTHON = ENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def install(*requirements):
    if not importlib.util.find_spec("pip"):
        subprocess.run([sys.executable, "-m", "ensurepip"], check=True)
    subprocess.run([sys.executable, "-m", "pip", "install", *requirements], check=True)


def check_studio():
    from app import create_app
    response = create_app().test_client().get("/api/studio")
    if response.status_code != 200 or not response.json["ready"]:
        raise SystemExit("No usable engine. Check FFmpeg, edge-tts, SAPI or .pagevox.json.")
    print("PageVox is ready.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="Prepare and verify without starting the server")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--port", type=int, default=8791)
    args = parser.parse_args()
    os.chdir(ROOT)
    if sys.version_info < (3, 11):
        raise SystemExit("PageVox needs Python 3.11 or newer.")
    if Path(sys.prefix).resolve() != ENV.resolve():
        if not PYTHON.is_file():
            print("Creating .venv ...", flush=True)
            venv.create(ENV, with_pip=True)
        return subprocess.call([str(PYTHON), str(ROOT / "start.py"), *sys.argv[1:]])

    deps = ["flask", "waitress", "pypdf", "bs4", "defusedxml", "opencc", "edge_tts"]
    if os.name == "nt":
        deps += ["win32com"]
    if not all(importlib.util.find_spec(dep) for dep in deps):
        install("-r", "requirements.txt")
    from voices import find_ffmpeg
    if not find_ffmpeg():
        install("imageio-ffmpeg==0.6.0")
    if not find_ffmpeg():
        raise SystemExit("Install FFmpeg and retry.")

    if not (ROOT / "web/dist/index.html").is_file():
        npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
        if not npm:
            raise SystemExit("Install Node.js 22.12+ to build from source, or download the prebuilt release.")
        subprocess.run([npm, "ci", "--no-audit", "--no-fund"], cwd=ROOT / "web", check=True)
        subprocess.run([npm, "run", "build"], cwd=ROOT / "web", check=True)

    if args.check:
        # Like the real server, start after pip has installed pywin32's .pth hooks.
        return subprocess.call([sys.executable, "-c", "from start import check_studio; check_studio()"])

    import socket
    import webbrowser
    import urllib.request
    import json
    url = f"http://127.0.0.1:{args.port}/"
    with socket.socket() as check:
        if check.connect_ex(("127.0.0.1", args.port)) == 0:
            try:
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                with opener.open(url + "api/studio", timeout=2) as response:
                    if json.load(response).get("app") != "PageVox":
                        raise ValueError
            except (OSError, ValueError, AttributeError):
                raise SystemExit("Port occupied. Try python start.py --port 8792")
            if not args.no_browser:
                webbrowser.open(url)
            print("PageVox is already running:", url)
            return 0
    command = [sys.executable, str(ROOT / "app.py"), "--port", str(args.port)]
    if not args.no_browser:
        command.append("--open")
    return subprocess.call(command)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        pass
