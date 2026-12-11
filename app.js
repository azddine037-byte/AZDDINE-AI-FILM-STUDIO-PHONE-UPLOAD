// AZDDINE AI FILM STUDIO v3 — client
const $ = (id) => document.getElementById(id);
const on = (id, ev, fn) => { const el = $(id); if (el) el.addEventListener(ev, fn); };
const API = "/api";
let CODE = "";

// ---------- storage
const LS_CODE = ["azddine_code", "app_code", "azddine_access_code"];
function readCode() {
  const u = new URL(location.href);
  const q = u.searchParams.get("code");
  if (q) { try { localStorage.setItem("azddine_code", q); } catch (_) {} return q; }
  for (const k of LS_CODE) { const v = localStorage.getItem(k); if (v) return v; }
  return "";
}
function hfToken() { try { return localStorage.getItem("azddine_hf_token") || ""; } catch (_) { return ""; } }
function headers(json) {
  const h = {};
  if (json) h["Content-Type"] = "application/json";
  if (CODE) h["x-app-code"] = CODE;
  const t = hfToken();
  if (t) h["x-hf-token"] = t;
  return h;
}
async function api(path, body, method) {
  const r = await fetch(API + path, {
    method: method || (body ? "POST" : "GET"),
    headers: headers(!!body),
    body: body ? JSON.stringify(body) : undefined,
  });
  let d = null;
  try { d = await r.json(); } catch (_) { d = { error: "bad_response", status: r.status }; }
  if (r.status === 401) { throw new Error("ماشي مصرح."); }
  if (!r.ok) {
    const msg = d && (d.message || d.error) ? (d.message || d.error) : ("HTTP " + r.status);
    const e = new Error(msg); e.payload = d; throw e;
  }
  return d;
}
function showGate() { $("gate").classList.remove("hide"); }
function hideGate() { $("gate").classList.add("hide"); }

// ---------- project state
const PROJECT_KEY = "azddine_studio_project_v3";
const LIB_KEY = "azddine_studio_library_v3";
let P = null;
let running = false;

function blankProject() {
  return {
    id: "p" + Date.now().toString(36),
    title: "فيلم جديد", logline: "", story: "", language: "ar-MA", genre: "كوميديا",
    seconds: 120, ratio: "16:9", voiceId: "", voiceId2: "", mode: "dialogue", autoResume: false, createdAt: Date.now(),
    scenes: [],
  };
}
function saveProject() {
  try {
    const light = JSON.parse(JSON.stringify(P));
    light.scenes.forEach((s) => { delete s.stillUrl; delete s.clipUrl; delete s.voiceUrl; });
    localStorage.setItem(PROJECT_KEY, JSON.stringify(light));
  } catch (_) {}
  saveLibrary();
}
function loadProject() {
  try { const s = localStorage.getItem(PROJECT_KEY); if (s) return JSON.parse(s); } catch (_) {}
  return null;
}
function saveLibrary() {
  try {
    const lib = JSON.parse(localStorage.getItem(LIB_KEY) || "[]").filter((x) => x.id !== P.id);
    lib.unshift({ id: P.id, title: P.title, logline: P.logline, n: P.scenes.length, ts: Date.now() });
    localStorage.setItem(LIB_KEY, JSON.stringify(lib.slice(0, 40)));
  } catch (_) {}
}
function library() { try { return JSON.parse(localStorage.getItem(LIB_KEY) || "[]"); } catch (_) { return []; } }

// ---------- IndexedDB asset store
const DB_NAME = "azddine_studio_assets_v3";
function db() {
  return new Promise((res, rej) => {
    const r = indexedDB.open(DB_NAME, 1);
    r.onupgradeneeded = () => { const d = r.result; if (!d.objectStoreNames.contains("assets")) d.createObjectStore("assets", { keyPath: "k" }); };
    r.onsuccess = () => res(r.result); r.onerror = () => rej(r.error);
  });
}
async function putAsset(k, blob) {
  const d = await db();
  const buf = await blob.arrayBuffer();
  await new Promise((res, rej) => { const tx = d.transaction("assets", "readwrite"); tx.objectStore("assets").put({ k, buf, type: blob.type || "application/octet-stream", ts: Date.now() }); tx.oncomplete = res; tx.onerror = () => rej(tx.error); });
}
async function getAsset(k) {
  try {
    const d = await db();
    const row = await new Promise((res, rej) => { const tx = d.transaction("assets", "readonly"); const q = tx.objectStore("assets").get(k); q.onsuccess = () => res(q.result); q.onerror = () => rej(q.error); });
    if (!row || !row.buf) return null;
    return new Blob([row.buf], { type: row.type || "application/octet-stream" });
  } catch (_) { return null; }
}
async function delAsset(k) { try { const d = await db(); await new Promise((res) => { const tx = d.transaction("assets", "readwrite"); tx.objectStore("assets").delete(k); tx.oncomplete = res; }); } catch (_) {} }
const akey = (kind, n) => P.id + ":" + kind + ":" + n;

