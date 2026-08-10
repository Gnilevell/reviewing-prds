#!/usr/bin/env python3
"""Extract reviewable, source-mapped content from PRD documents."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Iterable, Sequence


class ExtractionError(RuntimeError):
    """Raised when a document cannot be extracted safely."""


_MARKDOWN_EXTENSIONS = {".md", ".markdown"}
_SUPPORTED_EXTENSIONS = _MARKDOWN_EXTENSIONS | {".docx", ".pdf"}
_ATX_HEADING = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.+?)[ \t]*$")
_SETEXT_HEADING = re.compile(r"^[ \t]*(=+|-+)[ \t]*$")
_FENCE = re.compile(r"^[ \t]*(`{3,}|~{3,})")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    try:
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
    except OSError as exc:
        raise ExtractionError(f"无法读取输入文件：{exc}") from exc
    return digest.hexdigest()


def _json_text(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2) + "\n"


def _write_outputs(
    out_dir: Path,
    content: str,
    source_map: list[dict[str, Any]],
    manifest: dict[str, Any],
) -> None:
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "content.md").write_text(content, encoding="utf-8")
        (out_dir / "source-map.json").write_text(
            _json_text(source_map), encoding="utf-8"
        )
        (out_dir / "manifest.json").write_text(
            _json_text(manifest), encoding="utf-8"
        )
    except OSError as exc:
        raise ExtractionError(f"无法写入提取结果：{exc}") from exc


def _block(
    number: int,
    kind: str,
    text: str,
    location: dict[str, Any],
) -> dict[str, Any]:
    return {
        "id": f"B{number:04d}",
        "type": kind,
        "text": text,
        "location": location,
    }


def _render_content(blocks: Iterable[tuple[dict[str, Any], str]]) -> str:
    rendered = [f"<!-- {item['id']} -->\n{markdown}" for item, markdown in blocks]
    return "\n\n".join(rendered) + ("\n" if rendered else "")


def _atx_heading(line: str) -> tuple[int, str] | None:
    match = _ATX_HEADING.match(line)
    if not match:
        return None
    title = re.sub(r"[ \t]+#+[ \t]*$", "", match.group(2)).strip()
    return len(match.group(1)), title


def _update_heading_path(path: list[str], level: int, title: str) -> None:
    del path[level - 1 :]
    while len(path) < level - 1:
        path.append("")
    path.append(title)


def _extract_markdown(path: Path) -> tuple[str, list[dict[str, Any]], dict[str, Any]]:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ExtractionError("Markdown 无法读取：文件必须使用 UTF-8 编码") from exc
    except OSError as exc:
        raise ExtractionError(f"Markdown 无法读取：{exc}") from exc

    lines = text.splitlines()
    heading_path: list[str] = []
    mapped: list[dict[str, Any]] = []
    content_blocks: list[tuple[dict[str, Any], str]] = []
    index = 0

    while index < len(lines):
        if not lines[index].strip():
            index += 1
            continue

        atx = _atx_heading(lines[index])
        setext = None
        if (
            index + 1 < len(lines)
            and lines[index].strip()
            and not _FENCE.match(lines[index])
        ):
            match = _SETEXT_HEADING.match(lines[index + 1])
            if match:
                setext = (1 if match.group(1).startswith("=") else 2, lines[index].strip())

        if atx or setext:
            level, title = atx or setext  # type: ignore[misc]
            _update_heading_path(heading_path, level, title)
            line_end = index + (2 if setext else 1)
            item = _block(
                len(mapped) + 1,
                "heading",
                title,
                {
                    "heading_path": [part for part in heading_path if part],
                    "line_start": index + 1,
                    "line_end": line_end,
                },
            )
            original = "\n".join(lines[index:line_end])
            mapped.append(item)
            content_blocks.append((item, original))
            index = line_end
            continue

        start = index
        fence_marker: str | None = None
        while index < len(lines):
            line = lines[index]
            fence_match = _FENCE.match(line)
            if fence_marker:
                index += 1
                if fence_match and fence_match.group(1).startswith(fence_marker[0]) and len(
                    fence_match.group(1)
                ) >= len(fence_marker):
                    fence_marker = None
                continue
            if fence_match:
                fence_marker = fence_match.group(1)
                index += 1
                continue
            if not line.strip() or (index > start and _atx_heading(line)):
                break
            if (
                index > start
                and index + 1 < len(lines)
                and _SETEXT_HEADING.match(lines[index + 1])
            ):
                break
            index += 1

        body = "\n".join(lines[start:index])
        item = _block(
            len(mapped) + 1,
            "text",
            body,
            {
                "heading_path": [part for part in heading_path if part],
                "line_start": start + 1,
                "line_end": index,
            },
        )
        mapped.append(item)
        content_blocks.append((item, body))

    return _render_content(content_blocks), mapped, {}


def _docx_heading_level(paragraph: Any) -> int | None:
    style = paragraph.style
    style_id = getattr(style, "style_id", "") or ""
    style_name = getattr(style, "name", "") or ""
    if style_id.lower() == "title" or style_name.lower() == "title":
        return 0
    match = re.match(r"Heading\s*([1-9])$", style_id, re.IGNORECASE)
    if not match:
        match = re.match(r"Heading\s+([1-9])$", style_name, re.IGNORECASE)
    return int(match.group(1)) if match else None


def _set_docx_heading(
    headings: list[tuple[int, str]], level: int, title: str
) -> list[str]:
    headings[:] = [(old_level, text) for old_level, text in headings if old_level < level]
    headings.append((level, title))
    return [text for _, text in headings]


def _extract_docx(path: Path) -> tuple[str, list[dict[str, Any]], dict[str, Any]]:
    try:
        from docx import Document
        from docx.document import Document as DocumentType
        from docx.table import Table
        from docx.text.paragraph import Paragraph
        from docx.oxml.table import CT_Tbl
        from docx.oxml.text.paragraph import CT_P
    except ImportError as exc:
        raise ExtractionError("缺少 python-docx，无法读取 DOCX 文件") from exc

    try:
        document = Document(path)
    except Exception as exc:
        raise ExtractionError(f"DOCX 无法读取：{exc}") from exc

    mapped: list[dict[str, Any]] = []
    content_blocks: list[tuple[dict[str, Any], str]] = []
    headings: list[tuple[int, str]] = []
    paragraph_number = 0
    table_number = 0

    for child in document.element.body.iterchildren():
        if isinstance(child, CT_P):
            paragraph_number += 1
            paragraph = Paragraph(child, document)
            text = paragraph.text.strip()
            if not text:
                continue
            level = _docx_heading_level(paragraph)
            if level is not None:
                heading_path = _set_docx_heading(headings, level, text)
                kind = "heading"
                markdown_level = level + 1
                markdown = f"{'#' * min(markdown_level, 6)} {text}"
            else:
                heading_path = [heading for _, heading in headings]
                kind = "paragraph"
                markdown = text
            item = _block(
                len(mapped) + 1,
                kind,
                text,
                {
                    "heading_path": heading_path,
                    "paragraph": paragraph_number,
                },
            )
            mapped.append(item)
            content_blocks.append((item, markdown))
        elif isinstance(child, CT_Tbl):
            table_number += 1
            table = Table(child, document)
            for row_number, row in enumerate(table.rows, start=1):
                for column_number, cell in enumerate(row.cells, start=1):
                    text = "\n".join(
                        paragraph.text.strip()
                        for paragraph in cell.paragraphs
                        if paragraph.text.strip()
                    )
                    if not text:
                        continue
                    item = _block(
                        len(mapped) + 1,
                        "table_cell",
                        text,
                        {
                            "heading_path": [heading for _, heading in headings],
                            "table": table_number,
                            "row": row_number,
                            "column": column_number,
                        },
                    )
                    mapped.append(item)
                    label = f"表 {table_number}，行 {row_number}，列 {column_number}"
                    content_blocks.append((item, f"**{label}**\n\n{text}"))

    if not isinstance(document, DocumentType):
        raise ExtractionError("DOCX 无法读取：文档结构无效")
    return _render_content(content_blocks), mapped, {}


def _find_pdftoppm() -> Path | None:
    executable = shutil.which("pdftoppm")
    if executable:
        return Path(executable)
    runtime_cache = Path.home() / ".cache" / "codex-runtimes"
    for candidate in sorted(
        runtime_cache.glob("*/dependencies/bin/override/pdftoppm")
    ):
        if candidate.is_file():
            return candidate
    return None


def _render_pdf_pages(path: Path, out_dir: Path, pages: Sequence[int]) -> None:
    if not pages:
        return
    pdftoppm = _find_pdftoppm()
    if pdftoppm is None:
        raise ExtractionError("未找到 pdftoppm，无法将低文本 PDF 页面渲染供视觉读取")
    pages_dir = out_dir / "pages"
    try:
        pages_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ExtractionError(f"无法创建 PDF 页面输出目录：{exc}") from exc

    for page_number in pages:
        output_prefix = pages_dir / f"page-{page_number:03d}"
        command = [
            str(pdftoppm),
            "-f",
            str(page_number),
            "-l",
            str(page_number),
            "-r",
            "180",
            "-png",
            "-singlefile",
            str(path),
            str(output_prefix),
        ]
        try:
            result = subprocess.run(
                command,
                check=False,
                capture_output=True,
                text=True,
            )
        except OSError as exc:
            raise ExtractionError(f"PDF 第 {page_number} 页视觉渲染失败：{exc}") from exc
        if result.returncode != 0:
            detail = result.stderr.strip() or "pdftoppm 返回非零状态"
            raise ExtractionError(f"PDF 第 {page_number} 页视觉渲染失败：{detail}")
        if not output_prefix.with_suffix(".png").is_file():
            raise ExtractionError(f"PDF 第 {page_number} 页视觉渲染失败：未生成 PNG")


def _extract_pdf(
    path: Path, out_dir: Path
) -> tuple[str, list[dict[str, Any]], dict[str, Any]]:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise ExtractionError("缺少 pypdf，无法读取 PDF 文件") from exc

    try:
        reader = PdfReader(path, strict=True)
        if reader.is_encrypted:
            raise ExtractionError("PDF 已加密，无法提取；请先提供未加密版本")
        page_count = len(reader.pages)
    except ExtractionError:
        raise
    except Exception as exc:
        raise ExtractionError(f"PDF 无法读取：{exc}") from exc

    mapped: list[dict[str, Any]] = []
    content_blocks: list[tuple[dict[str, Any], str]] = []
    needs_visual_pages: list[int] = []
    for page_number, page in enumerate(reader.pages, start=1):
        try:
            text = (page.extract_text() or "").strip()
        except Exception as exc:
            raise ExtractionError(
                f"PDF 无法读取：第 {page_number} 页文本提取失败：{exc}"
            ) from exc
        if sum(not character.isspace() for character in text) < 40:
            needs_visual_pages.append(page_number)
        item = _block(
            len(mapped) + 1,
            "page",
            text,
            {"page": page_number},
        )
        mapped.append(item)
        page_text = text or (
            f"*此页未提取到足够的可搜索文本；请查看 "
            f"`pages/page-{page_number:03d}.png`。*"
        )
        content_blocks.append((item, f"## 第 {page_number} 页\n\n{page_text}"))

    _render_pdf_pages(path, out_dir, needs_visual_pages)
    warnings = [
        f"第 {page_number} 页可搜索文本不足，已渲染供视觉读取。"
        for page_number in needs_visual_pages
    ]
    return (
        _render_content(content_blocks),
        mapped,
        {
            "page_count": page_count,
            "needs_visual_pages": needs_visual_pages,
            "warnings": warnings,
        },
    )


def extract_document(input_path: str | Path, out_dir: str | Path) -> dict[str, Any]:
    """Extract *input_path* into content, source map, and manifest artifacts."""
    source = Path(input_path).expanduser()
    output = Path(out_dir).expanduser()
    if not source.exists():
        raise ExtractionError(f"输入文件不存在：{source}")
    if not source.is_file():
        raise ExtractionError(f"输入路径不是文件：{source}")
    extension = source.suffix.lower()
    if extension not in _SUPPORTED_EXTENSIONS:
        raise ExtractionError(
            f"不支持的输入格式：{extension or '无扩展名'}；仅支持 Markdown、DOCX 和 PDF"
        )
    try:
        resolved_source = source.resolve()
        conflicting_outputs = {
            (output / name).resolve()
            for name in ("content.md", "source-map.json", "manifest.json")
        }
    except OSError as exc:
        raise ExtractionError(f"无法解析输入或输出路径：{exc}") from exc
    if resolved_source in conflicting_outputs:
        raise ExtractionError("输出目录会覆盖输入文件，请选择其他输出目录")
    if output.exists() and not output.is_dir():
        raise ExtractionError(f"输出路径不是目录：{output}")

    source_hash = _sha256(source)
    if extension in _MARKDOWN_EXTENSIONS:
        format_name = "markdown"
        content, source_map, details = _extract_markdown(source)
    elif extension == ".docx":
        format_name = "docx"
        content, source_map, details = _extract_docx(source)
    else:
        format_name = "pdf"
        content, source_map, details = _extract_pdf(source, output)

    manifest: dict[str, Any] = {
        "source_file": source.name,
        "format": format_name,
        "sha256": source_hash,
        "block_count": len(source_map),
        "warnings": [],
        "needs_visual_pages": [],
    }
    manifest.update(details)
    _write_outputs(output, content, source_map, manifest)
    return manifest


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="将 Markdown、DOCX 或 PDF PRD 提取为可审阅的 Markdown 和来源映射。"
    )
    parser.add_argument("input", help="待提取的 PRD 文件")
    parser.add_argument("--out", required=True, help="输出目录")
    args = parser.parse_args(argv)
    try:
        extract_document(args.input, args.out)
    except ExtractionError as exc:
        print(f"提取失败：{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
