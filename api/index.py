"""AZDDINE AI FILM STUDIO — v3 backend.

Story in -> script -> stills -> real-motion clips (HF Wan I2V) ->
voice (ElevenLabs) -> lip-sync (HF LongCat avatar) -> assembly in the browser.

Every provider is behind its own endpoint so a failure names the provider
instead of hanging the studio. Long jobs are two-phase: submit returns a job
id, the client polls until the provider finishes, so no request has to outlive
the platform's function limit.
"""

import base64
import contextvars
import hmac
from pathlib import Path
import json
import os
import re
import time
import uuid
import mimetypes
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

from fastapi import FastAPI, HTTPException, Request as FRequest
from fastapi.responses import JSONResponse, Response, HTMLResponse

APP_VERSION = "3.3.2"

_HERE = Path(__file__).resolve().parent
ROOT = _HERE.parent


def _asset(name, *dirs):
    for d in dirs:
        f = d / name
        if f.is_file():
            return f
    return ROOT / name

app = FastAPI(title="AZDDINE AI FILM STUDIO", version=APP_VERSION)

NO_STORE = "no-store, max-age=0, must-revalidate"
_CLIENT_HF = contextvars.ContextVar("client_hf", default="")


# ---------------------------------------------------------------- limits
# The studio holds no user data server-side (assets live in his browser) and
# every provider is on a free tier, so the old shared access code is no longer
# a wall between him and his own studio. Instead each IP gets a light budget.
_RATE = {}
_RATE_WINDOW = 600
_RATE_MAX = 90


def _rate_ok(req):
    try:
        ip = (req.headers.get("x-forwarded-for") or "").split(",")[0].strip() or (req.client.host if req.client else "?")
    except Exception:
        ip = "?"
    now = time.time()
    hits = [t for t in _RATE.get(ip, []) if now - t < _RATE_WINDOW]
    hits.append(now)
    _RATE[ip] = hits[-200:]
    return len(hits) <= _RATE_MAX


@app.middleware("http")
async def _gate(request: FRequest, call_next):
    path = request.url.path or ""
    _CLIENT_HF.set((request.headers.get("x-hf-token") or "").strip())
    if path.startswith("/api/") and path not in ("/api/health", "/api/ping", "/api/config", "/api/selftest"):
        if not _rate_ok(request):
            return JSONResponse(
                {"error": "rate_limited", "message": "بزاف من الطلبات. تسنّى شوية."},
                status_code=429,
                headers={"Cache-Control": NO_STORE},
            )
    resp = await call_next(request)
    if path.startswith("/api/"):
        resp.headers["Cache-Control"] = NO_STORE
    return resp


def _j(body, status=200):
    return JSONResponse(body, status_code=status, headers={"Cache-Control": NO_STORE})


# ---------------------------------------------------------------- http helpers
def _http(url, data=None, headers=None, method=None, timeout=90):
    req = Request(url, data=data, headers=headers or {}, method=method)
    try:
        with urlopen(req, timeout=timeout) as r:
            return r.status, r.read(), dict(r.headers)
    except HTTPError as e:
        return e.code, e.read(), dict(e.headers or {})
    except URLError as e:
        return 0, str(e.reason).encode(), {}


def _json_or_text(raw):
    try:
        return json.loads(raw.decode("utf-8", "replace"))
    except Exception:
        return raw.decode("utf-8", "replace")[:800]


def _b64_to_bytes(s):
    if not s:
        return b""
    if "," in s and s.strip().startswith("data:"):
        s = s.split(",", 1)[1]
    return base64.b64decode(s)


def _bytes_to_b64(b):
    return base64.b64encode(b).decode()


# ---------------------------------------------------------------- env
def _env(name):
    return (os.getenv(name) or "").strip()


CF_TOKEN = lambda: _env("CLOUDFLARE_API_TOKEN")
CF_ACCOUNT = lambda: _env("CLOUDFLARE_ACCOUNT_ID")
POLL_TOKEN = lambda: _env("POLLINATIONS_API_KEY")
HF_TOKEN = lambda: _env("HF_TOKEN")
XI_KEY = lambda: _env("ELEVENLABS_API_KEY")


# ---------------------------------------------------------------- providers: text
LANG_NAMES = {
    "ar": "Modern Standard Arabic",
    "ar-MA": "Moroccan Darija (Arabic script)",
    "fr": "French",
    "en": "English",
}


