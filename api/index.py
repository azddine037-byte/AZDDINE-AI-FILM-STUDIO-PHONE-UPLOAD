import base64, hmac, json, os, random, re, uuid
from pathlib import Path
from threading import Lock
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, Field

# api/index.py sits inside the api folder; index.html is one level above it.
_HERE = Path(__file__).resolve().parent
ROOT = _HERE.parent
HTML = next(
    (d / "index.html" for d in (_HERE, _HERE.parent, _HERE.parent.parent) if (d / "index.html").is_file()),
    ROOT / "index.html",
)
APP_VERSION = "2.3.9"
app = FastAPI(title="AZDDINE AI FILM STUDIO", version=APP_VERSION)

NO_STORE = "no-store, max-age=0, must-revalidate"

def _access_code():
    return (os.getenv("APP_ACCESS_CODE") or "").strip()

def _code_ok(request):
    """Fail closed: no configured code means nobody gets in."""
    required = _access_code()
    if not required:
        return False
    supplied = (request.headers.get("x-app-code") or "").strip()
    if not supplied:
        supplied = (request.query_params.get("code") or "").strip()
    return bool(supplied) and hmac.compare_digest(supplied, required)

@app.middleware("http")
async def no_store(request, call_next):
    path = request.url.path or ""
    if path.startswith("/api/"):
        if not _access_code():
            resp = JSONResponse(status_code=503,
                                content={"detail": "الموقع مقفل: كود الدخول مازال ما تفعّلش فإعدادات Vercel."})
        elif not _code_ok(request):
            if path == "/api/health":
                resp = JSONResponse(status_code=200, content={"ok": True, "version": APP_VERSION})
            else:
                resp = JSONResponse(status_code=401,
                                    content={"detail": "الكود ديال الدخول ماشي صحيح. راجع الكود وعاود."})
        else:
            resp = await call_next(request)
    else:
        resp = await call_next(request)
    resp.headers["Cache-Control"] = NO_STORE
    resp.headers["Pragma"] = "no-cache"
    return resp
JOBS = {}
LOCK = Lock()

CF_MODEL = "@cf/black-forest-labs/flux-2-klein-4b"
POLL_REF_MODEL = "black-forest-labs/flux.2-klein-4b"
POLL_TEXT_MODEL = "tongyi-mai/z-image-turbo"

class FilmRequest(BaseModel):
    title: str = Field(default="فيلم جديد", max_length=100)
    script: str = Field(min_length=40, max_length=50000)
    duration_minutes: int = Field(default=3, ge=1, le=5)
    language: str = "ar-MA"
    visual_style: str = "cinematic realistic"

class ImageRequest(BaseModel):
    prompt: str = Field(min_length=5, max_length=20000)
    characters: str = Field(default="", max_length=8000)
    style: str = Field(default="cinematic realistic", max_length=80)
    aspect_ratio: str = "16:9"
    scene_number: int = Field(default=1, ge=1, le=100)
    reference_image: str = Field(default="", max_length=4_000_000)
    seed: int = Field(default=0, ge=0, le=2_000_000_000)

@app.get("/")
def home():
    if not HTML.is_file():
        raise HTTPException(status_code=500, detail="index.html ما كاينش فالجذر ديال المشروع.")
    return FileResponse(HTML, media_type="text/html")

@app.get("/api/health")
def health():
    cf = bool(os.getenv("CLOUDFLARE_API_TOKEN") and os.getenv("CLOUDFLARE_ACCOUNT_ID"))
    poll = bool(os.getenv("POLLINATIONS_API_KEY"))
    return {"ok": True, "service": "AZDDINE AI FILM STUDIO", "version": APP_VERSION,
            "image_provider_configured": bool(cf or poll),
            "primary_provider": "cloudflare" if cf else ("pollinations" if poll else None),
            "cloudflare_configured": cf, "pollinations_configured": poll,
            "video_provider": "huggingface-wan2.2", "video_configured": bool(os.getenv("HF_TOKEN") or os.getenv("HUGGINGFACE_TOKEN"))}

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

DIALOGUE_LABEL = re.compile(r"\*{1,2}\s*([^*\n]{1,40}?)\s*:?\s*\*{1,2}\s*:?")

