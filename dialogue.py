"""Offline dialogue detection and validation of human-edited casting decisions."""
import re
from books import clean, HEADING, MAX_CHAPTERS, MAX_CHARS
from voices import RenderError

NARRATOR = "旁白"
UNKNOWN = "待確認"
MAX_LINES = 150_000
PAIRS = {"「": "」", "『": "』", "“": "”", "‘": "’", '"': '"', "﹁": "﹂", "﹃": "﹄"}
INTRO = r"[\u3400-\u9fff·]{1,6}?"
EN_NAME = r"[A-Z][A-Za-z'’-]{0,20}(?: [A-Z][A-Za-z'’-]{0,16})?"
LABEL = re.compile(rf"^[ \t]*(?:【(?P<boxed>{INTRO}|{EN_NAME})】[：:]?|(?P<name>{INTRO}|{EN_NAME})[：:])[ \t]*")
NOT_LABELS = set("時間 时间 地點 地点 天氣 天气 地址 章節 章节 日期 城市 重要提醒 重點 重点 小結 小结 場景 场景 注意 內容 内容 例如 作者 譯者 译者 注 註 備註 备注 提示 標題 标题 序章 前言 後記 后记 電話 电话 來源 来源 說明 说明 小說 小说 目錄 目录 Chapter Note Time".split())
PRONOUNS = set("我 你 妳 他 她 它 祂 他們 她們 他们 她们 有人 那人 對方 对方 眾人 众人 大家 一個人 一个人 He She They I You We".split())
VERB = (r"(?:回答|回應|回应|回覆|回复|反問|反问|追問|追问|詢問|询问|解釋|解释|補充|补充|"
        r"開口|开口|安慰|叮囑|叮嘱|強調|强调|打斷|打断|嘀咕|喃喃|提醒|喊道|叫道|笑道|應道|应道|嘆道|叹道|答道|問道|问道|"
        r"說道|说道|說著|说着|低語|低语|道|說|说|講|讲|問|问|喊|叫|答|回|嚷|笑|嘆|叹)")
MOD = (r"(?:笑著|笑着|哭著|哭着|轉身|转身|低聲|低声|輕聲|轻声|輕輕|轻轻|高聲|高声|大聲|大声|"
       r"小聲|小声|開口|开口|接著|接着|突然|緩緩|缓缓|悄悄|慢慢|冷冷|高興|高兴|興奮|兴奋|"
       r"生氣|生气|急忙|連忙|连忙|平靜|平静|微笑著|微笑着|笑|又|便|也|才|卻|却|地|忙|急|輕|轻|低|冷)")
ACTION = (r"(?:(?:對|对|向|朝|跟|看著|看着)[\u3400-\u9fff]{1,6}?|"
          r"(?:抬起頭|抬起头|點點頭|点点头|點頭|点头|搖頭|摇头|笑了笑|笑了|皺眉|皱眉|停下來|停下来|停下腳步|停下脚步|抬頭|抬头|轉過身|转过身|頓了頓|顿了顿))")
# Keep candidate windows short. A cue may be either before or after the quoted words.
CUE = rf"(?P<name>{INTRO})(?:{ACTION}[\s，,]{{0,2}})?(?:{MOD}){{0,4}}{VERB}(?:道|著|着|了)?"
BEFORE = re.compile(rf"(?:^|[。！？；，、,!?;\s]){CUE}[\s：:，,]{{0,4}}$")
AFTER = re.compile(rf"^[\s，,。！!？?]{{0,4}}{CUE}(?=$|[\s。！？，,.;!？?；：:])")
EN_VERB = r"(?:said|asked|replied|answered|whispered|shouted|cried|called|added|murmured|exclaimed)"
EN_CUE = rf"(?:(?P<first>{EN_NAME})\s+(?:[a-z]{{2,12}}ly\s+)?{EN_VERB}|{EN_VERB}\s+(?P<last>{EN_NAME}))"
EN_BEFORE = re.compile(rf"\b{EN_CUE}[\s,:]*$")
EN_AFTER = re.compile(rf"^[\s,.!?]*{EN_CUE}(?=$|[\s,.!?;:])")
SPEECH_END = re.compile(rf"(?:{VERB}(?:道|了)?|{EN_VERB})$")