KAHF_32_44 = [
    "۞ وَاضْرِبْ لَهُمْ مَثَلًا رَجُلَيْنِ جَعَلْنَا لِأَحَدِهِمَا جَنَّتَيْنِ مِنْ أَعْنَابٍ وَحَفَفْنَاهُمَا بِنَخْلٍ وَجَعَلْنَا بَيْنَهُمَا زَرْعًا",  # 18:32
    "كِلْتَا الْجَنَّتَيْنِ آتَتْ أُكُلَهَا وَلَمْ تَظْلِمْ مِنْهُ شَيْئًا ۚ وَفَجَّرْنَا خِلَالَهُمَا نَهَرًا",  # 18:33
    "وَكَانَ لَهُ ثَمَرٌ فَقَالَ لِصَاحِبِهِ وَهُوَ يُحَاوِرُهُ أَنَا أَكْثَرُ مِنْكَ مَالًا وَأَعَزُّ نَفَرًا",  # 18:34
    "وَدَخَلَ جَنَّتَهُ وَهُوَ ظَالِمٌ لِنَفْسِهِ قَالَ مَا أَظُنُّ أَنْ تَبِيدَ هَٰذِهِ أَبَدًا",  # 18:35
    "وَمَا أَظُنُّ السَّاعَةَ قَائِمَةً وَلَئِنْ رُدِدْتُ إِلَىٰ رَبِّي لَأَجِدَنَّ خَيْرًا مِنْهَا مُنْقَلَبًا",  # 18:36
    "قَالَ لَهُ صَاحِبُهُ وَهُوَ يُحَاوِرُهُ أَكَفَرْتَ بِالَّذِي خَلَقَكَ مِنْ تُرَابٍ ثُمَّ مِنْ نُطْفَةٍ ثُمَّ سَوَّاكَ رَجُلًا",  # 18:37
    "لَٰكِنَّا هُوَ اللَّهُ رَبِّي وَلَا أُشْرِكُ بِرَبِّي أَحَدًا",  # 18:38
    "وَلَوْلَا إِذْ دَخَلْتَ جَنَّتَكَ قُلْتَ مَا شَاءَ اللَّهُ لَا قُوَّةَ إِلَّا بِاللَّهِ ۚ إِنْ تَرَنِ أَنَا أَقَلَّ مِنْكَ مَالًا وَوَلَدًا",  # 18:39
    "فَعَسَىٰ رَبِّي أَنْ يُؤْتِيَنِ خَيْرًا مِنْ جَنَّتِكَ وَيُرْسِلَ عَلَيْهَا حُسْبَانًا مِنَ السَّمَاءِ فَتُصْبِحَ صَعِيدًا زَلَقًا",  # 18:40
    "أَوْ يُصْبِحَ مَاؤُهَا غَوْرًا فَلَنْ تَسْتَطِيعَ لَهُ طَلَبًا",  # 18:41
    "وَأُحِيطَ بِثَمَرِهِ فَأَصْبَحَ يُقَلِّبُ كَفَّيْهِ عَلَىٰ مَا أَنْفَقَ فِيهَا وَهِيَ خَاوِيَةٌ عَلَىٰ عُرُوشِهَا وَيَقُولُ يَا لَيْتَنِي لَمْ أُشْرِكْ بِرَبِّي أَحَدًا",  # 18:42
    "وَلَمْ تَكُنْ لَهُ فِئَةٌ يَنْصُرُونَهُ مِنْ دُونِ اللَّهِ وَمَا كَانَ مُنْتَصِرًا",  # 18:43
    "هُنَالِكَ الْوَلَايَةُ لِلَّهِ الْحَقِّ ۚ هُوَ خَيْرٌ ثَوَابًا وَخَيْرٌ عُقْبًا",  # 18:44
]

_DIAC = re.compile(r"[\u0610-\u061A\u064B-\u065F\u0670\u06D6-\u06ED\u0640\u08F0-\u08FF]")
_AR_MAP = (("\u0671", "\u0627"), ("\u0623", "\u0627"), ("\u0625", "\u0627"), ("\u0622", "\u0627"),
           ("\u0649", "\u064A"), ("\u0626", "\u064A"), ("\u0624", "\u0648"), ("\u0629", "\u0647"))
_QURAN_GRAMS = None


def _ar_norm(s):
    s = _DIAC.sub("", s or "")
    for a, b in _AR_MAP:
        s = s.replace(a, b)
    s = re.sub(r"[^\u0621-\u064A0-9\s]", " ", s)
    return [t for t in s.split() if t]


def _quran_grams():
    global _QURAN_GRAMS
    if _QURAN_GRAMS is None:
        grams = set()
        for verse in KAHF_32_44:
            toks = _ar_norm(verse)
            for k in (3, 4):
                for i in range(len(toks) - k + 1):
                    grams.add(" ".join(toks[i:i + k]))
        _QURAN_GRAMS = grams
    return _QURAN_GRAMS


def _s(v):
    """Models sometimes return lists or dicts where a string belongs."""
    if isinstance(v, str):
        return v
    if isinstance(v, (list, tuple)):
        return " ".join(_s(x) for x in v if isinstance(x, (str, int, float)))
    if isinstance(v, dict):
        return " ".join(_s(x) for x in v.values() if isinstance(x, (str, int, float)))
    if isinstance(v, (int, float)):
        return str(v)
    return ""


def quran_hits(text):
    """Word runs of 3+ shared with al-Kahf 32-44: the voice must never speak Quran."""
    toks = _ar_norm(text)
    ref = _quran_grams()
    hits = []
    for k in (3, 4):
        for i in range(len(toks) - k + 1):
            g = " ".join(toks[i:i + k])
            if g in ref and g not in hits:
                hits.append(g)
    return hits


def _rewrite_line(line, hits):
    ask = (
        "أعد صياغة الجملة التالية بكلماتك أنت، بنفس المعنى، وبالعربية الفصحى، "
        "بدون أي لفظ أو تركيب من القرآن الكريم، وبدون نقل أو اقتباس. "
        "اكتب الجملة الجديدة فقط، بلا شرح ولا علامات تنصيص.\n"
        f"الجملة: {line}\n"
        f"تجنّب هذه الألفاظ حرفياً: {'، '.join(hits[:4])}"
    )
    out, _ = _cf_llm(ask, timeout=40)
    if not out:
        out, _ = _pollinations_llm(ask)
    out = (out or "").strip().strip('"').strip("«»").strip()
    return out if 8 <= len(out) <= 400 else ""