def strip_dialogue_markers(text):
    """Remove speaker labels written as *name:* or **name:** and stray asterisks."""
    kept = []
    for raw in (text or "").splitlines():
        line = DIALOGUE_LABEL.sub("", raw).replace("*", " ").strip()
        if line:
            kept.append(line)
    return " ".join(kept).strip()

def to_english(text):
    """Translate an Arabic scene description to English for the image model."""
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

# Any short label before a separator that contains one of these words is treated as script
# metadata (header block) and dropped: "العنوان:", "عنوان الفيلم:", "Title:", "Genre:" ...
HEADER_WORDS = (
    "عنوان", "نوع", "مدة", "لغة", "تاريخ", "سجل", "ميزانية", "جمهور", "أسلوب",
    "نبرة", "ملخص", "لوجلاين", "مشاهد", "حالة", "إنتاج", "كاتب", "مخرج",
    "title", "genre", "duration", "language", "date", "logline", "format", "style",
    "tone", "audience", "budget", "scenes", "status", "writer", "director", "runtime",
)
HEADER_SPLIT = re.compile(r"[:：\-–—]")

def is_header_line(line):
    if len(line) > 200:
        return False
    m = HEADER_SPLIT.search(line)
    if not m:
        return False
    key = line[:m.start()].strip().lower()
    if not key or len(key) > 40:
        return False
    return any(word in key for word in HEADER_WORDS)

def strip_header(script):
    """Drop the metadata header block so it does not become part of scene 1."""
    kept = []
    for raw in (script or "").splitlines():
        line = raw.strip()
        if not line or is_header_line(line):
            continue
        kept.append(line)
    return "\n".join(kept)

SCENE_HEAD = re.compile(
    r"^\s*\*{0,2}\s*(?:المشهد|مشهد|scene)\s*([0-9\u0660-\u0669]+)\s*[:\uff1a\-\u2013\u2014.]?\s*",
    re.I)
TIMECODE = re.compile(r"^\s*\*{0,2}\s*\d{1,2}:\d{2}\s*[-\u2013\u2014]\s*\d{1,2}:\d{2}\s*\*{0,2}\s*$")
LABEL_LINE = re.compile(r"^\s*\*{1,2}\s*([^*:\n]{1,40}?)\s*:?\s*\*{1,2}\s*:?\s*(.*)$")
STRUCT_LOCATION = ("المكان", "الموقع", "الزمان", "المكان والزمان")
STRUCT_ACTION = ("الوصف", "الحدث", "الحركة", "الفعل")
STRUCT_DIALOGUE = ("الحوار", "الكلام", "الديالوج")
STRUCT_SKIP = ("المدة", "الزمن", "الانتقال", "مؤثرات", "الموسيقى", "ملاحظة")
SPEECH_CHARS_PER_SECOND = 18.0
MIN_SHOT, MAX_SHOT = 3, 5

def _scene_blocks(body):
    """Group the script by his «مشهد N» headings; fall back to paragraphs."""
    lines = [l.strip() for l in (body or "").splitlines() if l.strip()]
    blocks, cur = [], None
    for line in lines:
        if SCENE_HEAD.match(line):
            if cur: blocks.append(cur)
            cur = [line]
        elif cur is not None:
            cur.append(line)
    if cur: blocks.append(cur)
    blocks = [b for b in blocks if len(b) > 1 or not SCENE_HEAD.match(b[0])]
    if len(blocks) >= 2:
        return blocks
    chunks = [x.strip() for x in re.split(r"(?<=[.!؟?])\s+|\n+", body or "") if x.strip()]
    deduped = []
    for c in chunks:
        if not deduped or deduped[-1] != c: deduped.append(c)
    return [[c] for c in deduped] or [[body or ""]]

