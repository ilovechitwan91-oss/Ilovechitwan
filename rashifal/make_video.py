"""Daily Rashifal video (1080x1350)
नेपाली आवाज (लेखसँग वाक्य-वाक्य मिल्ने) + भक्ति संगीत + साउन्ड इफेक्ट।"""
import asyncio, base64, hashlib, json, os, re, shutil, subprocess, time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
import sys

sys.stdout.reconfigure(line_buffering=True)

import nepali_datetime
from playwright.sync_api import sync_playwright

VOICE_LOG = []
ROOT = Path(__file__).resolve().parent      # rashifal/
REPO = ROOT.parent
OUT = REPO / "output"
FRAMES = OUT / "frames"
AUD = OUT / "audio"
FPS, W, H = 24, 1080, 1350
PRESENTER_NAME = "ज्योतिषाचार्य"             # <- आफ्नो नाम यहाँ राख्नुहोस्

# आवाज छान्नुहोस् (RASHIFAL_VOICE):
#   gemini_nepali_female | gemini_nepali_male   <- Gemini को Nepali Voice Library (शुद्ध नेपाली उच्चारण)
#   gemini_female | gemini_male                 <- Gemini को सामान्य (prebuilt) आवाज
#   google | nepali_male_calm | nepali_female_calm   (fallback)
GEMINI_MODEL = os.environ.get("GEMINI_TTS_MODEL") or "gemini-3.8-flash-tts"   # छिटो/हल्का: gemini-3.8-flash-lite-tts
GEMINI_STYLE = "Warm and clear, speaking briskly at a lively, energetic pace."
GEMINI_BATCH = (os.environ.get("GEMINI_BATCH") or "1") != "0"   # 1 = सबै लेख एउटै request मा (free quota बचाउन)
GEMINI_GAP = 6         # दुई request बीचको सेकेन्ड (free limit नकाटियोस् भनेर)
GEMINI_VOICE_INDEX = int(os.environ.get("GEMINI_VOICE_INDEX") or 0)   # Voice Test बाट छानेको नम्बर (0,1,2,3)
VOICE_SPEED = float(os.environ.get("VOICE_SPEED") or 1.15)           # 1.0 = सामान्य, 1.25 = धेरै छिटो
VOICE_OPTIONS = {
    "gemini_nepali_female": dict(kind="gemini", name="auto:female"),
    "gemini_nepali_male": dict(kind="gemini", name="auto:male"),
    "gemini_female": dict(kind="gemini", name="Sulafat"),
    "gemini_male": dict(kind="gemini", name="Charon"),
    "google": dict(kind="gtts"),
    "nepali_male_calm": dict(kind="edge", name="ne-NP-SagarNeural", rate="-12%", pitch="-8Hz"),
    "nepali_female_calm": dict(kind="edge", name="ne-NP-HemkalaNeural", rate="-10%", pitch="-4Hz"),
}
VOICE = os.environ.get("RASHIFAL_VOICE") or ("gemini_nepali_female" if os.environ.get("GEMINI_API_KEY") else "google")
MUSIC_VOLUME = 0.5     # भक्ति संगीतको आवाज (voice बोल्दा आफैँ कम हुन्छ)
SFX_VOLUME = 0.6       # साउन्ड इफेक्टको आवाज

SIGNS = [("मेष", "Aries", "♈"), ("वृष", "Taurus", "♉"), ("मिथुन", "Gemini", "♊"),
         ("कर्कट", "Cancer", "♋"), ("सिंह", "Leo", "♌"), ("कन्या", "Virgo", "♍"),
         ("तुला", "Libra", "♎"), ("वृश्चिक", "Scorpio", "♏"), ("धनु", "Sagittarius", "♐"),
         ("मकर", "Capricorn", "♑"), ("कुम्भ", "Aquarius", "♒"), ("मीन", "Pisces", "♓")]
OPEN = ["कार्यक्षेत्रमा नयाँ अवसर देखिन्छ।", "आर्थिक पक्ष सन्तोषजनक रहनेछ।",
        "परिवारसँग रमाइलो समय बित्नेछ।", "पुरानो साथीसँग भेट हुन सक्छ।",
        "मेहनतको राम्रो फल प्राप्त हुनेछ।", "मनमा शान्ति र आत्मविश्वास रहनेछ।",
        "यात्रा वा भेटघाटबाट फाइदा हुनेछ।", "सम्बन्धमा मिठास बढ्नेछ।"]
ADVICE = ["हतार नगरी निर्णय लिनुहोस्।", "खर्चमा अलि सजग रहनुहोस्।", "स्वास्थ्यमा ध्यान दिनुहोस्।",
          "धैर्य नै आजको शक्ति हो।", "अरूको कुरा ध्यानले सुन्नुहोस्।", "ठूलो लगानी आज नगर्नु राम्रो।",
          "सकारात्मक सोचले काम बनाउँछ।", "बिहान सुरु गरेको काम सफल हुनेछ।"]
