"""Hamro Chitwan - Daily Rashifal card generator + Facebook publisher (Gemini)."""
import datetime as dt
import json
import math
import os
import pathlib
from zoneinfo import ZoneInfo

import ephem
import nepali_datetime
import requests
from playwright.sync_api import sync_playwright

TZ = ZoneInfo("Asia/Kathmandu")
HERE = pathlib.Path(__file__).parent
OUT = HERE / "output"
OUT.mkdir(exist_ok=True)

DIG = str.maketrans("0123456789", "०१२३४५६७८९")
nd = lambda s: str(s).translate(DIG)

MONTHS = ["बैशाख", "जेष्ठ", "आषाढ", "श्रावण", "भाद्र", "आश्विन",
          "कार्तिक", "मंसिर", "पौष", "माघ", "फाल्गुन", "चैत्र"]
WEEKDAYS = ["सोमबार", "मंगलबार", "बुधबार", "बिहीबार", "शुक्रबार", "शनिबार", "आइतबार"]
EN_MONTHS = ["जनवरी", "फेब्रुअरी", "मार्च", "अप्रिल", "मे", "जुन",
             "जुलाई", "अगस्ट", "सेप्टेम्बर", "अक्टोबर", "नोभेम्बर", "डिसेम्बर"]

SIGNS = [("मेष", "♈"), ("वृष", "♉"), ("मिथुन", "♊"), ("कर्कट", "♋"),
         ("सिंह", "♌"), ("कन्या", "♍"), ("तुला", "♎"), ("वृश्चिक", "♏"),
         ("धनु", "♐"), ("मकर", "♑"), ("कुम्भ", "♒"), ("मीन", "♓")]

TITHIS = ["प्रतिपदा", "द्वितीया", "तृतीया", "चतुर्थी", "पञ्चमी", "षष्ठी", "सप्तमी",
          "अष्टमी", "नवमी", "दशमी", "एकादशी", "द्वादशी", "त्रयोदशी", "चतुर्दशी"]
NAKSHATRAS = ["अश्विनी", "भरणी", "कृत्तिका", "रोहिणी", "मृगशिरा", "आर्द्रा", "पुनर्वसु",
              "पुष्य", "आश्लेषा", "मघा", "पूर्वफाल्गुनी", "उत्तरफाल्गुनी", "हस्त", "चित्रा",
              "स्वाती", "विशाखा", "अनुराधा", "जेष्ठा", "मूल", "पूर्वाषाढा", "उत्तराषाढा",
              "श्रवण", "धनिष्ठा", "शतभिषा", "पूर्वभाद्रपद", "उत्तरभाद्रपद", "रेवती"]
YOGAS = ["विष्कम्भ", "प्रीति", "आयुष्मान", "सौभाग्य", "शोभन", "अतिगण्ड", "सुकर्मा", "धृति",
         "शूल", "गण्ड", "वृद्धि", "ध्रुव", "व्याघात", "हर्षण", "वज्र", "सिद्धि", "व्यतीपात",
         "वरीयान", "परिघ", "शिव", "सिद्ध", "साध्य", "शुभ", "शुक्ल", "ब्रह्म", "ऐन्द्र", "वैधृति"]

# weekday index Mon=0 ; 1-based eighth-of-day segment
RAHU = [2, 7, 5, 6, 4, 3, 8]
YAMA = [4, 3, 2, 1, 7, 6, 5]
GULIKA = [6, 5, 4, 3, 2, 1, 7]
DEITY = ["शिव पूजा", "हनुमान पूजा", "गणेश पूजा", "विष्णु पूजा", "लक्ष्मी पूजा", "शनि पूजा", "सूर्य पूजा"]


