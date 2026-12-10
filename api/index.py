import base64, json, os, re, uuid
from pathlib import Path
from threading import Lock
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

# api/index.py sits inside the api folder; index.html is one level above it.
# Look in the app's own folder and its parents too, so the page is found
# whether Vercel bundles index.html at the project root or beside the function.
_HERE = Path(__file__).resolve().parent
ROOT = _HERE.parent
HTML = next(
    (d / "index.html" for d in (_HERE, _HERE.parent, _HERE.parent.parent) if (d / "index.html").is_file()),
    ROOT / "index.html",
)
app = FastAPI(title="AZDDINE AI FILM STUDIO", version="1.3.0")
JOBS = {}
LOCK = Lock()

class FilmRequest(BaseModel):
    title: str = Field(default="فيلم جديد", max_length=100)
    script: str = Field(min_length=40, max_length=50000)
    duration_minutes: int = Field(default=3, ge=2, le=5)
    language: str = "ar-MA"
    visual_style: str = "cinematic realistic"

class ImageRequest(BaseModel):
    prompt: str = Field(min_length=5, max_length=1800)
    characters: str = Field(default="", max_length=700)
    style: str = Field(default="cinematic realistic", max_length=80)
    aspect_ratio: str = "16:9"
    scene_number: int = Field(default=1, ge=1, le=100)

@app.get("/")
def home():
    if not HTML.is_file():
        raise HTTPException(status_code=500, detail="index.html ما كاينش فالجذر ديال المشروع.")
    return FileResponse(HTML, media_type="text/html")

@app.get("/api/health")
def health():
    return {"ok": True, "service": "AZDDINE AI FILM STUDIO", "version": "1.3.0",
            "image_provider_configured": bool(os.getenv("POLLINATIONS_API_KEY"))}

ARABIC_RE = re.compile(r"[\u0600-\u06FF]")
LATIN_RE = re.compile(r"[A-Za-z]")
BAD_MARKERS = ("paid balance", "top up", "top-up", "pollinations account", "{url}", "error", "http")

def _clean(out):
    out = (out or "").strip().strip('"').strip()
    low = out.lower()
    if not out or len(out) < 3:
        return ""
    if any(m in low for m in BAD_MARKERS):
        return ""
    if not LATIN_RE.search(out) or ARABIC_RE.search(out):
        return ""
    return out

def _google(text):
    url = ("https://translate.googleapis.com/translate_a/single?client=gtx&sl=ar&tl=en&dt=t&q="
           + quote(text, safe=""))
    with urlopen(Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=12) as resp:
        data = json.loads(resp.read().decode("utf-8", "ignore"))
    return " ".join(part[0] for part in data[0] if part and part[0])

def _mymemory(text):
    url = "https://api.mymemory.translated.net/get?langpair=ar%7Cen&q=" + quote(text, safe="")
    with urlopen(Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=12) as resp:
        data = json.loads(resp.read().decode("utf-8", "ignore"))
    return (data.get("responseData") or {}).get("translatedText", "")

def to_english(text):
    """Translate an Arabic scene description to English for the image model.
    Falls back to the original text when translation is unavailable or looks wrong."""
    text = (text or "").strip()
    if not text or not ARABIC_RE.search(text):
        return text
    text = text[:1200]
    for fn in (_google, _mymemory):
        try:
            out = _clean(fn(text))
            if out:
                return out
        except Exception:
            continue
    return text

def split_scenes(script, minutes, style):
    chunks = [x.strip() for x in re.split(r"(?<=[.!؟?])\s+|\n+", script) if x.strip()]
    if not chunks: chunks = [script.strip()]
    count = min(30, max(8, minutes * 5), len(chunks))
    groups = [[] for _ in range(count)]
    for i, chunk in enumerate(chunks): groups[min(i * count // len(chunks), count - 1)].append(chunk)
    seconds = max(5, round(minutes * 60 / count))
    return [{"number":i+1,"seconds":seconds,"summary":" ".join(g),
             "visual_prompt":f"{style}, cinematic composition, scene {i+1}: "+" ".join(g)[:700]}
            for i,g in enumerate(groups)]

@app.post("/api/jobs")
def create_job(data: FilmRequest):
    jid = uuid.uuid4().hex[:12]
    job = {"id":jid,"title":data.title,"status":"scenes_ready",
           "message":"تم تقسيم السكريبت. تقدر تولّد صورة لكل مشهد إذا تم إعداد مفتاح مزود الصور.",
           "duration_minutes":data.duration_minutes,"language":data.language,
           "visual_style":data.visual_style,
           "scenes":split_scenes(data.script,data.duration_minutes,data.visual_style),"video_url":None}
    with LOCK: JOBS[jid] = job
    return job

@app.get("/api/jobs/{job_id}")
def get_job(job_id: str):
    with LOCK:
        job = JOBS.get(job_id)
        if job is None: raise HTTPException(status_code=404, detail="المشروع غير موجود مؤقتاً.")
        return job

@app.post("/api/images")
def generate_image(data: ImageRequest):
    key = os.getenv("POLLINATIONS_API_KEY")
    if not key:
        raise HTTPException(status_code=503, detail="خاص إعداد POLLINATIONS_API_KEY في Vercel (Production) قبل توليد الصور. إلا كنت كتشوف هاد الرسالة ف رابط Preview، حل رابط الإنتاج.")
    width,height = (576,1024) if data.aspect_ratio == "9:16" else (1024,576)
    scene_en = to_english(f"{data.characters.strip()} {data.prompt}".strip())
    prompt = (f"{data.style}, single cinematic film still, one frame, scene {data.scene_number}. "
              f"Consistent character appearance. {scene_en}. "
              f"Detailed environment, coherent lighting, no captions, no watermark, no grid, no collage.")
    params = urlencode({"model":"tongyi-mai/z-image-turbo","width":width,"height":height,
                        "safe":"true","seed":12000+data.scene_number})
    url = "https://gen.pollinations.ai/image/" + quote(prompt,safe="") + "?" + params
    req = Request(url,headers={"Authorization":"Bearer "+key,"Accept":"image/jpeg,image/png,image/webp"})
    try:
        with urlopen(req,timeout=55) as resp:
            ctype = resp.headers.get("Content-Type","image/jpeg").split(";")[0]
            raw = resp.read(5_000_000)
            if not ctype.startswith("image/") or not raw:
                raise HTTPException(status_code=502,detail="مزود الصور رجّع جواباً غير صالح.")
            return {"ok":True,"content_type":ctype,"image_base64":base64.b64encode(raw).decode("ascii"),
                    "scene_number":data.scene_number}
    except HTTPError as e:
        detail=e.read(1000).decode("utf-8","ignore")
        if e.code == 402:
            raise HTTPException(status_code=402, detail="الرصيد سالا فمزود الصور (Pollinations). عمّر الرصيد من عندهم ومن بعد عاود المحاولة.")
        if e.code in (401, 403):
            raise HTTPException(status_code=502, detail="المفتاح ديال مزود الصور ما بقاش صالح. راجع POLLINATIONS_API_KEY في إعدادات Vercel.")
        raise HTTPException(status_code=502,detail=f"مزود الصور رفض الطلب ({e.code}). راجع المفتاح أو الرصيد. {detail[:300]}")
    except (URLError,TimeoutError):
        raise HTTPException(status_code=504,detail="انتهت مهلة الاتصال بمزود الصور. حاول مرة أخرى.")
