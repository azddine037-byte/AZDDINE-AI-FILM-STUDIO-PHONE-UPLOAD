# AZDDINE AI FILM STUDIO - root page fix

Repository layout (the `api` folder is required):
- index.html
- requirements.txt
- vercel.json
- api/index.py

`api/index.py` holds the FastAPI app: `/` returns the root `index.html`, `/api/health` reports status, and `/api/jobs` splits a script into scenes. `vercel.json` bundles `index.html` with the function so the `/` route can find it.

Vercel settings:
- Root Directory: `./`
- Framework preset: FastAPI
- No custom output directory.

Test:
1. Open `/` - the studio interface should load.
2. Open `/api/health` - JSON should show `"ok": true`.

Current functionality: script splitting and scene prompt preparation only. No MP4 generation engine is connected yet. Long-running video generation needs a separate worker/provider and persistent storage.