def _parse_scene(block):
    """Split one scene block into location/action text, dialogue lines and speakers."""
    location, action, dialogue, speakers = [], [], [], []
    in_dialogue = False
    declared = 0
    for line in block:
        if SCENE_HEAD.match(line):
            rest = SCENE_HEAD.sub("", line).strip().strip("*").strip()
            m = re.match(r"^(\d{1,2}):(\d{2})\s*[-\u2013\u2014]\s*(\d{1,2}):(\d{2})$", rest)
            if m:
                declared = (int(m.group(3)) * 60 + int(m.group(4))) - (int(m.group(1)) * 60 + int(m.group(2)))
            elif rest:
                action.append(rest)
            continue
        if TIMECODE.match(line):
            m = re.match(r"^\s*\*{0,2}\s*(\d{1,2}):(\d{2})\s*[-\u2013\u2014]\s*(\d{1,2}):(\d{2})", line)
            if m:
                declared = (int(m.group(3)) * 60 + int(m.group(4))) - (int(m.group(1)) * 60 + int(m.group(2)))
            continue
        m = LABEL_LINE.match(line)
        label = m.group(1).strip() if m else ""
        rest = m.group(2).strip() if m else line.strip().strip("*").strip()
        if label in STRUCT_LOCATION:
            if rest: location.append(rest)
            continue
        if label in STRUCT_ACTION:
            in_dialogue = False
            if rest: action.append(rest)
            continue
        if label in STRUCT_DIALOGUE:
            in_dialogue = True
            if rest: dialogue.append(rest)
            continue
        if label in STRUCT_SKIP:
            continue
        if label:
            if label not in speakers: speakers.append(label)
            in_dialogue = True
            if rest: dialogue.append(rest)
        elif rest:
            (dialogue if in_dialogue else action).append(rest)
    return " ".join(location).strip(), " ".join(action).strip(), " ".join(dialogue).strip(), speakers, declared

def split_scenes(script, minutes, style):
    body = strip_header(script) or (script or "").strip()
    blocks = _scene_blocks(body)
    scenes = []
    for i, block in enumerate(blocks):
        location, action, dialogue, speakers, declared = _parse_scene(block)
        visual = (location + ". " + action).strip(". ") or strip_dialogue_markers(" ".join(block))
        spoken = declared or round(len(dialogue) / SPEECH_CHARS_PER_SECOND) or MIN_SHOT
        seconds = max(MIN_SHOT, min(MAX_SHOT, int(spoken)))
        scenes.append({
            "number": i + 1,
            "seconds": seconds,
            "location": location,
            "action": action,
            "dialogue": dialogue,
            "characters": speakers,
            "summary": (action or dialogue)[:220],
            "visual_note": f"{style}, cinematic composition",
            "visual_prompt": f"{style}, cinematic composition, scene {i+1}: " + visual[:700],
        })
    total = sum(x["seconds"] for x in scenes)
    return {
        "scenes": scenes,
        "plan": {
            "scene_count": len(scenes),
            "planned_seconds": total,
            "clip_cap_seconds": MAX_SHOT,
            "note": f"{len(scenes)} مشاهد × حتى {MAX_SHOT} ثواني = حوالي {len(scenes) * MAX_SHOT} ثانية في الفيلم النهائي.",
        },
    }

@app.post("/api/jobs")
def create_job(data: FilmRequest):
    jid = uuid.uuid4().hex[:12]
    split = split_scenes(data.script, data.duration_minutes, data.visual_style)
    job = {"id":jid,"title":data.title,"status":"scenes_ready",
           "message":"تم تقسيم السكريبت حسب مشاهدك. ولّد صورة المشهد الأول، وهي غادي تولي مرجع الشخصيات فباقي المشاهد.",
           "duration_minutes":data.duration_minutes,"language":data.language,
           "visual_style":data.visual_style,
           "scenes":split["scenes"],"plan":split["plan"],"video_url":None}
    with LOCK: JOBS[jid] = job
    return job

@app.get("/api/jobs/{job_id}")
def get_job(job_id: str):
    with LOCK:
        job = JOBS.get(job_id)
        if job is None: raise HTTPException(status_code=404, detail="المشروع غير موجود مؤقتاً.")
        return job

# ---------- image providers ----------

def _multipart(fields, files=()):
    boundary = "----azddine" + uuid.uuid4().hex
    body = bytearray()
    for k, v in fields.items():
        body += ("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n" % (boundary, k, v)).encode("utf-8")
    for name, filename, ctype, data in files:
        body += ("--%s\r\nContent-Disposition: form-data; name=\"%s\"; filename=\"%s\"\r\nContent-Type: %s\r\n\r\n"
                 % (boundary, name, filename, ctype)).encode("utf-8")
        body += data + b"\r\n"
    body += ("--%s--\r\n" % boundary).encode("utf-8")
    return bytes(body), "multipart/form-data; boundary=" + boundary