def _script_prompt(story, language, genre, seconds, mode="dialogue"):
    scenes = max(4, min(24, round(seconds / 5)))
    lang = LANG_NAMES.get(language, "Moroccan Darija (Arabic script)")
    return (
        "You are a professional screenwriter and film director. Turn the story below into a shot list "
        "for an AI-generated short film.\n"
        f"Spoken language for all dialogue: {lang}.\n"
        f"Genre: {genre}.\n"
        f"Total screen time target: about {seconds} seconds. Produce exactly {scenes} scenes, each about 5 seconds.\n"
        "Rules:\n"
        "- Every scene is one shot that a video model can render: one location, one continuous action.\n"
        "- 'motion' is the visual instruction in ENGLISH for an image-to-video model: describe how the "
        "characters move (walk, gesture, turn, hands, body), the camera move, and the lighting. "
        "Never ask for text or subtitles inside the image.\n"
        "- 'image' is the still-frame description in ENGLISH: the same location, characters, wardrobe and "
        "lighting as 'motion', written as a single rich prompt for a text-to-image model, cinematic, "
        "16:9, no text, no watermark.\n"
        "- 'dialogue' is the exact line spoken in this scene, written in the spoken language, or an empty "
        "string when nobody speaks.\n"
        "- 'speaker' is the character name speaking, or an empty string.\n"
        "- 'characters' lists every character visible in the scene, each with 'name' and 'look' "
        "(species/age/build, face, hair, wardrobe and colours, in English, detailed enough to redraw the "
        "same person). Reuse identical 'look' strings for the same character across all scenes.\n"
        "- Keep continuity: same characters, same wardrobe, same world, in every scene.\n"
        "- The narrator speaks in his own plain words. Never quote the Quran and never reuse Quranic "
        "wording or verse fragments, even when the story retells a Quranic parable: describe the same "
        "events in ordinary modern standard Arabic.\n"
        + (
            "- This film is NARRATED: nobody speaks on screen. EVERY scene that is not a card MUST have a "
            "non-empty 'dialogue': the narrator's sentence for that scene, in the spoken language, "
            "natural spoken rhythm, about 5 seconds of speech, and 'speaker' is always 'الراوي'. "
            "A narrated scene with an empty 'dialogue' is a mistake.\n"
            "- In 'motion', keep every character's mouth closed or busy with action: no talking gestures, "
            "no lip movement, nobody addressing the camera.\n"
            if mode == "narration"
            else ""
        )
        + (
            "- A line in the story that starts with [بطاقة] is ON-SCREEN TEXT, never speech. Put one "
            "scene at that point in the story with 'card' = the exact Arabic text after [بطاقة] copied "
            "verbatim (never translate, reword or shorten it), 'cardSub' = the attribution after a dash "
            "if the line has one, 'dialogue' empty, 'speaker' empty, and 'image'/'motion' describing a "
            "quiet atmospheric shot of the place or object, nobody speaking.\n"
            "If the story has no [بطاقة] line, every scene has an empty 'card'.\n"
        )
        + "Return ONLY minified JSON, no markdown, in this exact shape:\n"
        '{"title":"...","logline":"...","scenes":[{"n":1,"image":"...","motion":"...","dialogue":"...",'
        '"speaker":"...","card":"...","cardSub":"...","characters":[{"name":"...","look":"..."}]}]}\n'
        f"STORY:\n{story}"
    )


def _cf_llm(prompt, timeout=60):
    tok, acct = CF_TOKEN(), CF_ACCOUNT()
    if not tok or not acct:
        return None, "cloudflare_not_configured"
    url = f"https://api.cloudflare.com/client/v4/accounts/{acct}/ai/run/@cf/meta/llama-3.1-8b-instruct"
    body = json.dumps({"messages": [{"role": "user", "content": prompt}], "max_tokens": 2400}).encode()
    st, raw, _ = _http(url, body, {"Authorization": f"Bearer {tok}", "Content-Type": "application/json"}, timeout=timeout)
    if st != 200:
        return None, f"cloudflare_llm_{st}: {_json_or_text(raw)[:200] if isinstance(_json_or_text(raw), str) else _json_or_text(raw)}"
    d = _json_or_text(raw)
    try:
        return d["result"]["response"], None
    except Exception:
        return None, "cloudflare_llm_bad_shape"


