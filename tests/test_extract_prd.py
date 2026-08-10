from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from docx import Document
from PIL import Image, PngImagePlugin
from pypdf import PdfWriter
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas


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
        self.assertEqual(manifest["needs_visual_assets"], [])
        self.assertEqual(manifest.get("normalization_schema"), 2)
        saved_manifest = json.loads((self.root / "out/manifest.json").read_text())
        self.assertEqual(saved_manifest, manifest)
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
        self.assertEqual(manifest["needs_visual_assets"], [])
        self.assertEqual(manifest.get("normalization_schema"), 2)
        saved_manifest = json.loads((self.root / "out/manifest.json").read_text())
        self.assertEqual(saved_manifest, manifest)
        mapping = json.loads((self.root / "out/source-map.json").read_text())
        paragraph = next(item for item in mapping if item["text"] == "客服提交申请。")
        self.assertEqual(paragraph["location"]["heading_path"], ["退款", "规则"])
        self.assertEqual(paragraph["location"]["paragraph"], 3)
        cell = next(item for item in mapping if item["text"] == "发起退款")
        self.assertEqual(cell["location"]["table"], 1)
        self.assertEqual(cell["location"]["row"], 2)
        self.assertEqual(cell["location"]["column"], 2)

    def test_docx_merged_cell_is_mapped_once_with_span(self):
        module = load_extractor()
        source = self.root / "merged.docx"
        doc = Document()
        table = doc.add_table(rows=3, cols=3)
        table.cell(0, 0).merge(table.cell(1, 1)).text = "合并区域"
        table.cell(2, 2).text = "普通单元格"
        doc.save(source)

        module.extract_document(source, self.root / "out")

        mapping = json.loads((self.root / "out/source-map.json").read_text())
        merged = [item for item in mapping if item["text"] == "合并区域"]
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["location"]["row"], 1)
        self.assertEqual(merged[0]["location"]["column"], 1)
        self.assertEqual(merged[0]["location"]["row_span"], 2)
        self.assertEqual(merged[0]["location"]["column_span"], 2)

    def test_docx_images_create_visual_blocks_and_deduplicated_asset(self):
        module = load_extractor()
        image_path = self.root / "refund-rule.png"
        image = Image.new("RGB", (32, 24), (180, 20, 40))
        metadata = PngImagePlugin.PngInfo()
        metadata.add_text("rule", "REFUND_LIMIT_731")
        image.save(image_path, pnginfo=metadata)
        self.assertIn(b"REFUND_LIMIT_731", image_path.read_bytes())

        source = self.root / "images.docx"
        doc = Document()
        first = doc.add_paragraph("退款金额规则见图。")
        first.add_run().add_picture(str(image_path))
        second = doc.add_paragraph("同一规则再次引用。")
        second.add_run().add_picture(str(image_path))
        table = doc.add_table(rows=1, cols=1)
        table.cell(0, 0).paragraphs[0].add_run().add_picture(str(image_path))
        doc.save(source)

        manifest = module.extract_document(source, self.root / "out")

        visual_path = "media/asset-001.png"
        self.assertEqual(manifest.get("needs_visual_assets"), [visual_path])
        extracted_asset = self.root / "out" / visual_path
        self.assertEqual(extracted_asset.read_bytes(), image_path.read_bytes())
        mapping = json.loads((self.root / "out/source-map.json").read_text())
        visual_blocks = [item for item in mapping if item["type"] == "visual"]
        self.assertEqual(len(visual_blocks), 3)
        self.assertEqual(
            [item["location"].get("paragraph") for item in visual_blocks[:2]],
            [1, 2],
        )
        self.assertEqual(visual_blocks[2]["location"]["table"], 1)
        self.assertEqual(visual_blocks[2]["location"]["row"], 1)
        self.assertEqual(visual_blocks[2]["location"]["column"], 1)
        self.assertTrue(
            all(item["location"]["heading_path"] == [] for item in visual_blocks)
        )
        content = (self.root / "out/content.md").read_text()
        self.assertEqual(content.count(visual_path), 3)

    def test_text_pdf_uses_page_numbers_without_visual_fallback(self):
        module = load_extractor()
        source = self.root / "text.pdf"
        pdf = canvas.Canvas(str(source), pagesize=A4)
        pdf.drawString(72, 800, "Export requirements contain enough searchable text for direct review and citation.")
        pdf.showPage()
        pdf.save()

        manifest = module.extract_document(source, self.root / "out")

        self.assertEqual(manifest["page_count"], 1)
        self.assertEqual(manifest["needs_visual_pages"], [])
        self.assertEqual(manifest["needs_visual_assets"], [])
        self.assertEqual(manifest.get("normalization_schema"), 2)
        saved_manifest = json.loads((self.root / "out/manifest.json").read_text())
        self.assertEqual(saved_manifest, manifest)
        mapping = json.loads((self.root / "out/source-map.json").read_text())
        self.assertEqual(mapping[0]["location"]["page"], 1)
        self.assertIn("Export requirements", mapping[0]["text"])

    def test_text_pdf_with_nested_image_form_requires_visual_page(self):
        module = load_extractor()
        image_path = self.root / "embedded.png"
        Image.new("RGB", (24, 24), (20, 120, 220)).save(image_path)
        source = self.root / "mixed.pdf"
        pdf = canvas.Canvas(str(source), pagesize=A4)
        pdf.beginForm("EvidenceForm", 0, 0, 60, 60)
        pdf.drawImage(str(image_path), 0, 0, width=40, height=40)
        pdf.endForm()
        pdf.doForm("EvidenceForm")
        pdf.drawString(
            72,
            800,
            "This searchable paragraph contains more than forty visible characters for direct review.",
        )
        pdf.showPage()
        pdf.save()

        out = self.root / "out"

        def render_pages(source_path, render_dir, pages):
            page_dir = render_dir / "pages"
            page_dir.mkdir(parents=True, exist_ok=True)
            (page_dir / "page-001.png").write_bytes(b"mixed-render")

        with mock.patch.object(module, "_render_pdf_pages", side_effect=render_pages):
            manifest = module.extract_document(source, out)

        visual_path = "pages/page-001.png"
        self.assertEqual(manifest["needs_visual_pages"], [1])
        self.assertTrue((out / visual_path).is_file())
        self.assertIn(visual_path, (out / "content.md").read_text())
        mapping = json.loads((out / "source-map.json").read_text())
        self.assertEqual(mapping[0]["location"]["visual_path"], visual_path)

    def test_pdf_image_scan_handles_cyclic_form_resources(self):
        module = load_extractor()
        first_form = {"/Subtype": "/Form"}
        second_form = {"/Subtype": "/Form"}
        image = {"/Subtype": "/Image"}
        first_resources = {"/XObject": {"/Next": second_form}}
        second_resources = {
            "/XObject": {
                "/Cycle": first_form,
                "/Evidence": image,
            }
        }
        first_form["/Resources"] = first_resources
        second_form["/Resources"] = second_resources
        page_resources = {"/XObject": {"/Root": first_form}}

        self.assertTrue(module._pdf_resources_have_image(page_resources, set()))

    def test_render_pdf_pages_batches_sorted_contiguous_pages_once(self):
        module = load_extractor()
        source = self.root / "source.pdf"
        source.write_bytes(b"placeholder")
        out = self.root / "out"
        out.mkdir()
        commands = []

        def fake_pdftoppm(command, **kwargs):
            commands.append(command)
            start = int(command[command.index("-f") + 1])
            end = int(command[command.index("-l") + 1])
            output_prefix = Path(command[-1])
            if "-singlefile" in command:
                output_prefix.with_suffix(".png").write_bytes(b"single")
            else:
                for page_number in range(start, end + 1):
                    Path(f"{output_prefix}-{page_number:02d}.png").write_bytes(
                        f"page-{page_number}".encode()
                    )
            return subprocess.CompletedProcess(command, 0, "", "")

        with (
            mock.patch.object(module, "_find_pdftoppm", return_value=Path("/fake/pdftoppm")),
            mock.patch.object(module.subprocess, "run", side_effect=fake_pdftoppm),
        ):
            module._render_pdf_pages(source, out, [4, 2, 3, 1, 2])

        self.assertEqual(len(commands), 1)
        command = commands[0]
        self.assertEqual(command[command.index("-f") + 1], "1")
        self.assertEqual(command[command.index("-l") + 1], "4")
        self.assertEqual(command[command.index("-r") + 1], "180")
        self.assertNotIn("-singlefile", command)
        for page_number in range(1, 5):
            self.assertEqual(
                (out / f"pages/page-{page_number:03d}.png").read_bytes(),
                f"page-{page_number}".encode(),
            )

    def test_render_pdf_pages_uses_one_process_per_contiguous_range(self):
        module = load_extractor()
        source = self.root / "source.pdf"
        source.write_bytes(b"placeholder")
        out = self.root / "out"
        out.mkdir()
        rendered_ranges = []

        def fake_pdftoppm(command, **kwargs):
            start = int(command[command.index("-f") + 1])
            end = int(command[command.index("-l") + 1])
            rendered_ranges.append((start, end))
            output_prefix = Path(command[-1])
            if "-singlefile" in command:
                output_prefix.with_suffix(".png").write_bytes(b"single")
            else:
                for page_number in range(start, end + 1):
                    Path(f"{output_prefix}-{page_number}.png").write_bytes(b"range")
            return subprocess.CompletedProcess(command, 0, "", "")

        with (
            mock.patch.object(module, "_find_pdftoppm", return_value=Path("/fake/pdftoppm")),
            mock.patch.object(module.subprocess, "run", side_effect=fake_pdftoppm),
        ):
            module._render_pdf_pages(source, out, [5, 1, 4, 2])

        self.assertEqual(rendered_ranges, [(1, 2), (4, 5)])
        self.assertEqual(
            sorted(path.name for path in (out / "pages").glob("page-*.png")),
            ["page-001.png", "page-002.png", "page-004.png", "page-005.png"],
        )

    def test_repeated_images_across_pdf_pages_render_in_one_process(self):
        module = load_extractor()
        image_path = self.root / "repeated.png"
        Image.new("RGB", (24, 24), (25, 80, 170)).save(image_path)
        source = self.root / "repeated-images.pdf"
        pdf = canvas.Canvas(str(source), pagesize=A4)
        for page_number in range(1, 4):
            pdf.drawImage(str(image_path), 72, 720, width=40, height=40)
            pdf.drawString(
                72,
                800,
                f"Page {page_number} contains enough searchable requirement text for direct review and citation.",
            )
            pdf.showPage()
        pdf.save()
        commands = []

        def fake_pdftoppm(command, **kwargs):
            commands.append(command)
            start = int(command[command.index("-f") + 1])
            end = int(command[command.index("-l") + 1])
            output_prefix = Path(command[-1])
            if "-singlefile" in command:
                output_prefix.with_suffix(".png").write_bytes(b"single")
            else:
                for page_number in range(start, end + 1):
                    Path(f"{output_prefix}-{page_number}.png").write_bytes(b"batch")
            return subprocess.CompletedProcess(command, 0, "", "")

        with (
            mock.patch.object(module, "_find_pdftoppm", return_value=Path("/fake/pdftoppm")),
            mock.patch.object(module.subprocess, "run", side_effect=fake_pdftoppm),
        ):
            manifest = module.extract_document(source, self.root / "out")

        self.assertEqual(manifest["needs_visual_pages"], [1, 2, 3])
        self.assertEqual(len(commands), 1)
        for page_number in range(1, 4):
            self.assertTrue(
                (self.root / f"out/pages/page-{page_number:03d}.png").is_file()
            )

    def test_scan_pdf_renders_low_text_page_for_visual_reading(self):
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

    def test_sparse_text_pdf_links_visual_page_in_content_and_source_map(self):
        module = load_extractor()
        source = self.root / "sparse.pdf"
        pdf = canvas.Canvas(str(source), pagesize=A4)
        pdf.drawString(72, 800, "Short text")
        pdf.showPage()
        pdf.save()

        out = self.root / "out"
        render_directories = []

        def render_pages(source_path, render_dir, pages):
            render_directories.append(render_dir)
            page_dir = render_dir / "pages"
            page_dir.mkdir(parents=True, exist_ok=True)
            (page_dir / "page-001.png").write_bytes(b"rendered")

        with mock.patch.object(module, "_render_pdf_pages", side_effect=render_pages):
            manifest = module.extract_document(source, out)

        visual_path = "pages/page-001.png"
        self.assertEqual(manifest["needs_visual_pages"], [1])
        self.assertEqual(len(render_directories), 1)
        self.assertNotEqual(render_directories[0], out)
        self.assertEqual(render_directories[0].parent, out.parent)
        self.assertIn(visual_path, (out / "content.md").read_text())
        mapping = json.loads((out / "source-map.json").read_text())
        self.assertEqual(mapping[0]["location"]["visual_path"], visual_path)

    def test_encrypted_and_corrupt_pdf_stop_with_clear_errors(self):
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

    def test_input_inside_output_tree_is_rejected_without_modification(self):
        module = load_extractor()

        for case_name, relative_source in (
            ("direct", Path("source.md")),
            ("deep", Path("nested/deeper/source.md")),
        ):
            with self.subTest(case_name=case_name):
                out = self.root / case_name / "out"
                source = out / relative_source
                source.parent.mkdir(parents=True)
                source.write_text("# 输入保持只读\n", encoding="utf-8")
                before_bytes = source.read_bytes()
                before_hash = hashlib.sha256(before_bytes).hexdigest()
                before_inode = source.stat().st_ino

                with self.assertRaisesRegex(
                    module.ExtractionError, "输入文件不能位于输出目录"
                ):
                    module.extract_document(source, out)

                self.assertEqual(source.read_bytes(), before_bytes)
                self.assertEqual(
                    hashlib.sha256(source.read_bytes()).hexdigest(), before_hash
                )
                self.assertEqual(source.stat().st_ino, before_inode)

        symlink_case = self.root / "symlink-case"
        out = symlink_case / "out"
        internal_source = out / "source.md"
        internal_source.parent.mkdir(parents=True)
        internal_source.write_text("# symlink 输入\n", encoding="utf-8")
        alias = symlink_case / "source-alias.md"
        alias.symlink_to(internal_source)
        before_bytes = alias.read_bytes()
        before_inode = alias.stat().st_ino
        with self.assertRaisesRegex(
            module.ExtractionError, "输入文件不能位于输出目录"
        ):
            module.extract_document(alias, out)
        self.assertEqual(alias.read_bytes(), before_bytes)
        self.assertEqual(alias.stat().st_ino, before_inode)

        sibling_case = self.root / "sibling-case"
        sibling_out = sibling_case / "out"
        sibling_source = sibling_case / "out-peer" / "source.md"
        sibling_source.parent.mkdir(parents=True)
        sibling_source.write_text("# 合法并列输入\n", encoding="utf-8")
        before_bytes = sibling_source.read_bytes()
        before_inode = sibling_source.stat().st_ino
        manifest = module.extract_document(sibling_source, sibling_out)
        self.assertEqual(manifest["format"], "markdown")
        self.assertEqual(sibling_source.read_bytes(), before_bytes)
        self.assertEqual(sibling_source.stat().st_ino, before_inode)

    def test_case_alias_of_existing_output_rejects_internal_input(self):
        module = load_extractor()
        actual_out = self.root / "OutputCase"
        actual_out.mkdir()
        alias_out = self.root / "outputcase"
        if not alias_out.exists() or not os.path.samefile(actual_out, alias_out):
            self.skipTest("当前文件系统卷区分路径大小写")

        source = actual_out / "input.md"
        source.write_text("# 大小写别名输入\n", encoding="utf-8")
        before_bytes = source.read_bytes()
        before_hash = hashlib.sha256(before_bytes).hexdigest()
        before_inode = source.stat().st_ino

        with self.assertRaisesRegex(
            module.ExtractionError, "输入文件不能位于输出目录"
        ):
            module.extract_document(source, alias_out)

        self.assertEqual(source.read_bytes(), before_bytes)
        self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), before_hash)
        self.assertEqual(source.stat().st_ino, before_inode)

    def test_managed_output_symlinks_are_rejected_before_writing(self):
        module = load_extractor()
        source = self.root / "sample.md"
        source.write_text("# 标题\n正文\n", encoding="utf-8")

        for managed_name in ("content.md", "source-map.json", "manifest.json"):
            with self.subTest(managed_name=managed_name):
                out = self.root / f"out-{managed_name}"
                out.mkdir()
                external = self.root / f"external-{managed_name}"
                external.write_text("不得覆盖", encoding="utf-8")
                (out / managed_name).symlink_to(external)

                with self.assertRaisesRegex(module.ExtractionError, "符号链接"):
                    module.extract_document(source, out)

                self.assertEqual(external.read_text(encoding="utf-8"), "不得覆盖")
                self.assertEqual([path.name for path in out.iterdir()], [managed_name])

    def test_non_regular_managed_output_is_rejected(self):
        module = load_extractor()
        source = self.root / "sample.md"
        source.write_text("# 标题\n正文\n", encoding="utf-8")
        out = self.root / "out"
        out.mkdir()
        (out / "content.md").mkdir()

        with self.assertRaisesRegex(module.ExtractionError, "普通文件"):
            module.extract_document(source, out)

    def test_visual_output_symlinks_are_rejected_without_following(self):
        module = load_extractor()
        source = self.root / "scan.pdf"
        pdf = canvas.Canvas(str(source), pagesize=A4)
        pdf.rect(72, 700, 300, 80, fill=1)
        pdf.showPage()
        pdf.save()

        external_dir = self.root / "external-pages"
        external_dir.mkdir()
        out_with_linked_dir = self.root / "out-linked-dir"
        out_with_linked_dir.mkdir()
        (out_with_linked_dir / "pages").symlink_to(external_dir, target_is_directory=True)
        with self.assertRaisesRegex(module.ExtractionError, "符号链接"):
            module.extract_document(source, out_with_linked_dir)
        self.assertEqual(list(external_dir.iterdir()), [])

        external_file = self.root / "external.png"
        external_file.write_bytes(b"do-not-overwrite")
        out_with_linked_page = self.root / "out-linked-page"
        pages = out_with_linked_page / "pages"
        pages.mkdir(parents=True)
        (pages / "page-001.png").symlink_to(external_file)
        with self.assertRaisesRegex(module.ExtractionError, "符号链接"):
            module.extract_document(source, out_with_linked_page)
        self.assertEqual(external_file.read_bytes(), b"do-not-overwrite")

        external_media = self.root / "external-media"
        external_media.mkdir()
        out_with_linked_media = self.root / "out-linked-media"
        out_with_linked_media.mkdir()
        (out_with_linked_media / "media").symlink_to(
            external_media, target_is_directory=True
        )
        with self.assertRaisesRegex(module.ExtractionError, "符号链接"):
            module.extract_document(source, out_with_linked_media)
        self.assertEqual(list(external_media.iterdir()), [])

        external_asset = self.root / "external-asset.png"
        external_asset.write_bytes(b"do-not-overwrite-asset")
        out_with_linked_asset = self.root / "out-linked-asset"
        media = out_with_linked_asset / "media"
        media.mkdir(parents=True)
        (media / "asset-001.png").symlink_to(external_asset)
        with self.assertRaisesRegex(module.ExtractionError, "符号链接"):
            module.extract_document(source, out_with_linked_asset)
        self.assertEqual(external_asset.read_bytes(), b"do-not-overwrite-asset")

    def test_reused_output_removes_only_owned_regular_page_files(self):
        module = load_extractor()
        source = self.root / "sample.md"
        source.write_text("# 标题\n正文\n", encoding="utf-8")
        out = self.root / "out"
        pages = out / "pages"
        pages.mkdir(parents=True)
        (pages / "page-001.png").write_bytes(b"old")
        (pages / "page-999.png").write_bytes(b"old")
        (pages / "notes.png").write_bytes(b"keep")
        (pages / "page-other.png").write_bytes(b"keep")

        media = out / "media"
        media.mkdir()
        (media / "asset-001.png").write_bytes(b"old")
        (media / "asset-999.jpg").write_bytes(b"old")
        (media / "notes.png").write_bytes(b"keep")
        (media / "asset-other.png").write_bytes(b"keep")

        manifest = module.extract_document(source, out)

        self.assertFalse((pages / "page-001.png").exists())
        self.assertFalse((pages / "page-999.png").exists())
        self.assertEqual((pages / "notes.png").read_bytes(), b"keep")
        self.assertEqual((pages / "page-other.png").read_bytes(), b"keep")
        self.assertFalse((media / "asset-001.png").exists())
        self.assertFalse((media / "asset-999.jpg").exists())
        self.assertEqual((media / "notes.png").read_bytes(), b"keep")
        self.assertEqual((media / "asset-other.png").read_bytes(), b"keep")
        self.assertEqual(manifest.get("needs_visual_assets"), [])

    def test_failed_reextract_preserves_complete_previous_output(self):
        module = load_extractor()
        source = self.root / "scan.pdf"
        pdf = canvas.Canvas(str(source), pagesize=A4)
        pdf.rect(72, 700, 300, 80, fill=1)
        pdf.showPage()
        pdf.save()

        out = self.root / "out"
        pages = out / "pages"
        pages.mkdir(parents=True)
        (out / "content.md").write_bytes(b"old-content")
        (out / "source-map.json").write_bytes(b'{"old": "map"}')
        (out / "manifest.json").write_bytes(b'{"old": "manifest"}')
        (pages / "page-001.png").write_bytes(b"old-visual-page")
        (pages / "notes.png").write_bytes(b"unrelated-page-file")
        (out / "unrelated.bin").write_bytes(b"unrelated-root-file")
        before = {
            path.relative_to(out): path.read_bytes()
            for path in out.rglob("*")
            if path.is_file()
        }

        write_directories = []

        def fail_after_visual_page(staging, content, source_map, manifest):
            write_directories.append(staging)
            self.assertTrue((staging / "pages/page-001.png").is_file())
            raise module.ExtractionError("模拟 managed 输出写入失败")

        with mock.patch.object(
            module, "_write_outputs", side_effect=fail_after_visual_page
        ):
            with self.assertRaisesRegex(module.ExtractionError, "模拟"):
                module.extract_document(source, out)

        after = {
            path.relative_to(out): path.read_bytes()
            for path in out.rglob("*")
            if path.is_file()
        }
        self.assertEqual(after, before)
        self.assertNotEqual(write_directories, [out])

    def test_failed_pdf_range_render_preserves_complete_previous_output(self):
        module = load_extractor()
        source = self.root / "gapped-visual-pages.pdf"
        pdf = canvas.Canvas(str(source), pagesize=A4)
        for page_number in range(1, 6):
            if page_number == 3:
                pdf.drawString(
                    72,
                    800,
                    "This middle page contains enough searchable requirement text and needs no visual rendering.",
                )
            else:
                pdf.rect(72, 700, 300, 80, fill=1)
            pdf.showPage()
        pdf.save()

        out = self.root / "out"
        pages = out / "pages"
        pages.mkdir(parents=True)
        (out / "content.md").write_bytes(b"old-content")
        (out / "source-map.json").write_bytes(b'{"old": "map"}')
        (out / "manifest.json").write_bytes(b'{"old": "manifest"}')
        (pages / "page-999.png").write_bytes(b"old-page")
        before = {
            path.relative_to(out): path.read_bytes()
            for path in out.rglob("*")
            if path.is_file()
        }
        rendered_ranges = []

        def fail_second_range(command, **kwargs):
            start = int(command[command.index("-f") + 1])
            end = int(command[command.index("-l") + 1])
            rendered_ranges.append((start, end))
            if start == 4:
                return subprocess.CompletedProcess(command, 1, "", "range failed")
            output_prefix = Path(command[-1])
            if "-singlefile" in command:
                output_prefix.with_suffix(".png").write_bytes(b"single")
            else:
                for page_number in range(start, end + 1):
                    Path(f"{output_prefix}-{page_number}.png").write_bytes(b"batch")
            return subprocess.CompletedProcess(command, 0, "", "")

        with (
            mock.patch.object(module, "_find_pdftoppm", return_value=Path("/fake/pdftoppm")),
            mock.patch.object(module.subprocess, "run", side_effect=fail_second_range),
        ):
            with self.assertRaisesRegex(module.ExtractionError, "第 4-5 页"):
                module.extract_document(source, out)

        after = {
            path.relative_to(out): path.read_bytes()
            for path in out.rglob("*")
            if path.is_file()
        }
        self.assertEqual(rendered_ranges, [(1, 2), (4, 5)])
        self.assertEqual(after, before)

    def test_failed_docx_asset_publish_preserves_previous_media(self):
        module = load_extractor()
        image_path = self.root / "new-evidence.png"
        Image.new("RGB", (20, 20), (70, 160, 30)).save(image_path)
        source = self.root / "image.docx"
        doc = Document()
        doc.add_paragraph("图中包含新规则。").add_run().add_picture(str(image_path))
        doc.save(source)

        out = self.root / "out"
        media = out / "media"
        media.mkdir(parents=True)
        (out / "content.md").write_bytes(b"old-content")
        (out / "source-map.json").write_bytes(b'{"old": "map"}')
        (out / "manifest.json").write_bytes(b'{"old": "manifest"}')
        (media / "asset-999.png").write_bytes(b"old-managed-asset")
        (media / "notes.png").write_bytes(b"unrelated-media")
        (out / "unrelated.bin").write_bytes(b"unrelated-root")
        before = {
            path.relative_to(out): path.read_bytes()
            for path in out.rglob("*")
            if path.is_file()
        }
        generated_asset_seen = []

        def fail_after_asset(staging, content, source_map, manifest):
            generated_asset_seen.append(
                (staging / "media/asset-001.png").is_file()
            )
            raise module.ExtractionError("模拟 asset 后续写入失败")

        with mock.patch.object(module, "_write_outputs", side_effect=fail_after_asset):
            with self.assertRaisesRegex(module.ExtractionError, "模拟 asset"):
                module.extract_document(source, out)

        after = {
            path.relative_to(out): path.read_bytes()
            for path in out.rglob("*")
            if path.is_file()
        }
        self.assertEqual(after, before)
        self.assertEqual(generated_asset_seen, [True])

    def test_failed_directory_switch_restores_previous_output(self):
        module = load_extractor()
        source = self.root / "sample.md"
        source.write_text("# 新内容\n", encoding="utf-8")
        out = self.root / "out"
        out.mkdir()
        (out / "content.md").write_bytes(b"old-content")
        (out / "source-map.json").write_bytes(b"old-map")
        (out / "manifest.json").write_bytes(b"old-manifest")
        (out / "unrelated.bin").write_bytes(b"keep")
        before = {
            path.relative_to(out): path.read_bytes()
            for path in out.rglob("*")
            if path.is_file()
        }
        real_replace = os.replace

        def fail_staging_switch(source_path, destination_path):
            source_path = Path(source_path)
            destination_path = Path(destination_path)
            if destination_path == out and ".staging-" in source_path.name:
                raise OSError("模拟目录切换失败")
            return real_replace(source_path, destination_path)

        with mock.patch("os.replace", side_effect=fail_staging_switch):
            with self.assertRaisesRegex(module.ExtractionError, "切换"):
                module.extract_document(source, out)

        after = {
            path.relative_to(out): path.read_bytes()
            for path in out.rglob("*")
            if path.is_file()
        }
        self.assertEqual(after, before)
        self.assertEqual(list(self.root.glob(".out.staging-*")), [])
        self.assertEqual(list(self.root.glob(".out.backup-*")), [])

    def test_relative_output_aliases_publish_from_sibling_staging(self):
        module = load_extractor()
        original_cwd = Path.cwd()

        for case_name, output_argument in (
            ("dot", "."),
            ("parent", "nested/.."),
        ):
            with self.subTest(case_name=case_name):
                case_root = self.root / case_name
                working_dir = case_root / "workspace"
                working_dir.mkdir(parents=True)
                if case_name == "parent":
                    (working_dir / "nested").mkdir()
                source = case_root / "source.md"
                source.write_text("# 相对输出目录\n正文\n", encoding="utf-8")
                unrelated = working_dir / "unrelated.bin"
                unrelated.write_bytes(b"keep-relative-output")

                os.chdir(working_dir)
                try:
                    manifest = module.extract_document(source, output_argument)
                finally:
                    os.chdir(original_cwd)

                self.assertEqual(manifest["format"], "markdown")
                self.assertTrue((working_dir / "content.md").is_file())
                json.loads((working_dir / "source-map.json").read_text())
                json.loads((working_dir / "manifest.json").read_text())
                self.assertEqual(unrelated.read_bytes(), b"keep-relative-output")
                transaction_artifacts = [
                    path.name
                    for path in working_dir.iterdir()
                    if ".staging-" in path.name or ".backup-" in path.name
                ]
                self.assertEqual(transaction_artifacts, [])

    def test_cli_success_writes_outputs(self):
        source = self.root / "sample.md"
        source.write_text("# 标题\n正文\n", encoding="utf-8")
        out = self.root / "out"

        result = subprocess.run(
            [sys.executable, str(SCRIPT), str(source), "--out", str(out)],
            capture_output=True,
            text=True,
            check=False,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertTrue((out / "content.md").is_file())
        self.assertTrue((out / "source-map.json").is_file())
        self.assertTrue((out / "manifest.json").is_file())

    def test_cli_error_uses_stderr_and_nonzero_exit(self):
        missing = self.root / "missing.md"

        result = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                str(missing),
                "--out",
                str(self.root / "out"),
            ],
            capture_output=True,
            text=True,
            check=False,
        )

        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        self.assertIn("提取失败", result.stderr)
        self.assertIn("不存在", result.stderr)


if __name__ == "__main__":
    unittest.main()