def _decode_ref(ref):
    ref = (ref or "").strip()
    if not ref: return None
    if "," in ref and ref.startswith("data:"):
        ref = ref.split(",", 1)[1]
    try:
        raw = base64.b64decode(ref + "=" * (-len(ref) % 4))
        return raw if len(raw) > 1000 else None
    except Exception:
        return None

def _cf_error_message(raw, code):
    try:
        err = (json.loads(raw.decode("utf-8", "ignore")).get("errors") or [{}])[0]
    except Exception:
        err = {}
    msg = str(err.get("message") or "")
    ec = err.get("code")
    if ec == 3030 or "flagged" in msg.lower():
        return "مزود الصور رفض الوصف (output flagged). بدّل وصف المشهد أو جرّب مرجع صورة واضح."
    if code == 429 or "limit" in msg.lower() or "quota" in msg.lower():
        return "وصلتي للحد اليومي المجاني ديال مزود الصور. جرّب غدا ولا عمّر الرصيد."
    return ""

def cloudflare_image(prompt, width, height, seed, ref_bytes):
    token = os.getenv("CLOUDFLARE_API_TOKEN")
    acct = os.getenv("CLOUDFLARE_ACCOUNT_ID")
    if not token or not acct:
        raise RuntimeError("cloudflare_not_configured")
    fields = {"prompt": prompt, "width": str(width), "height": str(height), "seed": str(seed)}
    files = [("input_image_0", "reference.jpg", "image/jpeg", ref_bytes)] if ref_bytes else []
    body, ctype = _multipart(fields, files)
    req = Request("https://api.cloudflare.com/client/v4/accounts/%s/ai/run/%s" % (acct, CF_MODEL),
                  data=body, headers={"Authorization": "Bearer " + token, "Content-Type": ctype})
    try:
        with urlopen(req, timeout=90) as resp:
            raw = resp.read(8_000_000)
            ct = (resp.headers.get("Content-Type") or "").split(";")[0]
    except HTTPError as e:
        raw = e.read(2000)
        msg = _cf_error_message(raw, e.code)
        raise HTTPException(status_code=502, detail=msg or ("مزود الصور (Cloudflare) رفض الطلب (%s)." % e.code))
    except (URLError, TimeoutError):
        raise HTTPException(status_code=504, detail="انتهت مهلة الاتصال بمزود الصور. عاود المحاولة.")
    if ct.startswith("image/") and len(raw) > 1000:
        if not _aspect_ok(raw, width, height):
            raise HTTPException(status_code=502, detail="مزود الصور رجّع صورة مركبة (شبكة صور) عوض إطار واحد. عاود التوليد.")
        return raw, ct
    try:
        data = json.loads(raw.decode("utf-8", "ignore"))
    except Exception:
        raise HTTPException(status_code=502, detail="مزود الصور رجّع جواباً غير صالح.")
    img = ((data.get("result") or {}).get("image") or "") if isinstance(data, dict) else ""
    if img:
        _raw = base64.b64decode(img)
        if not _aspect_ok(_raw, width, height):
            raise HTTPException(status_code=502, detail="مزود الصور رجّع صورة مركبة (شبكة صور) عوض إطار واحد. عاود التوليد.")
        return _raw, "image/jpeg"
    raise HTTPException(status_code=502, detail=_cf_error_message(raw, 0) or "مزود الصور (Cloudflare) رجع جواب فارغ.")

def _image_size(raw):
    """Return (width, height) for a PNG or JPEG payload, or None if unknown."""
    try:
        if raw[:8] == b"\x89PNG\r\n\x1a\n":
            return (int.from_bytes(raw[16:20], "big"), int.from_bytes(raw[20:24], "big"))
        if raw[:2] == b"\xff\xd8":
            i = 2
            n = len(raw)
            while i < n - 9:
                if raw[i] != 0xFF:
                    i += 1
                    continue
                marker = raw[i + 1]
                if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                    h = int.from_bytes(raw[i + 5:i + 7], "big")
                    w = int.from_bytes(raw[i + 7:i + 9], "big")
                    return (w, h)
                seg = int.from_bytes(raw[i + 2:i + 4], "big")
                i += 2 + seg
    except Exception:
        return None
    return None

def _aspect_ok(raw, width, height):
    """Reject provider output that is not roughly the shape we asked for (grids, collages, squares)."""
    size = _image_size(raw)
    if not size or not width or not height:
        return True
    w, h = size
    if not w or not h:
        return True
    want = width / float(height)
    got = w / float(h)
    return abs(got - want) / want <= 0.06