def _role(label):
    if label in ("Narrator", "旁白", "敘述", "叙述"):
        return NARRATOR
    if label in PRONOUNS:
        return UNKNOWN
    return label


def script_label(text):
    match = LABEL.match(text)
    if not match or not re.search(r"\w", text[match.end():]):
        return None
    name = match.group("boxed") or match.group("name")
    if name in NOT_LABELS or HEADING.match(name):
        return None
    if not match.group("boxed") and name != NARRATOR and SPEECH_END.search(name):
        return None
    return _role(name), match.end()


def _speaker(fragment, after=False):
    match = (AFTER if after else BEFORE).search(fragment)
    if match:
        name = match.group("name")
        if name in NOT_LABELS or re.fullmatch(rf"(?:{MOD}){{1,4}}", name):
            return UNKNOWN
        return _role(name)
    match = (EN_AFTER if after else EN_BEFORE).search(fragment)
    if match:
        return _role(match.group("first") or match.group("last"))
    return None


def _quotes(text):
    """Return the outer pairs, leaving quotes inside a line of dialogue with its speaker."""
    closing = []
    start = 0
    for i, char in enumerate(text):
        if closing and char == closing[-1]:
            closing.pop()
            if not closing:
                yield start, i + 1
        elif char in PAIRS:
            if char == '"' and i and text[i - 1].isdigit():
                # A measurement such as 15" must not consume the rest of a chapter.
                continue
            if not closing:
                start = i
            closing.append(PAIRS[char])
        elif char == "\n" and closing:
            # Recover a new speaker after an unclosed quote without breaking nested dialogue.
            following = text[i + 1:i + 81]
            if (PAIRS.get(following[:1]) == closing[0]
                    or re.match(r'^[^「『“："\n]{1,30}[：:]\s*["「『“]', following)):
                closing.clear()


def _paragraphs(body):
    # Most lines stand alone. Preserve embedded newlines inside a matched quotation.
    pairs = iter(_quotes(body))
    pair = next(pairs, None)
    start = 0
    while start < len(body):
        stop = body.find("\n", start)
        stop = len(body) if stop < 0 else stop + 1
        if stop < len(body) and body[stop] in PAIRS and LABEL.fullmatch(body[start:stop].strip()):
            more = body.find("\n", stop)
            stop = len(body) if more < 0 else more + 1
        inside = []
        while pair and pair[0] < stop:
            a, b = pair
            inside.append((a - start, b - start))
            if b > stop:
                stop = body.find("\n", b)
                stop = len(body) if stop < 0 else stop + 1
            pair = next(pairs, None)
        yield body[start:stop], inside
        start = stop


def identify(body):
    """Partition a normalized chapter without dropping or duplicating characters."""
    lines = []
    recent = []
    inferred = 0

    def add(text, role=NARRATOR, source="narration"):
        if text:
            if lines and not re.search(r"\w", text):
                lines[-1]["text"] += text
            else:
                lines.append(dict(role=role, source=source, text=text))
                if len(lines) > MAX_LINES:
                    raise RenderError("朗讀段落太多，請將書稿分冊。")

    def remember(role):
        if role in (UNKNOWN, NARRATOR):
            recent.clear()
        else:
            recent.append(role)
            del recent[:-2]

    carry = None
    for paragraph, pairs in _paragraphs(body):
        preceding, carry = carry, None
        label = script_label(paragraph)
        if label and (not pairs or (len(pairs) == 1 and not paragraph[pairs[0][1]:].strip())):
            add(paragraph, label[0], "label")
            remember(label[0])
            inferred = 0
            continue
        if not pairs:
            colon = re.search(r"[：:]", paragraph[:80])
            if colon and re.search(r"\w", paragraph[colon.end():]):
                who = _speaker(paragraph[:colon.end()])
                if who:
                    add(paragraph[:colon.end()])
                    add(paragraph[colon.end():], who, "unknown" if who == UNKNOWN else "explicit")
                    remember(who)
                    inferred = 0
                    continue
            add(paragraph)
            carry = _speaker(paragraph[-80:]) if paragraph.rstrip().endswith(("：", ":")) else None
            recent.clear()
            continue
        previous = 0
        for index, (a, b) in enumerate(pairs):
            left = paragraph[previous:a]
            # Multiple "Name: quote" pairs may share one paragraph.
            if left.strip() and LABEL.fullmatch(left.strip()):
                labelled = paragraph[previous:b]
                tag = script_label(labelled)
                if tag:
                    add(labelled, tag[0], "label")
                    remember(tag[0])
                    inferred = 0
                    previous = b
                    continue
            right_end = pairs[index + 1][0] if index + 1 < len(pairs) else len(paragraph)
            right = paragraph[b:min(b + 80, right_end)]
            who = _speaker(left[-80:]) or (preceding if not index and not left.strip() else None)
            # "..." Alice said. / 「……」小明說。 A cue introducing a new quote belongs to it.
            if not who and not (index + 1 < len(pairs) and right.rstrip().endswith(("：", ":"))):
                who = _speaker(right, True)
            source = "explicit"
            if who:
                inferred = 0
            elif not left.strip() and len(recent) == 2 and recent[0] != recent[1] and inferred < 4:
                who, source = recent[0], "inferred"
                inferred += 1
            if not who or who == UNKNOWN:
                who, source = UNKNOWN, "unknown"
            add(left)
            add(paragraph[a:b], who, source)
            remember(who)
            previous = b
        add(paragraph[previous:])
    return lines


