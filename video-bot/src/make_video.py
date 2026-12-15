"""Script JSON -> 1080x1350 MP4.
Daily-rotating TEMPLATES (colors + layout), AI images with Ken Burns motion, scene transitions,
Nepali voice (Gemini -> gTTS -> edge fallback), Roman subtitles."""
import argparse, asyncio, base64, datetime, io, json, os, random, subprocess, sys, tempfile, time
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter

W, H, FPS = 1080, 1350, 30
HANDLE = os.getenv("PAGE_HANDLE", "@ilovechitwan")
ENGINE = os.getenv("TTS_ENGINE", "gemini")  # gemini -> gtts -> edge (automatic fallback chain)
GEMINI_VOICE = os.getenv("GEMINI_VOICE", "Cruz")
GEMINI_MODELS = [m for m in [os.getenv("GEMINI_TTS_MODEL"), "gemini-3.8-flash-tts", "gemini-2.5-flash-preview-tts"] if m]
IMG_MODELS = [m for m in [os.getenv("GEMINI_IMAGE_MODEL"), "gemini-3.1-flash-lite-image", "gemini-3.1-flash-image", "gemini-2.5-flash-image"] if m]
VOICE = os.getenv("TTS_VOICE", "hi-IN-SwaraNeural")  # edge fallback only
RATE = os.getenv("TTS_RATE", "+0%")
PAD = 0.45

ROOT = Path(__file__).resolve().parent.parent

# ---------------- templates ----------------
def _h(x): x = x.lstrip("#"); return tuple(int(x[i:i + 2], 16) for i in (0, 2, 4))
BASE_COL = {"green": "#22c55e", "yellow": "#facc15", "blue": "#60a5fa", "red": "#f87171",
            "purple": "#a855f7", "white": "#e2e8f0", "gray": "#94a3b8"}
LIGHT_COL = {"green": "#15803d", "yellow": "#b45309", "blue": "#1d4ed8", "red": "#b91c1c",
             "purple": "#7e22ce", "white": "#0f172a", "gray": "#64748b"}
THEMES = {
    "cyber":  dict(layout="card", grad=("#050a14", "#0b1a33"), tint="#050a14", dim=0.78, panel=(12, 20, 36, 228), border="#1f2f4d",
                   ptext="#ffffff", accent="#3b82f6", chip=(15, 23, 42, 255), hook1="#ffffff", hook2="#ef4444", cap="#ffffff", cap_hi="#3b82f6",
                   light=False, style="dark futuristic cybersecurity illustration, blue neon glow, cinematic lighting"),
    "neon":   dict(layout="banner", grad=("#12001f", "#3b0764"), tint="#12001f", dim=0.6, panel=(30, 8, 56, 232), border="#a855f7",
                   ptext="#ffffff", accent="#e879f9", chip=(40, 10, 70, 255), hook1="#ffffff", hook2="#facc15", cap="#ffffff", cap_hi="#facc15",
                   light=False, style="vibrant purple and magenta neon synthwave illustration, glowing"),
    "news":   dict(layout="banner", grad=("#f8fafc", "#dbe4f0"), tint="#f8fafc", dim=0.85, panel=(255, 255, 255, 246), border="#cbd5e1",
                   ptext="#0f172a", accent="#2563eb", chip=(255, 255, 255, 255), hook1="#0f172a", hook2="#dc2626", cap="#0f172a", cap_hi="#2563eb",
                   light=True, style="clean modern editorial flat illustration, bright friendly colors, white background"),
    "matrix": dict(layout="card", grad=("#000000", "#03150a"), tint="#000a03", dim=0.8, panel=(4, 20, 10, 230), border="#14532d",
                   ptext="#e2ffe9", accent="#22c55e", chip=(4, 24, 12, 255), hook1="#e2ffe9", hook2="#22c55e", cap="#e2ffe9", cap_hi="#22c55e",
                   light=False, style="green hacker terminal aesthetic, dark background, digital rain"),
    "sunset": dict(layout="card", grad=("#1c0a1f", "#7c2d12"), tint="#1c0a1f", dim=0.55, panel=(255, 247, 237, 240), border="#fdba74",
                   ptext="#431407", accent="#ea580c", chip=(60, 20, 30, 255), hook1="#ffffff", hook2="#fde047", cap="#ffffff", cap_hi="#fde047",
                   light=True, style="warm sunset orange and pink gradient illustration, cinematic"),
}
def load_theme(name):
    t = dict(THEMES[name]); t["name"] = name
    for k, v in list(t.items()):
        if isinstance(v, str) and v.startswith("#"): t[k] = _h(v)
        elif k == "grad": t[k] = (_h(v[0]), _h(v[1]))
    t["cols"] = {k: _h((LIGHT_COL if t["light"] else BASE_COL)[k]) for k in BASE_COL}
    t["pgray"] = t["cols"]["gray"]
    return t
