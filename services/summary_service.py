from __future__ import annotations

from services.gemini_service import GeminiService


SUMMARY_FORMAT_GUIDANCE = """Write clean, study-ready Markdown for any subject and any language.
Use short descriptive headings, concise paragraphs, and standard Markdown lists with one item per line.
Do not emit decorative bullets, empty list items, repeated fragments, raw tool errors, or HTML.
Keep source terminology and facts; do not add unsupported conclusions.
Use inline code for literal commands, identifiers, API names, and code. Do not typeset code as mathematics.
Use LaTeX only for actual mathematical or scientific expressions: \\(...\\) inline and \\[...\\] on a separate line for display.
Escape literal ampersands in LaTeX as \\&. Use alignment markers only inside a valid aligned equation environment.
Do not use dollar-sign math delimiters or leave broken LaTeX commands."""


def generate_summary(document: dict, style: str, gemini: GeminiService) -> dict:
    cache_key = f"summary_{style}"
    if cache_key in document:
        return document[cache_key]
    detail = (
        "Be comprehensive: cover every section, definitions, formulas, theorems, methods, examples, and conclusions."
        if style == "comprehensive"
        else "Be concise: retain the essential ideas, definitions, and most important formulas."
    )
    source_units = "slides" if document.get("source_unit") == "slide" else "pages"
    partials = []
    for chunk in document["chunks"]:
        partials.append(
            gemini.generate(
                f"""You are summarizing part of a course document.
{detail}
{SUMMARY_FORMAT_GUIDANCE}
Preserve {source_units} references from the source. Do not invent content.
Source {source_units} {chunk['pages']}:
{chunk['text']}"""
            )
        )
    combined = "\n\n".join(
        f"Section from {source_units} {chunk['pages']}:\n{partial}"
        for chunk, partial in zip(document["chunks"], partials)
    )
    final = gemini.generate(
        f"""Create the final {style} study summary from ALL partial summaries below.
{SUMMARY_FORMAT_GUIDANCE}
Keep {source_units} references, reconcile overlap, and do not claim coverage beyond the supplied material.
Partial summaries:
{combined}"""
    )
    result = {"style": style, "content": final, "covered_pages": document["page_count"], "warnings": document["warnings"]}
    document[cache_key] = result
    return result
