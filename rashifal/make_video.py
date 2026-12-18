"""Daily Rashifal video (1080x1350) - Playwright frames + ffmpeg."""
import hashlib, json, shutil, subprocess
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import nepali_datetime
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent      # rashifal/
REPO = ROOT.parent
OUT = REPO / "output"
FRAMES = OUT / "frames"
FPS, W, H = 24, 1080, 1350
PRESENTER_NAME = "ज्योतिषाचार्य"             # <- आफ्नो नाम यहाँ राख्नुहोस्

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


def build_data(now):
    bs = nepali_datetime.date.from_datetime_date(now.date())
    iso = now.strftime("%Y-%m-%d")
    # वैकल्पिक: rashifal/today.json ({"मेष": "आजको लेख", ...}) राखेमा त्यही प्रयोग हुन्छ
    custom = {}
    f = ROOT / "today.json"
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


def main():
    now = datetime.now(ZoneInfo("Asia/Kathmandu"))
    data, iso = build_data(now)
    shutil.rmtree(OUT, ignore_errors=True)
    FRAMES.mkdir(parents=True)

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

    video = OUT / f"rashifal_{iso}.mp4"
    cmd = ["ffmpeg", "-y", "-framerate", str(FPS), "-i", str(FRAMES / "%05d.jpg")]
    music = REPO / "music.mp3"                 # वैकल्पिक: background music
    if music.exists():
        cmd += ["-stream_loop", "-1", "-i", str(music), "-shortest",
                "-af", f"afade=t=out:st={total - 2}:d=2", "-c:a", "aac", "-b:a", "192k"]
    cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18",
            "-preset", "medium", "-movflags", "+faststart", str(video)]
    subprocess.run(cmd, check=True)
    shutil.copy(video, OUT / "rashifal_latest.mp4")
    shutil.rmtree(FRAMES)
    (OUT / "caption.txt").write_text(
        f"🔮 आजको राशिफल | {data['d1']}\n{data['d2']}\n\n"
        "आफ्नो राशि कमेन्टमा लेख्नुहोस्।\n\n#राशिफल #आजकोराशिफल #Chitwan",
        encoding="utf-8")
    print("done:", video)


if __name__ == "__main__":
    main()