def pollinations_image(prompt, width, height, seed, ref_bytes):
    key = os.getenv("POLLINATIONS_API_KEY")
    if not key:
        raise RuntimeError("pollinations_not_configured")
    if ref_bytes:
        body, ctype = _multipart({"prompt": prompt, "model": POLL_REF_MODEL, "size": "%dx%d" % (width, height)},
                                 [("image", "reference.jpg", "image/jpeg", ref_bytes)])
        req = Request("https://gen.pollinations.ai/v1/images/edits", data=body,
                      headers={"Authorization": "Bearer " + key, "Content-Type": ctype})
        with urlopen(req, timeout=90) as resp:
            data = json.loads(resp.read(8_000_000).decode("utf-8", "ignore"))
        b64 = ((data.get("data") or [{}])[0]).get("b64_json") or ""
        if not b64: raise HTTPException(status_code=502, detail="مزود الصور رجّع صورة فارغة.")
        raw = base64.b64decode(b64)
        if not _aspect_ok(raw, width, height):
            raise HTTPException(status_code=502, detail="مزود الصور رجّع صورة مركبة (شبكة صور) عوض إطار واحد. عاود التوليد.")
        return raw, "image/jpeg"
    params = urlencode({"model": POLL_TEXT_MODEL, "width": width, "height": height, "safe": "true", "seed": seed})
    url = "https://gen.pollinations.ai/image/" + quote(prompt, safe="") + "?" + params
    req = Request(url, headers={"Authorization": "Bearer " + key, "Accept": "image/jpeg,image/png,image/webp"})
    with urlopen(req, timeout=60) as resp:
        ct = (resp.headers.get("Content-Type") or "image/jpeg").split(";")[0]
        raw = resp.read(8_000_000)
    if not ct.startswith("image/") or not raw:
        raise HTTPException(status_code=502, detail="مزود الصور رجّع جواباً غير صالح.")
    if not _aspect_ok(raw, width, height):
        raise HTTPException(status_code=502, detail="مزود الصور رجّع صورة مركبة (شبكة صور) عوض إطار واحد. عاود التوليد.")
    return raw, ct

@app.post("/api/images")
def generate_image(data: ImageRequest):
    cf = bool(os.getenv("CLOUDFLARE_API_TOKEN") and os.getenv("CLOUDFLARE_ACCOUNT_ID"))
    poll = bool(os.getenv("POLLINATIONS_API_KEY"))
    if not cf and not poll:
        raise HTTPException(status_code=503,
                            detail="خاص إعداد مفتاح مزود الصور في Vercel (Production) قبل توليد الصور.")
    width, height = (576, 1024) if data.aspect_ratio == "9:16" else (1024, 576)
    chars_clean = strip_dialogue_markers(data.characters)[:700]
    scene_clean = strip_dialogue_markers(data.prompt)[:900]
    scene_en = to_english(("%s %s" % (chars_clean, scene_clean)).strip())[:1400]
    seed = data.seed or random.randint(1, 2_000_000_000)
    ref = _decode_ref(data.reference_image)
    if ref:
        prompt = ("%s, single cinematic film still, one frame, scene %d. The same person as the reference image: "
                  "identical face, hair and clothing, but in a NEW scene and a NEW location. %s. "
                  "Do not reuse the reference background or camera angle. Detailed environment, coherent lighting, "
                  "no captions, no watermark, no grid, no collage."
                  % (data.style, data.scene_number, scene_en))
    else:
        prompt = ("%s, single cinematic film still, one frame, scene %d. Consistent character appearance. %s. "
                  "Detailed environment, coherent lighting, no captions, no watermark, no grid, no collage."
                  % (data.style, data.scene_number, scene_en))
    errors = []
    if cf:
        for attempt in range(2):
            try:
                raw, ctype = cloudflare_image(prompt, width, height, seed + attempt, ref)
                return {"ok": True, "content_type": ctype, "image_base64": base64.b64encode(raw).decode("ascii"),
                        "scene_number": data.scene_number, "provider": "cloudflare", "used_reference": bool(ref)}
            except HTTPException as e:
                errors.append(str(e.detail))
                if "مركبة" in str(e.detail):
                    continue
                break
            except Exception as e:
                errors.append(str(e))
                break
    if poll and not cf:
        try:
            raw, ctype = pollinations_image(prompt, width, height, seed, ref)
            return {"ok": True, "content_type": ctype, "image_base64": base64.b64encode(raw).decode("ascii"),
                    "scene_number": data.scene_number, "provider": "pollinations", "used_reference": bool(ref)}
        except HTTPError as e:
            detail = e.read(1000).decode("utf-8", "ignore")
            if e.code == 402:
                errors.append("الرصيد سالا فمزود الصور (Pollinations).")
            elif e.code in (401, 403):
                errors.append("المفتاح ديال Pollinations ما بقاش صالح.")
            else:
                errors.append("مزود الصور رفض الطلب (%s)." % e.code)
        except HTTPException as e:
            errors.append(str(e.detail))
        except (URLError, TimeoutError):
            errors.append("انتهت مهلة الاتصال بمزود الصور.")
    raise HTTPException(status_code=502, detail="تعذر توليد الصورة. " + " / ".join(dict.fromkeys(errors)))

