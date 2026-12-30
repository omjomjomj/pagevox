"""Bounded, local-only discovery. A search result is never an executable or a plugin."""
from collections import deque
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import stat
import sys

ROOT = Path(__file__).resolve().parent
CONFIG = ROOT / ".pagevox.json"
KINDS = {"base": "Base", "custom_voice": "CustomVoice", "voice_design": "VoiceDesign"}
IGNORE = {".git", ".venv", "venv", "node_modules", "blobs", "refs", "__pycache__", "site-packages"}
CUSTOM = ("Vivian", "Serena", "Dylan", "Eric", "Ryan", "Aiden", "Ono_Anna", "Sohee", "Uncle_Fu")
STYLES = [{"id": "warm", "name": "溫暖女聲 · 華語"}, {"id": "calm", "name": "沉穩男聲 · 華語"}]


def local_path(value):
    """Validate path syntax before filesystem access, including UNC paths on Windows."""
    if not isinstance(value, str) or not value or len(value) > 2048 or "\x00" in value:
        raise ValueError
    path = Path(value)
    if (not path.is_absolute() or value.startswith(("\\\\", "//"))
            or path == Path(path.anchor) or ".." in path.parts):
        raise ValueError
    if os.name == "nt":
        import ctypes
        if not path.drive.endswith(":") or ctypes.windll.kernel32.GetDriveTypeW(path.anchor) == 4:
            raise ValueError
    return path


def is_link(path):
    return (path.is_symlink() or bool(getattr(path.lstat(), "st_file_attributes", 0)
                                      & stat.FILE_ATTRIBUTE_REPARSE_POINT))


def search_path(value):
    path = local_path(value)
    for parent in reversed([path, *path.parents[:-1]]):
        if is_link(parent):
            raise ValueError
    if not path.is_dir():
        raise ValueError
    return path.resolve()


def settings():
    cfg = {}
    if CONFIG.is_file():
        cfg = json.loads(CONFIG.read_text(encoding="utf-8-sig"))
        if not isinstance(cfg, dict):
            raise ValueError
    runtime = None
    if cfg.get("python"):
        python = local_path(cfg["python"])
        if python.is_file():
            runtime = {k: cfg[k] for k in ("python", "device", "packages") if k in cfg}
    elif all(importlib.util.find_spec(m) for m in ("qwen_tts", "torch", "torchaudio", "soundfile")):
        runtime = {"python": sys.executable}
    return cfg, runtime


def search_roots(cfg, extra):
    # Prefer explicitly configured models. Unrelated trees and entire drives are never scanned.
    for key in ("base", "model"):
        if cfg.get(key):
            path = local_path(cfg[key])
            yield path
    if extra:
        yield extra
    for key in ("base", "model"):
        if cfg.get(key):
            yield local_path(cfg[key]).parent
    yield ROOT / "models"
    yield Path.home() / "models"
    for name in ("HF_HUB_CACHE", "HUGGINGFACE_HUB_CACHE", "TRANSFORMERS_CACHE", "MODELSCOPE_CACHE"):
        if os.environ.get(name):
            yield Path(os.environ[name])
    yield Path(os.environ.get("HF_HOME", Path.home() / ".cache/huggingface")) / "hub"
    yield Path.home() / ".cache/modelscope/hub/models"
    for path in os.environ.get("PAGEVOX_MODEL_DIRS", "").split(os.pathsep):
        if path:
            yield Path(path)


def file_present(path):
    if path.is_symlink():
        # Hugging Face caches may symlink files into the same repository's blobs directory.
        target = local_path(os.path.normpath(path.parent / path.readlink()))
        repo = next((p.parent for p in path.parents if p.name == "snapshots"), None)
        if not repo or target.parent != repo / "blobs" or is_link(target.parent) or is_link(target):
            return False
        return target.is_file() and target.stat().st_size > 0
    return path.is_file() and path.stat().st_size > 0


def has_weights(path):
    if not file_present(path):
        return False
    # A Git LFS pointer or empty download is not a safetensors file.
    with path.open("rb") as stream:
        header = int.from_bytes(stream.read(8), "little")
        return 2 <= header < path.stat().st_size - 8 and stream.read(1) == b"{"