TH = load_theme("cyber")

def pick_template(last=None):
    names = list(THEMES); rnd = random.Random(datetime.date.today().toordinal())
    return rnd.choice([n for n in names if n != last] or names)

# ---------------- drawing helpers ----------------
def font(size, bold=True, mono=False):
    names = (["assets/fonts/mono.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"] if mono else
             ["assets/fonts/bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
              "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"])
    for n in names:
        p = Path(n) if n.startswith("/") else ROOT / n
        if p.exists(): return ImageFont.truetype(str(p), int(size))
    return ImageFont.load_default()
def tw(d, t, f): return d.textlength(t, font=f)
def center(d, t, y, f, fill, cx=W // 2): d.text((cx - tw(d, t, f) / 2, y), t, font=f, fill=fill)
def fit(d, t, size, maxw=960):
    while size > 30 and tw(d, t, font(size)) > maxw: size -= 2
    return font(size)
def col(c): return TH["cols"].get(c, TH["cols"]["white"]) if isinstance(c, str) else tuple(c)
def pill(d, cx, y, text, color, f, padx=22, h=44):
    w = tw(d, text, f) + padx * 2
    fill = tuple(int(255 - (255 - c) * 0.14) for c in color) if TH["light"] else tuple(int(c * 0.18) for c in color)
    d.rounded_rectangle((cx - w / 2, y, cx + w / 2, y + h), radius=h // 2, fill=fill, outline=color, width=2)
    d.text((cx - tw(d, text, f) / 2, y + (h - f.size) / 2 - 2), text, font=f, fill=color)
def draw_logo(d, cx, cy, r=24):
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=TH["accent"], outline=(255, 255, 255), width=2)
    center(d, "IC", cy - r * 0.6, font(r * 0.95), (255, 255, 255), cx)

GEOM = {"card":   dict(hook=(125, 205), hf=70, banner=None, panel=(70, 330, 1010, 960), hdr=150, compact=False),
        "banner": dict(hook=(100, 170), hf=60, banner=(70, 262, 1010, 622), panel=(70, 642, 1010, 1050), hdr=112, compact=True)}

def draw_overlay(script, sc, layout):
    g = GEOM[layout]; im = Image.new("RGBA", (W, H), (0, 0, 0, 0)); d = ImageDraw.Draw(im, "RGBA")
    hf = font(26); hw = tw(d, HANDLE, hf) + 90
    d.rounded_rectangle((W / 2 - hw / 2, 36, W / 2 + hw / 2, 92), radius=28, fill=TH["chip"], outline=TH["border"], width=2)
    draw_logo(d, W / 2 - hw / 2 + 36, 64, 18)
    d.text((W / 2 - hw / 2 + 64, 50), HANDLE, font=hf, fill=TH["hook1"] if not TH["light"] or TH["name"] == "news" else (255, 255, 255))
    center(d, script["hook_top"], g["hook"][0], fit(d, script["hook_top"], g["hf"]), TH["hook1"])
    center(d, script["hook_bottom"], g["hook"][1], fit(d, script["hook_bottom"], g["hf"]), TH["hook2"])
    px0, py0, px1, py1 = g["panel"]; vis = sc.get("visual", {}); t = vis.get("type", "lines"); compact = g["compact"]
    if g["banner"]: d.rounded_rectangle(g["banner"], radius=24, outline=TH["accent"], width=4)
    d.rounded_rectangle((px0, py0, px1, py1), radius=26, fill=TH["panel"], outline=TH["border"], width=3)
    if t == "check": draw_check(d, vis, py0 + 120); return im
    if t == "outro": draw_outro(d, vis, py0 + 40); return im
    bc = col(sc.get("badge_color", "blue"))
    if sc.get("badge"): pill(d, W / 2, py0 + (16 if compact else 22), sc["badge"], bc, font(22), h=36)
    if sc.get("title"): center(d, sc["title"], py0 + (58 if compact else 78), font(34 if compact else 40), TH["ptext"])
    y0 = py0 + g["hdr"]; ft = sc.get("footer"); fh = 56 if compact else 70
    fy = py1 - fh - (20 if compact else 40); bottom = (fy - 10) if ft else (py1 - 20); avail = bottom - y0
    if t == "keys": draw_keys(d, vis, y0 + (4 if compact else 50), min(150, max(80, avail - 90)))
    elif t == "rows":
        rows = vis["rows"]; n = len(rows); step = min(82, avail / n); fs = 26 * max(0.8, min(1, step / 80))
        for r in rows:
            hl = r.get("highlight"); rh = step - 14
            d.rounded_rectangle((px0 + 40, y0, px1 - 40, y0 + rh), radius=12, fill=(235, 240, 250, 255) if TH["light"] else (20, 30, 50, 255),
                                outline=col(hl) if hl else TH["border"], width=2)
            d.text((px0 + 62, y0 + (rh - fs) / 2 - 2), r["label"], font=font(fs), fill=TH["pgray"])
            vf = font(fs, mono=True); v = r["value"]
            d.text((px1 - 62 - tw(d, v, vf), y0 + (rh - fs) / 2 - 2), v, font=vf, fill=col(r.get("color", "white"))); y0 += step
    else:
        lines = vis.get("lines", []); n = max(1, len(lines)); step = min(62, avail / n); fs = 27 * max(0.82, min(1, step / 58))
        for ln in lines:
            f = font(fs, mono=ln.get("mono", True)); ind = ln.get("indent", 0) * (28 if compact else 34)
            txt = ("▸ " if ln.get("tree") else "") + ln["text"]
            if ln.get("box"):
                c = col(ln.get("color", "green"))
                d.rounded_rectangle((px0 + 40 + ind, y0 - 4, px1 - 40, y0 + step - 8), radius=10,
                                    fill=tuple(int(255 - (255 - x) * 0.12) for x in c) if TH["light"] else tuple(int(x * 0.15) for x in c), outline=c, width=2)
            d.text((px0 + 62 + ind, y0 + (step - 10 - fs) / 2), txt, font=f, fill=col(ln.get("color", "white"))); y0 += step
    if ft:
        fc = col(ft.get("color", "green"))
        d.rounded_rectangle((px0 + 40, fy, px1 - 40, fy + fh), radius=14, fill=(240, 245, 252, 255) if TH["light"] else (18, 28, 46, 255), outline=fc, width=2)
        center(d, ft["text"], fy + (fh - 26) / 2 - 2, fit(d, ft["text"], 26, 820), fc)
    return im

def draw_keys(d, vis, y, size):
    keys = vis.get("keys", ["WIN", "R"]); gap = int(size * 0.66); kf = font(size * 0.36)
    total = len(keys) * size + (len(keys) - 1) * gap; x = W / 2 - total / 2; ac = TH["accent"]
    for i, k in enumerate(keys):
        d.rounded_rectangle((x, y, x + size, y + size), radius=22, fill=(235, 240, 250, 255) if TH["light"] else (15, 23, 42, 255), outline=ac, width=4)
        if k.upper() == "WIN":
            s = size * 0.21
            for dx in (0, 1):
                for dy in (0, 1):
                    x0 = x + size * 0.24 + dx * (s + 6); y0 = y + size * 0.24 + dy * (s + 6); d.rectangle((x0, y0, x0 + s, y0 + s), fill=ac)
        else: center(d, k, y + size * 0.3, kf, TH["ptext"], int(x + size / 2))
        x += size
        if i < len(keys) - 1: center(d, "+", y + size * 0.25, font(size * 0.4), TH["pgray"], int(x + gap / 2)); x += gap
    if vis.get("note"): center(d, vis["note"], y + size + 28, font(26), TH["pgray"])

def draw_check(d, vis, y):
    cx = W // 2; r = 80; g = col("green")
    d.ellipse((cx - r, y, cx + r, y + 2 * r), outline=g, width=7)
    d.line((cx - 38, y + 82, cx - 8, y + 112, cx + 42, y + 52), fill=g, width=12, joint="curve")
    center(d, vis.get("headline", "Congratulations!"), y + 215, font(58), TH["ptext"])
    pills = vis.get("pills", []); f = font(24); ws = [tw(d, p, f) + 56 for p in pills]
    x = cx - (sum(ws) + 20 * (len(ws) - 1)) / 2
    for p, w, c in zip(pills, ws, ["blue", "yellow", "green"]):
        d.rounded_rectangle((x, y + 320, x + w, y + 366), radius=23, outline=col(c), width=2)
        d.text((x + 28, y + 331), p, font=f, fill=col(c)); x += w + 20

def draw_outro(d, vis, y):
    cx = W // 2; draw_logo(d, cx, y + 130, 100)
    center(d, vis.get("name", "I Love Chitwan"), y + 260, font(50), TH["ptext"])
    center(d, HANDLE, y + 325, font(30), TH["pgray"])
    d.rounded_rectangle((cx - 150, y + 390, cx + 150, y + 455), radius=32, fill=TH["accent"])
    center(d, "+ Follow", y + 404, font(32), (255, 255, 255))
    tags = vis.get("tags", []); f = font(22); ws = [tw(d, t, f) + 40 for t in tags]
    x = cx - (sum(ws) + 14 * (len(ws) - 1)) / 2
    for t, w, c in zip(tags, ws, ["blue", "green", "yellow"]):
        d.rounded_rectangle((x, y + 490, x + w, y + 530), radius=20, outline=col(c), width=2)
        d.text((x + 20, y + 498), t, font=f, fill=col(c)); x += w + 14

def caption_overlay(base, chunk, active):
    im = base.copy(); d = ImageDraw.Draw(im, "RGBA"); f = font(68); maxw = W - 160
    lines, cur, curw, sp = [], [], 0, tw(d, " ", f)
    for i, w in enumerate(chunk):
        ww = tw(d, w, f)
        if cur and curw + sp + ww > maxw: lines.append(cur); cur, curw = [], 0
        cur.append((i, w, ww)); curw += ww + (sp if len(cur) > 1 else 0)
    if cur: lines.append(cur)
    y = 1090
    for ln in lines:
        total = sum(x[2] for x in ln) + sp * (len(ln) - 1); x0 = W / 2 - total / 2
        for i, w, ww in ln:
            d.text((x0, y), w, font=f, fill=TH["cap_hi"] if i == active else TH["cap"]); x0 += ww + sp
        y += 88
    return im

# ---------------- backgrounds, AI images, Ken Burns ----------------
def grad_img(size, c1, c2):
    w, h = size; t = np.linspace(0, 1, h)[:, None, None]
    arr = (np.array(c1)[None, None, :] * (1 - t) + np.array(c2)[None, None, :] * t) * np.ones((h, w, 1))
    return Image.fromarray(arr.astype("uint8"), "RGB")

def procedural(size, seed):
    rnd = random.Random(seed); w, h = size
    im = grad_img(size, TH["grad"][0], TH["grad"][1]); lay = Image.new("RGB", size, (0, 0, 0)); d = ImageDraw.Draw(lay)
    ac = TH["accent"]
    for _ in range(7):
        r = rnd.randint(int(w * 0.12), int(w * 0.35)); x = rnd.randint(0, w); y = rnd.randint(0, h)
        k = rnd.uniform(0.25, 0.7); d.ellipse((x - r, y - r, x + r, y + r), fill=tuple(int(c * k) for c in ac))
    for x in range(0, w, 90): d.line((x, 0, x, h), fill=tuple(int(c * 0.12) for c in ac), width=2)
    for y in range(0, h, 90): d.line((0, y, w, y), fill=tuple(int(c * 0.12) for c in ac), width=2)
    lay = lay.filter(ImageFilter.GaussianBlur(40))
    if TH["light"]:   # light theme: tint with accent instead of brightening
        mask = lay.convert("L").point(lambda v: min(255, v * 2))
        return Image.blend(im, Image.composite(Image.new("RGB", size, ac), im, mask), 0.45)
    return Image.blend(im, Image.fromarray(np.clip(np.array(im, int) + np.array(lay, int), 0, 255).astype("uint8")), 0.6)

def cover(img, size):
    img = img.convert("RGB"); w, h = size; s = max(w / img.width, h / img.height)
    img = img.resize((int(img.width * s) + 1, int(img.height * s) + 1), Image.LANCZOS)
    x, y = (img.width - w) // 2, (img.height - h) // 2
    return img.crop((x, y, x + w, y + h))

def tint_dim(img, tint, dim): return Image.blend(img, Image.new("RGB", img.size, tint), dim)

def kb(big, p, mode, out):
    BW, BH = big.size; ow, oh = out
    z = 0.16 * p if mode in ("in", "panl", "panr") else 0.16 * (1 - p)
    ww = BW / (1 + z); wh = ww * oh / ow
    fx = 0.5 if mode in ("in", "out") else (0.3 + 0.4 * p if mode == "panl" else 0.7 - 0.4 * p)
    x0 = (BW - ww) * fx; y0 = (BH - wh) * 0.5
    return big.resize((ow, oh), Image.BILINEAR, box=(x0, y0, x0 + ww, y0 + wh))

def _gem_image(prompt, key):
    import requests
    for model in IMG_MODELS:
        for with_ar in (True, False):
            gc = {"responseModalities": ["TEXT", "IMAGE"]}
            if with_ar: gc["imageConfig"] = {"aspectRatio": "4:5"}
            status = 0
            for attempt in range(3):
                try:
                    r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                                      headers={"x-goog-api-key": key, "Content-Type": "application/json"}, timeout=180,
                                      json={"contents": [{"parts": [{"text": prompt}]}], "generationConfig": gc})
                except Exception as e: print("image net error:", e, flush=True); break
                status = r.status_code
                if status in (429, 500, 503): time.sleep(12 * (attempt + 1)); continue
                if status == 200:
                    try:
                        for part in r.json()["candidates"][0]["content"]["parts"]:
                            inl = part.get("inlineData") or part.get("inline_data")
                            if inl: return Image.open(io.BytesIO(base64.b64decode(inl["data"]))).convert("RGB")
                    except Exception as e: print("image parse:", e, flush=True)
                else: print(f"image {model} {status}: {r.text[:160]}", flush=True)
                break
            if status == 404: break      # model gone -> next model
    return None

