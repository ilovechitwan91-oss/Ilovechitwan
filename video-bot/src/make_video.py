"""Script JSON -> 1080x1350 MP4 (scene-by-scene cards + karaoke captions + TTS voice)."""
import argparse, asyncio, json, os, re, subprocess, sys, tempfile
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

W, H, FPS = 1080, 1350, 30
HANDLE = os.getenv("PAGE_HANDLE", "@ilovechitwan")
ENGINE = os.getenv("TTS_ENGINE", "gemini")  # gemini -> gtts -> edge (automatic fallback chain)
GEMINI_VOICE = os.getenv("GEMINI_VOICE", "Cruz")
GEMINI_MODELS = [m for m in [os.getenv("GEMINI_TTS_MODEL"), "gemini-3.8-flash-tts", "gemini-2.5-flash-preview-tts"] if m]
VOICE = os.getenv("TTS_VOICE", "hi-IN-SwaraNeural")  # used only for edge fallback (reads Devanagari Nepali)
RATE = os.getenv("TTS_RATE", "+0%")
PAD = 0.45  # silence after each scene (sec)

BG, PANEL, BORDER = (6, 11, 20), (12, 20, 36), (31, 47, 77)
WHITE, BLUE, RED = (255, 255, 255), (59, 130, 246), (239, 68, 68)
COL = {"green": (34, 197, 94), "yellow": (250, 204, 21), "blue": (96, 165, 250),
       "red": (248, 113, 113), "purple": (168, 85, 247), "white": (226, 232, 240), "gray": (148, 163, 184)}

ROOT = Path(__file__).resolve().parent.parent
def font(size, bold=True, mono=False):
    names = (["assets/fonts/mono.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"] if mono else
             ["assets/fonts/bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
              "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"])
    for n in names:
        p = Path(n) if n.startswith("/") else ROOT / n
        if p.exists():
            return ImageFont.truetype(str(p), size)
    return ImageFont.load_default()

