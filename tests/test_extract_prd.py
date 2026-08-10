from __future__ import annotations

import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "extract_prd.py"


def load_extractor():
    spec = importlib.util.spec_from_file_location("extract_prd", SCRIPT)
    if spec is None or spec.loader is None:
        raise RuntimeError("cannot load extract_prd.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ExtractPrdTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_markdown_preserves_headings_lines_and_source_hash(self):
        module = load_extractor()
        source = self.root / "sample.md"
        source.write_text("# 产品\n\n## 背景\n第一行\n第二行\n", encoding="utf-8")
        before = hashlib.sha256(source.read_bytes()).hexdigest()

        manifest = module.extract_document(source, self.root / "out")

        self.assertEqual(manifest["format"], "markdown")
        self.assertEqual(manifest["sha256"], before)
        self.assertEqual(source.read_text(encoding="utf-8"), "# 产品\n\n## 背景\n第一行\n第二行\n")
        mapping = json.loads((self.root / "out/source-map.json").read_text())
        body = next(item for item in mapping if "第一行" in item["text"])
        self.assertEqual(body["location"]["heading_path"], ["产品", "背景"])
        self.assertEqual(body["location"]["line_start"], 4)
        self.assertEqual(body["location"]["line_end"], 5)
        self.assertIn("<!-- B0003 -->", (self.root / "out/content.md").read_text())

    def test_markdown_accepts_utf8_bom(self):
        module = load_extractor()
        source = self.root / "bom.md"
        source.write_bytes("# 标题\n正文\n".encode("utf-8-sig"))
        manifest = module.extract_document(source, self.root / "out")
        self.assertEqual(manifest["warnings"], [])
        self.assertNotIn("\ufeff", (self.root / "out/content.md").read_text())

    def test_docx_maps_heading_paragraph_and_table_cell(self):
        try:
            from docx import Document
        except ImportError as exc:
            self.skipTest(str(exc))
        module = load_extractor()
        source = self.root / "sample.docx"
        doc = Document()
        doc.add_heading("退款", 0)
        doc.add_heading("规则", 1)
        doc.add_paragraph("客服提交申请。")
        table = doc.add_table(rows=2, cols=2)
        table.cell(0, 0).text = "角色"
        table.cell(0, 1).text = "权限"
        table.cell(1, 0).text = "客服"
        table.cell(1, 1).text = "发起退款"
        doc.save(source)

        manifest = module.extract_document(source, self.root / "out")

        self.assertEqual(manifest["format"], "docx")
        mapping = json.loads((self.root / "out/source-map.json").read_text())
        paragraph = next(item for item in mapping if item["text"] == "客服提交申请。")
        self.assertEqual(paragraph["location"]["heading_path"], ["退款", "规则"])
        self.assertEqual(paragraph["location"]["paragraph"], 3)
        cell = next(item for item in mapping if item["text"] == "发起退款")
        self.assertEqual(cell["location"]["table"], 1)
        self.assertEqual(cell["location"]["row"], 2)
        self.assertEqual(cell["location"]["column"], 2)

    def test_text_pdf_uses_page_numbers_without_visual_fallback(self):
        try:
            from reportlab.lib.pagesizes import A4
            from reportlab.pdfgen import canvas
        except ImportError as exc:
            self.skipTest(str(exc))
        module = load_extractor()
        source = self.root / "text.pdf"
        pdf = canvas.Canvas(str(source), pagesize=A4)
        pdf.drawString(72, 800, "Export requirements contain enough searchable text for direct review and citation.")
        pdf.showPage()
        pdf.save()

        manifest = module.extract_document(source, self.root / "out")

        self.assertEqual(manifest["page_count"], 1)
        self.assertEqual(manifest["needs_visual_pages"], [])
        mapping = json.loads((self.root / "out/source-map.json").read_text())
        self.assertEqual(mapping[0]["location"]["page"], 1)
        self.assertIn("Export requirements", mapping[0]["text"])

    def test_scan_pdf_renders_low_text_page_for_visual_reading(self):
        try:
            from reportlab.lib.pagesizes import A4
            from reportlab.pdfgen import canvas
        except ImportError as exc:
            self.skipTest(str(exc))
        module = load_extractor()
        source = self.root / "scan.pdf"
        pdf = canvas.Canvas(str(source), pagesize=A4)
        pdf.rect(72, 700, 300, 80, fill=1)
        pdf.showPage()
        pdf.save()

        manifest = module.extract_document(source, self.root / "out")

        self.assertEqual(manifest["needs_visual_pages"], [1])
        self.assertTrue((self.root / "out/pages/page-001.png").is_file())
        self.assertTrue(any("视觉读取" in warning for warning in manifest["warnings"]))

    def test_encrypted_and_corrupt_pdf_stop_with_clear_errors(self):
        try:
            from pypdf import PdfWriter
        except ImportError as exc:
            self.skipTest(str(exc))
        module = load_extractor()
        encrypted = self.root / "encrypted.pdf"
        writer = PdfWriter()
        writer.add_blank_page(width=100, height=100)
        writer.encrypt("secret")
        with encrypted.open("wb") as stream:
            writer.write(stream)
        with self.assertRaisesRegex(module.ExtractionError, "加密"):
            module.extract_document(encrypted, self.root / "encrypted-out")

        corrupt = self.root / "corrupt.pdf"
        corrupt.write_bytes(b"%PDF-1.7\ninvalid")
        with self.assertRaisesRegex(module.ExtractionError, "无法读取"):
            module.extract_document(corrupt, self.root / "corrupt-out")

    def test_missing_and_unsupported_inputs_stop(self):
        module = load_extractor()
        with self.assertRaisesRegex(module.ExtractionError, "不存在"):
            module.extract_document(self.root / "missing.md", self.root / "out")
        unsupported = self.root / "sample.txt"
        unsupported.write_text("text", encoding="utf-8")
        with self.assertRaisesRegex(module.ExtractionError, "不支持"):
            module.extract_document(unsupported, self.root / "out")


if __name__ == "__main__":
    unittest.main()