# ---------------------------------------------------------------- astronomy
def lons(t):
    d = ephem.Date(t.astimezone(dt.timezone.utc).replace(tzinfo=None))
    s, m = ephem.Sun(), ephem.Moon()
    s.compute(d)
    m.compute(d)
    sl = math.degrees(float(ephem.Ecliptic(s, epoch=d).lon))
    ml = math.degrees(float(ephem.Ecliptic(m, epoch=d).lon))
    ayan = 23.853 + (t.year + t.timetuple().tm_yday / 365.25 - 2000) * 0.01396
    return sl, ml, (sl - ayan) % 360, (ml - ayan) % 360


def tithi_n(t):
    sl, ml, _, _ = lons(t)
    return int(((ml - sl) % 360) // 12) + 1


def nak_n(t):
    return int(lons(t)[3] // (360 / 27))


def yoga_n(t):
    _, _, ss, ms = lons(t)
    return int(((ss + ms) % 360) // (360 / 27))


def find_end(fn, start):
    cur = fn(start)
    t = start
    for _ in range(600):
        t += dt.timedelta(minutes=5)
        if fn(t) != cur:
            return t
    return t


def sun_times(day):
    obs = ephem.Observer()
    obs.lat, obs.lon, obs.elevation = "27.7172", "85.3240", 1300
    obs.pressure = 0
    obs.horizon = "-0:34"
    mid = dt.datetime.combine(day, dt.time(0, 0), TZ).astimezone(dt.timezone.utc)
    obs.date = ephem.Date(mid.replace(tzinfo=None))
    rise = obs.next_rising(ephem.Sun()).datetime().replace(tzinfo=dt.timezone.utc)
    sset = obs.next_setting(ephem.Sun()).datetime().replace(tzinfo=dt.timezone.utc)
    return rise.astimezone(TZ), sset.astimezone(TZ)


def tmin(t):
    h = t.hour % 12 or 12
    return nd(f"{h}:{t.minute:02d}")


def period(t):
    h = t.hour
    if 4 <= h < 12:
        return "बिहान"
    if 12 <= h < 16:
        return "दिउँसो"
    if 16 <= h < 19:
        return "साँझ"
    return "राति"


def end_text(t, today):
    pre = "भोलि " if t.date() > today else ""
    return f"{pre}{period(t)} करिब {tmin(t)} सम्म"


# ---------------------------------------------------------------- panchang
def panchang(today):
    rise, sset = sun_times(today)
    n = tithi_n(rise)
    paksha = "शुक्ल पक्ष" if n <= 15 else "कृष्ण पक्ष"
    if n == 15:
        tname = "पूर्णिमा"
    elif n == 30:
        tname = "औंसी"
    else:
        tname = TITHIS[(n - 1) % 15]
    short_paksha = "शुक्ल" if n <= 15 else "कृष्ण"

    t_end = find_end(tithi_n, rise)
    n_end = find_end(nak_n, rise)
    y_end = find_end(yoga_n, rise)

    wd = today.weekday()
    seg = (sset - rise) / 8
    span = lambda k: f"{tmin(rise + seg * (k - 1))}-{tmin(rise + seg * k)}"

    midday = rise + (sset - rise) / 2
    half = (sset - rise) / 30
    abhijit = f"{tmin(midday - half)}-{tmin(midday + half)}"

    vrata = []
    if n == 4 and n <= 15:
        vrata.append("गणेश चतुर्थी व्रत")
    if tname == "अष्टमी":
        vrata.append("अष्टमी व्रत")
    if tname == "एकादशी":
        vrata.append("एकादशी व्रत")
    if tname == "त्रयोदशी":
        vrata.append("प्रदोष व्रत")
    if tname == "पूर्णिमा":
        vrata.append("पूर्णिमा व्रत")
    if tname == "औंसी":
        vrata.append("औंसी (पितृ तर्पण)")
    special = [DEITY[wd]] + vrata[:1]

    if tname == "पूर्णिमा":
        banner = "आज पूर्णिमा हो!"
    elif tname == "औंसी":
        banner = "आज औंसी हो!"
    else:
        banner = f"आज औंसी होइन, पुर्णिमा पनि होइन — {short_paksha} {tname} हो!"

    return dict(
        special=special, banner=banner,
        tithi=f"{paksha} {tname} ({end_text(t_end, today)})",
        nakshatra=f"{NAKSHATRAS[nak_n(rise)]} ({end_text(n_end, today)})",
        yoga=f"{YOGAS[yoga_n(rise)]} ({end_text(y_end, today)})",
        abhijit=abhijit,
        rahu=span(RAHU[wd]), yama=span(YAMA[wd]), gulika=span(GULIKA[wd]),
        sunrise=f"{period(rise)} {tmin(rise)}".replace("बिहान", "बिहान"),
        sunset=f"{tmin(sset)} साँझ",
        sunrise_t=f"{tmin(rise)} बिहान",
    )


# ---------------------------------------------------------------- rashifal text
def gen_rashifal(today, p):
    prompt = f"""तिमी नेपाली ज्योतिषीय राशिफल लेखक हौ। आजको मिति: {today.isoformat()} ({WEEKDAYS[today.weekday()]}),
तिथि: {p['tithi']}, नक्षत्र: {p['nakshatra']}।

१२ वटै राशि (मेष, वृष, मिथुन, कर्कट, सिंह, कन्या, तुला, वृश्चिक, धनु, मकर, कुम्भ, मीन) को आजको राशिफल लेख।
नियम:
- प्रत्येकको text सरल नेपालीमा, अधिकतम १२ शब्द, सकारात्मक र सामान्य (पैसा/स्वास्थ्यको पक्का भविष्यवाणी नगर्ने)।
- प्रत्येक राशिको text फरक हुनुपर्छ।
- color: नेपालीमा एक शुभ रंग (सेतो, रातो, पहेंलो, खैरो, केसरी, निलो, गुलाबी, हरियो, सिन्दूरी, कालो, बैजनी मध्ये)।
- number: १ देखि ९ बीचको एउटा अंक, नेपाली अंकमा।

केवल JSON array फर्काऊ, ठीक १२ वटा object: [{{"text":"...","color":"...","number":"..."}}]"""
    url = ("https://generativelanguage.googleapis.com/v1beta/models/"
           f"gemini-2.5-flash:generateContent?key={os.environ['GEMINI_API_KEY']}")
    body = {"contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json",
                                 "maxOutputTokens": 8000}}
    for _ in range(3):
        r = requests.post(url, json=body, timeout=120)
        if not r.ok:
            print("Gemini error:", r.status_code, r.text[:300])
            continue
        try:
            raw = r.json()["candidates"][0]["content"]["parts"][0]["text"]
            data = json.loads(raw.replace("```json", "").replace("```", "").strip())
            if len(data) == 12 and all({"text", "color", "number"} <= set(x) for x in data):
                return data
        except (KeyError, IndexError, json.JSONDecodeError):
            pass
    raise RuntimeError("Could not get valid rashifal JSON from Gemini")


# ---------------------------------------------------------------- image
CSS = """
*{box-sizing:border-box;margin:0;padding:0}
body{width:1080px;height:1350px;font-family:'Noto Sans Devanagari',sans-serif;color:#fff;overflow:hidden;
background:radial-gradient(circle at 50% 0%,#1b4fd8 0%,#0a2a9c 45%,#061a6b 100%);position:relative}
body.bg{background:url(BGURL) center/cover}
.head{display:flex;align-items:center;justify-content:space-between;padding:22px 34px 0;height:210px}
.brand h1{font-size:62px;font-weight:900;color:#ffd23a;-webkit-text-stroke:2px #fff;paint-order:stroke fill;line-height:1.1}
.brand h1 span{color:#fff}
.brand .tag{display:inline-block;background:#d3141c;border:2px solid #ffd23a;border-radius:10px;padding:2px 22px;font-size:25px;font-weight:800;margin-top:4px}
.title{text-align:center}
.title .a{font-size:62px;font-weight:900;line-height:1}
.title .b{font-size:122px;font-weight:900;line-height:1.05;color:#ffc61a;-webkit-text-stroke:3px #7a3b00;paint-order:stroke fill;text-shadow:0 6px 0 #a04e00}
.date{margin:0 auto;width:880px;text-align:center;background:linear-gradient(#e0161e,#a30a12);border:3px solid #ffd23a;border-radius:40px;font-size:35px;font-weight:900;padding:2px 0}
.grid{display:grid;grid-template-columns:repeat(3,1fr);gap:14px;padding:18px 18px 0}
.card{background:linear-gradient(#10308f,#08206f);border:3px solid #f5c542;border-radius:22px;height:186px;padding:10px 12px;position:relative;display:flex;flex-direction:column}
.row{display:flex;gap:10px;flex:1}
.ic{width:92px;font-size:78px;line-height:1;color:#ffc61a;text-shadow:0 3px 0 #8a4a00;font-family:'DejaVu Sans',sans-serif;text-align:center;padding-top:10px}
.ic img{width:92px;height:92px;object-fit:contain}
.tx h2{font-size:38px;font-weight:900;text-align:center;line-height:1.1}
.tx p{font-size:19.5px;font-weight:700;line-height:1.3;text-align:center}
.pill{border-radius:30px;font-size:19px;font-weight:900;color:#111;text-align:center;padding:2px 6px;border:2px solid #fff;white-space:nowrap}
.special{margin:14px 18px 0;border:3px solid #f5c542;border-radius:22px;background:linear-gradient(#0a2a9c,#061a6b);position:relative;padding:34px 16px 0}
.special .lab{position:absolute;top:-24px;left:50%;transform:translateX(-50%);background:linear-gradient(#e0161e,#a30a12);border:3px solid #ffd23a;border-radius:30px;padding:0 44px;font-size:32px;font-weight:900;white-space:nowrap}
.sp{display:flex;gap:16px;font-size:21px;font-weight:800;line-height:1.45}
.sp .l{width:330px;padding-left:60px}
.sp .r{flex:1;border-left:2px solid #f5c54288;padding-left:14px}
.banner{margin:8px -16px 0;background:linear-gradient(#e0161e,#8e0710);font-size:30px;font-weight:900;text-align:center;padding:2px 0}
.times{display:flex;font-size:20px;font-weight:800;line-height:1.4;padding:6px 8px;gap:10px}
.times div{flex:1}
.times b{color:#ffd23a;font-size:23px}
.foot{text-align:center;font-size:29px;font-weight:900;margin-top:16px}
"""

PILLS = {"सेतो": "#fff", "रातो": "#ff9db8", "पहेंलो": "#ffd23a", "पहेलो": "#ffd23a", "खैरो": "#ffc61a",
         "केसरी": "#ffa726", "निलो": "#8fd3ff", "गुलाबी": "#ff9ccf", "हरियो": "#7dff6a",
         "सिन्दूरी": "#ff9db8", "कालो": "#cfcfcf", "बैजनी": "#d7a8ff"}


def build_html(today, p, rashi):
    bs = nepali_datetime.date.from_datetime_date(today)
    date_line = (f"{nd(f'{bs.day:02d}')} {MONTHS[bs.month - 1]} {nd(bs.year)} • "
                 f"{WEEKDAYS[today.weekday()]} | {nd(today.day)} {EN_MONTHS[today.month - 1]} {nd(today.year)}")
    cards = ""
    for i, ((name, glyph), r) in enumerate(zip(SIGNS, rashi)):
        icon_file = HERE / "assets" / "zodiac" / f"{i + 1}.png"
        icon = (f'<img src="{icon_file.as_uri()}">' if icon_file.exists() else glyph + "\uFE0E")
        col = PILLS.get(r["color"], "#fff")
        cards += f"""<div class="card"><div class="row"><div class="ic">{icon}</div>
<div class="tx"><h2>{name}</h2><p>{r['text']}</p></div></div>
<div class="pill" style="background:{col}">शुभ रंग: {r['color']} | शुभ अंक: {r['number']}</div></div>"""
    sp_l = "".join(f"<div>◆ {s}</div>" for s in p["special"])
    bg = HERE / "assets" / "rashifal_bg.jpg"
    css = CSS.replace("BGURL", bg.as_uri()) if bg.exists() else CSS
    body_cls = "bg" if bg.exists() else ""
    return f"""<html><head><meta charset="utf-8"><style>{css}</style></head><body class="{body_cls}">
<div class="head"><div class="brand"><h1><span>हाम्रो</span> चितवन</h1><div class="tag">सधै खबर, सत्य खबर</div></div>
<div class="title"><div class="a">आजको</div><div class="b">राशिफल</div></div></div>
<div class="date">{date_line}</div>
<div class="grid">{cards}</div>
<div class="special"><div class="lab">आजको विशेष / पञ्चाङ्ग</div>
<div class="sp"><div class="l">{sp_l}</div><div class="r"><div>◆ तिथिः {p['tithi']}</div>
<div>◆ नक्षत्रः {p['nakshatra']}</div><div>◆ योगः {p['yoga']}</div></div></div>
<div class="banner">{p['banner']}</div>
<div class="times"><div><b>शुभ समयः</b><br>अभिजित मुहूर्त {p['abhijit']}</div>
<div><b>⚠ अशुभ समय</b><br>राहुकाल {p['rahu']} | यमगण्ड {p['yama']} | गुलिकाल {p['gulika']}</div>
<div><b>सुर्योदयः</b> {p['sunrise_t']}<br><b>सुर्यास्तः</b> {p['sunset']}</div></div></div>
<div class="foot">राशिफल तथा शुभ–अशुभ समय परम्परागत ज्योतिषीय मान्यतामा आधारित छन्!</div>
</body></html>"""


def render(html, path):
    tmp = OUT / "card.html"
    tmp.write_text(html, encoding="utf-8")
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        pg = b.new_page(viewport={"width": 1080, "height": 1350})
        pg.goto(tmp.resolve().as_uri())
        pg.wait_for_timeout(800)
        pg.screenshot(path=str(path))
        b.close()


# ---------------------------------------------------------------- facebook
def post_facebook(img, caption):
    page_id, token = os.environ["FB_PAGE_ID"], os.environ["FB_PAGE_TOKEN"]
    with open(img, "rb") as f:
        r = requests.post(f"https://graph.facebook.com/v21.0/{page_id}/photos",
                          data={"caption": caption, "access_token": token, "published": "true"},
                          files={"source": f}, timeout=120)
    if not r.ok:
        raise RuntimeError(f"Facebook error {r.status_code}: {r.text}")
    print("Posted:", r.json())


def main():
    today = dt.datetime.now(TZ).date()
    p = panchang(today)
    print("Panchang:", p)
    rashi = gen_rashifal(today, p)
    img = OUT / f"rashifal_{today.isoformat()}.png"
    render(build_html(today, p, rashi), img)
    print("Saved", img)
    caption = (f"🌟 आजको राशिफल | {WEEKDAYS[today.weekday()]}\n\n"
               "१२ वटै राशिको आजको फल, शुभ रंग, शुभ अंक र पञ्चाङ्ग माथिको फोटोमा हेर्नुहोस्। 🙏\n\n"
               "#राशिफल #आजकोराशिफल #हाम्रोचितवन #Chitwan #Nepal")
    if os.getenv("DRY_RUN") == "1":
        print("DRY_RUN: not posting")
        return
    post_facebook(img, caption)


if __name__ == "__main__":
    main()