class ElevenLabsRequest(BaseModel):
    text: str = Field(min_length=1, max_length=5000)
    voice_id: str = Field(min_length=5, max_length=120)
    language: str = Field(default="ar-MA", max_length=20)
    rate: float = Field(default=1.0, ge=0.7, le=1.2)

@app.post("/api/tts/elevenlabs")
def elevenlabs_tts(data: ElevenLabsRequest):
    """Optional paid/limited external TTS. API key is read only from server env."""
    key = (os.getenv("ELEVENLABS_API_KEY") or "").strip()
    if not key:
        raise HTTPException(status_code=503, detail="ElevenLabs مازال ما متفعلش. زيد ELEVENLABS_API_KEY في Vercel Environment Variables.")
    payload = {
        "text": data.text,
        "model_id": "eleven_multilingual_v2",
        "voice_settings": {"stability": 0.5, "similarity_boost": 0.75, "speed": data.rate}
    }
    req = Request(
        "https://api.elevenlabs.io/v1/text-to-speech/" + quote(data.voice_id, safe=""),
        data=json.dumps(payload).encode("utf-8"),
        headers={"xi-api-key": key, "Content-Type": "application/json", "Accept": "audio/mpeg"}
    )
    try:
        with urlopen(req, timeout=60) as resp:
            audio = resp.read(12_000_000)
            content_type = (resp.headers.get("Content-Type") or "audio/mpeg").split(";")[0]
        if not audio or not content_type.startswith("audio/"):
            raise RuntimeError("invalid_audio")
        return {"ok": True, "content_type": content_type, "audio_base64": base64.b64encode(audio).decode("ascii")}
    except HTTPError as e:
        detail = e.read(1200).decode("utf-8", "ignore")
        low = detail.lower()
        if e.code in (401, 403):
            msg = "مفتاح ElevenLabs غير صالح أو ما عندوش الصلاحية المطلوبة."
        elif e.code == 404:
            msg = "Voice ID ما تلقاش. راجع Voice ID في حساب ElevenLabs."
        elif e.code == 429:
            msg = "وصلتي لحد الاستعمال أو الرصيد ديال ElevenLabs. راجع حسابك."
        else:
            msg = "ElevenLabs رفض طلب الصوت (HTTP %s)." % e.code
        raise HTTPException(status_code=502, detail=msg)
    except (URLError, TimeoutError):
        raise HTTPException(status_code=504, detail="انتهت مهلة الاتصال بخدمة الصوت. عاود المحاولة.")
    except Exception:
        raise HTTPException(status_code=502, detail="تعذر إنشاء ملف الصوت من ElevenLabs.")

# ---------- video provider: Wan 2.2 image-to-video on Hugging Face (free zeroGPU quota) ----------

HF_SPACE = os.getenv("HF_VIDEO_SPACE", "Saravutw/WAN2.2_I2V_LIGHTNING_4-8step_custom")
HF_SPACE_URL = "https://%s.hf.space" % HF_SPACE.replace("/", "-").replace(".", "-").replace("_", "-").lower()
HF_NEG = "blurry, low quality, chaotic, deformed, watermark, bad anatomy, shaky camera view point"
DEFAULT_MOTION = "natural cinematic motion, characters move, camera slowly pushes in, realistic film"