def analyze(chapters):
    if not isinstance(chapters, list) or not 1 <= len(chapters) <= MAX_CHAPTERS:
        raise RenderError("請提供要辨識的章節。")
    result = []
    size = count = 0
    for part in chapters:
        if not isinstance(part, dict) or not isinstance(part.get("text"), str):
            raise RenderError("章節資料不完整。")
        size += len(part["text"])
        if size > MAX_CHARS:
            raise RenderError("全書超過 200 萬字，請分冊辨識。")
        lines = identify(clean(part["text"]))
        count += len(lines)
        if count > MAX_LINES:
            raise RenderError("一次最多辨識 15 萬段，請分冊處理。")
        result.append(lines)
    return result


def spoken(line):
    text = line["text"].strip()
    if line.get("source") == "label":
        label = script_label(text)
        if label and (line["role"] != NARRATOR or label[0] == NARRATOR):
            text = text[label[1]:].strip()
    if len(text) >= 2 and PAIRS.get(text[0]) == text[-1]:
        text = text[1:-1].strip()
    return text


def prepare_cast(payload, chapters, library, engine):
    """Validate the reviewed script against the book, then replace roles with private model slots."""
    assignments = payload["cast"]
    if not isinstance(assignments, dict) or not assignments:
        raise RenderError("請先從聲音庫指派配音。")
    slots, profiles, prepared = {}, [], []
    count = 0
    roles = set()
    preview = payload.get("preview") is True
    for part, (title, body) in zip(payload["chapters"], chapters):
        lines = part.get("lines")
        if not isinstance(lines, list) or not lines or len(lines) + count > MAX_LINES:
            raise RenderError("請重新辨識角色與對話。")
        count += len(lines)
        offset, turns = 0, []
        for line in lines:
            if not isinstance(line, dict):
                raise RenderError("配音段落格式不正確。")
            role, raw = line.get("role"), line.get("text")
            if not isinstance(role, str) or not 1 <= len(role.strip()) <= 48 or not isinstance(raw, str) or not raw:
                raise RenderError("請檢查角色名稱與配音段落。")
            if not body.startswith(raw, offset):
                raise RenderError("章節已變更，請重新辨識台詞。")
            offset += len(raw)
            text = spoken(line)
            if not re.search(r"\w", text):
                continue
            key = assignments.get(role)
            if not isinstance(key, str) or not key:
                raise RenderError("仍有角色尚未指派聲音，請確認配音設定。")
            if preview:
                if role in roles or len(roles) == 4:
                    continue
                text = text[:30]
            if key not in slots:
                if len(profiles) >= 128:
                    raise RenderError("一次最多使用 128 個不同音色，請分冊生成。")
                slots[key] = len(profiles)
                profiles.append(library.load(key, engine)[1])
            roles.add(role)
            turns.append((slots[key], text))
        if offset != len(body) or (not turns and not preview):
            raise RenderError("配音內容與原章節不符，請重新辨識。")
        prepared.append((title, turns))
    if preview:
        if not roles:
            raise RenderError("找不到可試聽的台詞。")
        prepared = [(prepared[0][0], [turn for _, turns in prepared for turn in turns])]
    return prepared, profiles, len(roles)