def _pollinations_llm(prompt, timeout=90):
    key = POLL_TOKEN()
    if not key:
        return None, "pollinations_not_configured"
    body = json.dumps(
        {
            "model": "openai/gpt-5.4-nano",
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.7,
        }
    ).encode()
    st, raw, _ = _http(
        "https://gen.pollinations.ai/v1/chat/completions",
        body,
        {"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        timeout=timeout,
    )
    if st != 200:
        d = _json_or_text(raw)
        return None, f"pollinations_llm_{st}: {str(d)[:200]}"
    d = _json_or_text(raw)
    try:
        return d["choices"][0]["message"]["content"], None
    except Exception:
        return None, "pollinations_llm_bad_shape"


def _extract_json(text):
    if not text:
        return None
    if isinstance(text, dict):
        return text
    if isinstance(text, list):
        return {"scenes": text}
    if not isinstance(text, str):
        return None
    t = text.strip()
    t = re.sub(r"^```(?:json)?|```$", "", t, flags=re.M).strip()
    i, j = t.find("{"), t.rfind("}")
    if i < 0 or j <= i:
        return None
    try:
        return json.loads(t[i : j + 1])
    except Exception:
        return None


def _fallback_script(story, seconds):
    """Deterministic shot list when the language model is unavailable."""
    sentences = [s.strip() for s in re.split(r"(?<=[.!?؟\n])\s+", story) if s.strip()]
    if not sentences:
        sentences = [story.strip() or "مشهد افتتاحي"]
    n = max(4, min(24, round(seconds / 5)))
    scenes = []
    for k in range(n):
        s = sentences[k % len(sentences)]
        scenes.append(
            {
                "n": k + 1,
                "image": f"cinematic film still, 16:9, natural lighting, detailed environment, {s}",
                "motion": f"continuous shot, the characters act out this moment: {s}. Natural body movement, hands and head move, camera slowly pushes in, realistic motion.",
                "dialogue": "",
                "speaker": "",
                "characters": [],
            }
        )
    return {"title": (sentences[0][:60] or "فيلم"), "logline": story[:180], "scenes": scenes}


@app.post("/api/script")
async def api_script(req: FRequest):
    body = await req.json()
    try:
        return await _script_impl(body)
    except Exception:
        import traceback
        tb = traceback.format_exc()
        return _j({"error": "script_failed", "message": "ما قدرناش نكتبو السيناريو. عاود المحاولة.", "detail": tb[-1200:]}, 500)


async def _script_impl(body):
    story = (body.get("story") or "").strip()
    if len(story) < 8:
        return _j({"error": "story_too_short", "message": "كتب قصة أطول شوية."}, 400)
    language = body.get("language") or "ar-MA"
    genre = body.get("genre") or "دراما"
    seconds = int(body.get("seconds") or 60)
    mode = body.get("mode") or "dialogue"
    prompt = _script_prompt(story, language, genre, seconds, mode)
    text, err = _cf_llm(prompt)
    data = _extract_json(text) if text else None
    source = "llm"
    if not data:
        text2, err2 = _pollinations_llm(prompt)
        data = _extract_json(text2) if text2 else None
        if data:
            source = "llm_pollinations"
            err = None
        else:
            err = (err or "") + " | " + (err2 or "")
    if not data or not data.get("scenes"):
        data = _fallback_script(story, seconds)
        source = "fallback"
        err = err or "llm_empty"
    # on-screen text cards: the exact text always comes from the story line, never from the model
    card_lines = []
    for raw in story.splitlines():
        line = raw.strip()
        if line.startswith("[بطاقة]"):
            body = line[len("[بطاقة]"):].strip()
            if not body:
                continue
            sub = ""
            for sep in (" — ", " – ", " - ", "|"):
                if sep in body:
                    body, sub = body.split(sep, 1)
                    body, sub = body.strip(), sub.strip()
                    break
            card_lines.append({"card": body, "cardSub": sub})

    scenes = []
    for i, sc in enumerate(data.get("scenes") or []):
        MARKS = "\u200e\u200f\u202a\u202b\u202c\ufeff"
        dlg = _s(sc.get("dialogue")).strip().strip(MARKS).strip()
        spk = _s(sc.get("speaker")).strip().strip(MARKS).strip()
        cut = dlg.find(":")
        if 0 < cut <= 14 and dlg[:cut].strip().strip(MARKS).strip() in {spk, "الراوي", "الراوية", "المعلق"}:
            dlg = dlg[cut + 1:].strip().strip(MARKS).strip()
        scenes.append(
            {
                "n": int(sc.get("n") or i + 1) if str(sc.get("n") or i + 1).strip().isdigit() else i + 1,
                "image": _s(sc.get("image")).strip(),
                "motion": _s(sc.get("motion")).strip(),
                "dialogue": dlg,
                "speaker": spk,
                "card": _s(sc.get("card")).strip(),
                "cardSub": _s(sc.get("cardSub")).strip(),
                "characters": sc.get("characters") or [],
            }
        )
    # ---- deterministic assembly: length, narration order, card placement
    target = max(4, min(24, round(seconds / 5)))
    story_no_cards = "\n".join(l for l in story.splitlines() if not l.strip().startswith("[بطاقة]"))

    noncards = [s for s in scenes if not s.get("card")]
    if len(noncards) > target:
        noncards = noncards[:target]
    n = len(noncards)

    def split_chunks(text, want):
        """Split the story into exactly `want` ordered pieces, so the narrator never reorders it."""
        parts = []
        for sent in re.split(r"(?<=[.!؟])\s+|\n+", text):
            sent = sent.strip()
            if not sent:
                continue
            for piece in re.split(r"(?<=[،؛:])\s+", sent):
                piece = piece.strip(" ،؛:.")
                if len(piece.split()) >= 3:
                    parts.append(piece)
        if not parts:
            return []
        while len(parts) > want:
            idx = min(range(len(parts)), key=lambda i: len(parts[i].split()))
            j = idx + 1 if idx + 1 < len(parts) else idx - 1
            a, b = (idx, j) if j > idx else (j, idx)
            parts[a:a + 2] = [parts[a] + "، " + parts[b]]
        while len(parts) < want:
            idx = max(range(len(parts)), key=lambda i: len(parts[i].split()))
            words = parts[idx].split()
            half = max(1, len(words) // 2)
            parts[idx:idx + 1] = [" ".join(words[:half]), " ".join(words[half:])]
        return parts[:want]

    covered = sum(1 for s in noncards if (s.get("dialogue") or "").strip())
    if n and (covered < 0.6 * n or mode == "narration"):
        chunks = split_chunks(story_no_cards, n)
        if chunks and len(chunks) == n:
            for s, line in zip(noncards, chunks):
                s["dialogue"] = line
                s["speaker"] = "الراوي"

    # cards keep the exact story text and land where the story puts them
    if card_lines:
        for cl in card_lines:
            pos = story.find(cl["card"])
            cl["frac"] = (pos / max(1, len(story))) if pos >= 0 else 1.0
        for cl in sorted(card_lines, key=lambda c: c["frac"], reverse=True):
            noncards.insert(min(n, max(0, round(cl["frac"] * n))), {
                "n": 0, "image": "", "motion": "", "dialogue": "", "speaker": "",
                "card": cl["card"], "cardSub": cl["cardSub"], "characters": [],
            })
        scenes = noncards
    else:
        scenes = noncards
    for i, s in enumerate(scenes):
        s["n"] = i + 1
        s.setdefault("card", "")
        s.setdefault("cardSub", "")

    warnings = []
    rewrites = 0
    for s in scenes:
        if s.get("card") or not s.get("dialogue"):
            continue
        hits = quran_hits(s["dialogue"])
        if not hits:
            continue
        fixed = ""
        if rewrites < 3:
            rewrites += 1
            fixed = _rewrite_line(s["dialogue"], hits)
        if fixed and not quran_hits(fixed):
            s["dialogue"] = fixed
        else:
            warnings.append("مشهد %d: تحيّد الصوت باش ما يتلاوةش لفظ قرآني." % s["n"])
            s["dialogue"] = ""

    return _j(
        {
            "title": data.get("title") or "فيلم جديد",
            "logline": data.get("logline") or "",
            "scenes": scenes,
            "source": source,
            "provider_error": err,
            "language": language,
            "mode": mode,
            "warnings": warnings,
            "version": APP_VERSION,
        }
    )


# ---------------------------------------------------------------- providers: image
def _cf_image(prompt, width=1280, height=720, seed=None, timeout=90):
    tok, acct = CF_TOKEN(), CF_ACCOUNT()
    if not tok or not acct:
        return None, "cloudflare_not_configured"
    url = f"https://api.cloudflare.com/client/v4/accounts/{acct}/ai/run/@cf/black-forest-labs/flux-1-schnell"
    payload = {"prompt": prompt, "steps": 6}
    if seed is not None:
        payload["seed"] = int(seed) % 1000000
    st, raw, _ = _http(url, json.dumps(payload).encode(), {"Authorization": f"Bearer {tok}", "Content-Type": "application/json"}, timeout=timeout)
    if st != 200:
        return None, f"cloudflare_image_{st}"
    d = _json_or_text(raw)
    try:
        b64 = d["result"]["image"]
        return _b64_to_bytes(b64), None
    except Exception:
        return None, "cloudflare_image_bad_shape"


def _pollinations_image(prompt, width=1280, height=720, seed=None, timeout=90):
    q = {"width": width, "height": height, "nologo": "true", "model": "flux"}
    if seed is not None:
        q["seed"] = int(seed) % 1000000
    url = "https://image.pollinations.ai/prompt/" + quote(prompt[:900]) + "?" + urlencode(q)
    headers = {}
    if POLL_TOKEN():
        headers["Authorization"] = f"Bearer {POLL_TOKEN()}"
    st, raw, hdrs = _http(url, headers=headers, timeout=timeout)
    if st != 200 or len(raw) < 5000:
        return None, f"pollinations_{st}"
    return raw, None


@app.post("/api/image")
async def api_image(req: FRequest):
    body = await req.json()
    prompt = (body.get("prompt") or "").strip()
    if not prompt:
        return _j({"error": "empty_prompt"}, 400)
    w = int(body.get("width") or 1280)
    h = int(body.get("height") or 720)
    seed = body.get("seed")
    errs = []
    for fn, name in ((_cf_image, "cloudflare"), (_pollinations_image, "pollinations")):
        data, err = fn(prompt, w, h, seed)
        if data:
            return _j({"provider": name, "b64": _bytes_to_b64(data), "mime": "image/png"})
        errs.append(f"{name}: {err}")
    return _j({"error": "image_failed", "message": "ما قدرناش نولّدو الصورة.", "detail": errs}, 502)


# ---------------------------------------------------------------- providers: video
POLL_BASE = "https://gen.pollinations.ai"
VIDEO_MODELS = [
    "google/veo-3.1-fast",
    "bytedance/seedance-2.5-fast",
    "kwaivgi/kling-v4.0-flash",
    "alibaba/wan-3.0",
    "lightricks/ltx-2.5-fast",
]


def _poll_image_url(prompt, seed=1, width=1280, height=720):
    q = urlencode({"model": "flux", "width": width, "height": height, "seed": int(seed) % 100000, "nologo": "true"})
    return f"{POLL_BASE}/image/{quote(prompt[:900])}?{q}"


@app.get("/api/video/models")
async def api_video_models():
    key = POLL_TOKEN()
    if not key:
        return _j({"models": VIDEO_MODELS, "provider": "fallback", "error": "no_key"})
    st, raw, _ = _http(f"{POLL_BASE}/video/models", headers={"Authorization": f"Bearer {key}"}, timeout=30)
    if st != 200:
        return _j({"models": VIDEO_MODELS, "provider": "fallback", "error": f"pollinations_{st}"})
    return _j({"models": _json_or_text(raw), "provider": "pollinations"})


@app.post("/api/video")
async def api_video(req: FRequest):
    body = await req.json()
    prompt = (body.get("prompt") or "").strip()
    if not prompt:
        return _j({"error": "empty_prompt"}, 400)
    key = POLL_TOKEN()
    if not key:
        return _j({"error": "pollinations_not_configured"}, 500)
    model = body.get("model") or "google/veo-3.1-fast"
    q = {
        "model": model,
        "duration": int(body.get("duration") or 8),
        "aspectRatio": body.get("aspect") or "16:9",
        "resolution": body.get("resolution") or "720p",
        "seed": int(body.get("seed") or 1) % 1000000,
    }
    if body.get("audio"):
        q["audio"] = "true"
    img = (body.get("image_url") or "").strip()
    if not img and body.get("image_prompt"):
        img = _poll_image_url(body["image_prompt"], q["seed"], 1280, 720)
    if img:
        q["image"] = img
    url = f"{POLL_BASE}/video/{quote(prompt[:900])}?" + urlencode(q)
    st, raw, hdrs = _http(url, headers={"Authorization": f"Bearer {key}", "Accept": "video/mp4"}, timeout=290)
    if st != 200:
        detail = _json_or_text(raw)
        return _j(
            {
                "error": "video_failed",
                "status": st,
                "message": "محرك الفيديو رفض الطلب.",
                "detail": detail if isinstance(detail, str) else json.dumps(detail)[:500],
                "model": model,
            },
            502,
        )
    if len(raw) < 20000:
        return _j({"error": "video_too_small", "bytes": len(raw)}, 502)
    link = hdrs.get("Link") or hdrs.get("link") or ""
    return _j({"b64": _bytes_to_b64(raw), "mime": "video/mp4", "model": model, "link": link, "bytes": len(raw)})


# ---------------------------------------------------------------- providers: voice
XI_BASE = "https://api.elevenlabs.io/v1"
DEFAULT_VOICES = [
    {"id": "pNInz6obpgDQGcFmaJgB", "name": "Adam (multilingual, male)"},
    {"id": "21m00Tcm4TlvDq8ikWAM", "name": "Rachel (multilingual, female)"},
    {"id": "EXAVITQu4vr4xnSDxMaL", "name": "Sarah (multilingual, female)"},
    {"id": "onwK4e9ZLuTAKqWW03F9", "name": "Daniel (multilingual, male)"},
]


@app.post("/api/clone")
async def api_clone(req: FRequest):
    """Instant voice clone from a sample. The key never leaves the server."""
    body = await req.json()
    audio = _b64_to_bytes(body.get("audio_b64") or "")
    name = _s(body.get("name")).strip()[:60] or "صوتي"
    if len(audio) < 15000:
        return _j({"error": "sample_too_small", "message": "العينة قصيرة بزاف. سجّل 60 ثانية على الأقل."}, 400)
    key = XI_KEY()
    if not key:
        return _j({"error": "elevenlabs_not_configured", "message": "مفتاح الصوت ما كاينش."}, 500)
    boundary = "----studio" + uuid.uuid4().hex
    def _part(field, value):
        return (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field}\"\r\n\r\n{value}\r\n").encode()
    payload = b""
    payload += _part("name", name)
    payload += _part("description", "voice clone created by AZDDINE AI FILM STUDIO")
    payload += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"files\"; filename=\"sample.mp3\"\r\n"
                "Content-Type: audio/mpeg\r\n\r\n").encode() + audio + b"\r\n"
    payload += f"--{boundary}--\r\n".encode()
    st, raw, _ = _http(
        f"{XI_BASE}/voices/add",
        payload,
        {"xi-api-key": key, "Content-Type": f"multipart/form-data; boundary={boundary}"},
        timeout=120,
    )
    if st != 200:
        return _j({"error": "clone_failed", "message": "ما قدرناش ننسخو الصوت.", "detail": _json_or_text(raw)}, 502)
    d = _json_or_text(raw)
    vid = d.get("voice_id") if isinstance(d, dict) else None
    return _j({"voice_id": vid, "name": name, "provider": "elevenlabs", "bytes": len(audio)})