def hf_token():
    return (os.getenv("HF_TOKEN") or os.getenv("HUGGINGFACE_TOKEN") or "").strip()

class VideoStartRequest(BaseModel):
    image_base64: str = Field(min_length=100, max_length=9_000_000)
    prompt: str = Field(default="", max_length=4000)
    scene_number: int = Field(default=1, ge=1, le=100)
    duration_seconds: float = Field(default=3.5, ge=1.0, le=5.0)

def _hf_error_message(text):
    raw = str(text or "")
    low = raw.lower()
    if "zerogpu" in low or "quota" in low or "runs limit" in low:
        return "الحصة المجانية ديال التحريك سالات لليوم (Hugging Face). كتتجدد غداً على 00:00 UTC."
    if "authenticate" in low or "invalid token" in low or "401" in low or "403" in low:
        return "توكن Hugging Face ماشي صالح ولا ماشي مضبوط فإعدادات Vercel."
    if "queue" in low or "busy" in low or "too many" in low:
        return "السيرفر المجاني مشغول دابا. عاود المحاولة من بعد شوية."
    return "تعذر تحريك الصورة. عاود المحاولة، وإلا كانت الحصة سالات كتتجدد غداً."

def _hf_auth_header():
    tok = hf_token()
    return {"Authorization": "Bearer " + tok} if tok else {}

def hf_upload_image(raw):
    body, ctype = _multipart({}, [("files", "scene.jpg", "image/jpeg", raw)])
    req = Request(HF_SPACE_URL + "/gradio_api/upload", data=body,
                  headers={"Content-Type": ctype, **_hf_auth_header()})
    with urlopen(req, timeout=45) as resp:
        files = json.loads(resp.read(200_000).decode("utf-8", "ignore"))
    if not isinstance(files, list) or not files:
        raise RuntimeError("upload_failed")
    return files[0]

@app.post("/api/video/start")
def start_video(data: VideoStartRequest):
    if not hf_token():
        raise HTTPException(status_code=503,
                            detail="التحريك مازال ما متفعلش: خاص توكن Hugging Face فإعدادات Vercel.")
    raw = _decode_ref(data.image_base64)
    if not raw:
        raise HTTPException(status_code=400, detail="الصورة اللي بغيت تحرك ماشي صالحة.")
    try:
        uploaded = hf_upload_image(raw)
    except HTTPError as e:
        raise HTTPException(status_code=502, detail=_hf_error_message(e.read(400).decode("utf-8", "ignore")))
    except Exception:
        raise HTTPException(status_code=504, detail="تعذر رفع الصورة لسيرفر التحريك. عاود المحاولة.")
    motion = (data.prompt or "").strip() or DEFAULT_MOTION
    payload = {"data": [{"path": uploaded, "meta": {"_type": "gradio.FileData"}}, None, motion, 4, HF_NEG,
                        float(data.duration_seconds), 1, 1, 4200 + data.scene_number, True,
                        5, "UniPCMultistep", 3, 16, False, True]}
    req = Request(HF_SPACE_URL + "/gradio_api/call/generate_video",
                  data=json.dumps(payload).encode("utf-8"),
                  headers={"Content-Type": "application/json", **_hf_auth_header()})
    try:
        with urlopen(req, timeout=45) as resp:
            body = json.loads(resp.read(200_000).decode("utf-8", "ignore"))
    except HTTPError as e:
        raise HTTPException(status_code=502, detail=_hf_error_message(e.read(400).decode("utf-8", "ignore")))
    except (URLError, TimeoutError):
        raise HTTPException(status_code=504, detail="انتهت مهلة الاتصال بسيرفر التحريك. عاود المحاولة.")
    eid = (body or {}).get("event_id")
    if not eid:
        raise HTTPException(status_code=502, detail=_hf_error_message(json.dumps(body)[:400]))
    return {"ok": True, "event_id": eid, "space": HF_SPACE, "scene_number": data.scene_number,
            "state": "running", "message": "التحريك بدا. هاد العملية كتاخد من دقيقة حتى 3 دقايق."}

def _video_url_from(item):
    if isinstance(item, list):
        item = item[0] if item else None
    if isinstance(item, dict):
        if item.get("url"):
            return item["url"]
        if item.get("path"):
            return HF_SPACE_URL + "/gradio_api/file=" + str(item["path"])
        for key in ("video", "file", "data"):
            v = item.get(key)
            found = _video_url_from(v) if isinstance(v, (dict, list)) else ""
            if found:
                return found
    return ""