COLORS = ["रातो", "सेतो", "हरियो", "निलो", "पहेंलो", "गुलाबी", "सुनौलो", "कालो", "खैरो", "सुन्तला", "बैजनी", "चाँदी"]
BS_MONTHS = ["बैशाख", "जेठ", "असार", "श्रावण", "भदौ", "असोज", "कार्तिक", "मंसिर", "पौष", "माघ", "फागुन", "चैत"]
AD_MONTHS = ["जनवरी", "फेब्रुअरी", "मार्च", "अप्रिल", "मे", "जुन", "जुलाई", "अगस्ट",
             "सेप्टेम्बर", "अक्टोबर", "नोभेम्बर", "डिसेम्बर"]
WEEKDAYS = ["सोमबार", "मङ्गलबार", "बुधबार", "बिहीबार", "शुक्रबार", "शनिबार", "आइतबार"]


def dg(x):
    return str(x).translate(str.maketrans("0123456789", "०१२३४५६७८९"))


def seed(*parts):
    return int(hashlib.md5("-".join(map(str, parts)).encode()).hexdigest(), 16)


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        print(r.stderr[-1500:])
        raise SystemExit("❌ ffmpeg command failed")


def split_sentences(text):
    return [s.strip() for s in re.findall(r"[^।]+।?", text) if s.strip()]


# ---------- हाम्रो पत्रोबाट राशिफल ----------
RASHIFAL_SOURCE = os.environ.get("RASHIFAL_SOURCE") or "hamropatro"   # "hamropatro" वा "own" (आफ्नै बनाइएको लेख)
HP_URL = "https://www.hamropatro.com/rashifal/daily"
HP_MAX_SENTENCES = 3        # हरेक राशिको लेखबाट कति वाक्य लिने (भिडियो ३ मिनेट भित्र राख्न)
HP_CREDIT = "स्रोत: हाम्रो पत्रो"
HP_STATUS = "प्रयास गरिएन"
HP_PATTERNS = ["मेष", "वृष|बृष", "मिथुन", "कर्कट", "सिंह", "कन्या", "तुला", "वृश्चिक|बृश्चिक", "धनु", "मकर", "कुम्भ", "मीन"]