@app.get("/api/voices")
async def api_voices():
    key = XI_KEY()
    if not key:
        return _j({"voices": DEFAULT_VOICES, "provider": "fallback", "error": "elevenlabs_not_configured"})
    st, raw, _ = _http(f"{XI_BASE}/voices", headers={"xi-api-key": key}, timeout=30)
    if st != 200:
        return _j({"voices": DEFAULT_VOICES, "provider": "fallback", "error": f"elevenlabs_{st}"})
    d = _json_or_text(raw)
    out = []
    for v in (d.get("voices") or [])[:60]:
        out.append({"id": v.get("voice_id"), "name": v.get("name") or "voice", "labels": v.get("labels") or {}})
    return _j({"voices": out or DEFAULT_VOICES, "provider": "elevenlabs"})


@app.post("/api/tts")
async def api_tts(req: FRequest):
    body = await req.json()
    text = (body.get("text") or "").strip()
    if not text:
        return _j({"error": "empty_text"}, 400)
    key = XI_KEY()
    if not key:
        return _j({"error": "elevenlabs_not_configured", "message": "مفتاح الصوت ما كاينش."}, 500)
    voice = body.get("voice_id") or DEFAULT_VOICES[0]["id"]
    model = body.get("model_id") or "eleven_multilingual_v2"
    payload = {
        "text": text[:2000],
        "model_id": model,
        "voice_settings": {"stability": 0.4, "similarity_boost": 0.75, "style": 0.25, "use_speaker_boost": True},
    }
    st, raw, _ = _http(
        f"{XI_BASE}/text-to-speech/{voice}?output_format=mp3_44100_128",
        json.dumps(payload).encode(),
        {"xi-api-key": key, "Content-Type": "application/json", "Accept": "audio/mpeg"},
        timeout=120,
    )
    if st != 200:
        return _j({"error": "tts_failed", "message": "توليد الصوت فشل.", "detail": _json_or_text(raw)}, 502)
    return _j({"b64": _bytes_to_b64(raw), "mime": "audio/mpeg", "provider": "elevenlabs"})


