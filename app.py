"""
Draw2CAD 3D Cloud Web Server (FastAPI + Gemini Vision API + FreeCAD/FluidCAD Exporters)
Deployable directly to Render, Railway, Fly.io, Cloud Run, or any Docker host.
Set environment variable GEMINI_API_KEY to enable automatic any-shape PDF-to-3D reconstruction.
"""

import base64
import io
import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from cad_exporter import generate_fluidcad_script, generate_freecad_script

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
MAX_PDF_BYTES = 25 * 1024 * 1024  # 25 MB upload limit
DEFAULT_GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"
GEMINI_MODEL_RE = re.compile(r"^gemini-[a-zA-Z0-9._-]+$")

ALLOWED_PART_TYPES = {"revolve", "flange_pcd", "keyed_bore", "extrude", "box", "cylinder"}

app = FastAPI(title="Draw2CAD 3D Universal Web Studio", version="2.1")

UNIVERSAL_VISION_PROMPT = """You are a senior mechanical CAD engineer. Read this 2D engineering drawing page (and any extracted drawing text below) and convert it into a Universal 3D CAD JSON model (all units in mm).
Return ONLY valid JSON (no markdown fences) with this exact schema:
{
  "meta": { "title": "...", "drawingNo": "...", "density": 7.85 },
  "parts": [
    // Combine as many of these 6 feature types as needed for ANY solid, hollow, flanged, or asymmetrical shape:
    // 1. "revolve": {"name":"...", "type":"revolve", "profile":[[x,r],...], "pos":[0,0,0], "rot":[0,0,0], "explode":[0,0,0], "color":"#b8c6d6"}
    // 2. "flange_pcd": {"name":"...", "type":"flange_pcd", "od":625, "id":309, "len":33, "pcd":560, "holeCount":12, "holeDia":32, "startAngle":0, "extraAngles":[135,315], "extraHoleDia":24, "pos":[0,0,0], "explode":[-50,0,0], "color":"#a8b8c9"}
    // 3. "keyed_bore": {"name":"...", "type":"keyed_bore", "od":400, "id":195, "len":528, "kwWidth":50, "kwDepth":11.4, "isInternal":true, "pos":[33,0,0], "explode":[0,0,0], "color":"#b8c6d6"}
    // 4. "extrude": {"name":"...", "type":"extrude", "contour":[[x,y],...], "holes":[{"x":0,"y":0,"r":10}], "depth":20, "pos":[0,0,0], "rot":[0,0,0], "explode":[0,40,0], "color":"#64748b"}
    // 5. "box": {"name":"...", "type":"box", "w":100, "h":20, "d":80, "pos":[0,0,0], "rot":[0,0,0], "explode":[0,0,0], "color":"#7c90a6"}
    // 6. "cylinder": {"name":"...", "type":"cylinder", "od":80, "id":40, "len":100, "pos":[0,0,0], "rot":[0,0,0], "explode":[0,0,0], "color":"#38bdf8"}
  ]
}
Be dimensionally faithful to every view, diameter, bore, keyway, PCD bolt circle, thickness, and cross-section in the drawing."""


def sanitize_ai_model(raw_obj: object) -> dict | None:
    if not isinstance(raw_obj, dict):
        return None
    raw_parts = raw_obj.get("parts")
    if not isinstance(raw_parts, list) or not raw_parts:
        return None
    clean_parts = []
    for i, part in enumerate(raw_parts, 1):
        if not isinstance(part, dict):
            continue
        ptype = str(part.get("type", "box")).strip()
        if ptype not in ALLOWED_PART_TYPES:
            ptype = "box"
        clean = dict(part)
        clean["type"] = ptype
        clean["name"] = str(part.get("name") or f"Part {i}")[:120]
        clean_parts.append(clean)
    if not clean_parts:
        return None
    meta = raw_obj.get("meta") if isinstance(raw_obj.get("meta"), dict) else {}
    try:
        density = float(meta.get("density", 7.85))
    except (TypeError, ValueError):
        density = 7.85
    return {
        "meta": {
            "title": str(meta.get("title") or "AI Reconstructed Model")[:120],
            "drawingNo": str(meta.get("drawingNo") or "AI-DWG")[:60],
            "density": density if density > 0 else 7.85,
        },
        "parts": clean_parts,
    }


def render_pdf_to_png_b64(pdf_bytes: bytes, page_num: int = 1) -> tuple[str, int, str]:
    raw_text, page_count, preview_b64 = "", 0, ""
    idx = max(0, page_num - 1)

    try:
        import pypdf

        reader = pypdf.PdfReader(io.BytesIO(pdf_bytes))
        page_count = len(reader.pages)
        if page_count > 0:
            clamped = min(idx, page_count - 1)
            raw_text = (reader.pages[clamped].extract_text() or "").strip()
    except Exception:
        pass

    try:
        import pypdfium2 as pdfium

        pdf = pdfium.PdfDocument(pdf_bytes)
        pdf_pages = len(pdf)
        page_count = max(page_count, pdf_pages)
        if pdf_pages > 0:
            clamped = min(idx, pdf_pages - 1)
            bmp = pdf[clamped].render(scale=200 / 72)
            buf = io.BytesIO()
            bmp.to_pil().save(buf, format="PNG")
            preview_b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    except Exception:
        pass

    return preview_b64, page_count, raw_text


