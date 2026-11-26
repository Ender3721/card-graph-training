"""Read Word's main text into the lab's editable, line-oriented source format."""
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
from threading import Semaphore
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile
from zlib import error as ZlibError

from .data import require


WORD_LIMIT = 64 * 1024 * 1024
WORD_SUFFIXES = {".docx", ".doc"}
W_NAMESPACES = ("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}",
                "{http://purl.oclc.org/ooxml/wordprocessingml/main}")
MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
IMAGE_TAGS = {"{http://schemas.openxmlformats.org/drawingml/2006/main}blip",
              "{http://purl.oclc.org/ooxml/drawingml/main}blip", "{urn:schemas-microsoft-com:vml}imagedata"}
OLE_HEADER = bytes.fromhex("D0 CF 11 E0 A1 B1 1A E1")
LEGACY_SLOT = Semaphore(1)


class WordTree(ET.TreeBuilder):
    def start(self, tag, attributes):
        if tag.startswith(W_NAMESPACES):
            tag = tag.split("}", 1)[1]
            attributes = {k.split("}", 1)[1] if k.startswith(W_NAMESPACES) else k: v for k, v in attributes.items()}
        return super().start(tag, attributes)

    def doctype(self, name, public, system):
        raise ValueError("Word XML 含有不支持的文档类型声明")


def read_part(archive, name, optional=False):
    try:
        entry = archive.getinfo("word/" + name + ".xml")
    except KeyError:
        if optional:
            return ET.Element(name)
        raise ValueError("文档中没有 Word 正文，请另存为 .docx 后重试") from None
    require(entry.file_size <= 12 * 1024 * 1024, "Word 正文或样式过大，请分章节导入")
    return ET.fromstring(archive.read(entry), parser=ET.XMLParser(target=WordTree()))


def val(node, path, default=None):
    child = node.find(path) if node is not None else None
    return child.get("val", default) if child is not None else default


def children(node):
    """Read one visible branch and unwrap Word's transparent content containers."""
    for child in node:
        if child.tag == MC + "AlternateContent":
            branch = child.find(MC + "Choice")
            if branch is None:
                branch = child.find(MC + "Fallback")
            if branch is not None:
                yield from children(branch)
        elif child.tag in ("sdt", "sdtContent", "customXml", "ins", "moveTo"):
            yield from children(child)
        elif child.tag not in ("del", "moveFrom", "sdtPr", "pPr", "rPr", "instrText", "delText"):
            yield child


def ordinal(number, fmt):
    if fmt in ("lowerLetter", "upperLetter") and number > 0:
        result = ""
        while number:
            number, digit = divmod(number - 1, 26)
            result = chr(65 + digit) + result
        return result.lower() if fmt == "lowerLetter" else result
    if fmt in ("lowerRoman", "upperRoman") and 0 < number < 4000:
        result = ""
        for n, mark in ((1000,"M"), (900,"CM"), (500,"D"), (400,"CD"), (100,"C"), (90,"XC"),
                        (50,"L"), (40,"XL"), (10,"X"), (9,"IX"), (5,"V"), (4,"IV"), (1,"I")):
            count, number = divmod(number, n)
            result += mark * count
        return result.lower() if fmt == "lowerRoman" else result
    return str(number)