def _pollinations(prompt):
    import requests, urllib.parse
    try:
        r = requests.get("https://image.pollinations.ai/prompt/" + urllib.parse.quote(prompt) + "?width=1080&height=1350&nologo=true",
                         timeout=120)
        if r.status_code == 200 and r.headers.get("content-type", "").startswith("image"):
            return Image.open(io.BytesIO(r.content)).convert("RGB")
        print("pollinations", r.status_code, flush=True)
    except Exception as e: print("pollinations failed:", e, flush=True)
    return None

def fetch_image(prompt):
    full = f"{prompt}. {TH['style']}. vertical composition, no text, no letters, no logos, no watermark"
    img = None
    if os.getenv("GEMINI_API_KEY"): img = _gem_image(full, os.environ["GEMINI_API_KEY"])
    return img or _pollinations(full)

def gen_images(script):
    imgs, last, made = {}, None, 0; mx = int(os.getenv("IMAGE_MAX", "8"))
    for i, sc in enumerate(script["scenes"]):
        pr = sc.get("image_prompt")
        if pr and made < mx and os.getenv("IMAGES", "1") != "0":
            made += 1; im = fetch_image(pr); print(f"image {made}: {'ok' if im else 'FAILED -> generated background'}", flush=True)
            if im: last = im
            time.sleep(2)
        imgs[i] = last
    return imgs