def tw(d, t, f): return d.textlength(t, font=f)
def center(d, t, y, f, fill, cx=W // 2):
    d.text((cx - tw(d, t, f) / 2, y), t, font=f, fill=fill)
def pill(d, cx, y, text, color, f, padx=22, h=44, fill=None):
    w = tw(d, text, f) + padx * 2
    d.rounded_rectangle((cx - w / 2, y, cx + w / 2, y + h), radius=h // 2, fill=fill or tuple(int(c * 0.18) for c in color), outline=color, width=2)
    d.text((cx - tw(d, text, f) / 2, y + (h - f.size) / 2 - 2), text, font=f, fill=color)

def color(c): return COL.get(c, COL["white"]) if isinstance(c, str) else tuple(c)

def draw_logo(d, cx, cy, r=24):
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=BLUE, outline=WHITE, width=2)
    center(d, "IC", cy - r * 0.6, font(int(r * 0.95)), WHITE, cx)

def base_frame(script, sc):
    im = Image.new("RGB", (W, H), BG); d = ImageDraw.Draw(im)
    # top handle pill
    hf = font(26); hw = tw(d, HANDLE, hf) + 90
    d.rounded_rectangle((W / 2 - hw / 2, 36, W / 2 + hw / 2, 92), radius=28, fill=(15, 23, 42), outline=BORDER)
    draw_logo(d, W / 2 - hw / 2 + 36, 64, 18); d.text((W / 2 - hw / 2 + 64, 50), HANDLE, font=hf, fill=WHITE)
    # hook
    center(d, script["hook_top"], 125, font(70), WHITE)
    center(d, script["hook_bottom"], 205, font(70), RED)
    # panel
    px0, py0, px1, py1 = 70, 330, W - 70, 960
    d.rounded_rectangle((px0, py0, px1, py1), radius=26, fill=PANEL, outline=BORDER, width=3)
    bc = color(sc.get("badge_color", "blue"))
    if sc.get("badge"): pill(d, W / 2, py0 + 22, sc["badge"], bc, font(22), h=36)
    if sc.get("title"): center(d, sc["title"], py0 + 78, font(40), WHITE)
    vis = sc.get("visual", {}); t = vis.get("type", "lines"); y = py0 + 150
    if t == "keys": draw_keys(d, vis, y + 60)
    elif t == "check": draw_check(d, vis, py0 + 120)
    elif t == "outro": draw_outro(d, vis, py0 + 40)
    elif t == "rows":
        for r in vis["rows"]:
            hl = r.get("highlight")
            d.rounded_rectangle((px0 + 40, y, px1 - 40, y + 66), radius=12, fill=(20, 30, 50),
                                outline=color(hl) if hl else BORDER, width=2)
            d.text((px0 + 62, y + 16), r["label"], font=font(26), fill=COL["gray"])
            vf = font(26, mono=True); v = r["value"]
            d.text((px1 - 62 - tw(d, v, vf), y + 16), v, font=vf, fill=color(r.get("color", "white")))
            y += 82
    else:  # lines
        for ln in vis.get("lines", []):
            f = font(27, mono=ln.get("mono", True)); ind = ln.get("indent", 0) * 34
            txt = ("▸ " if ln.get("tree") else "") + ln["text"]
            if ln.get("box"):
                d.rounded_rectangle((px0 + 40 + ind, y - 6, px1 - 40, y + 46), radius=10, fill=(20, 40, 36),
                                    outline=color(ln.get("color", "green")))
            d.text((px0 + 62 + ind, y + 4), txt, font=f, fill=color(ln.get("color", "white"))); y += 62
    ft = sc.get("footer")
    if ft:
        fc = color(ft.get("color", "green"))
        fy = py1 - 110; f = font(26)
        d.rounded_rectangle((px0 + 40, fy, px1 - 40, fy + 70), radius=14, fill=(18, 28, 46), outline=fc, width=2)
        center(d, ft["text"], fy + 18, f, fc)
    return im

def draw_keys(d, vis, y):
    keys = vis.get("keys", ["WIN", "R"]); kf = font(54); size = 150; gap = 100
    total = len(keys) * size + (len(keys) - 1) * gap; x = W / 2 - total / 2
    for i, k in enumerate(keys):
        d.rounded_rectangle((x, y, x + size, y + size), radius=22, fill=(15, 23, 42), outline=BLUE, width=4)
        if k.upper() == "WIN":
            s = 32
            for dx in (0, 1):
                for dy in (0, 1):
                    d.rectangle((x + 36 + dx * (s + 6), y + 36 + dy * (s + 6), x + 36 + dx * (s + 6) + s, y + 36 + dy * (s + 6) + s), fill=BLUE)
        else: center(d, k, y + 45, kf, WHITE, int(x + size / 2))
        x += size
        if i < len(keys) - 1: center(d, "+", y + 40, font(60), COL["gray"], int(x + gap / 2)); x += gap
    if vis.get("note"): center(d, vis["note"], y + size + 50, font(28), COL["gray"])

def draw_check(d, vis, y):
    cx = W // 2; r = 80
    d.ellipse((cx - r, y, cx + r, y + 2 * r), outline=COL["green"], width=7)
    d.line((cx - 38, y + 82, cx - 8, y + 112, cx + 42, y + 52), fill=COL["green"], width=12, joint="curve")
    center(d, vis.get("headline", "Congratulations!"), y + 215, font(58), WHITE)
    pills = vis.get("pills", []); f = font(24); ws = [tw(d, p, f) + 56 for p in pills]
    x = cx - (sum(ws) + 20 * (len(ws) - 1)) / 2
    for p, w, c in zip(pills, ws, ["blue", "yellow", "green"]):
        d.rounded_rectangle((x, y + 320, x + w, y + 366), radius=23, outline=color(c), width=2)
        d.text((x + 28, y + 331), p, font=f, fill=color(c)); x += w + 20

def draw_outro(d, vis, y):
    cx = W // 2; draw_logo(d, cx, y + 130, 100)
    center(d, vis.get("name", "I Love Chitwan"), y + 260, font(50), WHITE)
    center(d, HANDLE, y + 325, font(30), COL["gray"])
    d.rounded_rectangle((cx - 150, y + 390, cx + 150, y + 455), radius=32, fill=BLUE)
    center(d, "+ Follow", y + 404, font(32), WHITE)
    tags = vis.get("tags", []); f = font(22); ws = [tw(d, t, f) + 40 for t in tags]
    x = cx - (sum(ws) + 14 * (len(ws) - 1)) / 2
    for t, w, c in zip(tags, ws, ["blue", "green", "yellow"]):
        d.rounded_rectangle((x, y + 490, x + w, y + 530), radius=20, outline=color(c), width=2)
        d.text((x + 20, y + 498), t, font=f, fill=color(c)); x += w + 14

def caption_frame(base, chunk, active):
    im = base.copy(); d = ImageDraw.Draw(im); f = font(68); maxw = W - 160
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
            d.text((x0, y), w, font=f, fill=BLUE if i == active else WHITE); x0 += ww + sp
        y += 88
    return im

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

# ---------- sound effects (generated, no files needed) ----------
def make_sfx(dirp):
    import numpy as np, wave
    SR = 48000; rng = np.random.default_rng(7)
    def save(name, x):
        x = np.clip(x, -1, 1); st = np.repeat(x[:, None], 2, 1)
        with wave.open(str(Path(dirp) / f"{name}.wav"), "wb") as w:
            w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR); w.writeframes((st * 32767).astype("<i2").tobytes())
    T = lambda d: np.linspace(0, d, int(SR * d), endpoint=False)
    d = 0.5; t = T(d); x = rng.normal(size=t.size); y = np.zeros_like(x); prev = 0.0
    al = np.linspace(0.015, 0.45, t.size)
    for i in range(t.size): prev += al[i] * (x[i] - prev); y[i] = prev
    env = np.sin(np.pi * t / d) ** 1.5; w_ = y * env; save("whoosh", 0.9 * w_ / np.abs(w_).max())
    t = T(1.2); ding = (np.sin(2 * np.pi * 1318 * t) + 0.6 * np.sin(2 * np.pi * 1975 * t) + 0.3 * np.sin(2 * np.pi * 2637 * t)) * np.exp(-3.5 * t)
    save("ding", 0.5 * ding / np.abs(ding).max())
    t = T(0.05); c = (rng.normal(size=t.size) * 0.7 + np.sin(2 * np.pi * 2400 * t)) * np.exp(-90 * t); save("click", 0.6 * c / np.abs(c).max())
    t = T(0.18); f = 700 - 450 * t / 0.18; pop = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-18 * t); save("pop", 0.6 * pop)

