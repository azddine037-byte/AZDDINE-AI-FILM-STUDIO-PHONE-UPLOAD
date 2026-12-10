# AZDDINE AI FILM STUDIO — root page fix

Upload these files to the repository root, preserving the `api` folder:
- index.html
- requirements.txt
- vercel.json
- api/index.py

This version adds a FastAPI `/` route that returns the root `index.html`. It also keeps `/api/health` and `/api/jobs`.

Vercel settings:
- Root Directory: `./`
- Framework preset: FastAPI (if this was the preset already selected)
- Do not set a custom output directory.
- Deploy after committing all files.

Test:
1. Open `/` — the studio interface should load.
2. Open `/api/health` — JSON should show `"ok": true`.

Current functionality: script splitting and scene prompt preparation only. No MP4 generation engine is connected yet. Long-running video generation needs a separate worker/provider and persistent storage.
