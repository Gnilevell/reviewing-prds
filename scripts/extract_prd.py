#!/usr/bin/env python3
"""Extract reviewable, source-mapped content from PRD documents."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Iterable, Sequence


class ExtractionError(RuntimeError):
    """Raised when a document cannot be extracted safely."""


NORMALIZATION_SCHEMA = 2

_MARKDOWN_EXTENSIONS = {".md", ".markdown"}
_SUPPORTED_EXTENSIONS = _MARKDOWN_EXTENSIONS | {".docx", ".pdf"}
_ATX_HEADING = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.+?)[ \t]*$")
_SETEXT_HEADING = re.compile(r"^[ \t]*(=+|-+)[ \t]*$")
_FENCE = re.compile(r"^[ \t]*(`{3,}|~{3,})")
_MANAGED_OUTPUT_NAMES = ("content.md", "source-map.json", "manifest.json")
_MANAGED_PAGE = re.compile(r"^page-\d{3,}\.png$")
_MANAGED_ASSET = re.compile(r"^asset-\d{3,}\.[A-Za-z0-9]+$")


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


def _validate_managed_file(path: Path) -> None:
    if path.is_symlink():
        raise ExtractionError(f"拒绝使用符号链接作为 managed 输出：{path}")
    if path.exists() and not path.is_file():
        raise ExtractionError(f"managed 输出必须是普通文件：{path}")


def _is_within(path: Path, directory: Path) -> bool:
    return path == directory or directory in path.parents


def _existing_parent_matches_output(source: Path, out_dir: Path) -> bool:
    if not out_dir.exists():
        return False
    candidate = source.parent
    while True:
        try:
            if os.path.samefile(candidate, out_dir):
                return True
        except OSError:
            pass
        parent = candidate.parent
        if parent == candidate:
            return False
        candidate = parent


def _validate_output_paths(out_dir: Path) -> None:
    if out_dir.is_symlink():
        raise ExtractionError(f"拒绝使用符号链接作为输出目录：{out_dir}")
    if out_dir.exists() and not out_dir.is_dir():
        raise ExtractionError(f"输出路径不是目录：{out_dir}")
    if not out_dir.exists():
        return

    for name in _MANAGED_OUTPUT_NAMES:
        _validate_managed_file(out_dir / name)
    pages_dir = out_dir / "pages"
    if pages_dir.is_symlink():
        raise ExtractionError(f"拒绝使用符号链接作为视觉页目录：{pages_dir}")
    if pages_dir.exists() and not pages_dir.is_dir():
        raise ExtractionError(f"视觉页输出路径必须是目录：{pages_dir}")
    if pages_dir.is_dir():
        try:
            managed_pages = [
                path for path in pages_dir.iterdir() if _MANAGED_PAGE.fullmatch(path.name)
            ]
        except OSError as exc:
            raise ExtractionError(f"无法检查视觉页输出目录：{exc}") from exc
        for path in managed_pages:
            _validate_managed_file(path)
    media_dir = out_dir / "media"
    if media_dir.is_symlink():
        raise ExtractionError(f"拒绝使用符号链接作为视觉资产目录：{media_dir}")
    if media_dir.exists() and not media_dir.is_dir():
        raise ExtractionError(f"视觉资产输出路径必须是目录：{media_dir}")
    if media_dir.is_dir():
        try:
            managed_assets = [
                path
                for path in media_dir.iterdir()
                if _MANAGED_ASSET.fullmatch(path.name)
            ]
        except OSError as exc:
            raise ExtractionError(f"无法检查视觉资产输出目录：{exc}") from exc
        for path in managed_assets:
            _validate_managed_file(path)


def _prepare_output_directory(out_dir: Path) -> None:
    _validate_output_paths(out_dir)
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ExtractionError(f"无法创建输出目录：{exc}") from exc
    _validate_output_paths(out_dir)

    try:
        for directory_name, pattern in (
            ("pages", _MANAGED_PAGE),
            ("media", _MANAGED_ASSET),
        ):
            directory = out_dir / directory_name
            if not directory.is_dir():
                continue
            managed_files = [
                path for path in directory.iterdir() if pattern.fullmatch(path.name)
            ]
            for path in managed_files:
                _validate_managed_file(path)
                path.unlink()
    except OSError as exc:
        raise ExtractionError(f"无法清理旧视觉证据：{exc}") from exc


def _cleanup_private_directory(path: Path) -> None:
    try:
        if path.exists():
            shutil.rmtree(path)
    except OSError:
        pass


def _validate_complete_output(
    out_dir: Path,
    visual_pages: Sequence[int],
    visual_assets: Sequence[str],
) -> None:
    _validate_output_paths(out_dir)
    for name in _MANAGED_OUTPUT_NAMES:
        path = out_dir / name
        if not path.is_file():
            raise ExtractionError(f"staging 缺少完整 managed 输出：{path}")
    try:
        (out_dir / "content.md").read_text(encoding="utf-8")
        json.loads((out_dir / "source-map.json").read_text(encoding="utf-8"))
        json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ExtractionError(f"staging 输出验证失败：{exc}") from exc
    for page_number in visual_pages:
        page_path = out_dir / "pages" / f"page-{page_number:03d}.png"
        _validate_managed_file(page_path)
        if not page_path.is_file():
            raise ExtractionError(f"staging 缺少视觉页：{page_path}")
    for relative_path in visual_assets:
        asset_path = out_dir / relative_path
        _validate_managed_file(asset_path)
        if not asset_path.is_file():
            raise ExtractionError(f"staging 缺少视觉资产：{asset_path}")


def _unused_sibling_path(parent: Path, prefix: str) -> Path:
    try:
        placeholder = Path(tempfile.mkdtemp(prefix=prefix, dir=parent))
        placeholder.rmdir()
    except OSError as exc:
        raise ExtractionError(f"无法创建同目录事务路径：{exc}") from exc
    return placeholder


def _replace_output_transactionally(staging: Path, out_dir: Path) -> None:
    backup: Path | None = None
    if out_dir.exists():
        backup = _unused_sibling_path(out_dir.parent, f".{out_dir.name}.backup-")
        try:
            os.replace(out_dir, backup)
        except OSError as exc:
            raise ExtractionError(f"无法准备输出目录切换：{exc}") from exc

    try:
        os.replace(staging, out_dir)
    except OSError as switch_error:
        if backup is not None:
            try:
                os.replace(backup, out_dir)
            except OSError as restore_error:
                raise ExtractionError(
                    f"输出目录切换失败，且旧输出恢复失败：{restore_error}"
                ) from switch_error
            raise ExtractionError(
                f"输出目录切换失败，已恢复旧输出：{switch_error}"
            ) from switch_error
        raise ExtractionError(f"输出目录切换失败：{switch_error}") from switch_error

    if backup is not None:
        _cleanup_private_directory(backup)


def _publish_outputs_transactionally(
    source: Path,
    out_dir: Path,
    content: str,
    source_map: list[dict[str, Any]],
    manifest: dict[str, Any],
    visual_asset_payloads: Sequence[tuple[str, bytes]],
) -> None:
    _validate_output_paths(out_dir)
    try:
        out_dir.parent.mkdir(parents=True, exist_ok=True)
        staging = Path(
            tempfile.mkdtemp(
                prefix=f".{out_dir.name}.staging-",
                dir=out_dir.parent,
            )
        )
    except OSError as exc:
        raise ExtractionError(f"无法创建同目录 staging：{exc}") from exc

    try:
        if out_dir.exists():
            shutil.copytree(out_dir, staging, dirs_exist_ok=True, symlinks=True)
        _prepare_output_directory(staging)
        visual_pages = manifest["needs_visual_pages"]
        if manifest["format"] == "pdf":
            _render_pdf_pages(source, staging, visual_pages)
        _write_visual_assets(staging, visual_asset_payloads)
        _write_outputs(staging, content, source_map, manifest)
        _validate_complete_output(
            staging,
            visual_pages,
            manifest["needs_visual_assets"],
        )
        _validate_output_paths(out_dir)
        _replace_output_transactionally(staging, out_dir)
    except ExtractionError:
        _cleanup_private_directory(staging)
        raise
    except (OSError, shutil.Error) as exc:
        _cleanup_private_directory(staging)
        raise ExtractionError(f"事务性生成输出失败：{exc}") from exc


def _write_visual_assets(
    out_dir: Path,
    visual_asset_payloads: Sequence[tuple[str, bytes]],
) -> None:
    if not visual_asset_payloads:
        return
    media_dir = out_dir / "media"
    try:
        media_dir.mkdir(parents=True, exist_ok=True)
        _validate_output_paths(out_dir)
        for relative_path, payload in visual_asset_payloads:
            asset_path = out_dir / relative_path
            if asset_path.parent != media_dir or not _MANAGED_ASSET.fullmatch(
                asset_path.name
            ):
                raise ExtractionError(f"视觉资产路径不安全：{relative_path}")
            _validate_managed_file(asset_path)
            asset_path.write_bytes(payload)
    except OSError as exc:
        raise ExtractionError(f"无法写入视觉资产：{exc}") from exc


def _write_outputs(
    out_dir: Path,
    content: str,
    source_map: list[dict[str, Any]],
    manifest: dict[str, Any],
) -> None:
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        _validate_output_paths(out_dir)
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


def _extract_markdown(
    path: Path,
) -> tuple[
    str,
    list[dict[str, Any]],
    dict[str, Any],
    list[tuple[str, bytes]],
]:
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

    return _render_content(content_blocks), mapped, {}, []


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


def _extract_docx(
    path: Path,
) -> tuple[
    str,
    list[dict[str, Any]],
    dict[str, Any],
    list[tuple[str, bytes]],
]:
    try:
        from docx import Document
        from docx.document import Document as DocumentType
        from docx.oxml.ns import qn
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
    asset_paths_by_part: dict[str, str] = {}
    visual_asset_payloads: list[tuple[str, bytes]] = []

    def add_visual_blocks(element: Any, location: dict[str, Any]) -> None:
        relationship_attributes = (
            (qn("a:blip"), qn("r:embed")),
            (
                "{urn:schemas-microsoft-com:vml}imagedata",
                qn("r:id"),
            ),
        )
        for element_name, relationship_attribute in relationship_attributes:
            for image_element in element.iter(element_name):
                relationship_id = image_element.get(relationship_attribute)
                if not relationship_id:
                    continue
                image_part = document.part.related_parts.get(relationship_id)
                if image_part is None:
                    raise ExtractionError(
                        f"DOCX 图片关系无法解析：{relationship_id}"
                    )
                content_type = getattr(image_part, "content_type", "") or ""
                if not content_type.startswith("image/"):
                    continue
                part_name = str(getattr(image_part, "partname", relationship_id))
                asset_path = asset_paths_by_part.get(part_name)
                if asset_path is None:
                    original_suffix = Path(part_name).suffix
                    suffix = (
                        original_suffix
                        if re.fullmatch(r"\.[A-Za-z0-9]+", original_suffix)
                        else ".bin"
                    )
                    asset_path = (
                        f"media/asset-{len(visual_asset_payloads) + 1:03d}{suffix}"
                    )
                    try:
                        payload = bytes(image_part.blob)
                    except Exception as exc:
                        raise ExtractionError(
                            f"DOCX 图片无法读取：{part_name}"
                        ) from exc
                    asset_paths_by_part[part_name] = asset_path
                    visual_asset_payloads.append((asset_path, payload))

                visual_location = dict(location)
                visual_location["visual_path"] = asset_path
                item = _block(
                    len(mapped) + 1,
                    "visual",
                    f"嵌入图片：{asset_path}",
                    visual_location,
                )
                mapped.append(item)
                content_blocks.append((item, f"![嵌入视觉证据]({asset_path})"))

    for child in document.element.body.iterchildren():
        if isinstance(child, CT_P):
            paragraph_number += 1
            paragraph = Paragraph(child, document)
            text = paragraph.text.strip()
            heading_path = [heading for _, heading in headings]
            if text:
                level = _docx_heading_level(paragraph)
                if level is not None:
                    heading_path = _set_docx_heading(headings, level, text)
                    kind = "heading"
                    markdown_level = level + 1
                    markdown = f"{'#' * min(markdown_level, 6)} {text}"
                else:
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
            add_visual_blocks(
                paragraph._p,
                {
                    "heading_path": heading_path,
                    "paragraph": paragraph_number,
                },
            )
        elif isinstance(child, CT_Tbl):
            table_number += 1
            table = Table(child, document)
            grid = [list(row.cells) for row in table.rows]
            coordinates: dict[int, list[tuple[int, int]]] = {}
            for row_number, row in enumerate(grid, start=1):
                for column_number, cell in enumerate(row, start=1):
                    coordinates.setdefault(id(cell._tc), []).append(
                        (row_number, column_number)
                    )
            seen_cells: set[int] = set()
            for row_number, row in enumerate(grid, start=1):
                for column_number, cell in enumerate(row, start=1):
                    cell_key = id(cell._tc)
                    if cell_key in seen_cells:
                        continue
                    seen_cells.add(cell_key)
                    cell_coordinates = coordinates[cell_key]
                    first_row = min(row for row, _ in cell_coordinates)
                    last_row = max(row for row, _ in cell_coordinates)
                    first_column = min(column for _, column in cell_coordinates)
                    last_column = max(column for _, column in cell_coordinates)
                    text = "\n".join(
                        paragraph.text.strip()
                        for paragraph in cell.paragraphs
                        if paragraph.text.strip()
                    )
                    location = {
                        "heading_path": [heading for _, heading in headings],
                        "table": table_number,
                        "row": first_row,
                        "column": first_column,
                        "row_span": last_row - first_row + 1,
                        "column_span": last_column - first_column + 1,
                    }
                    if text:
                        item = _block(
                            len(mapped) + 1,
                            "table_cell",
                            text,
                            location,
                        )
                        mapped.append(item)
                        label = f"表 {table_number}，行 {first_row}，列 {first_column}"
                        content_blocks.append((item, f"**{label}**\n\n{text}"))
                    add_visual_blocks(cell._tc, location)

    if not isinstance(document, DocumentType):
        raise ExtractionError("DOCX 无法读取：文档结构无效")
    visual_assets = [relative_path for relative_path, _ in visual_asset_payloads]
    return (
        _render_content(content_blocks),
        mapped,
        {"needs_visual_assets": visual_assets},
        visual_asset_payloads,
    )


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


def _continuous_page_ranges(pages: Sequence[int]) -> list[tuple[int, int]]:
    sorted_pages = sorted(set(pages))
    if not sorted_pages:
        return []
    ranges: list[tuple[int, int]] = []
    range_start = sorted_pages[0]
    range_end = range_start
    for page_number in sorted_pages[1:]:
        if page_number == range_end + 1:
            range_end = page_number
            continue
        ranges.append((range_start, range_end))
        range_start = page_number
        range_end = page_number
    ranges.append((range_start, range_end))
    return ranges


def _page_range_label(range_start: int, range_end: int) -> str:
    if range_start == range_end:
        return f"第 {range_start} 页"
    return f"第 {range_start}-{range_end} 页"


def _render_pdf_pages(path: Path, out_dir: Path, pages: Sequence[int]) -> None:
    if not pages:
        return
    pdftoppm = _find_pdftoppm()
    if pdftoppm is None:
        raise ExtractionError("未找到 pdftoppm，无法将需视觉检查的 PDF 页面渲染供视觉读取")
    _validate_output_paths(out_dir)
    pages_dir = out_dir / "pages"
    try:
        pages_dir.mkdir(parents=True, exist_ok=True)
        _validate_output_paths(out_dir)
    except OSError as exc:
        raise ExtractionError(f"无法创建 PDF 页面输出目录：{exc}") from exc

    for range_start, range_end in _continuous_page_ranges(pages):
        range_label = _page_range_label(range_start, range_end)
        try:
            with tempfile.TemporaryDirectory(
                prefix=".render-", dir=pages_dir
            ) as render_directory_name:
                output_prefix = Path(render_directory_name) / "page"
                command = [
                    str(pdftoppm),
                    "-f",
                    str(range_start),
                    "-l",
                    str(range_end),
                    "-r",
                    "180",
                    "-png",
                    str(path),
                    str(output_prefix),
                ]
                result = subprocess.run(
                    command,
                    check=False,
                    capture_output=True,
                    text=True,
                )
                if result.returncode != 0:
                    detail = result.stderr.strip() or "pdftoppm 返回非零状态"
                    raise ExtractionError(
                        f"PDF {range_label}视觉渲染失败：{detail}"
                    )

                rendered_pages: dict[int, Path] = {}
                for rendered_path in Path(render_directory_name).iterdir():
                    match = re.fullmatch(r"page-(\d+)\.png", rendered_path.name)
                    if match:
                        rendered_pages[int(match.group(1))] = rendered_path
                for page_number in range(range_start, range_end + 1):
                    rendered_path = rendered_pages.get(page_number)
                    if rendered_path is None:
                        raise ExtractionError(
                            f"PDF {range_label}视觉渲染失败："
                            f"未生成第 {page_number} 页 PNG"
                        )
                    _validate_managed_file(rendered_path)
                    page_path = pages_dir / f"page-{page_number:03d}.png"
                    _validate_managed_file(page_path)
                    os.replace(rendered_path, page_path)
        except ExtractionError:
            raise
        except OSError as exc:
            raise ExtractionError(f"PDF {range_label}视觉渲染失败：{exc}") from exc


def _pdf_object_key(reference: Any, value: Any) -> tuple[Any, ...]:
    indirect_reference = reference
    if not hasattr(indirect_reference, "idnum"):
        indirect_reference = getattr(value, "indirect_reference", None)
    if hasattr(indirect_reference, "idnum"):
        return (
            "indirect",
            indirect_reference.idnum,
            getattr(indirect_reference, "generation", 0),
        )
    return ("direct", id(value))


def _pdf_resolve(value: Any) -> Any:
    get_object = getattr(value, "get_object", None)
    return get_object() if callable(get_object) else value


def _pdf_resources_have_image(resources: Any, seen: set[tuple[Any, ...]]) -> bool:
    resources = _pdf_resolve(resources)
    if resources is None or not hasattr(resources, "get"):
        return False
    xobjects = _pdf_resolve(resources.get("/XObject"))
    if xobjects is None or not hasattr(xobjects, "values"):
        return False
    for reference in xobjects.values():
        value = _pdf_resolve(reference)
        key = _pdf_object_key(reference, value)
        if key in seen:
            continue
        seen.add(key)
        if not hasattr(value, "get"):
            continue
        subtype = str(value.get("/Subtype"))
        if subtype == "/Image":
            return True
        if subtype == "/Form" and _pdf_resources_have_image(
            value.get("/Resources"), seen
        ):
            return True
    return False


def _pdf_page_has_image(page: Any) -> bool:
    return _pdf_resources_have_image(page.get("/Resources"), set())


def _extract_pdf(
    path: Path,
) -> tuple[
    str,
    list[dict[str, Any]],
    dict[str, Any],
    list[tuple[str, bytes]],
]:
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
            has_image = _pdf_page_has_image(page)
        except Exception as exc:
            raise ExtractionError(
                f"PDF 无法读取：第 {page_number} 页内容提取失败：{exc}"
            ) from exc
        needs_visual = (
            sum(not character.isspace() for character in text) < 40 or has_image
        )
        visual_path = f"pages/page-{page_number:03d}.png"
        if needs_visual:
            needs_visual_pages.append(page_number)
        location: dict[str, Any] = {"page": page_number}
        if needs_visual:
            location["visual_path"] = visual_path
        item = _block(
            len(mapped) + 1,
            "page",
            text,
            location,
        )
        mapped.append(item)
        visual_hint = f"*此页包含需视觉检查的内容；请查看 `{visual_path}`。*"
        page_text = text
        if needs_visual:
            page_text = f"{text}\n\n{visual_hint}" if text else visual_hint
        content_blocks.append((item, f"## 第 {page_number} 页\n\n{page_text}"))

    warnings = [
        f"第 {page_number} 页包含需视觉检查的内容，已渲染供视觉读取。"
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
        [],
    )


def extract_document(input_path: str | Path, out_dir: str | Path) -> dict[str, Any]:
    """Extract *input_path* into content, source map, and manifest artifacts."""
    source = Path(input_path).expanduser()
    output = Path(os.path.abspath(Path(out_dir).expanduser()))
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
        absolute_source = Path(os.path.abspath(source))
        absolute_output = Path(os.path.abspath(output))
        resolved_source = source.resolve()
        resolved_output = output.resolve()
        conflicting_outputs = {
            (output / name).resolve()
            for name in ("content.md", "source-map.json", "manifest.json")
        }
    except OSError as exc:
        raise ExtractionError(f"无法解析输入或输出路径：{exc}") from exc
    if (
        _is_within(absolute_source, absolute_output)
        or _is_within(resolved_source, resolved_output)
        or _existing_parent_matches_output(source, output)
    ):
        raise ExtractionError("输入文件不能位于输出目录或其子目录中")
    if resolved_source in conflicting_outputs:
        raise ExtractionError("输出目录会覆盖输入文件，请选择其他输出目录")
    if output.exists() and not output.is_dir():
        raise ExtractionError(f"输出路径不是目录：{output}")
    _validate_output_paths(output)

    source_hash = _sha256(source)
    if extension in _MARKDOWN_EXTENSIONS:
        format_name = "markdown"
        content, source_map, details, visual_asset_payloads = _extract_markdown(
            source
        )
    elif extension == ".docx":
        format_name = "docx"
        content, source_map, details, visual_asset_payloads = _extract_docx(source)
    else:
        format_name = "pdf"
        content, source_map, details, visual_asset_payloads = _extract_pdf(source)

    manifest: dict[str, Any] = {
        "normalization_schema": NORMALIZATION_SCHEMA,
        "source_file": source.name,
        "format": format_name,
        "sha256": source_hash,
        "block_count": len(source_map),
        "warnings": [],
        "needs_visual_pages": [],
        "needs_visual_assets": [],
    }
    manifest.update(details)
    _publish_outputs_transactionally(
        source,
        output,
        content,
        source_map,
        manifest,
        visual_asset_payloads,
    )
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