# ---------------------------------------------------------------- HF gradio
HF_SPACES = {
    "motion": {
        "space": "saravutw-wan2-2-i2v-lightning-4-8step-custom",
        "fn": "generate_video",
        "label": "Wan 2.2 image-to-video",
    },
    "motion2": {
        "space": "ast-1320-wan2-2-14b-image-to-video-lightning",
        "fn": "generate_video",
        "label": "Wan 2.2 Lightning (backup)",
    },
    "lipsync": {
        "space": "victor-longcat-video-avatar-1-6",
        "fn": "generate",
        "label": "LongCat avatar lip-sync",
    },
}


def _hf_token():
    """A token the studio owner pasted into the app wins over the server env."""
    client = (_CLIENT_HF.get() or "").strip()
    return client or HF_TOKEN()


def _hf_headers(extra=None):
    h = dict(extra or {})
    tok = _hf_token()
    if tok:
        h["Authorization"] = f"Bearer {tok}"
    return h


def _hf_upload(space, filename, data, mime=None):
    boundary = "----studio" + uuid.uuid4().hex
    ctype = mime or mimetypes.guess_type(filename)[0] or "application/octet-stream"
    body = (
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"files\"; filename=\"{filename}\"\r\n"
        f"Content-Type: {ctype}\r\n\r\n"
    ).encode() + data + b"\r\n" + f"--{boundary}--\r\n".encode()
    url = f"https://{space}.hf.space/gradio_api/upload?upload_id=" + uuid.uuid4().hex
    st, raw, _ = _http(url, body, _hf_headers({"Content-Type": f"multipart/form-data; boundary={boundary}"}), timeout=120)
    if st != 200:
        raise RuntimeError(f"hf_upload_{st}: {_json_or_text(raw)}")
    d = _json_or_text(raw)
    return d[0] if isinstance(d, list) else d


