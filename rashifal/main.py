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

    if tname in ("पूर्णिमा", "औंसी"):
        banner = f"आज {tname} हो!"
    else:
        banner = f"आज {short_paksha} {tname} हो!"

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
- प्रत्येकको text सरल नेपालीमा, अधिकतम १० शब्द (५५ अक्षरभन्दा कम), सकारात्मक र सामान्य (पैसा/स्वास्थ्यको पक्का भविष्यवाणी नगर्ने)।
- प्रत्येक राशिको text फरक हुनुपर्छ।
- color: नेपालीमा एक शुभ रंग (सेतो, रातो, पहेंलो, खैरो, केसरी, निलो, गुलाबी, हरियो, सिन्दूरी, कालो, बैजनी मध्ये)।
- number: १ देखि ९ बीचको एउटा अंक, नेपाली अंकमा।

केवल JSON array फर्काऊ, ठीक १२ वटा object: [{{"text":"...","color":"...","number":"..."}}]"""
    url = ("https://generativelanguage.googleapis.com/v1beta/models/"
           f"gemini-3.5-flash-lite:generateContent?key={os.environ['GEMINI_API_KEY']}")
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
W, H = 1122, 1402
CSS = """
*{box-sizing:border-box;margin:0;padding:0}
body{width:1122px;height:1402px;position:relative;overflow:hidden;color:#fff;
font-family:'Noto Sans Devanagari',sans-serif;font-weight:800;
background:radial-gradient(ellipse at 50% 20%,#2a66ee 0%,#1a4bd0 35%,#0e2ca8 70%,#081a78 100%)}
.abs{position:absolute}
.wheel{left:0;top:0;width:268px}
.temple{right:0;top:0;width:160px}
.brand{left:272px;top:34px;font-size:58px;font-weight:900;line-height:1.1;white-space:nowrap;
-webkit-text-stroke:5px #0b1d6e;paint-order:stroke fill}
.brand .g{color:#ffd23a}
.tag{left:286px;top:104px;background:linear-gradient(#e61c25,#b30d15);border:3px solid #fff;border-radius:10px;
padding:0 20px;font-size:24px;font-weight:900;line-height:38px;white-space:nowrap}
.a1{left:580px;top:12px;width:380px;text-align:center;font-size:60px;font-weight:900;line-height:1.1;
-webkit-text-stroke:6px #0b1d6e;paint-order:stroke fill}
.b1{left:580px;top:62px;width:380px;text-align:center;font-size:112px;font-weight:900;line-height:1.1;
background:linear-gradient(#fff6a8,#ffc61a 55%,#ff9a00);-webkit-background-clip:text;background-clip:text;color:transparent;
filter:drop-shadow(0 5px 0 #7a3b00) drop-shadow(0 0 6px #5a2a00)}
.date{left:222px;top:192px;width:693px;height:62px;border-radius:34px;text-align:center;font-size:38px;font-weight:900;
line-height:56px;background:linear-gradient(#f0222b,#a30a12);border:3px solid #ffd23a;box-shadow:0 0 14px #ffb300}
.grid{left:15px;top:258px;width:1092px;display:grid;grid-template-columns:repeat(3,358px);
grid-template-rows:192px 170px 183px 170px;gap:8px 9px}
.card{position:relative;border:3px solid #f5c542;border-radius:24px;overflow:hidden;
background:linear-gradient(#10329a,#0a2478);box-shadow:0 0 10px rgba(255,200,60,.55)}
.ic{position:absolute;left:6px;top:6px;width:128px;bottom:54px;display:flex;align-items:center;justify-content:center;
font-family:'DejaVu Sans',sans-serif;font-size:80px;color:#ffc61a}
.ic img{max-width:128px;max-height:100%;object-fit:contain;filter:drop-shadow(0 3px 3px rgba(0,0,0,.45))}
.tx{position:absolute;left:134px;right:6px;top:4px}
.tx h2{font-size:36px;font-weight:900;text-align:center;line-height:1.05;
-webkit-text-stroke:3px #06154f;paint-order:stroke fill}
.tx p{font-size:19px;font-weight:800;text-align:center;line-height:1.22;
display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden}
.pill{position:absolute;left:12px;right:12px;bottom:8px;height:38px;border-radius:20px;border:2px solid #fff;
color:#12122a;font-size:22px;font-weight:900;line-height:34px;text-align:center;white-space:nowrap}
.sp{left:12px;top:1022px;width:1098px;height:268px;border:3px solid #f5c542;border-radius:24px;
background:linear-gradient(#0c2c9a,#071c78);box-shadow:0 0 10px rgba(255,200,60,.5)}
.lab{position:absolute;left:50%;top:-27px;transform:translateX(-50%);height:52px;padding:0 64px;border-radius:30px;
background:linear-gradient(#f0222b,#a30a12);border:3px solid #ffd23a;font-size:38px;font-weight:900;line-height:46px;white-space:nowrap}
.lamp{left:20px;top:26px;width:84px;
-webkit-mask-image:radial-gradient(ellipse at 50% 50%,#000 55%,transparent 78%);
mask-image:radial-gradient(ellipse at 50% 50%,#000 55%,transparent 78%)}
.l1{left:150px;top:30px;font-size:32px;font-weight:900;line-height:1.3}
.l1 i,.r1 i{color:#ffd23a;font-style:normal}
.vd{left:392px;top:26px;height:92px;border-left:2px solid #f5c54299}
.r1{left:410px;top:22px;font-size:24px;font-weight:800;line-height:1.3;white-space:nowrap}
.banner{left:0;right:0;top:122px;height:46px;background:linear-gradient(#e61c25,#8e0710);
font-size:36px;font-weight:900;line-height:44px;text-align:center}
.c1{left:84px;top:176px;width:250px}
.c2{left:405px;top:172px;width:400px}
.c3{left:880px;top:176px;width:215px;white-space:nowrap}
.hd{font-size:29px;font-weight:900;color:#ffd23a;line-height:1.2}
.c3 .hd{font-size:24px}
.dt{font-size:22px;font-weight:800;line-height:1.25}
.clock{left:14px;top:178px;width:64px}
.warn{left:352px;top:184px;width:42px}
.sun{left:812px;top:180px;width:58px}
.foot{left:0;right:0;top:1308px;text-align:center;font-size:31px;font-weight:900;line-height:1.3;white-space:nowrap}
"""

PILLS = {"सेतो": "#fff", "रातो": "#ff9db8", "पहेंलो": "#ffd23a", "पहेलो": "#ffd23a", "खैरो": "#ffc61a",
         "केसरी": "#ffa726", "निलो": "#8fd3ff", "गुलाबी": "#ff9ccf", "हरियो": "#7dff6a",
         "सिन्दूरी": "#ff9db8", "कालो": "#cfcfcf", "बैजनी": "#d7a8ff"}


def build_html(today, p, rashi, A):
    """A = folder with cut-out assets (or None)."""
    bs = nepali_datetime.date.from_datetime_date(today)
    date_line = (f"{nd(f'{bs.day:02d}')} {MONTHS[bs.month - 1]} {nd(bs.year)} • "
                 f"{WEEKDAYS[today.weekday()]} | {nd(today.day)} {EN_MONTHS[today.month - 1]} {nd(today.year)}")

    def img(name, cls):
        f = A / f"{name}.png" if A else None
        return f'<img class="abs {cls}" src="{f.as_uri()}">' if f and f.exists() else ""

    cards = ""
    for i, ((name, glyph), r) in enumerate(zip(SIGNS, rashi)):
        f = A / f"z{i + 1}.png" if A else None
        icon = f'<img src="{f.as_uri()}">' if f and f.exists() else glyph + "\uFE0E"
        col = PILLS.get(r["color"], "#fff")
        cards += f"""<div class="card"><div class="ic">{icon}</div>
<div class="tx"><h2>{name}</h2><p>{r['text']}</p></div>
<div class="pill" style="background:{col}">शुभ रंग: {r['color']} | शुभ अंक: {r['number']}</div></div>"""
    sp_l = "".join(f"<div><i>◆</i> {s}</div>" for s in p["special"])
    return f"""<html><head><meta charset="utf-8"><style>{CSS}</style></head><body>
{img('wheel','wheel')}{img('temple','temple')}
<div class="abs brand"><span>हाम्रो</span> <span class="g">चितवन</span></div>
<div class="abs tag">सधै खबर, सत्य खबर</div>
<div class="abs a1">आजको</div><div class="abs b1">राशिफल</div>
<div class="abs date">{date_line}</div>
<div class="abs grid">{cards}</div>
<div class="abs sp">
<div class="lab">आजको विशेष / पञ्चाङ्ग</div>
{img('lamp','lamp')}
<div class="abs l1">{sp_l}</div><div class="abs vd"></div>
<div class="abs r1"><div><i>◆</i> तिथिः {p['tithi']}</div><div><i>◆</i> नक्षत्रः {p['nakshatra']}</div><div><i>◆</i> योगः {p['yoga']}</div></div>
<div class="abs banner">{p['banner']}</div>
{img('clock','clock')}{img('warn','warn')}{img('sun','sun')}
<div class="abs c1"><div class="hd">शुभ समयः</div><div class="dt">अभिजित मुहूर्त {p['abhijit']}</div></div>
<div class="abs c2"><div class="hd">अशुभ समय</div><div class="dt">राहुकाल {p['rahu']} | यमगण्ड {p['yama']} | गुलिकाल {p['gulika']}</div></div>
<div class="abs c3"><div class="hd">सुर्योदयः {p['sunrise_t']}</div><div class="hd">सुर्यास्तः {p['sunset']}</div></div>
</div>
<div class="abs foot">राशिफल तथा शुभ–अशुभ समय परम्परागत ज्योतिषीय मान्यतामा आधारित छन्!</div>
</body></html>"""


def render(html, path):
    tmp = OUT / "card.html"
    tmp.write_text(html, encoding="utf-8")
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        pg = b.new_page(viewport={"width": W, "height": H})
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
    A = None
    ref = next((f for f in (HERE / "assets" / "reference.png", HERE.parent / "reference.png") if f.exists()),
               HERE / "assets" / "reference.png")
    if ref.exists():
        from assets import build_assets
        A = OUT / "assets"
        build_assets(ref, A)
    else:
        print("assets/reference.png not found: using plain icons")
    render(build_html(today, p, rashi, A), img)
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