@app.get("/api/video/file")
def video_file(event_id: str):
    """Stream the finished clip from our own domain, so a phone never has to load it from the Space."""
    if not event_id:
        raise HTTPException(status_code=400, detail="ما كاينش رقم العملية.")
    url = "%s/gradio_api/call/generate_video/%s" % (HF_SPACE_URL, event_id)
    link, note = "", ""
    try:
        with urlopen(Request(url, headers=_hf_auth_header()), timeout=25) as resp:
            for raw_line in resp:
                line = raw_line.decode("utf-8", "ignore").strip()
                if line.startswith("event:"):
                    note = line.split(":", 1)[1].strip()
                    continue
                if line.startswith("data:") and note == "complete":
                    try:
                        parsed = json.loads(line.split(":", 1)[1].strip())
                    except Exception:
                        continue
                    link = _video_url_from(parsed)
    except Exception:
        link = ""
    if not link:
        raise HTTPException(status_code=404, detail="الفيديو مازال ما واجدش.")
    try:
        with urlopen(Request(link, headers=_hf_auth_header()), timeout=45) as resp:
            data = resp.read(12_000_000)
            ctype = (resp.headers.get("Content-Type") or "video/mp4").split(";")[0]
    except Exception:
        raise HTTPException(status_code=504, detail="تعذر تحميل الفيديو من السيرفر. عاود المحاولة.")
    return Response(content=data, media_type=ctype if ctype.startswith("video/") else "video/mp4",
                    headers={"Cache-Control": "no-store"})

@app.get("/api/video/status")
def video_status(event_id: str, wait_seconds: int = 20):
    if not event_id:
        raise HTTPException(status_code=400, detail="ما كاينش رقم العملية.")
    wait_seconds = max(5, min(25, wait_seconds))
    url = "%s/gradio_api/call/generate_video/%s" % (HF_SPACE_URL, event_id)
    state, result, note = "running", None, ""
    try:
        with urlopen(Request(url, headers=_hf_auth_header()), timeout=wait_seconds + 5) as resp:
            for raw_line in resp:
                line = raw_line.decode("utf-8", "ignore").strip()
                if not line:
                    continue
                if line.startswith("event:"):
                    note = line.split(":", 1)[1].strip()
                    continue
                if not line.startswith("data:"):
                    continue
                data = line.split(":", 1)[1].strip()
                if data in ("", "null"):
                    continue
                try:
                    parsed = json.loads(data)
                except Exception:
                    continue
                if isinstance(parsed, dict) and parsed.get("error"):
                    return {"ok": False, "state": "error", "message": _hf_error_message(parsed.get("error"))}
                if note == "complete" and parsed:
                    result = parsed
                    state = "done"
    except HTTPError as e:
        return {"ok": False, "state": "error", "message": _hf_error_message(e.read(400).decode("utf-8", "ignore"))}
    except (URLError, TimeoutError):
        state = "running"
    if state == "done":
        link = _video_url_from(result)
        if link:
            try:
                with urlopen(Request(link, headers=_hf_auth_header()), timeout=40) as resp:
                    data = resp.read(12_000_000)
                    ctype = (resp.headers.get("Content-Type") or "video/mp4").split(";")[0]
                if data:
                    payload = {"ok": True, "state": "done", "video_url": link,
                               "file_url": "/api/video/file?event_id=" + quote(event_id, safe=""),
                               "content_type": ctype if ctype.startswith("video/") else "video/mp4",
                               "message": "التحريك سالا. الفيديو واجد."}
                    if len(data) <= 2_500_000:
                        payload["video_base64"] = base64.b64encode(data).decode("ascii")
                    return payload
            except Exception:
                pass
            return {"ok": True, "state": "done", "video_url": link,
                    "file_url": "/api/video/file?event_id=" + quote(event_id, safe=""),
                    "message": "التحريك سالا. الفيديو واجد."}
        return {"ok": True, "state": "running", "message": "مازال كيتحرك... عاود شوف من بعد شوية."}
    return {"ok": True, "state": state, "message": "مازال كيتحرك... عاود شوف من بعد شوية."}