def _hf_submit(kind, data):
    cfg = HF_SPACES[kind]
    url = f"https://{cfg['space']}.hf.space/gradio_api/call/{cfg['fn']}"
    st, raw, _ = _http(url, json.dumps({"data": data}).encode(), _hf_headers({"Content-Type": "application/json"}), timeout=90)
    if st != 200:
        raise RuntimeError(f"hf_submit_{st}: {_json_or_text(raw)}")
    d = _json_or_text(raw)
    if not isinstance(d, dict) or not d.get("event_id"):
        raise RuntimeError(f"hf_submit_shape: {d}")
    return d["event_id"]


def _hf_stream(kind, event_id, budget=50):
    """Read the SSE stream for at most `budget` seconds. Returns (state, payload)."""
    cfg = HF_SPACES[kind]
    url = f"https://{cfg['space']}.hf.space/gradio_api/call/{cfg['fn']}/{event_id}"
    req = Request(url, headers=_hf_headers({"Accept": "text/event-stream"}))
    deadline = time.time() + budget
    events = []
    try:
        with urlopen(req, timeout=budget + 15) as r:
            for raw in r:
                if time.time() > deadline:
                    return "pending", {"events": events}
                line = raw.decode("utf-8", "replace").strip()
                if not line:
                    continue
                if line.startswith("event:"):
                    events.append(line[6:].strip())
                elif line.startswith("data:"):
                    payload = line[5:].strip()
                    ev = events[-1] if events else ""
                    if ev == "error":
                        return "error", {"detail": payload[:400]}
                    if ev == "complete":
                        return "done", {"data": _json_or_text(payload.encode())}
                    if payload and payload not in ("null", "None"):
                        events.append(payload[:200])
        return "pending", {"events": events[-6:]}
    except Exception as e:
        return "pending", {"error": str(e)[:200]}


def _find_file(node):
    if isinstance(node, dict):
        if node.get("url") or (node.get("path") and node.get("meta")):
            return node.get("url") or node.get("path")
        for v in node.values():
            r = _find_file(v)
            if r:
                return r
    if isinstance(node, list):
        for v in node:
            r = _find_file(v)
            if r:
                return r
    return None


@app.post("/api/motion")
async def api_motion(req: FRequest):
    body = await req.json()
    img = _b64_to_bytes(body.get("image_b64") or "")
    if len(img) < 1000:
        return _j({"error": "image_missing", "message": "خاص صورة البداية."}, 400)
    kind = body.get("kind") or "motion"
    if kind not in ("motion", "motion2"):
        kind = "motion"
    prompt = (body.get("prompt") or "").strip() or "natural continuous movement, cinematic"
    seconds = float(body.get("seconds") or 5)
    seed = int(body.get("seed") or 42)
    try:
        path = _hf_upload(HF_SPACES[kind]["space"], "frame.png", img, "image/png")
        data = [
            {"path": path, "meta": {"_type": "gradio.FileData"}},
            None,
            prompt,
            4,
            "blurry, low quality, deformed, watermark, bad anatomy, static",
            float(seconds),
            1.0,
            1.0,
            int(seed),
            False,
            5,
            "UniPCMultistep",
            3.0,
            32,
            False,
            True,
        ]
        job = _hf_submit(kind, data)
    except Exception as e:
        return _j({"error": "motion_submit_failed", "message": "محرك الحركة ما قبلش الطلب.", "detail": str(e)[:400]}, 502)
    return _j({"kind": kind, "job": job, "provider": HF_SPACES[kind]["label"]})