class Lists:
    def __init__(self, numbering):
        self.levels = {}
        self.counts = {}
        abstract = {a.get("abstractNumId"): {int(v.get("ilvl", 0)): v for v in a.findall("lvl")}
                    for a in numbering.findall("abstractNum")}
        for num in numbering.findall("num"):
            levels = {}
            for level, spec in abstract.get(val(num, "abstractNumId"), {}).items():
                levels[level] = (spec, int(val(spec, "start", 1)))
            for override in num.findall("lvlOverride"):
                level = int(override.get("ilvl", 0))
                spec = override.find("lvl")
                if spec is None:
                    spec = levels.get(level, (None, 1))[0]
                levels[level] = (spec, int(val(override, "startOverride", val(spec, "start", 1))))
            self.levels[num.get("numId")] = levels

    def marker(self, ident, level):
        levels = self.levels.get(ident, {})
        counters = self.counts.setdefault(ident, {})
        spec, start = levels.get(level, (None, 1))
        for deeper in list(counters):
            if deeper > level:
                target = int(val(levels.get(deeper, (None, 1))[0], "lvlRestart", deeper))
                if 0 < target and level < target:
                    del counters[deeper]
        counters[level] = counters.get(level, start - 1) + 1
        fmt = val(spec, "numFmt", "bullet")
        if fmt == "none":
            return ""
        if fmt == "bullet" or spec is None:
            return "- "

        def substitute(match):
            index = int(match[1]) - 1
            parent, first = levels.get(index, (None, 1))
            return ordinal(counters.get(index, first), val(parent, "numFmt", "decimal"))

        label = re.sub(r"%([1-9])", substitute, val(spec, "lvlText", f"%{level+1}."))
        # Non-decimal labels retain their visible text inside the lab's Markdown list syntax.
        return (label if re.match(r"\d+[.)、]", label) else "- " + label) + " "


class BodyText:
    def __init__(self, styles, numbering):
        self.styles = {s.get("styleId"): s for s in styles.findall("style")}
        self.lists = Lists(numbering)
        self.tables = 0
        self.images = 0
        self.has_text = False

    def inline(self, node):
        if node.tag == "t":
            yield node.text or ""
        elif node.tag in ("br", "cr", "tab", "noBreakHyphen", "softHyphen"):
            yield {"br":"\n", "cr":"\n", "tab":"\t", "noBreakHyphen":"‑", "softHyphen":"\u00ad"}[node.tag]
        elif node.tag in IMAGE_TAGS:
            self.images += 1
        else:
            for child in children(node):
                if child.tag == "p":  # Text boxes can contain their own paragraphs.
                    yield "\n"
                yield from self.inline(child)

    def paragraph(self, p):
        text = "".join(self.inline(p)).strip()
        if not text:
            return ""
        self.has_text = True
        props = p.find("pPr")
        style_id = val(props, "pStyle")
        chain, names, seen = [props], [], set()
        while style_id in self.styles and style_id not in seen:
            seen.add(style_id)
            style = self.styles[style_id]
            names.extend((style_id, val(style, "name", "")))
            chain.append(style.find("pPr"))
            style_id = val(style, "basedOn")

        def property_value(path, default=None):
            return next((v for pr in chain if (v := val(pr, path)) is not None), default)

        num = property_value("numPr/numId")
        if num and num != "0":
            text = self.lists.marker(num, int(property_value("numPr/ilvl", 0))) + text
        outline = property_value("outlineLvl")
        if outline is not None:
            level = int(outline) + 1
        else:
            heading = next((m for s in names if (m := re.fullmatch(r"(?:heading|标题)\s*([1-9])", s, re.I))), None)
            level = int(heading[1]) if heading else 0
        if 1 <= level <= 9:
            text = "#" * min(level, 6) + " " + text
        return text

    def blocks(self, parent):
        for block in children(parent):
            if block.tag == "p":
                if text := self.paragraph(block):
                    yield text
            elif block.tag == "tbl":
                self.tables += 1
                for row in children(block):
                    if row.tag != "tr":
                        continue
                    before = int(val(row, "trPr/gridBefore", 0))
                    require(0 <= before <= 256, "Word 表格列数异常")
                    cells = [""] * before
                    for cell in children(row):
                        if cell.tag == "tc":
                            content = " / ".join(line for part in self.blocks(cell) for line in part.splitlines())
                            cells.append(content.replace("|", r"\|"))
                            span = int(val(cell, "tcPr/gridSpan", 1))
                            require(1 <= span <= 256, "Word 表格列跨度异常")
                            cells.extend([""] * (span - 1))
                    if any(cells):
                        yield "| " + " | ".join(cells) + " |"