def call_gemini_vision(png_b64: str, raw_text: str, model_name: str, api_key: str) -> dict | None:
    if not GEMINI_MODEL_RE.match(model_name):
        raise ValueError(f"Invalid Gemini model name: {model_name}")

    prompt = UNIVERSAL_VISION_PROMPT
    if raw_text:
        snippet = raw_text[:6000]
        prompt += f"\n\nExtracted PDF text hints (verify visually against drawing):\n{snippet}"

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent"
    payload = {
        "contents": [{
            "parts": [
                {"text": prompt},
                {"inline_data": {"mime_type": "image/png", "data": png_b64}},
            ]
        }],
        "generationConfig": {
            "temperature": 0.1,
            "responseMimeType": "application/json",
        },
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": api_key,
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        # Retry once without responseMimeType if a model does not accept it
        if err.code == 400:
            payload["generationConfig"] = {"temperature": 0.1}
            req2 = urllib.request.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "x-goog-api-key": api_key,
                },
            )
            with urllib.request.urlopen(req2, timeout=120) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        else:
            raw_err = err.read().decode("utf-8", errors="ignore")
            try:
                msg = json.loads(raw_err).get("error", {}).get("message", raw_err)
            except Exception:
                msg = raw_err
            raise RuntimeError(f"HTTP {err.code}: {str(msg).strip()[:300]}") from err

    candidates = data.get("candidates") or []
    if not candidates:
        return None
    parts = (candidates[0].get("content") or {}).get("parts") or []
    text = "".join(p.get("text", "") for p in parts if isinstance(p, dict) and not p.get("thought"))
    m = re.search(r"\{[\s\S]*\}", text)
    if not m:
        return None
    return sanitize_ai_model(json.loads(m.group(0)))


@app.get("/api/health")
def health():
    return {
        "ok": True,
        "version": "2.1-cloud",
        "geminiConfigured": bool(os.environ.get("GEMINI_API_KEY", "").strip()),
        "defaultModel": DEFAULT_GEMINI_MODEL,
    }


@app.post("/api/parse-pdf")
async def parse_pdf(request: Request):
    pdf_bytes = await request.body()
    if not pdf_bytes:
        return JSONResponse({"ok": False, "error": "Empty PDF payload."}, status_code=400)
    if len(pdf_bytes) > MAX_PDF_BYTES:
        return JSONResponse({"ok": False, "error": "PDF exceeds 25 MB limit."}, status_code=413)
    if not pdf_bytes.lstrip().startswith(b"%PDF-"):
        return JSONResponse({"ok": False, "error": "Uploaded file is not a valid PDF."}, status_code=400)

    try:
        page_num = max(1, int(request.headers.get("X-PDF-Page") or request.query_params.get("page") or "1"))
    except ValueError:
        page_num = 1

    req_model = (request.headers.get("X-AI-Model") or request.headers.get("X-Ollama-Model") or "").strip()
    model_name = req_model if GEMINI_MODEL_RE.match(req_model) else DEFAULT_GEMINI_MODEL
    header_key = (request.headers.get("X-Gemini-Key") or "").strip()
    api_key = header_key or os.environ.get("GEMINI_API_KEY", "").strip()

    png_b64, page_count, raw_text = render_pdf_to_png_b64(pdf_bytes, page_num=page_num)
    warnings = []
    ai_model = None

    if api_key and png_b64:
        try:
            ai_model = call_gemini_vision(png_b64, raw_text, model_name, api_key)
            if not ai_model:
                warnings.append(f"Gemini Vision ({model_name}) returned no valid CAD parts JSON.")
        except Exception as e:
            warnings.append(f"Gemini Vision error ({model_name}): {e}")
    elif not api_key:
        warnings.append("GEMINI_API_KEY not set on server; falling back to client-side PDF.js parsing.")
    elif not png_b64:
        warnings.append("Could not render PDF page to PNG on server; falling back to client-side PDF.js parsing.")

    return JSONResponse({
        "ok": True,
        "pageCount": page_count,
        "pageUsed": min(page_num, max(1, page_count)),
        "modelUsed": model_name if ai_model else None,
        "extractedTextChars": len(raw_text),
        "previewPngDataUrl": f"data:image/png;base64,{png_b64}" if png_b64 else "",
        "aiModel": ai_model,
        "warnings": warnings,
    })


@app.post("/api/export-freecad")
async def export_freecad(request: Request):
    try:
        model = await request.json()
    except Exception:
        return JSONResponse({"ok": False, "error": "Invalid JSON body."}, status_code=400)
    if not isinstance(model, dict):
        return JSONResponse({"ok": False, "error": "Model must be a JSON object."}, status_code=400)
    return {"ok": True, "content": generate_freecad_script(model)}


@app.post("/api/export-fluidcad")
async def export_fluidcad(request: Request):
    try:
        model = await request.json()
    except Exception:
        return JSONResponse({"ok": False, "error": "Invalid JSON body."}, status_code=400)
    if not isinstance(model, dict):
        return JSONResponse({"ok": False, "error": "Model must be a JSON object."}, status_code=400)
    return {"ok": True, "content": generate_fluidcad_script(model)}


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")


app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")
