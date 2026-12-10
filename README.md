# AZDDINE AI FILM STUDIO — Image Stage

## Repository structure
- index.html
- vercel.json
- requirements.txt
- README.md
- api/index.py

## New functionality
- Script splitting into scenes.
- Image generation per scene through Pollinations API.
- 16:9 and 9:16 image sizes.
- Character-description field to include consistent character details.
- Download each generated image to the phone.

## Configure the provider
Add `POLLINATIONS_API_KEY` in Vercel → Project Settings → Environment Variables, then redeploy.
Never put the secret key in index.html or commit it to GitHub.
The key is stored in Vercel as a Secret environment variable (Production) and is never committed here.
Pollinations requires a secret key; availability, pricing, credits and model access can change. Review:
https://gen.pollinations.ai/docs

## Limitations
This stage generates still images, not video clips or a finished MP4. The browser receives each image and lets you download it; persistent cloud image storage is not included.

## v2.1.0 — animation stage

Scene images can be animated (3-4s clips) with Wan 2.2 on Hugging Face. The token lives in Vercel as HF_TOKEN; nothing secret is stored in this repo.