def scene_layout(sc):
    return "banner" if TH["layout"] == "banner" and sc.get("visual", {}).get("type", "lines") in ("lines", "rows", "keys") else "card"

class SceneRenderer:
    def __init__(self, script, sc, idx, src, layout):
        self.layout = layout; self.base = draw_overlay(script, sc, layout); self.mode = ["in", "panl", "out", "panr"][idx % 4]
        src = src or procedural((1100, 1400), idx * 7 + 3)
        if layout == "banner":
            x0, y0, x1, y1 = GEOM["banner"]["banner"]; bw, bh = x1 - x0, y1 - y0; self.rect = (x0, y0, bw, bh)
            blur = cover(src, (W // 8, H // 8)).filter(ImageFilter.GaussianBlur(2)).resize((W, H), Image.BICUBIC)
            self.static = Image.blend(grad_img((W, H), *TH["grad"]), tint_dim(blur, TH["tint"], 0.35), 0.35)
            self.big = cover(src, (int(bw * 1.2), int(bh * 1.2)))
            self.mask = Image.new("L", (bw, bh), 0); ImageDraw.Draw(self.mask).rounded_rectangle((0, 0, bw - 1, bh - 1), radius=24, fill=255)
        else:
            self.big = tint_dim(cover(src, (int(W * 1.2), int(H * 1.2))), TH["tint"], TH["dim"])
    def background(self, p):
        if self.layout == "banner":
            fr = self.static.copy(); x, y, bw, bh = self.rect
            fr.paste(kb(self.big, p, self.mode, (bw, bh)), (x, y), self.mask); return fr
        return kb(self.big, p, self.mode, (W, H))

# ---------- audio ----------
import time
def run(cmd): subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
def dur(p): return float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", p]).strip())

def estimate(words, total):
    n = sum(len(w) + 1 for w in words); t = 0; out = []
    for w in words:
        d_ = total * (len(w) + 1) / n; out.append(t); t += d_
    return out

async def edge_run(text, path):
    import edge_tts
    words = []
    try: com = edge_tts.Communicate(text, VOICE, rate=RATE, boundary="WordBoundary")
    except TypeError: com = edge_tts.Communicate(text, VOICE, rate=RATE)
    with open(path, "wb") as f:
        async for ch in com.stream():
            if ch["type"] == "audio": f.write(ch["data"])
            elif ch["type"] == "WordBoundary": words.append(ch["offset"] / 1e7)
    return words

def _gem_post(model, text, voice_cfg, key):
    import requests
    body = {"contents": [{"parts": [{"text": text}]}],
            "generationConfig": {"responseModalities": ["AUDIO"],
                                 "speechConfig": {"languageCode": "ne-NP", "voiceConfig": voice_cfg}}}
    for attempt in range(4):
        r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                          headers={"x-goog-api-key": key, "Content-Type": "application/json"}, json=body, timeout=180)
        if r.status_code in (429, 500, 503): time.sleep(15 * (attempt + 1)); continue
        return r
    return r

def gemini_synth(text, mp3):
    import base64, requests
    key = os.environ["GEMINI_API_KEY"]; last = ""
    voice_tries = [{"prebuiltVoiceConfig": {"voiceName": GEMINI_VOICE}}]
    for model in GEMINI_MODELS:
        for vc in voice_tries:
            r = _gem_post(model, text, vc, key)
            if r.status_code == 200:
                try:
                    part = r.json()["candidates"][0]["content"]["parts"][0]["inlineData"]
                    raw = Path(mp3).with_suffix(".pcm"); raw.write_bytes(base64.b64decode(part["data"]))
                    run(["ffmpeg", "-y", "-f", "s16le", "-ar", "24000", "-ac", "1", "-i", str(raw), mp3]); return
                except Exception as e: last = f"parse error {e}: {r.text[:200]}"
            else:
                last = f"{model} {r.status_code}: {r.text[:300]}"
                if r.status_code == 400 and "voice" in r.text.lower():   # voice name not accepted -> try extended library id
                    vid = find_library_voice(key)
                    if vid and {"voice": vid} not in voice_tries: voice_tries.append({"voice": vid})
        print("Gemini TTS problem:", last, flush=True)
    raise RuntimeError(last)

_LIB = {}
def find_library_voice(key):
    import requests
    if "done" in _LIB: return _LIB.get("id")
    _LIB["done"] = True
    try:
        r = requests.get("https://generativelanguage.googleapis.com/v1beta/voices?pageSize=200",
                         headers={"x-goog-api-key": key}, timeout=60); r.raise_for_status()
        voices = r.json().get("voices", []); names = []
        for v in voices:
            nm = v.get("displayName") or v.get("name", ""); names.append(nm)
            if GEMINI_VOICE.lower() in nm.lower() or GEMINI_VOICE.lower() in v.get("name", "").lower():
                _LIB["id"] = v["name"].split("/")[-1]; print("Found library voice:", nm, flush=True); return _LIB["id"]
        print(f"Voice '{GEMINI_VOICE}' not found. Available voices:", ", ".join(names[:80]), flush=True)
    except Exception as e: print("voice list failed:", e, flush=True)
    return None

def synth(text, mp3):
    """Devanagari Nepali text -> audio file. Returns spoken-word start times or None."""
    if ENGINE == "gemini" and os.getenv("GEMINI_API_KEY"):
        try: gemini_synth(text, mp3); return None
        except Exception as e: print("Gemini voice failed -> trying gTTS:", e, flush=True)
    if ENGINE in ("gemini", "gtts"):
        for attempt in range(3):
            try:
                from gtts import gTTS
                gTTS(text=text, lang="ne").save(mp3); return None
            except Exception as e:
                print("gTTS try", attempt + 1, "failed:", e, flush=True); time.sleep(3)
        print("gTTS failed -> using edge fallback", flush=True)
    return asyncio.run(edge_run(text, mp3))

def scene_audio(sc, out_wav, tmp, no_tts):
    cap = (sc.get("caption") or sc["narration"]).split()
    if no_tts:
        total = max(2.0, len(cap) * 0.38); starts = estimate(cap, total)
        run(["ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", str(total + PAD), out_wav])
        return cap, starts, total + PAD
    mp3 = str(Path(tmp) / (Path(out_wav).stem + ".mp3"))
    sp = synth(sc["narration"], mp3); total = dur(mp3)
    m = len(cap)
    if sp and len(sp) >= 2 and len(sp) >= m:   # map roman caption words onto spoken word timings
        starts = [sp[min(len(sp) - 1, int(i * len(sp) / m))] for i in range(m)]
    else:
        starts = estimate(cap, total)
    run(["ffmpeg", "-y", "-i", mp3, "-af", f"apad=pad_dur={PAD}", "-ar", "48000", "-ac", "2", out_wav])
    return cap, starts, total + PAD

# ---------- sound effects (generated; NO transition sound) ----------
def make_sfx(dirp):
    import wave
    SR = 48000; rng = np.random.default_rng(7)
    def save(name, x):
        x = np.clip(x, -1, 1); st = np.repeat(x[:, None], 2, 1)
        with wave.open(str(Path(dirp) / f"{name}.wav"), "wb") as w:
            w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR); w.writeframes((st * 32767).astype("<i2").tobytes())
    T = lambda d: np.linspace(0, d, int(SR * d), endpoint=False)
    t = T(1.2); ding = (np.sin(2 * np.pi * 1318 * t) + 0.6 * np.sin(2 * np.pi * 1975 * t) + 0.3 * np.sin(2 * np.pi * 2637 * t)) * np.exp(-3.5 * t)
    save("ding", 0.5 * ding / np.abs(ding).max())
    t = T(0.05); c = (rng.normal(size=t.size) * 0.7 + np.sin(2 * np.pi * 2400 * t)) * np.exp(-90 * t); save("click", 0.6 * c / np.abs(c).max())

