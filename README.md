# AZDDINE AI FILM STUDIO — Image + Animation Stage

## Repository structure
- index.html
- vercel.json
- requirements.txt
- README.md
- api/index.py

## Current features
- Split a script into scenes.
- Generate scene images using Cloudflare Workers AI, with Pollinations as a fallback.
- Use a reference image to help keep character appearance consistent.
- Download generated still images.
- Animate each generated image individually or run available images sequentially.
- Preview and open/download each generated video clip.

## Vercel environment variables
Image provider:
- `CLOUDFLARE_ACCOUNT_ID`
- `CLOUDFLARE_API_TOKEN`
- Optional fallback: `POLLINATIONS_API_KEY`

Video provider:
- `HF_TOKEN` (or `HUGGINGFACE_TOKEN`) — Hugging Face access token used by the Wan 2.2 Gradio Space.
- Optional: `HF_VIDEO_SPACE` to override the default Space.

Add secrets in Vercel → Project → Settings → Environment Variables, then redeploy. Never put tokens in `index.html` or commit them to GitHub.

## Video limitations
- The current Wan 2.2 Space integration accepts clips from 1 to 5 seconds; the UI defaults to 5 seconds. It does not currently create 10-second clips.
- Hugging Face ZeroGPU availability and quotas are controlled by the Space/provider and may be limited, queued, changed, or unavailable. A valid token does not guarantee free unlimited generation.
- This project creates individual short clips. Voice, music, captions, persistent cloud storage, and automatic final MP4 assembly are not implemented yet.
- The app currently runs animation sequentially; keep the page open while the batch is running. If the page is closed, the browser-side batch process stops.


## Character voice studio (v2.2.0)
- Browser voice: free, works with no key. Uses the device's built-in speech synthesis; the Arabic voice depends on the phone or browser. Nothing is uploaded.
- ElevenLabs (optional): set `ELEVENLABS_API_KEY` in Vercel to enable. Without it the endpoint returns a clear Arabic 503 message instead of crashing.
- The key is read only from the server environment. Never put it in `index.html` or commit it to GitHub.
- Generated audio plays in the page and can be downloaded as an MP3.

## Deploy
Upload the repository files to GitHub and let Vercel redeploy. Confirm the environment variables above are configured in Vercel.
