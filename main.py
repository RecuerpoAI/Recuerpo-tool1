"""
main.py
-------
Recupero — FastAPI web server for roofing insurance supplement generation.

Routes:
    GET  /          -> serves index.html (upload page)
    POST /generate  -> reads uploaded PDF (optional), finds missing items,
                       builds a Word supplement, returns it as a download
    GET  /health    -> simple health check

Run:
    pip install fastapi "uvicorn[standard]" python-multipart pdfplumber python-docx groq
    export GROQ_API_KEY=...   # optional; app works without it
    python main.py            # serves on http://localhost:8000
"""

import io
import os
import re

from fastapi import FastAPI, File, Form, UploadFile, HTTPException
from fastapi.responses import HTMLResponse, StreamingResponse, JSONResponse

from extractor import extract_xactimate
from rules import check_missing_items
from generator import generate_supplement

app = FastAPI(title="Recupero", description="Roofing supplement generator")

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
HERE = os.path.dirname(os.path.abspath(__file__))
INDEX_PATH = os.path.join(HERE, "index.html")


def _safe_filename(text: str, fallback: str) -> str:
    text = (text or "").strip()
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", text).strip("_")
    return cleaned or fallback


@app.get("/", response_class=HTMLResponse)
def index():
    """Serve the upload page."""
    try:
        with open(INDEX_PATH, "r", encoding="utf-8") as f:
            return HTMLResponse(content=f.read())
    except FileNotFoundError:
        return HTMLResponse(
            "<h1>Recupero</h1><p>index.html not found next to main.py.</p>",
            status_code=500,
        )


@app.get("/health")
def health():
    return {"status": "ok", "groq_configured": bool(os.environ.get("GROQ_API_KEY"))}


@app.post("/generate")
async def generate(
    contractor_name: str = Form(...),
    claim_number: str = Form(...),
    insured_name: str = Form(...),
    carrier: str = Form(...),
    contractor_company: str = Form(""),
    contractor_phone: str = Form(""),
    contractor_email: str = Form(""),
    property_address: str = Form(""),
    date_of_loss: str = Form(""),
    pdf: UploadFile = File(None),
):
    """
    Process the estimate and return a Word supplement.

    The PDF is OPTIONAL — if none is uploaded (or it can't be parsed),
    the app falls back to built-in sample data so it still produces a doc.
    """
    try:
        pdf_bytes = None
        if pdf is not None:
            pdf_bytes = await pdf.read()
            if pdf_bytes and pdf.filename and not pdf.filename.lower().endswith(".pdf"):
                raise HTTPException(status_code=400, detail="Please upload a .pdf file.")
            if not pdf_bytes:
                pdf_bytes = None  # empty upload -> demo mode

        # 1) Extract
        extraction = extract_xactimate(pdf_bytes=pdf_bytes)

        # 2) Analyze
        missing = check_missing_items(extraction)

        # 3) Generate
        meta = {
            "contractor_name": contractor_name,
            "contractor_company": contractor_company,
            "contractor_phone": contractor_phone,
            "contractor_email": contractor_email,
            "claim_number": claim_number,
            "insured_name": insured_name,
            "carrier": carrier,
            "property_address": property_address,
            "date_of_loss": date_of_loss,
        }
        doc_bytes = generate_supplement(meta, missing, extraction)

        filename = f"Supplement_{_safe_filename(claim_number, 'request')}.docx"
        headers = {
            "Content-Disposition": f'attachment; filename="{filename}"',
            # expose extra info to the frontend if it wants it
            "X-Missing-Count": str(len(missing)),
            "X-Data-Source": extraction.get("source", "unknown"),
            "Access-Control-Expose-Headers": "Content-Disposition, X-Missing-Count, X-Data-Source",
        }
        return StreamingResponse(io.BytesIO(doc_bytes), media_type=DOCX_MIME, headers=headers)

    except HTTPException:
        raise
    except Exception as exc:
        # Any unexpected failure -> clean JSON error the frontend can show.
        return JSONResponse(
            status_code=500,
            content={"error": f"Failed to generate supplement: {exc}"},
        )


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