def parse_hamropatro(html):
    import html as htmllib
    text = re.sub(r"<(script|style).*?</\1>", " ", html, flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", "\n", text)
    text = htmllib.unescape(text)
    out = {}
    for i, pat in enumerate(HP_PATTERNS):
        m = re.search(rf"(?:{pat})\s*\([^)]*\)\s*(.+?)\s*आजको शुभ रंग\s*(.+?)\s*हो भने शुभ अंक\s*([०-९0-9]+)",
                      text, flags=re.S)
        if not m:
            continue
        body = re.sub(r"\s+", " ", m.group(1)).strip()
        if len(body) < 20 or len(body) > 900:
            continue
        out[i] = dict(text=" ".join(split_sentences(body)[:HP_MAX_SENTENCES]),
                      color=re.sub(r"\s+", " ", m.group(2)).strip(), num=dg(m.group(3)))
    return out


def fetch_hamropatro():
    try:
        import requests
        r = requests.get(HP_URL, timeout=40, headers={
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36",
            "Accept-Language": "ne,en;q=0.8"})
        global HP_STATUS
        print(f"हाम्रो पत्रो: HTTP {r.status_code}, {len(r.text)} अक्षर")
        r.raise_for_status()
        out = parse_hamropatro(r.text)
        print(f"हाम्रो पत्रो: {len(out)}/12 राशि भेटिए")
        if len(out) >= 10:
            HP_STATUS = f"हाम्रो पत्रोबाट {len(out)}/12 राशि भेटिए"
            return out
        HP_STATUS = f"HTTP {r.status_code} आयो तर {len(out)}/12 राशि मात्र भेटिए (पेजको format फरक हुन सक्छ)"
        snippet = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", r.text))[:300]
        print("पेजको सुरुको अंश:", snippet)
    except Exception as e:
        HP_STATUS = f"fetch असफल: {str(e)[:160]}"
        print("हाम्रो पत्रो fetch असफल:", e)
    VOICE_LOG.append(HP_STATUS)
    print("⚠ आफ्नै बनाइएको लेख प्रयोग गर्दै")
    return None


def sign_sentences(sign):
    parts = split_sentences(sign["text"])
    parts[0] = f"{sign['n']} राशि। {parts[0]}"
    return parts


def build_data(now):
    bs = nepali_datetime.date.from_datetime_date(now.date())
    iso = now.strftime("%Y-%m-%d")
    custom = {}
    f = ROOT / "today.json"            # वैकल्पिक: {"मेष": "आजको लेख", ...}
    if f.exists():
        custom = json.loads(f.read_text(encoding="utf-8"))
    hp = fetch_hamropatro() if RASHIFAL_SOURCE == "hamropatro" else None
    signs, used_hp = [], False
    for i, (n, e, g) in enumerate(SIGNS):
        s = seed(iso, i)
        h = hp.get(i) if hp and not custom.get(n) else None
        if h:       # हाम्रो पत्रोको असली लेख, रंग र अंक (नक्कली rating देखाउँदैनौं)
            used_hp = True
            signs.append(dict(n=n, e=e, g=g, text=h["text"], color=h["color"], num=h["num"], r=None))
            continue
        text = custom.get(n) or f"{OPEN[s % 8]} {ADVICE[(s // 8) % 8]}"
        rates = [55 + (seed(iso, i, j) % 41) for j in range(4)]
        signs.append(dict(n=n, e=e, g=g, text=text, color=COLORS[(s // 64) % 12],
                          num=dg(1 + (s // 768) % 9), r=rates))
    photo = REPO / "presenter.png"
    return dict(
        d1=f"{WEEKDAYS[now.weekday()]}, {BS_MONTHS[bs.month - 1]} {dg(bs.day)}, {dg(bs.year)}",
        d2=f"{dg(now.day)} {AD_MONTHS[now.month - 1]} {dg(now.year)}",
        signs=signs, presenter=PRESENTER_NAME, credit=HP_CREDIT if used_hp else None, iso=iso,
        intro="नमस्कार, आजको राशिफलमा स्वागत छ। हेरौं, आज तपाईंको राशिमा के छ।",
        outro="सबैलाई शुभ दिन। आफ्नो राशि कमेन्टमा लेख्नुहोस् र सेयर गर्न नबिर्सनुहोला।",
        photo=photo.as_uri() if photo.exists() else None), iso


# ---------- आवाज ----------
_VOICE_CACHE = {}


def nepali_voices(gender):
    """Gemini Voice Library बाट नेपाली आवाजहरूको सूची।"""
    import requests
    key = os.environ["GEMINI_API_KEY"]
    for lang in ("ne-NP", "ne"):
        r = requests.get("https://generativelanguage.googleapis.com/v1beta/voices",
                         headers={"x-goog-api-key": key}, timeout=60,
                         params={"language_code": lang, "gender": gender, "type": "prebuilt",
                                 "page_size": "50"})
        if r.status_code != 200:
            print(f"voices list {r.status_code}: {r.text[:200]}")
            continue
        out = []
        for v in r.json().get("voices", []):
            vid = v.get("id") or v.get("name")
            name = v.get("displayName") or v.get("display_name") or str(vid)
            if vid:
                out.append(dict(id=vid, name=re.sub(r"[^A-Za-z0-9_-]+", "_", name), desc=v.get("description", "")))
        if out:
            return out
    return []


def resolve_voice(name):
    if not name.startswith("auto:"):
        return name
    if name in _VOICE_CACHE:
        return _VOICE_CACHE[name]
    gender = name.split(":")[1]
    try:
        voices = nepali_voices(gender)
    except Exception as e:
        print("voice library error:", e)
        voices = []
    if voices:
        for i, v in enumerate(voices[:8]):
            print(f"   [{i}] {v['id']} {v['name']} {v['desc'][:50]}")
        pick = voices[min(GEMINI_VOICE_INDEX, len(voices) - 1)]
        print(f"नेपाली आवाज: [{min(GEMINI_VOICE_INDEX, len(voices) - 1)}] {pick['name']}")
        _VOICE_CACHE[name] = pick["id"]
    else:
        fb = "Sulafat" if gender == "female" else "Charon"
        print(f"⚠ नेपाली Voice Library भेटिएन, {fb} प्रयोग गर्दै (उच्चारण पूर्ण नेपाली नहुन सक्छ)")
        VOICE_LOG.append(f"Nepali Voice Library खाली/error - {fb} प्रयोग भयो")
        _VOICE_CACHE[name] = fb
    return _VOICE_CACHE[name]


def speed_up(path, factor):
    """आवाजको गति बढाउँछ (tone नबिग्रने गरी)।"""
    if abs(factor - 1.0) < 0.01:
        return
    tmp = path.with_suffix(".fast.wav")
    run(["ffmpeg", "-y", "-i", str(path), "-filter:a", f"atempo={factor}", "-ar", "44100", str(tmp)])
    tmp.replace(path)


async def _edge(text, path, opt):
    import edge_tts
    await edge_tts.Communicate(text, opt["name"], rate=opt["rate"], pitch=opt["pitch"]).save(str(path))


_MODELS = None


def _gemini_request(url, key, text, voice, meta_key):
    import requests
    body = {"contents": [{"role": "user",
                          "parts": [{"text": text, meta_key: {"style": GEMINI_STYLE}}]}],
            "generationConfig": {"responseModalities": ["AUDIO"],
                                 "speechConfig": {"voiceConfig": {"voice": voice}}}}
    return requests.post(url, headers={"x-goog-api-key": key}, json=body, timeout=180)


def _gemini(text, path, opt):
    global _MODELS
    key = os.environ["GEMINI_API_KEY"]
    voice = resolve_voice(opt["name"])
    if _MODELS is None:   # पहिलो model मा limit/error आए अर्को model (छुट्टै free quota) प्रयास गर्ने
        _MODELS = [GEMINI_MODEL] + [m for m in ("gemini-3.8-flash-lite-tts",) if m != GEMINI_MODEL]
    errors = []
    for model in list(_MODELS):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        r = None
        for attempt in range(2):
            r = _gemini_request(url, key, text, voice, "speechMetadata")
            if r.status_code == 400:            # फरक field-name format प्रयास
                r = _gemini_request(url, key, text, voice, "speech_metadata")
            if r.status_code in (429, 500, 503) and attempt == 0:
                print(f"gemini {model} {r.status_code}: {r.text[:250]}")
                print("  -> 20s पर्खँदै")
                time.sleep(20)
                continue
            break
        if r.status_code == 200:
            part = r.json()["candidates"][0]["content"]["parts"][0]
            inline = part.get("inlineData") or part.get("inline_data")
            if not inline:
                errors.append(f"{model}: audio आएन {str(part)[:200]}")
                print("gemini error:", errors[-1])
                continue
            raw = base64.b64decode(inline["data"])
            mime = (inline.get("mimeType") or inline.get("mime_type") or "").lower()
            if "l16" in mime or "pcm" in mime:       # headerless PCM भए WAV बनाउने
                tmp = path.with_suffix(".pcm")
                tmp.write_bytes(raw)
                run(["ffmpeg", "-y", "-f", "s16le", "-ar", "24000", "-ac", "1", "-i", str(tmp),
                     "-f", "wav", str(path)])
            else:
                path.write_bytes(raw)
            if _MODELS[0] != model:
                print(f"✓ {model} प्रयोग हुँदै")
                _MODELS = [model]
            time.sleep(GEMINI_GAP)
            return
        errors.append(f"{model} {r.status_code}: {r.text[:300]}")
        print("gemini error:", errors[-1])
    VOICE_LOG.extend(errors)
    raise RuntimeError(" | ".join(errors))


def tts(text, path, voice=None, strict=False):
    opt = VOICE_OPTIONS[voice or VOICE]
    if opt["kind"] == "gemini":
        try:
            _gemini(text, path, opt)
            return
        except Exception as e:
            print(f"Gemini failed: {type(e).__name__}: {e}")
            if strict:
                raise
            print("-> gTTS (Google) प्रयोग गर्दै")
    elif opt["kind"] == "edge":
        for attempt in range(3):
            try:
                asyncio.run(_edge(text, path, opt))
                if path.stat().st_size < 1000:
                    raise RuntimeError("empty audio")
                return
            except Exception as e:
                print(f"edge-tts try {attempt + 1} failed: {type(e).__name__}: {e}")
                time.sleep(2)
        if strict:
            raise RuntimeError("edge-tts failed")
        print("-> gTTS (Google) प्रयोग गर्दै")
    from gtts import gTTS
    for attempt in range(3):
        try:
            gTTS(text, lang="ne").save(str(path))
            time.sleep(0.3)
            return
        except Exception as e:
            print(f"gTTS try {attempt + 1} failed: {type(e).__name__}: {e}")
            if attempt == 2:
                raise
            time.sleep(2)


def duration(path):
    out = subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                   "-of", "csv=p=0", str(path)], text=True)
    return float(out.strip())


def detect_silences(path):
    r = subprocess.run(["ffmpeg", "-i", str(path), "-af", "silencedetect=noise=-38dB:d=0.3",
                        "-f", "null", "-"], capture_output=True, text=True)
    starts = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", r.stderr)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", r.stderr)]
    return [(max(a, 0.0), ends[i] if i < len(ends) else None) for i, a in enumerate(starts)]


def gemini_single_pass(steps, opt):
    """सबै वाक्य एउटै Gemini request मा बोल्न लगाएर, बीचका pause बाट वाक्य छुट्याउँछ।"""
    sents = [x for st in steps for x in st]
    n = len(sents)
    src = AUD / "all.audio"
    _gemini(" <long pause> ".join(sents), src, opt)
    total = duration(src)
    sil = [(a, b) for a, b in detect_silences(src) if b is not None and a > 0.2 and b < total - 0.1]
    if len(sil) < n - 1:
        raise RuntimeError(f"वाक्य छुट्याउन सकिएन (pause {len(sil)}/{n - 1})")
    best = sorted(sorted(sil, key=lambda x: x[1] - x[0], reverse=True)[:n - 1])
    bounds, prev = [], 0.0
    for a, b in best:
        bounds.append((prev, a))
        prev = b
    bounds.append((prev, total))
    rates = [(e - st) / max(1, len(t)) for (st, e), t in zip(bounds, sents)]
    med = sorted(rates)[len(rates) // 2]
    if any(r > med * 2.5 or r < med / 2.5 for r in rates):
        raise RuntimeError("वाक्य-विभाजन मेल खाएन")
    files = []
    for i, (st, e) in enumerate(bounds):
        f = AUD / f"{i:03d}.audio"
        run(["ffmpeg", "-y", "-i", str(src), "-ss", f"{st:.3f}", "-t", f"{max(e - st, 0.2):.3f}",
             "-f", "wav", str(f)])
        files.append(f)
    print(f"✓ एउटै Gemini request बाट {n} वाक्य छुट्याइयो")
    return files


def make_voice(steps, voice=None, stop_on_fail=False):
    """हरेक वाक्य छुट्टाछुट्टै बोल्न लगाउँछ, ताकि लेख र आवाज ठ्याक्कै मिलोस्।"""
    opt = VOICE_OPTIONS[voice or VOICE]
    pre = None
    if opt["kind"] == "gemini" and GEMINI_BATCH:
        try:
            pre = gemini_single_pass(steps, opt)
        except Exception as e:
            print(f"एउटै request बाट भएन, वाक्य-वाक्य गरी प्रयास गर्दै: {e}")
            VOICE_LOG.append(f"single-pass: {str(e)[:200]}")
    plan, ok, n = [], 0, 0
    for sents in steps:
        t, items = 0.5, []
        for text in sents:
            f, a = AUD / f"{n:03d}.audio", None
            n += 1
            try:
                if not pre:
                    tts(text, f, voice, strict=stop_on_fail)
                speed_up(f, VOICE_SPEED)
                a = duration(f)
                ok += 1
                print(f"  ✓ {ok}: {text[:28]}")
            except Exception as e:
                print("voice failed:", text, "->", e)
                if stop_on_fail:
                    raise
            items.append(dict(text=text, start=round(t, 2), dur=round(a or max(1.5, len(text) * 0.07), 2),
                              file=f if a else None))
            t += items[-1]["dur"] + 0.2
        plan.append(dict(sent=items, dur=round(max(5.0, t + 1.2), 2)))
    return plan, ok


NOISE_DB = -38
SPLIT_FALLBACK = False


def _silences(path):
    r = subprocess.run(["ffmpeg", "-i", str(path), "-af", f"silencedetect=noise={NOISE_DB}dB:d=0.15",
                        "-f", "null", "-"], capture_output=True, text=True)
    starts = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", r.stderr)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", r.stderr)]
    return starts, ends


def split_by_pauses(path, sents):
    """एउटै लामो आवाजलाई वाक्य-वाक्यमा काट्ने बिन्दुहरू (सेकेन्ड) फिर्ता गर्छ।"""
    total = duration(path)
    starts, ends = _silences(path)
    if len(starts) > len(ends):
        ends.append(total)
    pairs = list(zip(starts, ends))
    lead, tail = 0.0, total
    if pairs and pairs[0][0] <= 0.05:          # सुरुको चुपचाप
        lead = pairs[0][1]
        pairs = pairs[1:]
    if pairs and pairs[-1][1] >= total - 0.05:  # अन्तिमको चुपचाप
        tail = pairs[-1][0]
        pairs = pairs[:-1]
    n = len(sents)
    chars = [max(1, len(x)) for x in sents]
    internal = pairs
    cuts = None
    if len(internal) >= n - 1:
        top = sorted(sorted(internal, key=lambda p: p[1] - p[0], reverse=True)[:n - 1])
        pts = [lead] + [(a + b) / 2 for a, b in top] + [tail]
        rates = [(pts[i + 1] - pts[i]) / chars[i] for i in range(n)]
        med = sorted(rates)[n // 2]
        if all(0.4 * med <= r <= 2.3 * med for r in rates):
            cuts = pts
    if cuts is None:
        global SPLIT_FALLBACK
        SPLIT_FALLBACK = True
        print("⚠ वाक्य-सीमा pause बाट पत्ता लागेन, अक्षर-अनुपातबाट बाँड्दै")
        span, cum, cuts = tail - lead, 0, [lead]
        for c in chars:
            cum += c
            cuts.append(lead + span * cum / sum(chars))
    return cuts


def _plan_from_audio(full, steps):
    """एउटै लामो आवाज फाइललाई वाक्य-वाक्यमा काटेर योजना (plan) बनाउँछ।"""
    cuts = split_by_pauses(full, [t for st in steps for t in st])
    plan, k, ok = [], 0, 0
    for st in steps:
        t, items = 0.5, []
        for sent in st:
            a, b = cuts[k], cuts[k + 1]
            k += 1
            f = AUD / f"s{k:03d}.wav"
            run(["ffmpeg", "-y", "-i", str(full), "-ss", f"{a:.3f}", "-t", f"{b - a:.3f}",
                 "-ar", "44100", "-ac", "2", str(f)])
            d = duration(f)
            ok += 1
            print(f"  ✓ {ok}: {sent[:28]} ({d:.1f}s)")
            items.append(dict(text=sent, start=round(t, 2), dur=round(d, 2), file=f))
            t += d + 0.05
        plan.append(dict(sent=items, dur=round(max(5.0, t + 1.2), 2)))
    return plan, ok


def make_voice_single(steps, voice=None):
    """पूरै narration एउटै Gemini request मा बनाउँछ (free quota बचाउन), अनि वाक्य-वाक्य काट्छ।"""
    parts = []
    for st in steps:
        for j, t in enumerate(st):
            parts += [t, "<short pause>" if j < len(st) - 1 else "<long pause>"]
    text = " ".join(parts[:-1])
    full = AUD / "full.audio"
    print(f"Gemini लाई एउटै request ({len(text)} अक्षर) पठाउँदै ...")
    tts(text, full, voice, strict=True)
    speed_up(full, VOICE_SPEED)
    return _plan_from_audio(full, steps)


def find_external_voice(iso):
    """आफ्नै रेकर्ड गरेको आवाज: rashifal/voice/<आजको-मिति>.mp3 (वा wav, m4a ...). पुरानो फाइल आज प्रयोग हुँदैन।"""
    p = os.environ.get("VOICE_FILE")
    if p and Path(p).exists():
        return Path(p)
    for ext in ("wav", "mp3", "m4a", "aac", "ogg", "opus", "flac"):
        f = ROOT / "voice" / f"{iso}.{ext}"
        if f.exists():
            return f
    return None


def make_voice_external(steps, src):
    global NOISE_DB, SPLIT_FALLBACK
    full = AUD / "external.wav"
    run(["ffmpeg", "-y", "-i", str(src), "-ar", "44100", "-ac", "1", str(full)])
    sents = [t for st in steps for t in st]
    for db in (-38, -34, -30, -45):          # रेकर्डिङमा पृष्ठभूमि आवाज भए धेरै चुपचाप-स्तर प्रयास
        NOISE_DB, SPLIT_FALLBACK = db, False
        split_by_pauses(full, sents)
        if not SPLIT_FALLBACK:
            break
    if SPLIT_FALLBACK:
        VOICE_LOG.append("बाहिरी आवाज: वाक्य बीचको pause पत्ता लागेन, अक्षर-अनुपातले बाँडियो (sync कम सही)")
    return _plan_from_audio(full, steps)


def write_script(data, steps):
    """आजको स्क्रिप्ट: प्रत्येक वाक्य एक-एक लाइनमा। Actions को Summary पेजमा पनि देखाउँछ।"""
    lines = [s for st in steps for s in st + [""]]
    text = "\n".join(lines).strip() + "\n"
    (OUT / "script.txt").write_text(text, encoding="utf-8")
    print(text)
    n = sum(1 for x in lines if x)
    md = ["### 📝 आजको स्क्रिप्ट", f"- मिति: {data['d1']} ({data['d2']})", f"- जम्मा वाक्य: {n}",
          "- प्रत्येक वाक्य पछि **१ सेकेन्ड रोकेर** पढ्नुहोस्। पृष्ठभूमि संगीत/आवाज नराख्नुहोस्।",
          "- वाक्य यही क्रममा, शब्द जस्ताको तस्तै पढ्नुहोस् (लेख र आवाज मिल्नको लागि)।",
          f"- लेखको स्रोत: **{'हाम्रो पत्रो' if data.get('credit') else 'आफ्नै बनाइएको (हाम्रो पत्रोबाट आएन)'}** — {HP_STATUS}",
          f"- रेकर्ड भएपछि फाइल यो नामले राख्नुहोस्: `rashifal/voice/{data['iso']}.mp3` (वा .wav / .m4a)",
          "", "```text", text.strip(), "```"]
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write("\n".join(md) + "\n")


def concat_wavs(parts, out, extra=None):
    lst = AUD / f"{out.stem}_list.txt"
    lst.write_text("".join(f"file '{p}'\n" for p in parts))
    cmd = ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst)]
    cmd += extra if extra else ["-c", "copy"]
    run(cmd + [str(out)])


def build_voice_track(plan):
    parts = []
    for i, p in enumerate(plan):
        w = AUD / f"v{i:02d}.wav"
        items = [s for s in p["sent"] if s["file"]]
        if not items:
            run(["ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
                 "-t", str(p["dur"]), str(w)])
        else:
            cmd, flt = ["ffmpeg", "-y"], []
            for j, s in enumerate(items):
                cmd += ["-i", str(s["file"])]
                flt.append(f"[{j}]adelay={int(s['start'] * 1000)}:all=1[a{j}]")
            mix = "".join(f"[a{j}]" for j in range(len(items)))
            flt.append(f"{mix}amix=inputs={len(items)}:normalize=0:duration=longest,"
                       f"apad=whole_dur={p['dur']}[o]")
            run(cmd + ["-filter_complex", ";".join(flt), "-map", "[o]", "-t", str(p["dur"]),
                       "-ar", "44100", "-ac", "2", str(w)])
        parts.append(w)
    voice = AUD / "voice.wav"
    concat_wavs(parts, voice, ["-af", "loudnorm=I=-16:TP=-1.5:LRA=11", "-ar", "44100", "-ac", "2"])
    return voice


# ---------- साउन्ड इफेक्ट: हरेक स्लाइडमा "whoosh" + मन्दिरको घण्टी ----------
def build_sfx_track(plan):
    sfx = AUD / "sfx.wav"
    run(["ffmpeg", "-y",
         "-f", "lavfi", "-i", "anoisesrc=d=1.4:color=pink:amplitude=0.6",
         "-f", "lavfi", "-i", "aevalsrc=exp(-1.6*t)*(0.5*sin(2*PI*660*t)+0.3*sin(2*PI*1822*t)"
                             "+0.2*sin(2*PI*3564*t)):s=44100:d=3.2",
         "-filter_complex",
         "[0]bandpass=f=1200:width_type=h:w=1500,afade=t=in:d=0.7,afade=t=out:st=0.7:d=0.7,volume=0.5,"
         "aformat=sample_rates=44100:channel_layouts=stereo[w];"
         "[1]adelay=1400:all=1,aformat=sample_rates=44100:channel_layouts=stereo[b];"
         "[w][b]amix=inputs=2:normalize=0:duration=longest", str(sfx)])
    parts = []
    for i, p in enumerate(plan):
        w = AUD / f"e{i:02d}.wav"
        run(["ffmpeg", "-y", "-i", str(sfx), "-af", f"apad=whole_dur={p['dur']}", "-t", str(p["dur"]), str(w)])
        parts.append(w)
    track = AUD / "sfx_track.wav"
    concat_wavs(parts, track)
    return track


# ---------- भक्ति पृष्ठभूमि संगीत ----------
def music_track(total):
    for p in (REPO / "music.mp3", REPO / "assets" / "music.mp3"):
        if p.exists():
            return p          # आफ्नै भक्ति संगीत राख्नुभयो भने त्यही प्रयोग हुन्छ
    u = "(t-9*floor(t/9))"
    drone = ("(0.75+0.25*sin(2*PI*0.08*t))*(0.30*sin(2*PI*130.81*t)+0.22*sin(2*PI*261.63*t)"
             "+0.16*sin(2*PI*196.22*t)+0.10*sin(2*PI*392.44*t)+0.10*sin(2*PI*65.41*t)+0.06*sin(2*PI*523.25*t))")
    bell = (f"exp(-0.7*{u})*(0.45*sin(2*PI*660*{u})+0.30*sin(2*PI*1822*{u})"
            f"+0.15*sin(2*PI*3564*{u})+0.10*sin(2*PI*5300*{u}))")
    pad = AUD / "pad.wav"
    d = f"{total + 5:.0f}"
    run(["ffmpeg", "-y", "-f", "lavfi", "-i", f"aevalsrc={drone}:s=44100:d={d}",
         "-f", "lavfi", "-i", f"aevalsrc={bell}:s=44100:d={d}",
         "-filter_complex", "[0]volume=0.7[a];[1]volume=0.5[b];[a][b]amix=inputs=2:normalize=0,"
                            "aecho=0.8:0.85:700|1100:0.35|0.25,highpass=f=60", str(pad)])
    return pad


def write_summary(voice_used, ok):
    """Actions run को Summary पेजमा आवाज रिपोर्ट देखाउँछ।"""
    lines = ["### 🎙 आवाज रिपोर्ट",
             f"- प्रयोग भएको आवाज: **{voice_used}**",
             f"- Gemini model: `{_MODELS[0] if _MODELS else '-'}`",
             f"- Gemini नेपाली आवाज: `{', '.join(_VOICE_CACHE.values()) or '-'}` (index {GEMINI_VOICE_INDEX})",
             f"- बनेका वाक्य: {ok}",
             f"- गति: {VOICE_SPEED}x"]
    if voice_used == "google" and VOICE_OPTIONS[VOICE]["kind"] == "gemini":
        lines.append("- ⚠ **Gemini बाट बन्न सकेन, Google आवाज प्रयोग भयो**")
    if VOICE_LOG:
        lines.append("- त्रुटिहरू:")
        lines += [f"  - `{e[:230]}`" for e in VOICE_LOG[-4:]]
    text = "\n".join(lines)
    print(text)
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(text + "\n")


def main():
    now = datetime.now(ZoneInfo("Asia/Kathmandu"))
    data, iso = build_data(now)
    shutil.rmtree(OUT, ignore_errors=True)
    FRAMES.mkdir(parents=True)
    AUD.mkdir(parents=True)

    steps = ([split_sentences(data["intro"])]
             + [sign_sentences(s) for s in data["signs"]]
             + [split_sentences(data["outro"])])
    if "--script-only" in sys.argv:
        write_script(data, steps)
        return
    voice_used = VOICE
    ext = find_external_voice(iso)
    if ext:
        print(f"आफ्नै आवाज फाइल प्रयोग गर्दै: {ext}")
        plan, ok = make_voice_external(steps, ext)
        voice_used = f"बाहिरी फाइल ({ext.name})"
    elif VOICE_OPTIONS[VOICE]["kind"] == "gemini":
        try:
            plan, ok = make_voice_single(steps, VOICE)
        except Exception as e:
            print(f"⚠ Gemini बाट आवाज बन्न सकेन ({e}). सबै आवाज Google (gTTS) मा बनाउँदै।")
            print("::warning::Gemini आवाज बन्न सकेन - Google आवाज प्रयोग भयो। माथिको 'gemini error' लाइन हेर्नुहोस्।")
            VOICE_LOG.append(str(e))
            voice_used = "google"
            plan, ok = make_voice(steps, "google")
    else:
        plan, ok = make_voice(steps, VOICE)
    print(f"आवाज: {ok} वाक्य बने ({voice_used})")
    write_summary(voice_used, ok)
    if ok == 0:
        raise SystemExit("❌ आवाज बन्न सकेन। माथिका 'failed' लाइनहरू हेर्नुहोस्।")
    data["timing"] = [dict(dur=p["dur"], sent=[{k: v for k, v in s.items() if k != "file"}
                                               for s in p["sent"]]) for p in plan]

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": W, "height": H})
        page.goto((ROOT / "template.html").as_uri())
        total = page.evaluate("d => setup(d)", data)
        frames = int(total * FPS)
        print(f"{total}s, {frames} frames")
        for i in range(frames):
            page.evaluate("t => render(t)", i / FPS)
            page.screenshot(path=str(FRAMES / f"{i:05d}.jpg"), type="jpeg", quality=92)
        browser.close()

    voice = build_voice_track(plan)
    sfx = build_sfx_track(plan)
    music = music_track(total)
    video = OUT / f"rashifal_{iso}.mp4"
    flt = (f"[1:a]asplit=2[v1][v2];"
           f"[2:a]volume={MUSIC_VOLUME},afade=t=in:d=2,afade=t=out:st={total - 2.5:.2f}:d=2.5[m0];"
           f"[m0][v1]sidechaincompress=threshold=0.02:ratio=6:attack=30:release=600[m];"
           f"[3:a]volume={SFX_VOLUME}[s];"
           f"[v2][m][s]amix=inputs=3:duration=first:normalize=0,alimiter=limit=0.95[a]")
    run(["ffmpeg", "-y", "-framerate", str(FPS), "-i", str(FRAMES / "%05d.jpg"),
         "-i", str(voice), "-stream_loop", "-1", "-i", str(music), "-i", str(sfx),
         "-filter_complex", flt, "-map", "0:v", "-map", "[a]",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18", "-preset", "medium",
         "-c:a", "aac", "-b:a", "192k", "-t", f"{total:.2f}", "-movflags", "+faststart", str(video)])
    shutil.copy(video, OUT / "rashifal_latest.mp4")
    shutil.rmtree(FRAMES)
    shutil.rmtree(AUD)
    (OUT / "caption.txt").write_text(
        f"🔮 आजको राशिफल | {data['d1']}\n{data['d2']}\n\n"
        + (f"{data['credit']} (hamropatro.com)\n\n" if data.get("credit") else "")
        + "आफ्नो राशि कमेन्टमा लेख्नुहोस्।\n\n#राशिफल #आजकोराशिफल #Chitwan",
        encoding="utf-8")
    print("done:", video)


if __name__ == "__main__":
    main()
