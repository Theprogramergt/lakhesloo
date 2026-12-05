# Lakheslo

Lakheslo is a Flask study assistant for PDF and PowerPoint summaries, document-grounded quizzes, and chat. It uses PyMuPDF for page-aware extraction, python-pptx for slide text extraction, and the official Google GenAI SDK for AI operations.

## Local setup

Run these commands from the project folder in PowerShell:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
```

If PowerShell blocks environment activation, run `.\.venv\Scripts\python.exe` instead of `python` in the commands below. Set `GEMINI_API_KEY` in `.env` to a key from Google AI Studio. To configure fallback keys, set `GEMINI_API_KEYS` to a comma-separated list; when a key is rate-limited or rejected, the app tries the next configured key. Keep these keys private and do not commit `.env`. Then start the app:

```powershell
python app.py
```

Open `http://localhost:5000`, upload a text-based PDF or `.pptx` PowerPoint presentation, and choose **Quiz generator** to make a quiz. The API key remains server-side. The application reports pages or slides with no selectable text rather than silently treating them as successfully extracted.

## Render deployment

Create a Python web service from this repository. Render uses the `Procfile`; configure `GEMINI_API_KEY`, `GEMINI_MODEL`, and a strong `FLASK_SECRET_KEY` as environment variables. Uploaded documents are temporary on Render's filesystem and are held only for the process session.

## Limitations

Text extraction is page/slide-aware and flags image-only pages or slides. PowerPoint support is for `.pptx`; legacy `.ppt` files must be saved as `.pptx` first. Full OCR/vision processing for scanned PDFs or image-only slides requires adding an OCR pipeline; no fabricated text is generated for those pages. If a request reaches another worker on the same filesystem, the app reloads the document from its uploaded file. Multiple replicas with separate filesystems still need shared storage.
