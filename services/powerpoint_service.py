from __future__ import annotations

from pathlib import Path

from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

from services.chunking_service import chunk_pages


def _shape_text(shape) -> list[str]:
    parts = []
    if shape.has_text_frame:
        text = shape.text.strip()
        if text:
            parts.append(text)
    if shape.has_table:
        for row in shape.table.rows:
            cells = [cell.text.strip() for cell in row.cells]
            row_text = " | ".join(cell for cell in cells if cell)
            if row_text:
                parts.append(row_text)
    if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
        for child in shape.shapes:
            parts.extend(_shape_text(child))
    return parts


def extract_presentation(path: Path, filename: str, max_slides: int) -> dict:
    try:
        presentation = Presentation(path)
    except Exception as exc:
        raise ValueError("The uploaded file is not a readable PowerPoint presentation.") from exc

    slide_count = len(presentation.slides)
    if slide_count == 0:
        raise ValueError("The PowerPoint presentation has no slides.")
    if slide_count > max_slides:
        raise ValueError(f"This presentation has {slide_count} slides; the limit is {max_slides}.")

    pages = []
    failed_pages = []
    for number, slide in enumerate(presentation.slides, start=1):
        text = "\n\n".join(
            text
            for shape in slide.shapes
            for text in _shape_text(shape)
        )
        if not text:
            failed_pages.append(number)
            text = "[No selectable text extracted from this slide. It may contain images only.]"
        pages.append({"page": number, "text": text})

    warnings = []
    if failed_pages:
        warnings.append(
            f"{len(failed_pages)} slide(s) had no selectable text. Image-only slide content may need OCR."
        )
    return {
        "filename": filename,
        "source_type": "powerpoint",
        "source_unit": "slide",
        "page_count": slide_count,
        "extracted_pages": slide_count - len(failed_pages),
        "failed_pages": failed_pages,
        "warnings": warnings,
        "pages": pages,
        "chunks": chunk_pages(pages),
    }