function log(msg) { const el = $("log"); if (el) { el.textContent += msg + "\n"; el.scrollTop = el.scrollHeight; } }
function rlog(msg) { const el = $("renderLog"); if (el) { el.textContent += msg + "\n"; el.scrollTop = el.scrollHeight; } }
function b64ToBlob(b64, mime) {
  const bin = atob(b64); const len = bin.length; const u8 = new Uint8Array(len);
  for (let i = 0; i < len; i++) u8[i] = bin.charCodeAt(i);
  return new Blob([u8], { type: mime || "application/octet-stream" });
}
function blobToB64(blob) {
  return new Promise((res, rej) => { const fr = new FileReader(); fr.onload = () => res(String(fr.result).split(",")[1]); fr.onerror = rej; fr.readAsDataURL(blob); });
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// ---------- tabs
function setTab(name) {
  ["new", "shots", "edit", "lib"].forEach((t) => $("tab-" + t).classList.toggle("hide", t !== name));
  document.querySelectorAll(".tabs button").forEach((b) => b.classList.toggle("on", b.dataset.tab === name));
  if (name === "lib") renderLibrary();
  if (name === "shots") renderScenes();
  if (name === "edit") renderDurations();
}
document.querySelectorAll(".tabs button").forEach((b) => b.addEventListener("click", () => setTab(b.dataset.tab)));

// ---------- health
async function health() {
  try {
    const d = await api("/health");
    $("ver").textContent = d.version || "3.3.0";
    $("dot").className = "dot ok";
    return d;
  } catch (e) { $("dot").className = "dot bad"; return null; }
}

// ---------- script
async function makeScenes() {
  const story = $("story").value.trim();
  $("newErr").textContent = "";
  if (story.length < 10) { $("newErr").textContent = "كتب قصة أطول شوية (10 حروف على الأقل)."; return false; }
  const d = await api("/script", {
    story, language: $("lang").value, genre: $("genre").value,
    seconds: +$("dur").value, ratio: $("ratio").value,
    mode: ($("mode") && $("mode").value) || "dialogue",
  });
  P = blankProject();
  P.title = d.title || "فيلم جديد"; P.logline = d.logline || ""; P.story = story;
  P.language = $("lang").value; P.genre = $("genre").value; P.seconds = +$("dur").value; P.ratio = $("ratio").value;
  P.mode = ($("mode") && $("mode").value) || "dialogue";
  P.scenes = (d.scenes || []).map((s) => ({ ...s, status: "todo", error: "" }));
  saveProject();
  $("filmTitle").textContent = P.title; $("filmLog").textContent = P.logline;
  $("scriptCard").classList.remove("hide");
  log(`سيناريو: ${P.scenes.length} مشهد (${d.source === "fallback" ? "تحليل محلي" : "نموذج لغوي"}) · ${P.mode === "narration" ? "رواية" : "حوار"}.`);
  if (d.provider_error) log("ملاحظة: " + d.provider_error);
  if (d.warnings && d.warnings.length) d.warnings.forEach((w) => log("تحذير: " + w));
  setTab("shots");
  return true;
}
on("makeScript", "click", async () => {
  const btn = $("makeScript"); const t = btn.textContent; btn.disabled = true; btn.textContent = "كنحوّل القصة...";
  try { await makeScenes(); }
  catch (e) { $("newErr").textContent = e.message; }
  finally { btn.disabled = false; btn.textContent = t; }
});

// ---------- library render
function renderLibrary() {
  const box = $("library"); if (!box) return;
  const rows = library();
  if (!rows.length) { box.innerHTML = '<p class="hint">ما كاين حتى فيلم محفوظ بعد.</p>'; return; }
  box.innerHTML = "";
  rows.forEach((f) => {
    const d = document.createElement("div"); d.className = "film";
    d.innerHTML = `<div style="flex:1"><b>${f.title}</b><div class="meta">${f.n} مشهد · ${new Date(f.ts).toLocaleDateString("ar-MA")}</div></div>`;
    const b = document.createElement("button"); b.className = "mini"; b.textContent = f.id === (P && P.id) ? "حالي" : "حلّ";
    b.onclick = () => { const s = localStorage.getItem(PROJECT_KEY); if (f.id === (P && P.id)) { setTab("shots"); return; } alert("الفيلم الحالي فقط قابل للتحرير دابا."); };
    d.appendChild(b); box.appendChild(d);
  });
}

// ---------- scene rendering
function statusBadge(st) {
  const map = { todo: ["todo", "ماشي مولّد"], still: ["run", "صورة جاهزة"], motion: ["run", "كنولّد الحركة"], done: ["done", "مكمّل"], credit: ["bad", "تسنّى الكريدي"], bad: ["bad", "خطأ"], run: ["run", "كيخدم"] };
  const m = map[st] || map.todo;
  return `<span class="badge ${m[0]}">${m[1]}</span>`;
}
function sceneCard(sc) {
  const wrap = document.createElement("div"); wrap.className = "scene"; wrap.dataset.n = sc.n;
  wrap.innerHTML = `
    <div class="hd"><span class="no">مشهد ${sc.n}</span><span class="st">${statusBadge(sc.status)}</span></div>
    <div class="body"></div>
    <div class="row" style="margin-top:8px">
      <button class="mini bStill">صورة</button>
      <button class="mini bClip">حركة + سنّ</button>
      <button class="mini bCopy">انسخ المطالبة</button>
      <button class="mini bCard">بطاقة نص</button>
      <button class="mini bImport">استيراد مقطع</button>
      <button class="mini bPreview">تشغيل</button>
    </div>
    <input type="file" accept="video/*" class="fClip" aria-label="استيراد مقطع" style="position:absolute;left:-9999px;width:1px;height:1px;opacity:0">
    <p class="err e"></p>`;
  const body = wrap.querySelector(".body");
  const still = document.createElement("img"); still.className = "thumb"; still.alt = "مشهد " + sc.n;
  still.src = sc.stillUrl || "";
  if (!sc.stillUrl) still.style.display = "none";
  body.appendChild(still);
  const d = document.createElement("p"); d.className = "dlg"; d.textContent = sc.dialogue ? (sc.speaker ? sc.speaker + ": " : "") + "«" + sc.dialogue + "»" : "";
  body.appendChild(d);
  const m = document.createElement("p"); m.className = "meta"; m.textContent = sc.motion || sc.image || "";
  body.appendChild(m);
  const cardTxt = document.createElement("p"); cardTxt.className = "meta cardTxt";
  cardTxt.textContent = sc.card ? "بطاقة: " + sc.card + (sc.cardSub ? " — " + sc.cardSub : "") : "";
  body.appendChild(cardTxt);
  const vid = document.createElement("video"); vid.className = "preview"; vid.controls = true; vid.playsInline = true; vid.style.display = "none";
  body.appendChild(vid);
  wrap.querySelector(".bStill").onclick = () => withBtn(wrap.querySelector(".bStill"), () => makeStill(sc, wrap));
  wrap.querySelector(".bClip").onclick = () => withBtn(wrap.querySelector(".bClip"), () => makeClip(sc, wrap));
  wrap.querySelector(".bCopy").onclick = async () => {
    const txt = `المشهد ${sc.n}\nالصورة: ${sc.image || ""}\nالحركة: ${sc.motion || ""}\nالحوار: ${sc.dialogue || ""}`;
    try { await navigator.clipboard.writeText(txt); wrap.querySelector(".e").textContent = "تنسخت المطالبة."; }
    catch (_) { wrap.querySelector(".e").textContent = txt; }
  };
  wrap.querySelector(".bCard").onclick = () => {
    const cur = sc.card || "";
    const t = window.prompt("النص اللي كيبان على الشاشة (بطاقة، بلا صوت)", cur);
    if (t === null) return;
    const curSub = sc.cardSub || "";
    const sub = window.prompt("سطر صغير تحت النص (المصدر أو الإسناد) — خليه خاوي إلى ما بغيتيش", curSub);
    if (sub === null) return;
    sc.card = t.trim(); sc.cardSub = sub.trim();
    updateScene(sc, wrap);
    const mEl = wrap.querySelector(".cardTxt");
    if (mEl) { mEl.textContent = sc.card ? "بطاقة: " + sc.card + (sc.cardSub ? " — " + sc.cardSub : "") : ""; }
  };
  wrap.querySelector(".bImport").onclick = () => wrap.querySelector(".fClip").click();
  wrap.querySelector(".fClip").onchange = async (ev) => {
    const f = ev.target.files && ev.target.files[0];
    if (!f) return;
    await putAsset(akey("clip", sc.n), f);
    sc.status = "done"; sc.error = "";
    updateScene(sc, wrap);
    log(`مشهد ${sc.n}: تم استيراد مقطع (${(f.size / 1048576).toFixed(1)} ميغا).`);
  };
  wrap.querySelector(".bPreview").onclick = async () => {
    const b = await getAsset(akey("clip", sc.n)); if (!b) { wrap.querySelector(".e").textContent = "ما كاين حتى مقطع."; return; }
    vid.src = URL.createObjectURL(b); vid.style.display = "block"; vid.play().catch(() => {});
  };
  return wrap;
}
async function withBtn(btn, fn) {
  if (running) return;
  const t = btn.textContent; btn.disabled = true; btn.textContent = "…";
  try { await fn(); } catch (e) { console.warn(e); } finally { btn.disabled = false; btn.textContent = t; }
}
function renderScenes() {
  const box = $("scenes"); if (!box) return;
  box.innerHTML = "";
  if (!P || !P.scenes.length) { box.innerHTML = '<div class="card"><p class="hint">ما كاين حتى مشهد. بدا من «فيلم جديد».</p></div>'; return; }
  $("shotCount").textContent = P.scenes.length;
  P.scenes.forEach((sc) => box.appendChild(sceneCard(sc)));
}
function updateScene(sc, wrap) {
  const st = wrap.querySelector(".st"); if (st) st.innerHTML = statusBadge(sc.status);
  const e = wrap.querySelector(".e"); if (e) e.textContent = sc.error || "";
  const img = wrap.querySelector(".thumb");
  if (img && sc.stillUrl && img.src !== sc.stillUrl) { img.src = sc.stillUrl; img.style.display = "block"; }
  saveProject();
}
function findWrap(n) { return document.querySelector('.scene[data-n="' + n + '"]'); }

const CHAR_SUFFIX = " Character continuity: keep every character's face, species, body and wardrobe identical to the reference; same world and lighting style. Cinematic film still, 16:9, high detail, no text, no watermark, no captions.";
async function makeStill(sc, wrap) {
  sc.status = "run"; updateScene(sc, wrap);
  const ratio = P.ratio === "9:16" ? { w: 720, h: 1280 } : { w: 1280, h: 720 };
  const looks = (sc.characters || []).map((c) => `${c.name}: ${c.look}`).join(". ");
  const prompt = (sc.image || sc.motion || P.title) + (looks ? ". Characters — " + looks : "") + CHAR_SUFFIX;
  const d = await api("/image", { prompt, width: ratio.w, height: ratio.h, seed: sc.n * 137 });
  const blob = b64ToBlob(d.b64, d.mime || "image/png");
  await putAsset(akey("still", sc.n), blob);
  sc.stillUrl = URL.createObjectURL(blob); sc.status = "still"; sc.error = "";
  updateScene(sc, wrap);
  return blob;
}

async function pollJob(kind, job, onTick) {
  let waited = 0;
  for (let i = 0; i < 90; i++) {
    const d = await api(`/job/${kind}/${job}?budget=45`);
    if (d.state === "done") return d;
    if (d.state === "error") {
      const detail = JSON.stringify(d.detail || d.raw || "");
      const quota = /quota|gpu|exceed|limit|token|sign in|auth/i.test(detail);
      const e = new Error(quota ? (("الكريدي المجاني ديال محرك الحركة خلص دابا." + (quotaResetText(detail) || " الحصة كترجع من بعد شي سوايع.") + " الفيلم محفوظ: غير حل الصفحة من بعد وغادي يكمّل وحدو.")) : ("المحرك رفض المهمة: " + detail.slice(0, 200)));
      e.quota = quota; e.detail = detail; throw e;
    }
    waited += 45;
    if (onTick) onTick(waited);
    if (waited > 900) throw new Error("المحرك تأخر بزاف. عاود المحاولة.");
    await sleep(1500);
  }
  throw new Error("المحرك ما جاوبش.");
}

async function makeClip(sc, wrap) {
  if (sc.card) { sc.status = "done"; sc.error = ""; updateScene(sc, wrap); return; }
  sc.status = "run"; sc.error = ""; updateScene(sc, wrap);
  let still = await getAsset(akey("still", sc.n));
  if (!still) still = await makeStill(sc, wrap);
  const stillB64 = await blobToB64(still);
  const seed = sc.n * 137 + 7;
  const narr = P.mode === "narration";
  if (narr && sc.dialogue) {
    let voice = await getAsset(akey("voice", sc.n));
    if (!voice) {
      const t = await api("/tts", { text: sc.dialogue, voice_id: P.voiceId || undefined, model_id: "eleven_multilingual_v2" });
      voice = b64ToBlob(t.b64, t.mime || "audio/mpeg");
      await putAsset(akey("voice", sc.n), voice);
    }
  }
  let job;
  if (sc.dialogue && !narr) {
    // voice first
    let voice = await getAsset(akey("voice", sc.n));
    if (!voice) {
      const t = await api("/tts", { text: sc.dialogue, voice_id: P.voiceId || undefined, model_id: "eleven_multilingual_v2" });
      voice = b64ToBlob(t.b64, t.mime || "audio/mpeg");
      await putAsset(akey("voice", sc.n), voice);
    }
    const vb64 = await blobToB64(voice);
    const sub = await api("/lipsync", {
      image_b64: stillB64, audio_b64: vb64, seed,
      prompt: "The character speaks the line naturally, expressive mouth and face, small head and shoulder movement, looking at the camera.",
      resolution: "480p",
    });
    log(`مشهد ${sc.n}: سنّ + صوت…`);
    job = await pollJob("lipsync", sub.job);
  } else {
    const sub = await api("/motion", {
      image_b64: stillB64, prompt: sc.motion || "natural continuous movement", seconds: 5, seed, kind: "motion",
    });
    log(`مشهد ${sc.n}: حركة…`);
    job = await pollJob("motion", sub.job);
  }
  const clip = b64ToBlob(job.b64, job.mime || "video/mp4");
  await putAsset(akey("clip", sc.n), clip);
  sc.clipUrl = URL.createObjectURL(clip); sc.status = "done"; sc.error = "";
  updateScene(sc, wrap);
}

async function runAll(scenes) {
  if (running) return; running = true;
  const btn = $("runAll"); if (btn) btn.disabled = true;
  let done = 0; const total = scenes.length;
  const bar = $("progBar"), txt = $("progTxt");
  for (const sc of scenes) {
    const wrap = findWrap(sc.n);
    try {
      await makeClip(sc, wrap);
      done++;
    } catch (e) {
      sc.error = e.message; sc.status = e.quota ? "credit" : "bad";
      if (wrap) updateScene(sc, wrap);
      log(`مشهد ${sc.n}: ${e.message}`);
      if (e.quota) { log("وقّفنا هنا باش ما نحرقوش الكريدي. عاود «أنتج الفيلم كامل» منين يرجع الكريدي."); break; }
    }
    if (bar) bar.style.width = Math.round((done / total) * 100) + "%";
    if (txt) txt.textContent = `${done} / ${total} مشهد مكمّل`;
    saveProject();
  }
  running = false;
  if (btn) btn.disabled = false;
  if (done === total) { log("كل المشاهد واجدة. دوز لـ «التجميع»."); setTab("edit"); }
}
on("runAll", "click", () => {
  if (!P) return;
  const todo = P.scenes.filter((s) => s.status !== "done");
  runAll(todo.length ? todo : P.scenes);
});
on("rerunAll", "click", () => { if (!P) return; runAll(P.scenes); });

// ---------- one button: story -> scenes -> clips -> MP4
function pendingScenes() { return P ? P.scenes.filter((s) => s.status !== "done") : []; }
async function produceAndRender() {
  log("2/3 · كننتج المشاهد…");
  const pend = pendingScenes();
  await runAll(pend.length ? pend : P.scenes);
  if (pendingScenes().length) {
    P.autoResume = true; saveProject();
    log("وقفنا فالنص. الفيلم محفوظ — حل الصفحة من بعد وغادي يكمّل وحدو.");
    return false;
  }
  P.autoResume = false; saveProject();
  log("3/3 · كنتجمّع الفيلم…");
  setTab("edit");
  await renderFilm();
  const a = $("dlLink");
  if (a && !a.classList.contains("hide")) { log("الفيلم واجد. حمّلو من «التجميع»."); }
  return true;
}
on("oneBtn", "click", async () => {
  if (running) return;
  const btn = $("oneBtn"); const t = btn.textContent; btn.disabled = true; btn.textContent = "كنخدم…";
  try {
    const story = $("story").value.trim();
    const mode = ($("mode") && $("mode").value) || "dialogue";
    if (!P || !P.scenes.length || P.story !== story || P.mode !== mode) {
      log("1/3 · كنحوّل القصة لمشاهد…");
      const ok = await makeScenes();
      if (!ok) return;
    }
    await produceAndRender();
  } catch (e) { log("خطأ: " + e.message); }
  finally { btn.disabled = false; btn.textContent = t; }
});
async function maybeResume() {
  if (!P || !P.autoResume) return;
  const pend = pendingScenes();
  const bar = $("resumeBar");
  if (!pend.length) { P.autoResume = false; saveProject(); return; }
  if (bar) { bar.classList.remove("hide"); bar.innerHTML = `<b>الفيلم «${P.title}»</b> نعس فالنص: باقي ${pend.length} مشهد. كنكمّل دابا وحدي…`; }
  setTab("new");
  log("كنكمّل من فين وقفنا (" + pend.length + " مشهد).");
  try { await produceAndRender(); } catch (e) { log("خطأ: " + e.message); }
}
on("packBtn", "click", async () => {
  if (!P) return;
  const lines = [`فيلم: ${P.title}`, `اللغة: ${P.language} · النوع: ${P.genre} · المدة: ${P.seconds} ثانية`, ""];
  P.scenes.forEach((sc) => {
    lines.push(`— المشهد ${sc.n} —`);
    lines.push(`الصورة: ${sc.image || ""}`);
    lines.push(`الحركة: ${sc.motion || ""}`);
    if (sc.dialogue) lines.push(`الحوار (${sc.speaker || "شخصية"}): ${sc.dialogue}`);
    lines.push("");
  });
  const txt = lines.join("\n");
  try { await navigator.clipboard.writeText(txt); log("تنسخت حزمة المطالبات كاملة (" + P.scenes.length + " مشهد)."); }
  catch (_) { log(txt.slice(0, 400)); }
  const b = new Blob([txt], { type: "text/plain;charset=utf-8" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(b); a.download = (P.title || "prompts") + ".txt"; a.click();
});
on("addScene", "click", () => {
  if (!P) return;
  const n = (P.scenes[P.scenes.length - 1]?.n || 0) + 1;
  P.scenes.push({ n, image: "", motion: "", dialogue: "", speaker: "", characters: [], status: "todo", error: "" });
  saveProject(); renderScenes();
});

// ---------- durations + render
function videoDuration(blob) {
  return new Promise((res) => {
    const v = document.createElement("video");
    v.preload = "metadata"; v.muted = true;
    const url = URL.createObjectURL(blob);
    const done = (d) => { URL.revokeObjectURL(url); res(isFinite(d) && d > 0.2 ? d : 5); };
    v.onloadedmetadata = () => done(v.duration);
    v.onerror = () => done(0);
    setTimeout(() => done(v.duration), 4000);
    v.src = url;
  });
}
function audioDuration(blob) {
  return new Promise((res) => {
    const a = document.createElement("audio");
    a.preload = "metadata";
    const url = URL.createObjectURL(blob);
    const done = (d) => { URL.revokeObjectURL(url); res(isFinite(d) && d > 0.2 ? d : 3); };
    a.onloadedmetadata = () => done(a.duration);
    a.onerror = () => done(0);
    setTimeout(() => done(a.duration), 4000);
    a.src = url;
  });
}
function quotaResetText(detail) {
  const m = String(detail || "").match(/try again in\s+(\d+):(\d+):(\d+)/i);
  if (!m) return "";
  const secs = (+m[1]) * 3600 + (+m[2]) * 60 + (+m[3]);
  const t = new Date(Date.now() + secs * 1000);
  const hh = String(t.getHours()).padStart(2, "0"), mm = String(t.getMinutes()).padStart(2, "0");
  return ` الحصة المجانية كترجع تقريباً فـ ${hh}:${mm}.`;
}
async function orderedClips() {
  const out = [];
  for (const sc of P.scenes) {
    const b = await getAsset(akey("clip", sc.n));
    if (b || sc.card) out.push({ n: sc.n, blob: b, dialogue: sc.dialogue, speaker: sc.speaker, card: sc.card || "", cardSub: sc.cardSub || "" });
  }
  return out;
}
async function renderDurations() {
  const box = $("durations"); if (!box || !P) return;
  const clips = await orderedClips();
  if (!clips.length) { box.textContent = "ما كاين حتى مقطع مولّد."; return; }
  let total = 0; const lines = [];
  for (const c of clips) { const d = await videoDuration(c.blob); total += d; lines.push(`مشهد ${c.n}: ${d.toFixed(1)} ثانية`); }
  box.innerHTML = lines.join("<br>") + `<br><b>المجموع: ${total.toFixed(1)} ثانية</b>`;
}

// ffmpeg.wasm bootstrap (proven on this project)
const FF_BASE = "https://cdn.jsdelivr.net/npm/";
let ffmpegPromise = null;
async function getFFmpeg() {
  if (!ffmpegPromise) ffmpegPromise = (async () => {
    const mod = await import(FF_BASE + "@ffmpeg/ffmpeg@0.12.10/dist/esm/index.js");
    const shim = URL.createObjectURL(new Blob(['import "' + FF_BASE + '@ffmpeg/ffmpeg@0.12.10/dist/esm/worker.js";'], { type: "text/javascript" }));
    const coreJs = await (await fetch(FF_BASE + "@ffmpeg/core@0.12.6/dist/esm/ffmpeg-core.js")).blob();
    const coreWasm = await (await fetch(FF_BASE + "@ffmpeg/core@0.12.6/dist/esm/ffmpeg-core.wasm")).blob();
    const ff = new mod.FFmpeg();
    await ff.load({
      classWorkerURL: shim,
      coreURL: URL.createObjectURL(new Blob([coreJs], { type: "text/javascript" })),
      wasmURL: URL.createObjectURL(new Blob([coreWasm], { type: "application/wasm" })),
    });
    return ff;
  })();
  try { return await ffmpegPromise; } catch (e) { ffmpegPromise = null; throw e; }
}
function subtitlePng(text, W, H) {
  const c = document.createElement("canvas"); c.width = W; c.height = H;
  const ctx = c.getContext("2d");
  const fs = Math.round(H * 0.042);
  ctx.font = "700 " + fs + "px system-ui,-apple-system,'Segoe UI',Tahoma,Arial,sans-serif";
  ctx.textAlign = "center"; ctx.textBaseline = "middle";
  const maxW = W * 0.86; const words = String(text).split(/\s+/).filter(Boolean);
  const lines = []; let cur = "";
  for (const w of words) { const t = cur ? cur + " " + w : w; if (ctx.measureText(t).width > maxW && cur) { lines.push(cur); cur = w; } else cur = t; }
  if (cur) lines.push(cur);
  const shown = lines.slice(0, 3); const lh = fs * 1.3;
  const boxH = shown.length * lh + fs * 0.7;
  const bw = Math.min(maxW + fs, W * 0.94);
  const bx = (W - bw) / 2, by = H - H * 0.09 - boxH, r = fs * 0.4;
  ctx.fillStyle = "rgba(0,0,0,0.62)";
  ctx.beginPath();
  if (ctx.roundRect) ctx.roundRect(bx, by, bw, boxH, r); else ctx.rect(bx, by, bw, boxH);
  ctx.fill();
  ctx.lineWidth = Math.max(2, fs * 0.1); ctx.strokeStyle = "rgba(0,0,0,0.85)"; ctx.fillStyle = "#fff";
  shown.forEach((ln, i) => { const y = by + fs * 0.35 + lh * (i + 0.5); ctx.strokeText(ln, W / 2, y, maxW); ctx.fillText(ln, W / 2, y, maxW); });
  return new Promise((res) => c.toBlob((b) => res(b), "image/png"));
}

function cardPng(text, sub, W, H) {
  const c = document.createElement("canvas"); c.width = W; c.height = H;
  const ctx = c.getContext("2d");
  const g = ctx.createLinearGradient(0, 0, 0, H);
  g.addColorStop(0, "#0a1714"); g.addColorStop(0.55, "#122a22"); g.addColorStop(1, "#0a1714");
  ctx.fillStyle = g; ctx.fillRect(0, 0, W, H);
  ctx.strokeStyle = "rgba(212,175,55,0.5)"; ctx.lineWidth = Math.max(2, W * 0.004);
  ctx.strokeRect(W * 0.06, H * 0.07, W * 0.88, H * 0.86);
  const fs = Math.round(W * (W > H ? 0.052 : 0.062));
  ctx.font = "700 " + fs + "px Tahoma,'Segoe UI',Arial,sans-serif";
  ctx.textAlign = "center"; ctx.textBaseline = "middle"; ctx.direction = "rtl";
  const maxW = W * 0.78;
  const words = String(text || "").split(/\s+/).filter(Boolean);
  const lines = []; let cur = "";
  for (const w of words) {
    const t = cur ? cur + " " + w : w;
    if (ctx.measureText(t).width > maxW && cur) { lines.push(cur); cur = w; } else cur = t;
  }
  if (cur) lines.push(cur);
  const lh = fs * 1.55;
  const totalH = lines.length * lh + (sub ? fs * 1.9 : 0);
  let y = H / 2 - totalH / 2 + lh / 2;
  ctx.fillStyle = "#f6efdc";
  ctx.shadowColor = "rgba(0,0,0,0.6)"; ctx.shadowBlur = fs * 0.25;
  lines.forEach((ln) => { ctx.fillText(ln, W / 2, y, maxW); y += lh; });
  if (sub) {
    ctx.shadowBlur = 0;
    const sfs = Math.round(fs * 0.62);
    ctx.font = "600 " + sfs + "px Tahoma,'Segoe UI',Arial,sans-serif";
    ctx.fillStyle = "rgba(212,175,55,0.95)";
    ctx.fillText(sub, W / 2, y + sfs * 0.7, maxW);
  }
  return new Promise((res) => c.toBlob((b) => res(b), "image/png"));
}
async function renderFilm() {
  if (!P) return;
  const btn = $("renderBtn"); btn.disabled = true;
  const bar = $("renderBar"), txt = $("renderTxt");
  const setP = (p, t) => { if (bar) bar.style.width = Math.round(p * 100) + "%"; if (txt && t) txt.textContent = t; };
  try {
    const clips = await orderedClips();
    if (!clips.length) throw new Error("ما كاين حتى مقطع. أنتج المشاهد أولاً.");
    rlog(`تجميع ${clips.length} مقطع…`);
    const W = P.ratio === "9:16" ? 720 : 1280, H = P.ratio === "9:16" ? 1280 : 720;
    const ff = await getFFmpeg();
    setP(0.05, "كنحمّل ffmpeg…");
    const names = [], durs = [];
    for (let i = 0; i < clips.length; i++) {
      const c = clips[i];
      const src = "src" + i + ".mp4", out = "n" + i + ".mp4";
      if (c.card) {
        const cvoice = P.mode === "narration" ? await getAsset(akey("voice", c.n)) : null;
        const cdur = cvoice ? await audioDuration(cvoice) : 5;
        const png = await cardPng(c.card, c.cardSub || "", W, H);
        await ff.writeFile("c" + i + ".png", new Uint8Array(await png.arrayBuffer()));
        const cargs = ["-y", "-loop", "1", "-i", "c" + i + ".png"];
        if (cvoice) {
          await ff.writeFile("a" + i + ".mp3", new Uint8Array(await cvoice.arrayBuffer()));
          cargs.push("-i", "a" + i + ".mp3");
        } else {
          cargs.push("-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo");
        }
        cargs.push("-vf", `scale=${W}:${H},setsar=1,fps=30,format=yuv420p`, "-c:v", "libx264", "-preset", "ultrafast", "-crf", "27",
          "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-ac", "2", "-t", cdur.toFixed(2), out);
        const codeC = await ff.exec(cargs);
        if (codeC !== 0) throw new Error("فشل تركيب بطاقة النص " + c.n);
        try { await ff.deleteFile("c" + i + ".png"); await ff.deleteFile("a" + i + ".mp3"); } catch (_) {}
        names.push(out); durs.push(cdur);
        setP(0.05 + 0.55 * ((i + 1) / clips.length), `تجهيز المقطع ${i + 1}/${clips.length}`);
        continue;
      }
      await ff.writeFile(src, new Uint8Array(await c.blob.arrayBuffer()));
      const voice = P.mode === "narration" ? await getAsset(akey("voice", c.n)) : null;
      if (voice) {
        const vdur = await audioDuration(voice);
        const cdur = await videoDuration(c.blob);
        const factor = Math.max(1, vdur / Math.max(0.5, cdur)).toFixed(3);
        await ff.writeFile("a" + i + ".mp3", new Uint8Array(await voice.arrayBuffer()));
        const codeN = await ff.exec(["-y", "-i", src, "-i", "a" + i + ".mp3", "-filter_complex",
          `[0:v]scale=${W}:${H}:force_original_aspect_ratio=decrease,pad=${W}:${H}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=30,setpts=PTS*${factor}[v]`,
          "-map", "[v]", "-map", "1:a", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "27", "-pix_fmt", "yuv420p",
          "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-ac", "2", "-t", vdur.toFixed(2), out]);
        if (codeN !== 0) throw new Error("فشل تركيب الصوت على المشهد " + c.n);
        try { await ff.deleteFile(src); await ff.deleteFile("a" + i + ".mp3"); } catch (_) {}
        names.push(out); durs.push(vdur);
        setP(0.05 + 0.55 * ((i + 1) / clips.length), `تجهيز المقطع ${i + 1}/${clips.length}`);
        continue;
      }
      let code = await ff.exec(["-y", "-i", src, "-vf", `scale=${W}:${H}:force_original_aspect_ratio=decrease,pad=${W}:${H}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=30`, "-c:v", "libx264", "-preset", "ultrafast", "-crf", "27", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-ac", "2", "-shortest", out]);
      if (code !== 0) {
        code = await ff.exec(["-y", "-i", src, "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-vf", `scale=${W}:${H}:force_original_aspect_ratio=decrease,pad=${W}:${H}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=30`, "-map", "0:v:0", "-map", "1:a:0", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "27", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-ac", "2", "-shortest", out]);
      }
      if (code !== 0) throw new Error("فشل تحويل المقطع " + c.n);
      try { await ff.deleteFile(src); } catch (_) {}
      names.push(out);
      durs.push(await videoDuration(c.blob));
      setP(0.05 + 0.55 * ((i + 1) / clips.length), `تجهيز المقطع ${i + 1}/${clips.length}`);
    }
    await ff.writeFile("list.txt", new TextEncoder().encode(names.map((n) => "file '" + n + "'").join("\n")));
    let code = await ff.exec(["-y", "-f", "concat", "-safe", "0", "-i", "list.txt", "-c", "copy", "-movflags", "+faststart", "film.mp4"]);
    if (code !== 0) throw new Error("فشل دمج المقاطع");
    setP(0.7, "كنزيد الترجمة…");
    let finalName = "film.mp4";
    if ($("subsMode").value !== "none") {
      const subs = [];
      let t = 0;
      for (let i = 0; i < clips.length; i++) { const c = clips[i]; if (c.dialogue && !c.card) subs.push({ text: c.dialogue, start: t, end: t + durs[i] }); t += durs[i]; }
      if (subs.length) {
        const args = ["-y", "-i", "film.mp4"];
        for (let i = 0; i < subs.length; i++) {
          const png = await subtitlePng(subs[i].text, W, H);
          const nm = "s" + i + ".png";
          await ff.writeFile(nm, new Uint8Array(await png.arrayBuffer()));
          args.push("-i", nm);
        }
        let chain = ""; let last = "0:v";
        subs.forEach((s, i) => {
          const outl = "v" + i;
          chain += `[${last}][${i + 1}:v]overlay=0:0:enable='between(t,${s.start.toFixed(2)},${s.end.toFixed(2)})'[${outl}];`;
          last = outl;
        });
        args.push("-filter_complex", chain.replace(/;$/, ""), "-map", "[" + last + "]", "-map", "0:a?", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "26", "-pix_fmt", "yuv420p", "-c:a", "copy", "-movflags", "+faststart", "final.mp4");
        code = await ff.exec(args);
        if (code !== 0) { rlog("الترجمة فشلت، كنصدّرو الفيلم بلا ترجمة."); } else finalName = "final.mp4";
      }
    }
    setP(0.95, "كنكتب الملف…");
    const data = await ff.readFile(finalName);
    const blob = new Blob([data], { type: "video/mp4" });
    const url = URL.createObjectURL(blob);
    const v = $("filmPreview"); v.src = url; v.classList.remove("hide");
    const a = $("dlLink"); a.href = url; a.download = (P.title || "film") + ".mp4"; a.classList.remove("hide"); a.style.display = "block";
    await putAsset(P.id + ":film:last", blob);
    setP(1, "الفيلم واجد: " + (blob.size / 1048576).toFixed(1) + " ميغا");
    rlog("خلص. الفيلم واجد.");
    for (const n of names) { try { await ff.deleteFile(n); } catch (_) {} }
  } catch (e) {
    rlog("خطأ: " + e.message);
    if (txt) txt.textContent = "فشل: " + e.message;
  } finally { btn.disabled = false; }
}
on("renderBtn", "click", renderFilm);

// ---------- diagnostics
async function diag() {
  const out = $("diagOut") || $("log");
  const put = (s) => { if (out) out.textContent += s + "\n"; };
  put("كنفحص…");
  try {
    const d = await api("/selftest");
    put(JSON.stringify(d, null, 1));
  } catch (e) { put("فشل الفحص: " + e.message); }
}
on("diagBtn", "click", () => { setTab("lib"); diag(); });
on("diagBtn2", "click", diag);
(function initHf() {
  const el = $("hfTok"); if (!el) return;
  const cur = hfToken();
  if (cur) { el.value = cur; $("hfState").textContent = "المفتاح محفوظ فهاد الجهاز."; }
  on("hfSave", "click", () => {
    const v = $("hfTok").value.trim();
    try { localStorage.setItem("azddine_hf_token", v); } catch (_) {}
    $("hfState").textContent = v ? "تحفظ المفتاح. محرك الحركة ولا متاح." : "تحيد المفتاح.";
  });
})();

// ---------- gate
on("gateGo", "click", async () => {
  const v = $("gateCode").value.trim();
  if (!v) return;
  CODE = v; localStorage.setItem("azddine_code", v);
  $("gateErr").textContent = "";
  const d = await health();
  if (d) { hideGate(); boot(); } else { $("gateErr").textContent = "الكود ماشي صحيح."; }
});

// ---------- boot
async function boot() {
  P = loadProject();
  if (P) {
    $("story").value = P.story || "";
    $("lang").value = P.language || "ar-MA";
    $("genre").value = P.genre || "كوميديا";
    $("dur").value = String(P.seconds || 120);
    $("ratio").value = P.ratio || "16:9";
    if ($("mode")) $("mode").value = P.mode || "dialogue";
    $("filmTitle").textContent = P.title || "فيلم جديد";
    $("filmLog").textContent = P.logline || "";
    $("scriptCard").classList.remove("hide");
    for (const sc of P.scenes) {
      const s = await getAsset(akey("still", sc.n)); if (s) sc.stillUrl = URL.createObjectURL(s);
    }
    renderScenes();
  }
  renderLibrary();
  const h = await health();
  if (h && !CODE) { /* health is public */ }
  await maybeResume();
}
(async function start() {
  CODE = readCode();
  hideGate();
  await boot();
})();