def model_info(folder):
    path = folder / "config.json"
    if not file_present(path) or path.stat().st_size > 1024**2:
        return None
    cfg = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(cfg, dict) or cfg.get("model_type") != "qwen3_tts":
        return None
    kind = cfg.get("tts_model_type")
    if kind not in KINDS:
        return None
    required = ["tokenizer_config.json", "vocab.json", "merges.txt",
                "speech_tokenizer/config.json", "speech_tokenizer/model.safetensors"]
    if not has_weights(folder / "model.safetensors"):
        index = folder / "model.safetensors.index.json"
        if file_present(index) and index.stat().st_size <= 4 * 1024**2:
            shards = set(json.loads(index.read_text(encoding="utf-8"))["weight_map"].values())
            if not shards or any(Path(s).name != s or not s.endswith(".safetensors") for s in shards):
                raise ValueError
            required.extend(shards)
        else:
            required.append("model.safetensors")
    tokens = folder / "speech_tokenizer"
    complete = (tokens.is_dir() and not is_link(tokens) and all(
        (has_weights if name.endswith(".safetensors") else file_present)(folder / name)
        for name in required))
    size = {"1b7": "1.7B", "0b6": "0.6B"}.get(cfg.get("tts_model_size"), "")
    key = hashlib.sha256(os.fsencode(str(folder))).hexdigest()[:12]
    family = ("qwen3-12hz-" + size if size and cfg.get("tokenizer_type") == "qwen3_tts_tokenizer_12hz"
              else "qwen-" + key)
    return {"key": key, "kind": kind, "family": family,
            "name": f"Qwen3-TTS {size} {KINDS[kind]}".replace("  ", " "),
            "path": str(folder), "size": size, "complete": complete}


def discover(roots, budget=1600, depth=5):
    pending = deque((p, 0) for p in roots)
    seen, models = set(), []
    skipped = 0
    truncated = False
    while pending and len(seen) < budget:
        candidate, level = pending.popleft()
        try:
            path = search_path(str(candidate))
            if path in seen:
                continue
            seen.add(path)
            try:
                info = model_info(path)
            except (ValueError, OSError, KeyError, AttributeError, TypeError, RecursionError):
                # A malformed non-model config should not hide valid child models.
                skipped += 1
                info = None
            if info:
                models.append(info)
                continue
            if level >= depth:
                continue
            with os.scandir(path) as entries:
                for i, entry in enumerate(entries):
                    if i >= 4096 or len(pending) >= budget:
                        truncated = True
                        break
                    if entry.name.lower() in IGNORE or entry.name.startswith("."):
                        continue
                    if entry.is_dir(follow_symlinks=False) and not is_link(Path(entry.path)):
                        pending.append((Path(entry.path), level + 1))
        except (ValueError, OSError, KeyError, AttributeError, TypeError):
            if level:
                skipped += 1
    return models, {"visited": len(seen), "skipped": skipped, "truncated": bool(pending) or truncated}


def qwen_catalog(extra=None):
    notes = []
    try:
        cfg, runtime = settings()
        roots = list(search_roots(cfg, extra))
    except (OSError, ValueError, TypeError):
        cfg, runtime, roots = {}, None, list(search_roots({}, extra))
        notes.append("請檢查 .pagevox.json 的本機路徑與格式。")
    models, report = discover(roots)
    report["models"] = models
    report["runtime"] = bool(runtime)
    ready = [m for m in models if m["complete"]]
    bases = [m for m in ready if m["kind"] == "base"]
    result = []
    if not runtime:
        if models or cfg:
            notes.append("需要本機 Qwen 推論環境，請在 .pagevox.json 設定已安裝 qwen-tts 的 Python。")
        return result, notes, report
    if cfg.get("model") and not any(Path(m["path"]) == Path(cfg["model"]) for m in ready):
        notes.append("設定的 Qwen 模型不完整或不存在，請重新掃描模型資料夾。")
    for model in sorted(ready, key=lambda m: m["kind"] == "base"):
        kind = model["kind"]
        params = dict(runtime, model=model["path"])
        label = model["name"]
        if kind == "base":
            voices = [{"id": "reference", "name": "我的聲音"}]
            mode = "clone"
        elif kind == "custom_voice":
            voices = [{"id": v, "name": v} for v in CUSTOM]
            mode = "local"
        else:
            mode, voices = "local", STYLES
            if bases:
                base = next((m for m in bases if m["size"] == model["size"]), bases[0])
                params["base"] = base["path"]
                label += " + Base"
        if len([m for m in ready if m["name"] == model["name"]]) > 1:
            label += " · " + Path(model["path"]).name
        engine_id = "qwen-" + model["key"]
        model["engine"] = engine_id
        result.append({"id": engine_id, "name": label, "mode": mode, "voices": voices,
                       "_runtime": params, **({"family": model["family"]} if mode == "clone" else {})})
    return result, notes, report
