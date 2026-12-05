from __future__ import annotations

from services.gemini_service import GeminiService

MAX_SOURCE_CHARS = 30000
MAX_CONTEXT_CHUNKS = 12


def _sample_chunks(chunks: list[dict]) -> list[dict]:
    if not chunks:
        raise ValueError("This document has no readable content to use for a quiz.")
    sample_count = min(len(chunks), MAX_CONTEXT_CHUNKS)
    if sample_count == 1:
        indices = [0]
    else:
        indices = [round(index * (len(chunks) - 1) / (sample_count - 1)) for index in range(sample_count)]

    chars_per_chunk = MAX_SOURCE_CHARS // sample_count
    samples = []
    for index in indices:
        chunk = chunks[index]
        text = chunk["text"]
        if len(text) > chars_per_chunk:
            part_size = chars_per_chunk // 3
            middle_start = max(0, (len(text) - part_size) // 2)
            text = "\n[...]\n".join(
                (
                    text[:part_size],
                    text[middle_start : middle_start + part_size],
                    text[-part_size:],
                )
            )
        samples.append({"pages": chunk["pages"], "text": text})
    return samples


def _validate_questions(result: object, count: int) -> list[dict]:
    questions = result.get("questions") if isinstance(result, dict) else None
    if not isinstance(questions, list) or len(questions) != count:
        raise ValueError(f"Return exactly {count} questions.")
    for question in questions:
        if not isinstance(question, dict):
            raise ValueError("Every question must be an object.")
        if not isinstance(question.get("question"), str) or not question["question"].strip():
            raise ValueError("Every question must include question text.")
        options = question.get("options")
        if (
            not isinstance(options, list)
            or len(options) != 4
            or any(not isinstance(option, str) or not option.strip() for option in options)
        ):
            raise ValueError("Every question must include exactly four non-empty options.")
        answer = question.get("answer")
        if type(answer) is not int or not 0 <= answer < len(options):
            raise ValueError("Every answer must be a zero-based option index from 0 to 3.")
        if not isinstance(question.get("explanation"), str) or not question["explanation"].strip():
            raise ValueError("Every question must include an explanation.")
        pages = question.get("pages")
        if not isinstance(pages, list) or any(type(page) is not int or page < 1 for page in pages):
            raise ValueError("Every question must include valid source page numbers.")
    return questions


def generate_quiz(document: dict, difficulty: str, count: int, gemini: GeminiService) -> dict:
    if difficulty not in {"easy", "medium", "hard"}:
        raise ValueError("Difficulty must be easy, medium, or hard.")
    if type(count) is not int or not 1 <= count <= 15:
        raise ValueError("Question count must be between 1 and 15.")
    excerpts = _sample_chunks(document["chunks"])
    source_unit = document.get("source_unit", "page")
    source_units = "slides" if source_unit == "slide" else "pages"
    prompt = f"""Create exactly {count} {difficulty} multiple-choice questions from the course material below.
Identify the subject and language from the material. Do not assume it is mathematics or science.
Use the language of the material, retaining its subject-specific terms. Test a balanced range of
important concepts, facts, methods, or reasoning that the material actually teaches. Make each
question clear and unambiguous, with exactly four plausible options and one correct answer.
For mathematical or scientific notation, preserve the meaning and use valid LaTeX enclosed in
\\(...\\) for inline math or \\[...\\] for display math. Do not force formulas into non-mathematical
subjects. Never return bare LaTeX commands or dollar-sign math delimiters.
Return JSON only with this shape:
{{"questions":[{{"question":"...","options":["A","B","C","D"],"answer":0,"explanation":"...","pages":[1]}}]}}
The answer is a zero-based option index. Use source facts only, explain the correct answer, and
include the source {source_units} for each question in the pages field. Return exactly the requested number.
Course material:
{chr(10).join(f"Source {source_units} {chunk['pages']}:\n{chunk['text']}" for chunk in excerpts)}"""

    for attempt in range(2):
        try:
            result = gemini.generate(prompt, response_json=True)
            questions = _validate_questions(result, count)
            return {"difficulty": difficulty, "questions": questions}
        except ValueError as exc:
            if attempt == 1:
                raise ValueError(f"Gemini returned an invalid quiz: {exc}") from exc
            prompt += f"\n\nYour previous response did not meet the required JSON schema: {exc} Correct it and return the complete quiz."
    raise ValueError("Gemini returned an invalid quiz.")
