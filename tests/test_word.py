from io import BytesIO
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from cardgraph.__main__ import dispatch, parser
from cardgraph.data import make_source, read_json, validate_source
from cardgraph.word import OLE_HEADER, extract_word, office_binary


W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def package(body, styles="", numbering=""):
    stream = BytesIO()
    with ZipFile(stream, "w") as archive:
        archive.writestr("word/document.xml", f'<w:document xmlns:w="{W}"><w:body>{body}</w:body></w:document>')
        for part, value in (("styles", styles), ("numbering", numbering)):
            if value:
                archive.writestr(f"word/{part}.xml", f'<w:{part} xmlns:w="{W}">{value}</w:{part}>')
    return stream


def para(text, props=""):
    return f"<w:p><w:pPr>{props}</w:pPr><w:r><w:t>{text}</w:t></w:r></w:p>"


class WordImportTests(unittest.TestCase):
    def test_order_list_restarts_tables_and_evidence_anchors(self):
        styles = ('<w:style w:styleId="H"><w:pPr><w:outlineLvl w:val="1"/></w:pPr></w:style>'
                  '<w:style w:styleId="local"><w:basedOn w:val="H"/></w:style>')
        numbering = ('<w:abstractNum w:abstractNumId="1"><w:lvl w:ilvl="0"><w:numFmt w:val="decimal"/>'
                     '<w:lvlText w:val="%1)"/></w:lvl></w:abstractNum><w:num w:numId="8">'
                     '<w:abstractNumId w:val="1"/><w:lvlOverride w:ilvl="0"><w:startOverride w:val="4"/>'
                     '</w:lvlOverride></w:num>')
        item = '<w:numPr><w:ilvl w:val="0"/><w:numId w:val="8"/></w:numPr>'
        story = (para("校准 📏", '<w:pStyle w:val="local"/>') + para("登记编号。", item) +
                 '<w:tbl><w:tr><w:tc><w:tcPr><w:gridSpan w:val="2"/></w:tcPr>' +
                 para("A|B") + '</w:tc><w:tc>' + para("记录") + para("单位") + '</w:tc></w:tr></w:tbl>' +
                 '<w:sdt><w:sdtContent>' + para("核对单位。", item) + '</w:sdtContent></w:sdt>' +
                 '<w:p><w:del><w:r><w:delText>旧值</w:delText></w:r></w:del>'
                 '<w:hyperlink><w:r><w:t>图注</w:t></w:r></w:hyperlink><w:r><w:br/><w:t>结束。</w:t></w:r></w:p>')
        result = extract_word(package(story, styles, numbering), ".docx")
        self.assertEqual(result, {"text":"## 校准 📏\n4) 登记编号。\n| A\\|B |  | 记录 / 单位 |\n5) 核对单位。\n图注\n结束。",
                                  "tables":1, "images":0})
        source = make_source(result["text"], "校准", "现场", "dev")
        validate_source(source)
        self.assertEqual([u["kind"] for u in source["units"]], ["heading", "item", "table", "item", "paragraph", "paragraph"])
        self.assertTrue(all(u["section"] == "校准 📏" for u in source["units"]))

    def test_image_only_documents_and_unreadable_formats_are_actionable(self):
        image = ('<w:p><w:r><w:drawing><a:blip '
                 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"/></w:drawing></w:r></w:p>')
        with self.assertRaisesRegex(ValueError, "OCR"):
            extract_word(package(image), ".docx")
        self.assertEqual(extract_word(package(para("附图。") + image), ".docx")["images"], 1)
        with self.assertRaisesRegex(ValueError, "损坏"):
            extract_word(BytesIO(b"not a document"), ".docx")
        with patch("cardgraph.word.office_binary", return_value=None), self.assertRaisesRegex(ValueError, "LibreOffice"):
            extract_word(BytesIO(OLE_HEADER), ".doc")

    def test_cli_uses_same_normalized_word_text(self):
        with TemporaryDirectory() as temp:
            path, output = Path(temp) / "手册.DOCX", Path(temp) / "out.json"
            path.write_bytes(package(para("设置单位。") + para("逐项核对。")).getvalue())
            dispatch(parser().parse_args(["ingest", str(path), "--id", "手册", "--family", "工艺", "--split", "test",
                                          "--out", str(output)]))
            source = read_json(output)
            self.assertEqual(source["text"], "设置单位。\n逐项核对。")
            self.assertEqual(len(source["units"]), 2)

    @unittest.skipUnless(office_binary(), "LibreOffice is needed to exercise the Word 97–2003 converter")
    def test_real_binary_doc_uses_the_local_converter(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            sample = root / "legacy.rtf"
            sample.write_bytes(br"{\rtf1\ansi Verify legacy text.\par Second paragraph.}")
            subprocess.run([office_binary(), "-env:UserInstallation=" + (root / "writer").as_uri(), "--headless",
                            "--convert-to", "doc:MS Word 97", "--outdir", temp, str(sample)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60, check=True,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            with sample.with_suffix(".doc").open("rb") as stream:
                self.assertEqual(stream.read(8), OLE_HEADER)
                imported = extract_word(stream, ".doc")
            self.assertEqual(imported["text"], "Verify legacy text.\nSecond paragraph.")


if __name__ == "__main__":
    unittest.main()
