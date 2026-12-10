import re
import uuid
from pathlib import Path
from threading import Lock

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

# api/index.py is inside the api folder; index.html is one level above it.
# Look in the app's own folder and its parents too, so the page is found
# whether Vercel bundles index.html at the project root or beside the function.
_HERE = Path(__file__).resolve().parent
PROJECT_ROOT = _HERE.parent
HTML_FILE = next(
    (d / "index.html" for d in (_HERE, _HERE.parent, _HERE.parent.parent) if (d / "index.html").is_file()),
    PROJECT_ROOT / "index.html",
)

app = FastAPI(title="AZDDINE AI FILM STUDIO", version="1.0.1")
JOBS = {}
LOCK = Lock()


class FilmRequest(BaseModel):
    title: str = Field(default="فيلم جديد", max_length=100)
    script: str = Field(min_length=40, max_length=50000)
    duration_minutes: int = Field(default=3, ge=2, le=5)
    language: str = "ar-MA"
    visual_style: str = "cinematic realistic"


@app.get("/")
def home():
    if not HTML_FILE.is_file():
        raise HTTPException(status_code=500, detail="index.html ما كاينش فالجذر ديال المشروع.")
    return FileResponse(HTML_FILE, media_type="text/html")


@app.get("/api/health")
def health():
    return {"ok": True, "service": "AZDDINE AI FILM STUDIO", "version": "1.0.1"}


def split_scenes(script: str, minutes: int, style: str):
    chunks = [x.strip() for x in re.split(r"(?<=[.!؟?])\s+|\n+", script) if x.strip()]
    if not chunks:
        chunks = [script.strip()]
    count = min(30, max(8, minutes * 5), len(chunks))
    groups = [[] for _ in range(count)]
    for i, chunk in enumerate(chunks):
        groups[min(i * count // len(chunks), count - 1)].append(chunk)
    seconds = max(5, round(minutes * 60 / count))
    return [
        {
            "number": i + 1,
            "seconds": seconds,
            "summary": " ".join(group),
            "visual_prompt": f"{style}, cinematic lighting, consistent characters, scene {i + 1}: " + " ".join(group)[:700],
        }
        for i, group in enumerate(groups)
    ]


@app.post("/api/jobs")
def create_job(data: FilmRequest):
    job_id = uuid.uuid4().hex[:12]
    job = {
        "id": job_id,
        "title": data.title,
        "status": "needs_provider",
        "message": "تم تقسيم السكريبت بنجاح. لم يتم إنشاء MP4 بعد؛ يلزم ربط محرك توليد خارجي.",
        "duration_minutes": data.duration_minutes,
        "language": data.language,
        "visual_style": data.visual_style,
        "scenes": split_scenes(data.script, data.duration_minutes, data.visual_style),
        "video_url": None,
    }
    with LOCK:
        JOBS[job_id] = job
    return job


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str):
    with LOCK:
        job = JOBS.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="المشروع غير موجود مؤقتاً.")
        return job
