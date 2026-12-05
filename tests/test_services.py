from io import BytesIO
from pathlib import Path

import fitz
from pptx import Presentation
from pptx.util import Inches

import app as app_module
from services.chunking_service import chunk_pages
from services.gemini_service import GeminiService, GeminiServiceError
from services.pdf_service import extract_document
from services.powerpoint_service import extract_presentation
from services.quiz_service import MAX_SOURCE_CHARS, generate_quiz


def test_chunk_pages_preserves_page_numbers():
    chunks = chunk_pages([{"page": 1, "text": "alpha"}, {"page": 2, "text": "beta"}], max_chars=6)
    assert [chunk["pages"] for chunk in chunks] == [[1], [2]]


def test_extract_document_tracks_pages(tmp_path: Path):
    path = tmp_path / "sample.pdf"
    pdf = fitz.open()
    page = pdf.new_page()
    page.insert_text((72, 72), "A study page")
    pdf.new_page()
    pdf.save(path)
    pdf.close()
    document = extract_document(path, "sample.pdf", 10)
    assert document["page_count"] == 2
    assert document["extracted_pages"] == 1
    assert document["failed_pages"] == [2]


def test_extract_presentation_extracts_slide_text_and_reports_blank_slides(tmp_path: Path):
    path = tmp_path / "course.pptx"
    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[6])
    textbox = slide.shapes.add_textbox(Inches(1), Inches(1), Inches(5), Inches(1))
    textbox.text_frame.text = "Cell biology"
    table = slide.shapes.add_table(1, 2, Inches(1), Inches(2), Inches(5), Inches(1)).table
    table.cell(0, 0).text = "Cell"
    table.cell(0, 1).text = "Basic unit of life"
    presentation.slides.add_slide(presentation.slide_layouts[6])
    presentation.save(path)

    document = extract_presentation(path, "course.pptx", 10)

    assert document["source_type"] == "powerpoint"
    assert document["source_unit"] == "slide"
    assert document["page_count"] == 2
    assert document["extracted_pages"] == 1
    assert "Cell biology" in document["pages"][0]["text"]
    assert "Cell | Basic unit of life" in document["pages"][0]["text"]
    assert document["failed_pages"] == [2]
    assert document["chunks"][0]["pages"] == [1, 2]


def test_document_survives_worker_change_when_switching_summary_styles(tmp_path: Path, monkeypatch):
    class FakeGemini:
        def generate(self, _prompt, *, response_json=False):
            assert not response_json
            return "A study summary."

    monkeypatch.setattr(app_module, "GeminiService", lambda **_kwargs: FakeGemini())
    pdf_path = tmp_path / "lesson.pdf"
    pdf = fitz.open()
    page = pdf.new_page()
    page.insert_text((72, 72), "A lesson about biology.")
    pdf.save(pdf_path)
    pdf.close()

    first_worker = app_module.create_app()
    first_worker.config.update(TESTING=True, UPLOAD_FOLDER=str(tmp_path))
    with pdf_path.open("rb") as file:
        upload = first_worker.test_client().post(
            "/api/documents",
            data={"file": (BytesIO(file.read()), "lesson.pdf")},
            content_type="multipart/form-data",
        )
    assert upload.status_code == 200
    document_id = upload.get_json()["id"]

    comprehensive = first_worker.test_client().post(
        f"/api/documents/{document_id}/summary",
        json={"style": "comprehensive"},
    )
    assert comprehensive.status_code == 200

    second_worker = app_module.create_app()
    second_worker.config.update(TESTING=True, UPLOAD_FOLDER=str(tmp_path))
    response = second_worker.test_client().post(
        f"/api/documents/{document_id}/summary",
        json={"style": "quick"},
    )

    assert response.status_code == 200
    assert response.get_json()["content"] == "A study summary."