def read_docx(stream):
    try:
        with ZipFile(stream) as archive:
            doc = read_part(archive, "document")
            body = doc.find("body")
            require(body is not None, "没有找到 Word 正文")
            reader = BodyText(read_part(archive, "styles", optional=True), read_part(archive, "numbering", optional=True))
            text = "\n".join(reader.blocks(body))
    except (BadZipFile, ET.ParseError, RuntimeError, EOFError, ZlibError) as exc:
        raise ValueError("Word 文件损坏、受密码保护或格式不匹配，请另存为可读取的 .docx") from exc
    require(reader.has_text, "没有找到可导入的正文文字。图片或扫描件请先做 OCR")
    require(len(text.encode("utf-8")) <= 6 * 1024 * 1024, "提取的正文超过 6 MiB，请分章节导入")
    return {"text": text, "tables": reader.tables, "images": reader.images}


def office_binary():
    for name in (("soffice.com", "soffice.exe") if os.name == "nt" else ("soffice", "libreoffice")):
        if binary := shutil.which(name):
            return binary
    if os.name == "nt":
        for key in ("ProgramFiles", "ProgramFiles(x86)"):
            if folder := os.environ.get(key):
                path = Path(folder) / "LibreOffice" / "program" / "soffice.com"
                if path.is_file():
                    return str(path)
    mac = Path("/Applications/LibreOffice.app/Contents/MacOS/soffice")
    return str(mac) if mac.is_file() else None


def extract_word(stream, suffix):
    require(suffix in WORD_SUFFIXES, "请选择 .docx 或 .doc 文件")
    require(0 < stream.seek(0, 2) <= WORD_LIMIT, "Word 文件应为非空文件，且不超过 64 MiB")
    stream.seek(0)
    if suffix == ".docx":
        return read_docx(stream)
    require(stream.read(len(OLE_HEADER)) == OLE_HEADER, "文件不是 Word 97–2003 二进制文档，请另存为 .docx")
    binary = office_binary()
    require(binary, "此机器读取旧版 .doc 需要 LibreOffice，可将文件另存为 .docx 后直接导入")
    stream.seek(0)
    with LEGACY_SLOT, TemporaryDirectory(prefix="cardgraph-word-") as tmp:
        root = Path(tmp)
        source = root / "source.doc"
        with source.open("wb") as out:
            shutil.copyfileobj(stream, out)
        profile = root / "profile"
        user = profile / "user"
        user.mkdir(parents=True)
        (user / "registrymodifications.xcu").write_text(
            '<oor:items xmlns:oor="http://openoffice.org/2001/registry">'
            '<item oor:path="/org.openoffice.Office.Common/Security/Scripting">'
            '<prop oor:name="DisableMacrosExecution" oor:op="fuse"><value>true</value></prop>'
            '<prop oor:name="BlockUntrustedRefererLinks" oor:op="fuse"><value>true</value></prop>'
            '</item></oor:items>', encoding="utf-8")
        try:
            result = subprocess.run([binary, "-env:UserInstallation=" + profile.as_uri(), "--headless",
                                     "--convert-to", "docx:Office Open XML Text", "--outdir", str(root), str(source)],
                                    cwd=root, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL, timeout=60,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except subprocess.TimeoutExpired as exc:
            raise ValueError("旧版 Word 转换超时，请另存为 .docx 后重试") from exc
        except OSError as exc:
            raise ValueError("无法启动 LibreOffice 读取旧版 Word，请另存为 .docx 后重试") from exc
        output = source.with_suffix(".docx")
        require(result.returncode == 0 and output.is_file(), "无法读取旧版 Word，请检查密码保护或另存为 .docx")
        with output.open("rb") as converted:
            return read_docx(converted)
