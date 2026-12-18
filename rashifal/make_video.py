"""Daily Rashifal video (1080x1350) - Nepali voice + music, Playwright frames + ffmpeg."""
import asyncio, hashlib, json, os, shutil, subprocess, time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import nepali_datetime
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent      # rashifal/
REPO = ROOT.parent
OUT = REPO / "output"
FRAMES = OUT / "frames"
AUD = OUT / "audio"
FPS, W, H = 24, 1080, 1350
PRESENTER_NAME = "ज्योतिषाचार्य"             # <- आफ्नो नाम यहाँ राख्नुहोस्
# आवाज छान्नुहोस्: hindi_male | hindi_female | google | nepali_male | nepali_female
VOICE_OPTIONS = {
    "hindi_male": ("edge", "hi-IN-MadhurNeural"),
    "hindi_female": ("edge", "hi-IN-SwaraNeural"),
    "google": ("gtts", None),
    "nepali_male": ("edge", "ne-NP-SagarNeural"),
    "nepali_female": ("edge", "ne-NP-HemkalaNeural"),
}
VOICE = os.environ.get("RASHIFAL_VOICE") or "hindi_male"
MUSIC_VOLUME = 0.16                          # background music को आवाज (0.05 - 0.3)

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
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def build_data(now):
    bs = nepali_datetime.date.from_datetime_date(now.date())
    iso = now.strftime("%Y-%m-%d")
    custom = {}
    f = ROOT / "today.json"            # वैकल्पिक: {"मेष": "आजको लेख", ...}
    if f.exists():
        custom = json.loads(f.read_text(encoding="utf-8"))
    signs = []
    for i, (n, e, g) in enumerate(SIGNS):
        s = seed(iso, i)
        text = custom.get(n) or f"{OPEN[s % 8]} {ADVICE[(s // 8) % 8]}"
        rates = [55 + (seed(iso, i, j) % 41) for j in range(4)]
        signs.append(dict(n=n, e=e, g=g, text=text, color=COLORS[(s // 64) % 12],
                          num=dg(1 + (s // 768) % 9), r=rates))
    photo = REPO / "presenter.png"
    return dict(
        d1=f"{WEEKDAYS[now.weekday()]}, {BS_MONTHS[bs.month - 1]} {dg(bs.day)}, {dg(bs.year)}",
        d2=f"{dg(now.day)} {AD_MONTHS[now.month - 1]} {dg(now.year)}",
        signs=signs, presenter=PRESENTER_NAME,
        intro="नमस्कार, आजको राशिफलमा स्वागत छ। हेरौं, आज तपाईंको राशिमा के छ।",
        outro="सबैलाई शुभ दिन। आफ्नो राशि कमेन्टमा लेख्नुहोस् र सेयर गर्न नबिर्सनुहोला।",
        photo=photo.as_uri() if photo.exists() else None), iso


# ---------- आवाज ----------
async def _edge(text, path, name):
    import edge_tts
    await edge_tts.Communicate(text, name, rate="-8%").save(str(path))


def tts(text, path, voice=None, strict=False):
    kind, name = VOICE_OPTIONS[voice or VOICE]
    if kind == "edge":
        for attempt in range(3):
            try:
                asyncio.run(_edge(text, path, name))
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
    gTTS(text, lang="ne").save(str(path))


def duration(path):
    out = subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                   "-of", "csv=p=0", str(path)], text=True)
    return float(out.strip())


def make_voice(spoken):
    """हरेक स्लाइडको आवाज बनाउँछ र स्लाइडको समय (timing) फिर्ता गर्छ।"""
    AUD.mkdir(parents=True, exist_ok=True)
    files, timing = [], []
    for i, text in enumerate(spoken):
        f, a = AUD / f"{i:02d}.mp3", None
        try:
            tts(text, f)
            a = duration(f)
        except Exception as e:
            print(f"voice {i} failed:", e)
        files.append(f if a else None)
        a = a or 4.0
        timing.append(dict(dur=round(max(5.0, a + 1.5), 2), talk=round(a * 0.9, 2)))
    return files, timing


def build_voice_track(files, timing):
    parts = []
    for i, (f, t) in enumerate(zip(files, timing)):
        w = AUD / f"p{i:02d}.wav"
        if f:   # आवाज ०.५ सेकेन्डपछि सुरु हुन्छ
            run(["ffmpeg", "-y", "-i", str(f), "-af", f"adelay=500|500,apad=whole_dur={t['dur']}",
                 "-t", str(t["dur"]), "-ar", "44100", "-ac", "2", str(w)])
        else:
            run(["ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
                 "-t", str(t["dur"]), str(w)])
        parts.append(w)
    lst = AUD / "list.txt"
    lst.write_text("".join(f"file '{p}'\n" for p in parts))
    voice = AUD / "voice.wav"
    run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(voice)])
    return voice


def music_track(total):
    for p in (REPO / "music.mp3", REPO / "assets" / "music.mp3"):
        if p.exists():
            return p
    # music.mp3 नभए: ffmpeg ले सफ्ट ambient pad बनाउँछ
    pad = AUD / "pad.wav"
    d = f"{total + 5:.0f}"
    cmd = ["ffmpeg", "-y"]
    for f in (110, 164.81, 220, 277.18, 329.63):
        cmd += ["-f", "lavfi", "-i", f"sine=f={f}:d={d}"]
    cmd += ["-filter_complex",
            "amix=inputs=5:normalize=0,tremolo=f=0.15:d=0.5,aecho=0.8:0.7:600|900:0.4|0.3,lowpass=f=1500",
            str(pad)]
    run(cmd)
    return pad


def main():
    now = datetime.now(ZoneInfo("Asia/Kathmandu"))
    data, iso = build_data(now)
    shutil.rmtree(OUT, ignore_errors=True)
    FRAMES.mkdir(parents=True)

    spoken = [data["intro"]] + [f"{s['n']} राशि। {s['text']}" for s in data["signs"]] + [data["outro"]]
    files, timing = make_voice(spoken)
    ok = sum(1 for f in files if f)
    print(f"आवाज: {ok}/{len(files)} स्लाइडमा बन्यो")
    if ok == 0:
        raise SystemExit("❌ आवाज बन्न सकेन। माथिका 'failed' लाइनहरू हेर्नुहोस्।")
    data["timing"] = timing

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

    voice = build_voice_track(files, timing)
    music = music_track(total)
    video = OUT / f"rashifal_{iso}.mp4"
    flt = (f"[1:a]volume=1.0[v];"
           f"[2:a]volume={MUSIC_VOLUME},afade=t=in:d=1.5,afade=t=out:st={total - 2.5:.2f}:d=2.5[m];"
           f"[v][m]amix=inputs=2:duration=first:normalize=0[a]")
    subprocess.run(["ffmpeg", "-y", "-framerate", str(FPS), "-i", str(FRAMES / "%05d.jpg"),
                    "-i", str(voice), "-stream_loop", "-1", "-i", str(music),
                    "-filter_complex", flt, "-map", "0:v", "-map", "[a]",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18", "-preset", "medium",
                    "-c:a", "aac", "-b:a", "192k", "-t", f"{total:.2f}",
                    "-movflags", "+faststart", str(video)], check=True)
    shutil.copy(video, OUT / "rashifal_latest.mp4")
    shutil.rmtree(FRAMES)
    shutil.rmtree(AUD)
    (OUT / "caption.txt").write_text(
        f"🔮 आजको राशिफल | {data['d1']}\n{data['d2']}\n\n"
        "आफ्नो राशि कमेन्टमा लेख्नुहोस्।\n\n#राशिफल #आजकोराशिफल #Chitwan",
        encoding="utf-8")
    print("done:", video)


if __name__ == "__main__":
    main()