def test_gemini_retries_transient_failure(monkeypatch):
    class Models:
        calls = 0

        def generate_content(self, **_kwargs):
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("503 Service Unavailable")
            return type("Response", (), {"text": "ready"})()

    service = GeminiService("", "test-model")
    models = Models()
    service._client = type("Client", (), {"models": models})()
    monkeypatch.setattr("services.gemini_service.time.sleep", lambda _delay: None)

    assert service.generate("prompt") == "ready"
    assert models.calls == 2


def test_gemini_switches_to_next_key_after_quota_error():
    class LimitedModels:
        calls = 0

        def generate_content(self, **_kwargs):
            self.calls += 1
            raise RuntimeError("429 quota exceeded")

    class AvailableModels:
        calls = 0

        def generate_content(self, **_kwargs):
            self.calls += 1
            return type("Response", (), {"text": "ready"})()

    first_models = LimitedModels()
    second_models = AvailableModels()
    service = GeminiService("", "test-model")
    service._clients = [
        type("Client", (), {"models": first_models})(),
        type("Client", (), {"models": second_models})(),
    ]
    service._client = service._clients[0]

    assert service.generate("prompt") == "ready"
    assert first_models.calls == 1
    assert second_models.calls == 1


def test_gemini_does_not_retry_permanent_failure(monkeypatch):
    class Models:
        calls = 0

        def generate_content(self, **_kwargs):
            self.calls += 1
            raise RuntimeError("401 invalid API key")

    service = GeminiService("", "test-model")
    models = Models()
    service._client = type("Client", (), {"models": models})()
    monkeypatch.setattr("services.gemini_service.time.sleep", lambda _delay: None)

    try:
        service.generate("prompt")
    except GeminiServiceError as exc:
        assert "keys were rejected" in str(exc)
    else:
        raise AssertionError("Expected invalid API key to fail")
    assert models.calls == 1


def test_gemini_parses_fenced_json_with_unescaped_latex():
    class Models:
        def generate_content(self, **_kwargs):
            return type(
                "Response",
                (),
                {"text": r'```json' + '\n{"questions":[{"question":"Solve \\(x^2 = 4\\)"}]}\n```'},
            )()

    service = GeminiService("", "test-model")
    service._client = type("Client", (), {"models": Models()})()

    result = service.generate("prompt", response_json=True)

    assert result["questions"][0]["question"] == r"Solve \(x^2 = 4\)"


def test_generate_quiz_retries_invalid_structure_and_keeps_source_language():
    class FakeGemini:
        prompts = []

        def generate(self, prompt, *, response_json=False):
            self.prompts.append(prompt)
            assert response_json
            if len(self.prompts) == 1:
                return {"questions": [{"question": "Incomplete"}]}
            return {
                "questions": [
                    {
                        "question": "¿Cuál es la idea principal?",
                        "options": ["A", "B", "C", "D"],
                        "answer": 1,
                        "explanation": "El texto lo explica.",
                        "pages": [2],
                    }
                ]
            }

    gemini = FakeGemini()
    document = {"chunks": [{"pages": [2], "text": "Contenido del curso."}]}

    quiz = generate_quiz(document, "medium", 1, gemini)

    assert quiz["questions"][0]["question"].startswith("¿")
    assert len(gemini.prompts) == 2
    assert "Do not assume it is mathematics or science" in gemini.prompts[0]
    assert "previous response did not meet" in gemini.prompts[1]


def test_generate_quiz_bounds_long_document_context():
    class FakeGemini:
        prompt = ""

        def generate(self, prompt, *, response_json=False):
            self.prompt = prompt
            return {
                "questions": [
                    {
                        "question": "Question?",
                        "options": ["A", "B", "C", "D"],
                        "answer": 0,
                        "explanation": "Explanation.",
                        "pages": [1],
                    }
                ]
            }

    gemini = FakeGemini()
    chunks = [{"pages": [page], "text": f"Page {page}. " + ("content " * 2000)} for page in range(1, 30)]

    generate_quiz({"chunks": chunks}, "easy", 1, gemini)

    source = gemini.prompt.split("Course material:\n", 1)[1]
    assert len(source) <= MAX_SOURCE_CHARS + 1000
    assert "Source pages [1]" in source
    assert "Source pages [29]" in source
