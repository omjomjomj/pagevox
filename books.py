"""Read text without extracting archives, resolving external links, or keeping uploads."""
from io import BytesIO
from pathlib import PurePosixPath
import posixpath
import re
from urllib.parse import unquote, urlsplit
from zipfile import ZipFile

from bs4 import BeautifulSoup
from defusedxml import ElementTree as XML
from pypdf import PdfReader

MAX_FILE = 50 * 1024**2
MAX_CHARS = 2_000_000
MAX_CHAPTERS = 3000
HEADING = re.compile(
    r"^(?:第\s*[零〇一二兩三四五六七八九十百千萬壹貳參肆伍陸柒捌玖拾\d]+\s*[章回節部卷篇集]"
    r"|chapter\s+(?:\d+|[ivxlcdm]+)\b|序章|前言|楔子|尾聲|後記|終章|#{1,3}\s+).{0,75}$",
    re.IGNORECASE,
)


class BookError(ValueError):
    pass


def clean(text):
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufeff\u200b]", "", text)
    return "\n".join(line.strip() for line in text.splitlines() if line.strip())


def title_of(text):
    return " ".join(clean(text).split())[:120]


def chapter(name, text):
    return {"title": title_of(name) or "正文", "text": clean(text)}


def split_text(text):
    current, lines = "正文", []
    for line in clean(text).splitlines():
        if HEADING.match(line) and line[-1] not in "。；！.":
            if lines:
                yield chapter(current, "\n".join(lines))
            current, lines = line.lstrip("# ").strip(), []
            line = current
        lines.append(line)
    if lines:
        yield chapter(current, "\n".join(lines))


def decode_txt(data):
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16")
    if b"\x00" not in data:
        for encoding in ("utf-8-sig", "cp950"):
            try:
                return data.decode(encoding)
            except UnicodeDecodeError:
                continue
    raise BookError("無法辨識文字編碼，請另存為 UTF-8 的 TXT 再試。")


def read_pdf(data, fallback):
    book = PdfReader(BytesIO(data), strict=False)
    if book.is_encrypted:
        raise BookError("請選擇未加密的 PDF。")
    if len(book.pages) > MAX_CHAPTERS:
        raise BookError("PDF 超過 3,000 頁，請分冊匯入。")
    parts, count = [], 0
    for i, page in enumerate(book.pages, start=1):
        body = clean(page.extract_text() or "")
        if body:
            count += len(body)
            if count > MAX_CHARS:
                raise BookError("全書超過 200 萬字，請分冊匯入。")
            parts.append(chapter(f"第 {i} 頁", body))
    if not parts:
        raise BookError("PDF 沒有可讀文字。掃描檔請先用 OCR 辨識文字。")
    name = getattr(book.metadata, "title", None)
    return str(name or fallback), parts, len(book.pages) - len(parts)


def member_path(parent, href):
    # Only relative archive members are valid. Paths never touch the filesystem.
    link = urlsplit(href)
    path = posixpath.normpath(posixpath.join(parent, unquote(link.path)))
    if link.scheme or link.netloc or path.startswith(("/", "../")) or "\\" in path:
        raise BookError("EPUB 含有無效的章節路徑。")
    return path


def read_epub(data, fallback):
    with ZipFile(BytesIO(data)) as archive:
        entries = archive.infolist()
        if len(entries) > 10000 or sum(i.file_size for i in entries) > 250 * 1024**2:
            raise BookError("EPUB 解壓後過大，請分冊匯入。")

        def read(path, limit):
            info = archive.getinfo(path)
            if info.file_size > limit or info.flag_bits & 1:
                raise BookError("EPUB 章節過大或檔案已加密。")
            return archive.read(info)

        container = XML.fromstring(read("META-INF/container.xml", 1024**2))
        opf = member_path("", container.find(".//{*}rootfile").attrib["full-path"])
        package = XML.fromstring(read(opf, 4 * 1024**2))
        name = package.findtext(".//{*}metadata/{*}title") or fallback
        items = {node.get("id"): node for node in package.findall(".//{*}manifest/{*}item")}
        parts, seen = [], set()
        count = 0
        for node in package.findall(".//{*}spine/{*}itemref"):
            item = items[node.attrib["idref"]]
            if (item.get("media-type") not in ("application/xhtml+xml", "text/html")
                    or "nav" in item.get("properties", "").split()):
                continue
            path = member_path(posixpath.dirname(opf), item.attrib["href"])
            if path in seen:
                continue
            seen.add(path)
            raw = read(path, 8 * 1024**2)
            html = raw.decode("utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig")
            soup = BeautifulSoup(html, "html.parser")
            for element in soup.select("script,style,nav,svg,rt,rp,noscript,[hidden]"):
                element.decompose()
            if not soup.body and soup.head:
                soup.head.decompose()
            root = soup.body or soup
            heading = root.find(["h1", "h2", "h3", "h4", "h5", "h6"]) or soup.title
            label = heading.get_text(strip=True) if heading else f"第 {len(parts) + 1} 章"
            for tag in root.find_all(["p", "div", "h1", "h2", "h3", "h4", "h5", "h6", "li", "br", "section"]):
                tag.append("\n")
            body = clean(root.get_text())
            if body:
                count += len(body)
                if count > MAX_CHARS or len(parts) >= MAX_CHAPTERS:
                    raise BookError("EPUB 超過 200 萬字或 3,000 章，請分冊匯入。")
                parts.append(chapter(label, body))
        return str(name), parts, 0


def parse_book(filename, data):
    path = PurePosixPath(filename.replace("\\", "/"))
    name, ext = path.stem, path.suffix.lower()
    if not data or len(data) > MAX_FILE:
        raise BookError("檔案為空或超過 50 MB。")
    skipped = 0
    try:
        if ext == ".txt":
            body = decode_txt(data)
            if len(body) > MAX_CHARS:
                raise BookError("文字超過 200 萬字，請分冊匯入。")
            parts = []
            for part in split_text(body):
                parts.append(part)
                if len(parts) > MAX_CHAPTERS:
                    raise BookError("章節超過 3,000 章，請分冊匯入。")
        elif ext == ".epub":
            name, parts, skipped = read_epub(data, name)
        elif ext == ".pdf":
            name, parts, skipped = read_pdf(data, name)
        else:
            raise BookError("請選擇 EPUB、PDF 或 TXT 檔案。")
    except BookError:
        raise
    except Exception as exc:
        raise BookError("無法讀取檔案，請檢查格式、內容或加密狀態。") from exc
    if not parts:
        raise BookError("找不到可朗讀的文字。請確認電子書含有未加密的文字內容。")
    return {"title": title_of(name) or "未命名書稿", "chapters": parts, "skipped": skipped}


def chunks(text, limit):
    """Prefer sentence boundaries, then clauses, while bounding long unbroken strings."""
    for paragraph in text.splitlines():
        start = 0
        while len(paragraph) - start > limit:
            end = start
            for marks in ("。！？!?…", "，、；：,;: ."):
                end = max(paragraph.rfind(mark, start, start + limit) for mark in marks) + 1
                if end - start >= limit // 3:
                    break
            cut = end if end - start >= limit // 3 else start + limit
            yield paragraph[start:cut]
            start = cut
        if paragraph[start:].strip():
            yield paragraph[start:]