TRANS = ["fade", "slideleft", "circleopen", "wipeleft", "zoomin", "slideup", "dissolve", "radial", "smoothleft", "circleclose"]
TD = 0.35  # transition length (< PAD so narration is never cut)

def build(script_path, out_path, no_tts=False):
    script = json.loads(Path(script_path).read_text(encoding="utf-8"))
    tmp = tempfile.mkdtemp(prefix="vid_"); wavs, clips, durs = [], [], []
    n = 0; N = len(script["scenes"])
    for si, sc in enumerate(script["scenes"]):
        base = base_frame(script, sc)
        wav = str(Path(tmp) / f"a{si:02d}.wav"); wavs.append(wav)
        cw, starts, total = scene_audio(sc, wav, tmp, no_tts); durs.append(total)
        segs = []
        chunks = [list(range(i, min(i + 5, len(cw)))) for i in range(0, len(cw), 5)]
        for ci, idxs in enumerate(chunks):
            chunk = [cw[i] for i in idxs]
            for k, wi in enumerate(idxs):
                t0 = 0 if (ci == 0 and k == 0) else starts[wi]
                t1 = starts[wi + 1] if wi + 1 < len(cw) else total
                pth = Path(tmp) / f"f{n:04d}.png"; caption_frame(base, chunk, k).save(pth); n += 1
                segs.append((str(pth), max(0.04, t1 - t0)))
        if si < N - 1: segs[-1] = (segs[-1][0], segs[-1][1] + TD)   # hold last frame during transition
        lst = Path(tmp) / f"c{si:02d}.txt"
        with open(lst, "w") as f:
            for pth, d_ in segs: f.write(f"file '{pth}'\nduration {d_:.3f}\n")
            f.write(f"file '{segs[-1][0]}'\n")
        clip = str(Path(tmp) / f"clip{si:02d}.mp4"); clips.append(clip)
        run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-vf", f"fps={FPS},format=yuv420p",
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "14", clip])
        print(f"scene {si + 1}/{N}: {total:.1f}s", flush=True)
    # narration track
    alst = Path(tmp) / "audio.txt"; alst.write_text("".join(f"file '{w}'\n" for w in wavs))
    narr = str(Path(tmp) / "narr.wav"); run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(alst), "-c", "copy", narr])
    # sound effects
    sfxdir = Path(tmp) / "sfx"; sfxdir.mkdir(); make_sfx(sfxdir)
    starts_t = [sum(durs[:i]) for i in range(N)]
    ev = [(0.05, "pop", 0.8)]
    if os.getenv("SFX_WHOOSH") == "1":
        for i in range(1, N): ev.append((max(0, starts_t[i] - 0.05), "whoosh", 0.55))
    for i, sc in enumerate(script["scenes"]):
        k = sc.get("sfx") or ("click" if sc.get("visual", {}).get("type") == "keys" else "ding" if sc.get("visual", {}).get("type") == "check" else None)
        if k == "click": ev += [(starts_t[i] + 0.9, "click", 0.9), (starts_t[i] + 1.5, "click", 0.9)]
        elif k: ev.append((starts_t[i] + 0.3, k, 0.8))
    cmd = ["ffmpeg", "-y", "-i", narr]; fl = []; labels = ["[0:a]"]
    for j, (t, name, vol) in enumerate(ev):
        cmd += ["-i", str(sfxdir / f"{name}.wav")]; ms = int(t * 1000)
        fl.append(f"[{j + 1}:a]adelay={ms}|{ms},volume={vol}[s{j}]"); labels.append(f"[s{j}]")
    nin = len(ev) + 1
    bgm = ROOT / "assets" / "bgm.mp3"
    if bgm.exists():
        cmd += ["-stream_loop", "-1", "-i", str(bgm)]; fl.append(f"[{nin}:a]volume=0.07[bg]"); labels.append("[bg]"); nin += 1
    fl.append("".join(labels) + f"amix=inputs={nin}:duration=first:normalize=0,alimiter=limit=0.95[a]")
    mixed = str(Path(tmp) / "mixed.wav")
    run(cmd + ["-filter_complex", ";".join(fl), "-map", "[a]", mixed])
    # video with transitions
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
    cmd += ["-filter_complex", fc, "-map", "[vout]", "-map", f"{N}:a", "-c:v", "libx264", "-preset", "medium", "-profile:v", "high", "-level", "4.2", "-pix_fmt", "yuv420p",
            # constant 8 Mbps so Facebook sees a true 1080p-grade source (static slides would otherwise encode at ~1 Mbps)
            "-b:v", "8M", "-minrate", "8M", "-maxrate", "8M", "-bufsize", "16M", "-x264-params", "nal-hrd=cbr:force-cfr=1",
            "-r", str(FPS), "-g", "60", "-bf", "2", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", "-shortest", out_path]
    run(cmd); print("DONE ->", out_path)
    return script

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("script"); ap.add_argument("-o", "--out", default="out/video.mp4")
    ap.add_argument("--no-tts", action="store_true", help="silent test render (no internet needed)")
    a = ap.parse_args(); build(a.script, a.out, a.no_tts)
