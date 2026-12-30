"""Private Qwen clone prompts. Only metadata crosses the HTTP boundary."""
from contextlib import closing, contextmanager
import json
import math
import os
import re
import sqlite3
import time
import unicodedata
import uuid

from voices import RenderError


def voice_name(value):
    if isinstance(value, str):
        name = unicodedata.normalize("NFC", value.strip())
        if 1 <= len(name) <= 40 and all(unicodedata.category(c) not in ("Cc", "Cs", "Cf", "Zl", "Zp")
                                       for c in name):
            return name
    raise RenderError("聲音名稱請輸入 1 到 40 個字，不可包含換行或控制字元。")


def name_key(name):
    return unicodedata.normalize("NFKC", name).casefold()


def check_prompt(data):
    """Allow only bounded JSON numbers and text, never pickled Python objects."""
    try:
        if not isinstance(data, str) or len(data) > 512 * 1024:
            raise ValueError
        obj = json.loads(data)
        if not isinstance(obj, dict) or set(obj) != {"version", "embedding", "codes", "text"}:
            raise ValueError
        vector, codes, text = obj["embedding"], obj["codes"], obj["text"]
        if obj["version"] != 1 or not isinstance(vector, list) or not 64 <= len(vector) <= 8192:
            raise ValueError
        if not all(type(n) in (float, int) and math.isfinite(n) and abs(n) < 1e6 for n in vector):
            raise ValueError
        if codes is not None or text is not None:
            if not isinstance(text, str) or not text.strip() or len(text) > 1600:
                raise ValueError
            if not isinstance(codes, list) or not 1 <= len(codes) <= 1024:
                raise ValueError
            if not all(isinstance(row, list) and len(row) == 16 and
                       all(type(v) is int and 0 <= v < 2048 for v in row) for row in codes):
                raise ValueError
        return obj
    except (ValueError, TypeError, OverflowError, RecursionError) as exc:
        raise RenderError("無法讀取音色特徵，請確認模型版本或重新建立聲音。") from exc


class VoiceLibrary:
    def __init__(self, data):
        self.path = data / "voice-library.sqlite3"

    @contextmanager
    def _db(self):
        try:
            if self.path.is_symlink():
                raise RenderError("聲音庫不可使用檔案連結。")
            if not self.path.exists():
                try:
                    os.close(os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600))
                except FileExistsError:
                    if self.path.is_symlink():
                        raise RenderError("聲音庫不可使用檔案連結。")
            with closing(sqlite3.connect(self.path, timeout=4)) as db, db:
                db.row_factory = sqlite3.Row
                db.execute("PRAGMA trusted_schema = OFF")
                db.execute("PRAGMA secure_delete = ON")
                db.execute("""CREATE TABLE IF NOT EXISTS profiles (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, name_key TEXT UNIQUE NOT NULL,
                    family TEXT NOT NULL, model TEXT NOT NULL, created INTEGER NOT NULL,
                    prompt TEXT NOT NULL
                )""")
                yield db
        except sqlite3.IntegrityError as exc:
            raise RenderError("聲音庫中已有這個名稱，請換一個名稱。") from exc
        except (sqlite3.Error, OSError) as exc:
            raise RenderError("無法存取本機聲音庫，請檢查檔案權限或可用空間。") from exc

    def list(self):
        if not self.path.exists():
            return []
        with self._db() as db:
            return [dict(row) for row in db.execute(
                "SELECT id,name,family,model,created FROM profiles ORDER BY created DESC, rowid DESC")]

    def available_name(self, value):
        name = voice_name(value)
        if self.path.exists():
            with self._db() as db:
                if db.execute("SELECT 1 FROM profiles WHERE name_key = ?", (name_key(name),)).fetchone():
                    raise RenderError("聲音庫中已有這個名稱，請換一個名稱。")
        return name

    def add(self, name, engine, data):
        check_prompt(data)
        name = voice_name(name)
        item = dict(id=uuid.uuid4().hex, name=name, family=engine["family"],
                    model=engine["name"], created=int(time.time()))
        with self._db() as db:
            db.execute("""INSERT INTO profiles (id,name,name_key,family,model,created,prompt)
                          VALUES (:id,:name,:key,:family,:model,:created,:prompt)""",
                       {**item, "key": name_key(name), "prompt": data})
        return item

    def _require(self, key):
        if not isinstance(key, str) or not re.fullmatch("[0-9a-f]{32}", key) or not self.path.exists():
            raise RenderError("找不到這個聲音，請重新開啟聲音庫。")

    def load(self, key, engine):
        self._require(key)
        with self._db() as db:
            row = db.execute("SELECT name,family,prompt FROM profiles WHERE id=?", (key,)).fetchone()
        if not row:
            raise RenderError("這個聲音已經移除，請重新選擇。")
        if row["family"] != engine["family"]:
            raise RenderError("這個聲音與目前的模型不相容，請選擇建立時使用的 Base 模型。")
        return row["name"], check_prompt(row["prompt"])

    def rename(self, key, value):
        self._require(key)
        name = voice_name(value)
        with self._db() as db:
            if not db.execute("UPDATE profiles SET name=?, name_key=? WHERE id=?",
                              (name, name_key(name), key)).rowcount:
                raise RenderError("找不到這個聲音，請重新開啟聲音庫。")

    def remove(self, key):
        self._require(key)
        with self._db() as db:
            if not db.execute("DELETE FROM profiles WHERE id=?", (key,)).rowcount:
                raise RenderError("這個聲音已經移除。")
