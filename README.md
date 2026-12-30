# Draw2CAD 3D Studio (v2.1)

An interactive web application that converts 2D mechanical engineering drawing PDFs (solid, hollow, flanged, keyed, stepped shafts, asymmetrical brackets, and bearing housings) into interactive 3D CAD solids, X/Y/Z section cutaways, animations, and parametric CAD exports.

## Features
- **PDF Drawing Viewer & Dimension Extractor (PDF.js)**: Drag-and-drop multi-page engineering PDFs with zoom, page navigation, and automatic extraction of diameters (`Ø`), PCD bolt circles, threads (`M...`), and radii (`R...`).
- **Two AI Reconstruction Modes (Optional)**:
  - **GitHub Pages / Static Web**: Enter your own Gemini API key in *Gemini Vision AI Settings* (stored only in your browser's `localStorage`) to reconstruct any arbitrary shape straight from the browser.
  - **Cloud / Docker Server (`app.py`)**: Set `GEMINI_API_KEY` on the server so users can upload PDFs without entering a key.
- **6 Universal 3D Parametric Primitives**: `revolve`, `flange_pcd`, `keyed_bore` (both internal bore and external shaft keyways), `extrude` (2D polygon + holes), `box`, and `cylinder`.
- **Interactive 3D Studio (Three.js)**: Solid, Wireframe, Explode slider, Cutaway transparency, X/Y/Z Section plane, Turntable rotation, Callouts, Grid, Camera presets (`Iso`, `Front`, `Top`, `Side`), live Bounding Box, Triangle count, and Estimated Mass calculation.
- **Full Exports (Works Both Online & Offline)**:
  - Binary `.STL` (mm, for 3D printing / CAD import)
  - **FreeCAD `.py`** (OpenCASCADE B-Rep script that exports `.STEP` and `.STL` via `freecadcmd`)
  - **FluidCAD `.part.js`** (parametric assembly spec)
  - `.JSON` export & import
  - `.PNG` snapshot & `.WebM` video recording

## Run on GitHub Pages (Instant Web Hosting)
This repository includes `.github/workflows/pages.yml`, which automatically deploys `./static` to GitHub Pages whenever changes are pushed to `main`.

To enable GitHub Pages once on your repo:
1. Open **Settings → Pages** in your GitHub repository.
2. Under **Build and deployment → Source**, choose **GitHub Actions**.
3. Wait ~1 minute for the **Deploy GitHub Pages** workflow to complete and open your live URL:
   `https://<YOUR-USERNAME>.github.io/<REPO-NAME>/`

## Deploy with FastAPI + Gemini Vision Backend (Render / Docker)
1. Go to [render.com](https://render.com) → **New +** → **Blueprint**.
2. Connect this GitHub repository (`render.yaml` and `Dockerfile` are auto-detected).
3. Add environment variable `GEMINI_API_KEY` (from [Google AI Studio](https://aistudio.google.com)).
4. Click **Apply** to get your live backend-powered URL.

## Run Locally
```bash
pip install -r requirements.txt
export GEMINI_API_KEY="your-key-here"  # optional
uvicorn app:app --reload --port 8000
```
Open `http://127.0.0.1:8000`.

### Export FreeCAD `.STEP` Headlessly
After clicking **FreeCAD .py** in the web studio:
```bash
freecadcmd <DRAWING_NO>_freecad.py
```
This outputs `<DRAWING_NO>.step` and `<DRAWING_NO>.stl`.
