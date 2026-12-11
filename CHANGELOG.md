# Changelog

## v2.2.0

- Access gate: every `/api/*` call requires the `X-App-Code` header. Without it the API answers 401; if the server has no `APP_ACCESS_CODE` configured it fails closed with 503. `/api/health` returns only `ok` and `version` to callers that do not send the code.
- The page shows a lock card on first open, stores the code in the browser, and sends it with every request.
- Text to speech through ElevenLabs (`POST /api/tts/elevenlabs`), with Arabic messages for missing key, quota and rate-limit errors.
- Scenes are split by the «المشهد N» headings, keeping action, dialogue, characters and duration separate, plus a production plan line.
- Images are generated from the action text with a random seed, so a retry gives a different picture.
- `/api/video/status` returns `file_url` and only inlines base64 under 2.5 MB.
- Film editor: order clips by scene number, set each scene 5-20 seconds, hold the last frame with a slow zoom, optional 0.8x slow motion, 720p export.

## v2.1.1

- Keep the `/api/video/file` stream and the inline base64 clip so finished clips always play.

## v2.1.0

- Animate a scene image with Wan 2.2 on Hugging Face.

## Build note

- Editor export: H.264 MP4 when no audio file is chosen, WebM when one is, and a truncated file is refused instead of offered.