TRANS = ["fade", "slideleft", "circleopen", "wipeleft", "zoomin", "slideup", "dissolve", "radial", "smoothleft", "circleclose"]
TD = 0.35

def build(script_path, out_path, no_tts=False, template=None):
    global TH
    script = json.loads(Path(script_path).read_text(encoding="utf-8"))
    tpl = template or os.getenv("TEMPLATE") or script.get("template")
    if not tpl or tpl == "auto" or tpl not in THEMES: tpl = pick_template()
    TH = load_theme(tpl); script["_template"] = tpl; print("template:", tpl, flush=True)
    tmp = tempfile.mkdtemp(prefix="vid_"); wavs, clips, durs = [], [], []; N = len(script["scenes"])
    imgs = gen_images(script)
    for si, sc in enumerate(script["scenes"]):
        wav = str(Path(tmp) / f"a{si:02d}.wav"); wavs.append(wav)
        cw, starts, total = scene_audio(sc, wav, tmp, no_tts); durs.append(total)
        R = SceneRenderer(script, sc, si, imgs.get(si), scene_layout(sc))
        states = []   # (start_time, chunk_words, active_index)
        for i in range(0, len(cw), 5):
            idxs = list(range(i, min(i + 5, len(cw)))); chunk = [cw[j] for j in idxs]
            for k, wi in enumerate(idxs): states.append((0 if wi == 0 else starts[wi], chunk, k))
        nfr = int(round((total + (TD if si < N - 1 else 0)) * FPS)); clip = str(Path(tmp) / f"clip{si:02d}.mp4"); clips.append(clip)
        proc = subprocess.Popen(["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
                                 "-c:v", "libx264", "-preset", "veryfast", "-crf", "14", "-pix_fmt", "yuv420p", clip], stdin=subprocess.PIPE)
        ptr, cur, ov = 0, None, None
        for f in range(nfr):
            t = f / FPS
            while ptr + 1 < len(states) and states[ptr + 1][0] <= t: ptr += 1
            key = (ptr,)
            if key != cur: ov = caption_overlay(R.base, states[ptr][1], states[ptr][2]); cur = key
            fr = R.background(f / max(1, nfr - 1)); fr.paste(ov, (0, 0), ov); proc.stdin.write(fr.tobytes())
        proc.stdin.close()
        if proc.wait() != 0: raise RuntimeError("ffmpeg clip encode failed")
        print(f"scene {si + 1}/{N}: {total:.1f}s", flush=True)
    alst = Path(tmp) / "audio.txt"; alst.write_text("".join(f"file '{w}'\n" for w in wavs))
    narr = str(Path(tmp) / "narr.wav"); run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(alst), "-c", "copy", narr])
    starts_t = [sum(durs[:i]) for i in range(N)]; ev = []
    if os.getenv("SFX", "minimal") != "off":      # only content sounds: key click + success ding (no whoosh / no transition sound)
        for i, sc in enumerate(script["scenes"]):
            vt = sc.get("visual", {}).get("type"); k = sc.get("sfx") or ("click" if vt == "keys" else "ding" if vt == "check" else None)
            if k == "click": ev += [(starts_t[i] + 0.9, "click", 0.9), (starts_t[i] + 1.5, "click", 0.9)]
            elif k == "ding": ev.append((starts_t[i] + 0.3, "ding", 0.8))
    bgm = ROOT / "assets" / "bgm.mp3"
    if ev or bgm.exists():
        sfxdir = Path(tmp) / "sfx"; sfxdir.mkdir(); make_sfx(sfxdir)
        cmd = ["ffmpeg", "-y", "-i", narr]; fl = []; labels = ["[0:a]"]
        for j, (t, name, vol) in enumerate(ev):
            cmd += ["-i", str(sfxdir / f"{name}.wav")]; ms = int(t * 1000)
            fl.append(f"[{j + 1}:a]adelay={ms}|{ms},volume={vol}[s{j}]"); labels.append(f"[s{j}]")
        nin = len(ev) + 1
        if bgm.exists(): cmd += ["-stream_loop", "-1", "-i", str(bgm)]; fl.append(f"[{nin}:a]volume=0.07[bg]"); labels.append("[bg]"); nin += 1
        fl.append("".join(labels) + f"amix=inputs={nin}:duration=first:normalize=0,alimiter=limit=0.95[a]")
        mixed = str(Path(tmp) / "mixed.wav"); run(cmd + ["-filter_complex", ";".join(fl), "-map", "[a]", mixed])
    else: mixed = narr
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    cmd = ["ffmpeg", "-y"]
    for c in clips: cmd += ["-i", c]
    cmd += ["-i", mixed]
    if N == 1: fc = "[0:v]null[vout]"
    else:
        fc = []; prev = "[0:v]"; acc = 0.0
        for k in range(N - 1):
            acc += durs[k]; tr = script["scenes"][k + 1].get("transition") or TRANS[k % len(TRANS)]
            out = "[vout]" if k == N - 2 else f"[v{k + 1}]"
            fc.append(f"{prev}[{k + 1}:v]xfade=transition={tr}:duration={TD}:offset={acc:.3f}{out}"); prev = out
        fc = ";".join(fc)
    cmd += ["-filter_complex", fc, "-map", "[vout]", "-map", f"{N}:a", "-c:v", "libx264", "-preset", "medium", "-profile:v", "high", "-level", "4.2",
            "-pix_fmt", "yuv420p", "-b:v", "8M", "-minrate", "8M", "-maxrate", "8M", "-bufsize", "16M", "-x264-params", "nal-hrd=cbr:force-cfr=1",
            "-r", str(FPS), "-g", "60", "-bf", "2", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", "-shortest", out_path]
    run(cmd); print("DONE ->", out_path)
    return script

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("script"); ap.add_argument("-o", "--out", default="out/video.mp4")
    ap.add_argument("--no-tts", action="store_true", help="silent test render (no internet needed)")
    ap.add_argument("--template", default=None, help="cyber | neon | news | matrix | sunset")
    a = ap.parse_args(); build(a.script, a.out, a.no_tts, a.template)