@app.post("/api/lipsync")
async def api_lipsync(req: FRequest):
    body = await req.json()
    img = _b64_to_bytes(body.get("image_b64") or "")
    aud = _b64_to_bytes(body.get("audio_b64") or "")
    if len(img) < 1000 or len(aud) < 1000:
        return _j({"error": "inputs_missing", "message": "خاص صورة وصوت."}, 400)
    prompt = (body.get("prompt") or "The character speaks expressively, looking at the camera.").strip()
    res = body.get("resolution") or "480p"
    seed = int(body.get("seed") or 42)
    try:
        ip = _hf_upload(HF_SPACES["lipsync"]["space"], "face.png", img, "image/png")
        ap = _hf_upload(HF_SPACES["lipsync"]["space"], "line.mp3", aud, "audio/mpeg")
        data = [
            {"path": ip, "meta": {"_type": "gradio.FileData"}},
            {"path": ap, "meta": {"_type": "gradio.FileData"}},
            prompt,
            res,
            seed,
            "Clean speech (fast)",
            "DBCache faster",
        ]
        job = _hf_submit("lipsync", data)
    except Exception as e:
        return _j({"error": "lipsync_submit_failed", "message": "محرك السنّ ما قبلش الطلب.", "detail": str(e)[:400]}, 502)
    return _j({"kind": "lipsync", "job": job, "provider": HF_SPACES["lipsync"]["label"]})


@app.get("/api/job/{kind}/{job_id}")
async def api_job(kind: str, job_id: str, budget: int = 50):
    if kind not in HF_SPACES:
        return _j({"error": "unknown_kind"}, 400)
    state, payload = _hf_stream(kind, job_id, budget=max(10, min(120, budget)))
    if state == "error":
        # Gradio reports most handler failures as a bare null; one retry usually
        # surfaces the real text (quota, queue, model error).
        state2, payload2 = _hf_stream(kind, job_id, budget=25)
        if state2 == "done":
            state, payload = state2, payload2
        else:
            detail = (payload or {}).get("detail")
            if not detail or detail in ("null", "None"):
                detail = (
                    "محرك الحركة المجاني ديال Hugging Face رفض المهمة بلا تفصيل. "
                    "غالبا الكريدي المجاني ديال GPU خلص لليوم، وكيرجع بعد 24 ساعة. "
                    "جرّب من بعد، ولا استورد مقطع من Flow."
                )
            return _j({"state": "error", "detail": detail})
    if state != "done":
        return _j({"state": state, "detail": payload})
    url = _find_file(payload.get("data"))
    if not url:
        return _j({"state": "error", "detail": "no_file_in_result", "raw": str(payload)[:300]})
    full = url if url.startswith("http") else f"https://{HF_SPACES[kind]['space']}.hf.space/gradio_api/file={url}"
    st, raw, _ = _http(full, headers=_hf_headers(), timeout=180)
    if st != 200 or len(raw) < 1000:
        return _j({"state": "error", "detail": f"download_{st}"})
    return _j({"state": "done", "mime": "video/mp4", "b64": _bytes_to_b64(raw), "provider": HF_SPACES[kind]["label"]})


# ---------------------------------------------------------------- diagnostics
@app.get("/api/health")
async def api_health():
    return _j({"ok": True, "version": APP_VERSION, "ts": int(time.time())})


@app.get("/api/ping")
async def api_ping():
    return _j({"ok": True, "version": APP_VERSION})


@app.get("/api/config")
async def api_config():
    return _j(
        {
            "version": APP_VERSION,
            "keys": {
                "cloudflare": bool(CF_TOKEN() and CF_ACCOUNT()),
                "pollinations": bool(POLL_TOKEN()),
                "huggingface": bool(_hf_token()),
                "elevenlabs": bool(XI_KEY()),
            },
            "languages": list(LANG_NAMES.keys()),
        }
    )


@app.get("/api/selftest")
async def api_selftest():
    """Report each provider's real state with its own error text."""
    out = {"version": APP_VERSION, "keys": {}, "providers": {}}
    out["keys"] = {
        "cloudflare": bool(CF_TOKEN() and CF_ACCOUNT()),
        "pollinations": bool(POLL_TOKEN()),
        "huggingface": bool(HF_TOKEN()),
        "elevenlabs": bool(XI_KEY()),
    }
    img, err = _cf_image("a red apple on a table, cinematic", 512, 288)
    out["providers"]["image_cloudflare"] = {"ok": bool(img), "error": err, "bytes": len(img or b"")}
    if not img:
        img, err = _pollinations_image("a red apple on a table, cinematic", 512, 288)
        out["providers"]["image_pollinations"] = {"ok": bool(img), "error": err, "bytes": len(img or b"")}
    if HF_TOKEN():
        st, raw, _ = _http("https://huggingface.co/api/whoami-v2", headers=_hf_headers(), timeout=20)
        out["providers"]["hf_token"] = {"ok": st == 200, "status": st, "detail": (_json_or_text(raw) if st != 200 else "ok")}
    if XI_KEY():
        st, raw, _ = _http(f"{XI_BASE}/user/subscription", headers={"xi-api-key": XI_KEY()}, timeout=20)
        out["providers"]["elevenlabs"] = {"ok": st == 200, "status": st, "detail": (_json_or_text(raw) if st != 200 else "ok")}
    return _j(out)


# ---------------------------------------------------------------- page
@app.get("/")
async def page():
    f = _asset("index.html", _HERE, ROOT)
    return HTMLResponse(f.read_text(encoding="utf-8"), headers={"Cache-Control": NO_STORE})


@app.get("/app.js")
async def appjs():
    f = _asset("app.js", _HERE, ROOT)
    return Response(f.read_text(encoding="utf-8"), media_type="application/javascript", headers={"Cache-Control": NO_STORE})
