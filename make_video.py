"""Hamro Chitwan - automated Nepali news video bulletin."""
import os, sys, io, json, re, glob, wave, base64, shutil, subprocess, datetime, asyncio, time
try:
    sys.stdout.reconfigure(line_buffering=True)
    sys.stderr.reconfigure(line_buffering=True)
except Exception:
    pass

import requests, feedparser
from html import unescape
from urllib.parse import urljoin, urlparse
from mutagen.mp3 import MP3
from PIL import Image, ImageDraw, ImageFont, ImageFilter


try:
    import imageio_ffmpeg
    FFMPEG = shutil.which("ffmpeg") or imageio_ffmpeg.get_ffmpeg_exe()
except Exception:
    FFMPEG = "ffmpeg"

# ============================ SETTINGS ============================
ALLOW_ARTICLE_PHOTOS = True
GEMINI_VOICE = os.environ.get("GEMINI_VOICE", "Charon")
SPEED = 1.0
MUSIC_TARGET_DB = -40
VOICE_LUFS = -15
CLIP_TIMEOUT = 420

MODE = sys.argv[1] if len(sys.argv) > 1 else "morning"
if MODE not in ("morning", "evening"):
    raise SystemExit("MODE morning वा evening हुनुपर्छ।")

NPT = datetime.timezone(datetime.timedelta(hours=5, minutes=45))
NOW = datetime.datetime.now(NPT)
OUT = "out"
os.makedirs(OUT, exist_ok=True)

W, H = 1920, 1080
FPS = 30

BOT_CONTACT = os.environ.get("BOT_CONTACT", "https://fb.com/ilovechitwan")
UA = {"User-Agent": f"HamroChitwanBot/1.0 ({BOT_CONTACT}; Nepali news video bot)"}
BROWSER_UA = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36"
}

GEMINI_KEY = os.environ.get("GEMINI_API_KEY", "")
MODEL = None
NAMES = []
PRIVACY = "public"

MAX_AGE_HOURS = int(os.environ.get("MAX_AGE_HOURS", "18"))

FEEDS = [
    "https://www.onlinekhabar.com/feed",
    "https://www.setopati.com/feed",
    "https://ujyaaloonline.com/rss",
    "https://feeds.bbci.co.uk/nepali/rss.xml",
    "https://feeds.bbci.co.uk/news/world/rss.xml",
    "https://rss.cnn.com/rss/edition_world.rss",
    "https://news.google.com/rss/search?q=Chitwan&hl=ne&gl=NP&ceid=NP:ne",
    "https://news.google.com/rss/search?q=Nepal&hl=ne&gl=NP&ceid=NP:ne",
    "https://news.google.com/rss/headlines/section/topic/WORLD?hl=ne&gl=NP&ceid=NP:ne",
]

MONTHS = [
    "जनवरी", "फेब्रुअरी", "मार्च", "अप्रिल", "मे", "जुन",
    "जुलाई", "अगस्ट", "सेप्टेम्बर", "अक्टोबर", "नोभेम्बर", "डिसेम्बर"
]


def deva(s):
    return str(s).translate(str.maketrans("0123456789", "०१२३४५६७८९"))


DATE_STR = deva(f"{NOW.day} {MONTHS[NOW.month - 1]} {NOW.year}")

BS_MONTHS = [
    "बैशाख", "जेठ", "असार", "श्रावण", "भदौ", "असोज",
    "कार्तिक", "मङ्सिर", "पौष", "माघ", "फागुन", "चैत"
]
BS_2083 = [31, 31, 32, 31, 31, 31, 30, 29, 30, 29, 30, 30]


def bs_date_str():
    d = NOW.date()
    try:
        import nepali_datetime
        n = nepali_datetime.date.from_datetime_date(d)
        y, m, dd = n.year, n.month, n.day
    except Exception:
        off = (d - datetime.date(2026, 4, 14)).days
        if not 0 <= off < sum(BS_2083):
            return DATE_STR
        y, m = 2083, 0
        while off >= BS_2083[m]:
            off -= BS_2083[m]
            m += 1
        m, dd = m + 1, off + 1
    return deva(f"{y} {BS_MONTHS[m - 1]} {dd} गते")


class FFError(Exception):
    pass


def run(cmd, timeout=900):
    try:
        p = subprocess.run(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            timeout=timeout
        )
    except subprocess.TimeoutExpired:
        print("COMMAND TIMEOUT:", " ".join(cmd[:6]), "...")
        raise FFError("ffmpeg timeout")

    if p.returncode != 0:
        print("COMMAND FAILED:", " ".join(cmd[:6]), "...")
        print(p.stderr[-1500:])
        raise FFError("ffmpeg failed")


# ---------------------------- NEWS ----------------------------

def clean(t):
    t = re.sub(r"<[^>]+>", " ", t or "")
    return re.sub(r"\s+", " ", t).strip()


def entry_image(e):
    for k in ("media_content", "media_thumbnail"):
        for m in e.get(k, []) or []:
            if m.get("url"):
                return m["url"]

    for link in e.get("links", []) or []:
        if str(link.get("type", "")).startswith("image") and link.get("href"):
            return link["href"]

    blob = e.get("summary", "") + " ".join(
        c.get("value", "") for c in (e.get("content", []) or [])
    )
    m = re.search(r'<img[^>]+src=["\']([^"\']+)', blob)
    return m.group(1) if m else ""


ASSETS = (None, [], {})


def fetch_news():
    items = []
    seen = set()

    for url in FEEDS:
        try:
            d = feedparser.parse(
                url,
                request_headers={"User-Agent": "Mozilla/5.0"}
            )
            src = clean(d.feed.get("title", url))

            for e in d.entries[:25]:
                title = clean(e.get("title", ""))
                link = e.get("link", "")

                if not title or not link:
                    continue

                key = re.sub(r"[^a-z0-9अ-ह]", "", title.lower())
                if key in seen:
                    continue

                seen.add(key)

                published = None
                parsed = e.get("published_parsed") or e.get("updated_parsed")
                if parsed:
                    try:
                        published = datetime.datetime(
                            *parsed[:6],
                            tzinfo=datetime.timezone.utc
                        )
                    except Exception:
                        published = None

                if published:
                    age = (
                        datetime.datetime.now(datetime.timezone.utc) - published
                    ).total_seconds() / 3600

                    if age > MAX_AGE_HOURS or age < -1:
                        continue

                pub = clean((e.get("source") or {}).get("title", "")) or src

                items.append({
                    "title": title,
                    "summary": clean(e.get("summary", ""))[:500],
                    "source": pub,
                    "link": link,
                    "image": entry_image(e),
                    "published": published.isoformat() if published else ""
                })

            print(f"feed ok: {src} ({len(d.entries)} entries)")

        except Exception as ex:
            print("feed failed:", url, str(ex)[:200])

    # Chitwan सम्बन्धी समाचार पहिले
    local_words = (
        "चितवन", "भरतपुर", "नारायणगढ", "माडी", "रत्ननगर",
        "खैरहनी", "राप्ती", "कालिका", "इच्छाकामना", "सौराहा"
    )

    for item in items:
        text = item["title"] + " " + item["summary"]
        item["_local"] = any(word in text for word in local_words)

    items.sort(key=lambda x: (not x["_local"]))

    print("कुल ताजा समाचार:", len(items))
    print("चितवन प्राथमिकताका समाचार:", sum(1 for x in items if x["_local"]))

    return items


# ---------------------------- GEMINI WRITING ----------------------------

def pick_models():
    global NAMES

    try:
        r = requests.get(
            "https://generativelanguage.googleapis.com/v1beta/models",
            headers={"x-goog-api-key": GEMINI_KEY},
            params={"pageSize": 200},
            timeout=60
        )
        r.raise_for_status()

        for model in r.json().get("models", []):
            if "generateContent" in model.get("supportedGenerationMethods", []):
                NAMES.append(model["name"].split("/")[-1])

    except Exception as ex:
        print("model list failed:", ex)

    order = []
    preferred = os.environ.get("GEMINI_MODEL")

    if preferred:
        order.append(preferred)

    for name in [
        "gemini-3.5-flash",
        "gemini-2.5-flash",
        "gemini-2.5-flash-lite",
        "gemini-flash-latest"
    ]:
        if name in NAMES and name not in order:
            order.append(name)

    bad = (
        "tts", "live", "audio", "image", "embedding",
        "robotics", "computer", "omni", "transcribe"
    )

    for name in sorted(NAMES):
        if "flash" in name and not any(x in name for x in bad):
            if name not in order:
                order.append(name)

    if not order:
        raise SystemExit("चल्ने Gemini text model भेटिएन।")

    print("Gemini models:", order[:6])
    return order


def gemini(prompt):
    global MODEL

    if not GEMINI_KEY:
        raise SystemExit("GEMINI_API_KEY उपलब्ध छैन।")

    if MODEL is None:
        MODEL = pick_models()

    body = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "responseMimeType": "application/json",
            "temperature": 0.3,
            "maxOutputTokens": 16000
        }
    }

    last = None

    for model in MODEL[:6]:
        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"{model}:generateContent"
        )

        try:
            response = requests.post(
                url,
                headers={"x-goog-api-key": GEMINI_KEY},
                json=body,
                timeout=240
            )
            response.raise_for_status()

            result = response.json()
            content = result["candidates"][0]["content"]["parts"][0]["text"]
            data = json.loads(content)

            print("Gemini writing success:", model)
            return data

        except Exception as ex:
            last = ex
            print("Gemini model failed:", model, str(ex)[:160])
            time.sleep(5)

    raise SystemExit(f"Gemini समाचार लेखन असफल: {last}")

# ---------------------------------------------------------------- समाचार लेखनका नियम र Gemini prompt

RULES = (
    "नियम: तलको सूचीमा भएका शीर्षक र सारांश मात्र आधार बनाऊ। कुनै नाम, संख्या, मिति वा तथ्य आफैं नथप। "
    "पुष्टि नभएको कुरा स्पष्ट रूपमा 'भनिएको छ' वा 'प्रहरीका अनुसार' भनेर लेख। तटस्थ र सरल नेपाली प्रयोग गर। "
    "वाचनमा नमस्कार, स्वागत, लाइक/सब्सक्राइब वा अतिरिक्त कुरा नराख; समाचारको मुख्य विषयबाट सुरु गर। "
    "headline छोटो, पूरा अर्थ दिने र एक पङ्क्तिमा अट्ने हुनुपर्छ। "
    "'ref' मा समाचार सूचीको नम्बर integer राख। "
    "'type' मा person_event, accident, sensitive वा general मध्ये एउटा राख। "
    "sensitive समाचारमा पीडितको नाम, ठेगाना, विद्यालय, परिवार वा चिनिने विवरण नराख। "
    "घटनाको संवेदनशील तरिका वा अनावश्यक विवरण नलेख। आरोपितलाई दोषी नभन। "
    "accident समाचारमा पीडितको नाम वा अनुहार र डरलाग्दो विवरण नराख। "
    "video_query मा समाचारसँग मिल्ने सामान्य अंग्रेजी दृश्य खोजशब्द २-३ शब्दमा लेख। "
    "image_queries मा अंग्रेजीमा २ वटा सान्दर्भिक खोज वाक्यांश राख। "
)

SCHEMA = (
    'JSON मात्र फर्काऊ: {"title":"नेपाली शीर्षक","description":"२-३ वाक्यको विवरण",'
    '"items":[{"headline":"छोटो शीर्षक","narration":"वाचन पाठ","ref":1,'
    '"type":"general","image_queries":["Nepal parliament","Nepal politics"],'
    '"video_query":"parliament building"}]}. '
)


def make_prompt(listing):
    task = (
        "तिमी 'हाम्रै खबर' नेपाली समाचार च्यानलका वरिष्ठ सम्पादक हौ। "
        "तलको सूचीबाट ठ्याक्कै १० वटा फरक र महत्त्वपूर्ण समाचार छान। "
        "चितवन र आसपासका समाचारलाई पहिलो प्राथमिकता देऊ। त्यसपछि राष्ट्रिय राजनीति, "
        "दुर्घटना तथा अपराध, अन्तर्राष्ट्रिय समाचार र खेलकुद समेट। "
        "एउटै घटनालाई दोहोर्‍याएर दुई समाचार नबनाऊ। "
        "हरेक समाचारको narration करिब ५० देखि ५५ शब्दको सरल, स्वाभाविक नेपालीमा लेख। "
        "अङ्क सम्भव भएसम्म शब्दमा लेख। सूचीमा नभएको तथ्य नथप। "
        "१० वटै समाचारका ref सूचीमा भएका छुट्टाछुट्टै नम्बर हुनुपर्छ। "
    )
    return task + RULES + SCHEMA + "\n\nसमाचार सूची:\n" + listing


# ---------------------------------------------------------------- Gemini TTS: Charon मात्र, Edge fallback छैन

TTS_PREF = [
    os.environ.get("GEMINI_TTS_MODEL", "gemini-2.5-flash-preview-tts"),
    "gemini-2.5-flash-preview-tts",
]
GEMINI_TTS_DEAD = False


def gemini_tts(text, path):
    """Gemini Charon आवाज बनाउने। असफल भए स्पष्ट error दिने।"""
    global GEMINI_TTS_DEAD

    if GEMINI_TTS_DEAD:
        return False

    if not GEMINI_KEY:
        raise SystemExit("GEMINI_API_KEY उपलब्ध छैन; Gemini TTS चलाउन सकिँदैन।")

    models = list(dict.fromkeys(TTS_PREF))

    for model in models:
        try:
            url = (
                "https://generativelanguage.googleapis.com/v1beta/models/"
                f"{model}:generateContent"
            )

            body = {
                "systemInstruction": {
                    "parts": [{
                        "text": (
                            "Read the supplied Nepali news narration like a calm, "
                            "professional news anchor. Use a medium pace, neutral tone, "
                            "clear natural Nepali pronunciation, and an informative "
                            "lower-pitch male voice. Do not add or omit words."
                        )
                    }]
                },
                "contents": [{
                    "parts": [{"text": text}]
                }],
                "generationConfig": {
                    "responseModalities": ["AUDIO"],
                    "speechConfig": {
                        "voiceConfig": {
                            "prebuiltVoiceConfig": {
                                "voiceName": GEMINI_VOICE
                            }
                        }
                    }
                }
            }

            response = requests.post(
                url,
                headers={"x-goog-api-key": GEMINI_KEY},
                json=body,
                timeout=300
            )
            response.raise_for_status()

            data = response.json()
            parts = data["candidates"][0]["content"]["parts"]
            audio_data = next(
                p["inlineData"]["data"]
                for p in parts
                if "inlineData" in p
            )

            pcm = base64.b64decode(audio_data)

            with wave.open(path, "wb") as wav:
                wav.setnchannels(1)
                wav.setsampwidth(2)
                wav.setframerate(24000)
                wav.writeframes(pcm)

            if os.path.getsize(path) < 1000:
                raise RuntimeError("Gemini ले बनाएको आवाज फाइल खाली छ।")

            time.sleep(2)
            return True

        except requests.HTTPError as ex:
            status = ex.response.status_code if ex.response is not None else 0
            print("Gemini TTS error:", model, status, str(ex)[:200])

            if status == 429:
                GEMINI_TTS_DEAD = True
                print("Gemini TTS quota सकियो। अर्को आवाज सेवा प्रयोग गरिने छैन।")
                return False

        except Exception as ex:
            print("Gemini TTS error:", model, str(ex)[:200])

    return False


def make_voices(items):
    """सबै १० समाचारमा एउटै Gemini Charon आवाज प्रयोग गर्ने।"""
    raw_files = []

    for index, item in enumerate(items, 1):
        raw_path = f"{OUT}/raw_voice_{index}.wav"

        if not gemini_tts(item["narration"], raw_path):
            raise SystemExit(
                f"समाचार {index} को Gemini आवाज बनाउन सकिएन। "
                "अपूर्ण भिडियो Facebook मा प्रकाशित गरिने छैन।"
            )

        raw_files.append(raw_path)

    output_files = []

    for index, raw_path in enumerate(raw_files, 1):
        output_path = f"{OUT}/voice_{index}.wav"

        run([
            FFMPEG, "-y",
            "-i", raw_path,
            "-af",
            f"atempo={SPEED},loudnorm=I={VOICE_LUFS}:TP=-1.5:LRA=7",
            "-ar", "44100",
            "-ac", "2",
            output_path
        ])

        if not os.path.exists(output_path) or os.path.getsize(output_path) < 1000:
            raise SystemExit(f"समाचार {index} को आवाज फाइल तयार भएन।")

        output_files.append(output_path)

    return output_files


def duration(path):
    with wave.open(path, "rb") as wav:
        return wav.getnframes() / float(wav.getframerate())


# ---------------------------------------------------------------- Wikimedia फोटो/भिडियो अनुरोध नियन्त्रण

WM_GAP = 1.5
WM_LAST = 0.0
WM_429 = 0
WM_OFF = False


def is_wm(url):
    host = urlparse(url).netloc.lower()
    return host.endswith("wikimedia.org") or host.endswith("wikipedia.org")


def wm_wait():
    global WM_LAST
    delay = WM_GAP - (time.time() - WM_LAST)

    if delay > 0:
        time.sleep(delay)

    WM_LAST = time.time()


def wm_get(url, timeout=30, **kwargs):
    global WM_429, WM_OFF

    if WM_OFF:
        raise RuntimeError("Wikimedia अनुरोध बन्द गरिएको छ।")

    for attempt in range(3):
        wm_wait()

        response = requests.get(
            url,
            headers=UA,
            timeout=timeout,
            **kwargs
        )

        if response.status_code == 429:
            WM_429 += 1

            if WM_429 >= 4:
                WM_OFF = True
                raise RuntimeError("Wikimedia rate limit भयो।")

            try:
                wait_seconds = min(
                    15,
                    int(response.headers.get("Retry-After", 5))
                )
            except Exception:
                wait_seconds = 5

            print(f"Wikimedia rate limit: {wait_seconds} सेकेन्ड पर्खँदै")
            time.sleep(wait_seconds)
            continue

        response.raise_for_status()
        return response

    raise RuntimeError("Wikimedia बाट सामग्री लिन सकिएन।")


# ---------------------------------------------------------------- फोटो डाउनलोड

def download(url, path, minw=600):
    try:
        if is_wm(url):
            response = wm_get(url, timeout=25)
        else:
            response = requests.get(
                url,
                headers=BROWSER_UA,
                timeout=25
            )
            response.raise_for_status()

        content_type = response.headers.get("content-type", "").lower()

        if content_type and not (
            content_type.startswith("image") or "octet" in content_type
        ):
            print("फोटो होइन, छोडियो:", content_type[:50])
            return False

        image_obj = Image.open(io.BytesIO(response.content))
        image_obj.load()
        image_obj = image_obj.convert("RGB")

        if image_obj.width < minw:
            return False

        image_obj.save(path, quality=92)
        return True

    except Exception as ex:
        print("फोटो डाउनलोड असफल:", str(ex)[:150])
        return False


def download_file(url, path, max_mb=90):
    try:
        if is_wm(url):
            if WM_OFF:
                return False
            wm_wait()

        headers = UA if is_wm(url) else BROWSER_UA

        with requests.get(
            url,
            headers=headers,
            timeout=60,
            stream=True
        ) as response:
            response.raise_for_status()

            total_size = 0

            with open(path, "wb") as file:
                for chunk in response.iter_content(1 << 20):
                    if not chunk:
                        continue

                    total_size += len(chunk)

                    if total_size > max_mb * (1 << 20):
                        print("फाइल धेरै ठूलो भएकाले छोडियो।")
                        return False

                    file.write(chunk)

        return os.path.exists(path) and os.path.getsize(path) > 1000

    except Exception as ex:
        print("फाइल डाउनलोड असफल:", str(ex)[:150])
        return False

# ---------------------------------------------------------------- निःशुल्क भिडियो र फोटो स्रोत

def pexels_video(q, idx):
    """PEXELS_API_KEY उपलब्ध भए मात्र Pexels भिडियो खोज्ने।"""
    key = os.environ.get("PEXELS_API_KEY")
    if not key or not q:
        return None

    try:
        response = requests.get(
            "https://api.pexels.com/videos/search",
            headers={"Authorization": key},
            params={
                "query": q,
                "per_page": 10,
                "orientation": "landscape"
            },
            timeout=40
        )
        response.raise_for_status()

        for video in response.json().get("videos", []):
            if video.get("duration", 0) < 4:
                continue

            files = [
                f for f in video.get("video_files", [])
                if f.get("file_type") == "video/mp4"
                and 1280 <= (f.get("width") or 0) <= 1920
            ]

            if not files:
                continue

            selected = sorted(
                files,
                key=lambda x: x.get("width", 0)
            )[-1]

            path = f"{OUT}/raw_{idx}.mp4"

            if download_file(selected["link"], path):
                return (
                    path,
                    f'Pexels video: {video.get("url", "")}'
                )

    except Exception as ex:
        print("Pexels video error:", str(ex)[:150])

    return None


def pixabay_video(q, idx):
    """PIXABAY_API_KEY उपलब्ध भए मात्र Pixabay भिडियो खोज्ने।"""
    key = os.environ.get("PIXABAY_API_KEY")

    if not key or not q:
        return None

    try:
        response = requests.get(
            "https://pixabay.com/api/videos/",
            timeout=40,
            params={
                "key": key,
                "q": q[:100],
                "per_page": 12,
                "min_width": 1280,
                "safesearch": "true"
            }
        )
        response.raise_for_status()

        for video in response.json().get("hits", []):
            if video.get("duration", 0) < 4:
                continue

            variants = video.get("videos", {})
            selected = None

            for name in ("medium", "large", "small"):
                candidate = variants.get(name) or {}

                if (
                    candidate.get("url")
                    and 1280 <= (candidate.get("width") or 0) <= 1920
                ):
                    selected = candidate
                    break

            if not selected:
                continue

            path = f"{OUT}/raw_{idx}.mp4"

            if download_file(selected["url"], path):
                return (
                    path,
                    f'Pixabay video: {video.get("pageURL", "")}'
                )

    except Exception as ex:
        print("Pixabay video error:", str(ex)[:150])

    return None


def pixabay_image(q, idx):
    """Pixabay बाट समाचारसँग मिल्ने फोटो खोज्ने।"""
    key = os.environ.get("PIXABAY_API_KEY")

    if not key or not q:
        return None

    try:
        response = requests.get(
            "https://pixabay.com/api/",
            timeout=40,
            params={
                "key": key,
                "q": q[:100],
                "image_type": "all",
                "orientation": "horizontal",
                "min_width": 1280,
                "safesearch": "true",
                "per_page": 10
            }
        )
        response.raise_for_status()

        for result in response.json().get("hits", []):
            url = result.get("largeImageURL")
            path = f"{OUT}/photo_{idx}.jpg"

            if url and download(url, path):
                return (
                    path,
                    f'Pixabay photo: {result.get("pageURL", "")}'
                )

    except Exception as ex:
        print("Pixabay image error:", str(ex)[:150])

    return None


# ---------------------------------------------------------------- Wikimedia Commons खुला लाइसेन्स भिडियो

def commons_video(q, idx):
    if not q or WM_OFF:
        return None

    try:
        response = wm_get(
            "https://commons.wikimedia.org/w/api.php",
            timeout=40,
            params={
                "action": "query",
                "generator": "search",
                "gsrsearch": q + " filetype:video",
                "gsrnamespace": 6,
                "gsrlimit": 8,
                "prop": "imageinfo",
                "iiprop": "url|extmetadata|size|mime",
                "format": "json"
            }
        )

        pages = response.json().get(
            "query", {}
        ).get("pages", {})

        for page in sorted(
            pages.values(),
            key=lambda x: x.get("index", 99)
        ):
            info = (page.get("imageinfo") or [{}])[0]

            if not str(info.get("mime", "")).startswith("video/"):
                continue

            if info.get("size", 0) > 80 * (1 << 20):
                continue

            metadata = info.get("extmetadata", {})
            license_name = (
                metadata.get("LicenseShortName", {}).get("value", "")
            )

            if not (
                license_name.startswith("CC")
                or "public domain" in license_name.lower()
                or license_name.lower().startswith("pd")
            ):
                continue

            url = info.get("url", "")

            if not url:
                continue

            extension = url.rsplit(".", 1)[-1]
            path = f"{OUT}/raw_{idx}.{extension}"

            if download_file(url, path):
                artist = clean(
                    metadata.get("Artist", {}).get("value", "")
                ) or "Wikimedia Commons"

                return (
                    path,
                    f'Wikimedia Commons: {page.get("title", "")} '
                    f'- {artist} ({license_name})'
                )

    except Exception as ex:
        print("Commons video error:", str(ex)[:150])

    return None


# ---------------------------------------------------------------- Wikimedia Commons फोटो खोज

_CS_CACHE = {}


def commons_search(q, newest=False):
    cache_key = (q, newest)

    if cache_key in _CS_CACHE:
        return _CS_CACHE[cache_key]

    if WM_OFF:
        return None

    params = {
        "action": "query",
        "generator": "search",
        "gsrsearch": q,
        "gsrnamespace": 6,
        "gsrlimit": 15,
        "prop": "imageinfo",
        "iiprop": "url|extmetadata|size|mime",
        "iiurlwidth": 1600,
        "format": "json"
    }

    if newest:
        params["gsrsort"] = "create_timestamp_desc"

    try:
        response = wm_get(
            "https://commons.wikimedia.org/w/api.php",
            timeout=40,
            params=params
        )

        pages = response.json().get(
            "query", {}
        ).get("pages", {})

    except Exception as ex:
        print("Commons photo search error:", str(ex)[:120])
        return None

    result = None

    for page in sorted(
        pages.values(),
        key=lambda x: x.get("index", 99)
    ):
        info = (page.get("imageinfo") or [{}])[0]

        if info.get("mime") not in ("image/jpeg", "image/png"):
            continue

        if info.get("width", 0) < 1000:
            continue

        page_title = page.get("title", "").lower()

        if any(
            word in page_title
            for word in (
                "map", "logo", "symbol", "coat of arms",
                "diagram", "chart"
            )
        ):
            continue

        metadata = info.get("extmetadata", {})
        license_name = (
            metadata.get("LicenseShortName", {}).get("value", "")
        )

        if not (
            license_name.startswith("CC")
            or "public domain" in license_name.lower()
            or license_name.lower().startswith("pd")
        ):
            continue

        artist = clean(
            metadata.get("Artist", {}).get("value", "")
        ) or "Wikimedia Commons"

        image_url = info.get("thumburl") or info.get("url")

        if image_url:
            result = (
                image_url,
                f'"{page.get("title", "")}" - {artist} '
                f'({license_name}) via Wikimedia Commons'
            )
            break

    _CS_CACHE[cache_key] = result
    return result


def commons_photo(queries, idx):
    path = f"{OUT}/photo_{idx}.jpg"

    for query in queries:
        for newest in (True, False):
            if WM_OFF:
                return None

            result = commons_search(query, newest)

            if result and download(result[0], path):
                return path, result[1]

    return None


def commons_video_any(queries, idx):
    for query in queries:
        result = commons_video(query, idx)

        if result:
            return result

    return None


# ---------------------------------------------------------------- समाचारको आफ्नै वेबसाइटबाट फोटो निकाल्ने

BAD_IMG = (
    "logo", "icon", "avatar", "sprite", "banner",
    "advert", "/ads", "placeholder", "favicon",
    "emoji", "pixel", "blank", "loader", "share",
    "facebook", "twitter", "qr", "default"
)


def _meta(html_txt, keys):
    found = []

    for tag in re.findall(r"<meta[^>]+>", html_txt, re.I):
        prop = re.search(
            r'(?:property|name)=["\']([^"\']+)["\']',
            tag,
            re.I
        )

        content = re.search(
            r'content=["\']([^"\']+)["\']',
            tag,
            re.I
        )

        if (
            prop
            and content
            and prop.group(1).lower() in keys
        ):
            found.append(unescape(content.group(1)))

    return found


def article_page(news):
    link = news.get("link", "")

    if not link or "news.google.com" in link:
        return "", link

    try:
        response = requests.get(
            link,
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=15
        )
        response.raise_for_status()

        return response.text, response.url

    except Exception as ex:
        print("Article page error:", str(ex)[:100])
        return "", link


def _ahash(path):
    image_obj = Image.open(path).convert("L").resize((8, 8))
    pixels = list(image_obj.tobytes())
    average = sum(pixels) / len(pixels)

    return sum(
        (1 << index)
        for index, value in enumerate(pixels)
        if value >= average
    )

# ---------------------------------------------------------------- समाचार स्रोतको नाम

DOMAIN_NAMES = {
    "reuters.com": "Reuters",
    "cnn.com": "CNN",
    "bbc.co.uk": "BBC",
    "bbc.com": "BBC",
    "aninews.in": "ANI",
    "ptinews.com": "PTI",
    "pib.gov.in": "PIB India",
    "pmindia.gov.in": "PMO India",
    "opmcm.gov.np": "प्रधानमन्त्री कार्यालय",
    "pmo.gov.np": "प्रधानमन्त्री कार्यालय",
    "rss.com.np": "रासस",
    "risingnepaldaily.com": "राइजिङ नेपाल",
    "onlinekhabar.com": "अनलाइनखबर",
    "setopati.com": "सेतोपाटी",
    "ujyaaloonline.com": "उज्यालो अनलाइन",
    "kathmandupost.com": "The Kathmandu Post",
    "ekantipur.com": "कान्तिपुर",
}


def courtesy_name(host, fallback=""):
    host = (host or "").lower()

    for domain, name in DOMAIN_NAMES.items():
        if host == domain or host.endswith("." + domain):
            return name

    return fallback or re.sub(r"^www\.", "", host)


def find_video_urls(page, base):
    urls = list(_meta(
        page,
        (
            "og:video",
            "og:video:url",
            "og:video:secure_url",
            "twitter:player:stream"
        )
    ))

    urls += re.findall(
        r'<(?:video|source)[^>]+src=["\']([^"\']+)["\']',
        page,
        re.I
    )

    urls += re.findall(
        r'["\'](https?:[^"\'\s<>]+?\.(?:mp4|m3u8)[^"\'\s<>]*)["\']',
        page,
        re.I
    )

    output = []

    for url in urls:
        url = urljoin(base, unescape(url).replace("\\/", "/"))
        low = url.lower()

        if (
            (".mp4" in low or ".m3u8" in low)
            and url not in output
            and "preview" not in low
            and "/ads/" not in low
            and "advert" not in low
        ):
            output.append(url)

    return output[:6]


def grab_video(url, path):
    try:
        if ".m3u8" in url.lower():
            process = subprocess.run(
                [
                    FFMPEG, "-y",
                    "-user_agent", "Mozilla/5.0",
                    "-i", url,
                    "-t", "45",
                    "-c", "copy",
                    "-bsf:a", "aac_adtstoasc",
                    path
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=120
            )

            ok = (
                process.returncode == 0
                and os.path.exists(path)
                and os.path.getsize(path) > 50000
            )
        else:
            ok = download_file(url, path)

        return ok and audio_info(path)[0] >= 4

    except Exception as ex:
        print("Video grab error:", str(ex)[:100])
        return False


def article_media(news, idx, want_video=True, max_photos=3):
    page, base = article_page(news)

    candidates = [news["image"]] if news.get("image") else []

    if page:
        if want_video:
            for video_url in find_video_urls(page, base):
                path = f"{OUT}/raw_{idx}.mp4"

                if grab_video(video_url, path):
                    name = courtesy_name(
                        urlparse(base).netloc,
                        source_label(news.get("source", ""))
                    )

                    return (
                        "video",
                        [path],
                        f"भिडियो साभार: {name}"
                    )

        candidates += _meta(
            page,
            (
                "og:image",
                "og:image:secure_url",
                "twitter:image",
                "twitter:image:src"
            )
        )

        for match in re.finditer(
            r'<img[^>]+?(?:data-src|data-lazy-src|src)=["\']([^"\']+)["\']',
            page,
            re.I
        ):
            candidates.append(match.group(1))

    photos = []
    hashes = []
    tried = 0

    for url in candidates:
        if len(photos) >= max_photos or tried >= 10:
            break

        url = urljoin(base, url)

        if (
            not url.lower().startswith("http")
            or any(bad in url.lower() for bad in BAD_IMG)
        ):
            continue

        tried += 1
        path = f"{OUT}/photo_{idx}_{len(photos)}.jpg"

        if not download(url, path, minw=800):
            continue

        image_obj = Image.open(path)

        if image_obj.width / image_obj.height < 1.15:
            continue

        image_hash = _ahash(path)

        if any(
            sum(a != b for a, b in zip(image_hash, old_hash)) < 7
            for old_hash in hashes
        ):
            continue

        hashes.append(image_hash)
        photos.append(path)

    return ("photo", photos, "") if photos else None


def top_up_photos(photos, credits, image_queries, video_query, idx, want=2):
    count = len(photos)

    for query in image_queries:
        if len(photos) >= want or WM_OFF:
            break

        result = commons_search(query, False)
        path = f"{OUT}/photo_{idx}_c{count}.jpg"

        if (
            result
            and download(result[0], path, minw=1000)
            and Image.open(path).width / Image.open(path).height >= 1.15
        ):
            photos.append(path)
            credits.append(result[1])
            count += 1

    if len(photos) < want and video_query:
        result = pixabay_image(video_query, idx)

        if result:
            new_path = f"{OUT}/photo_{idx}_p{count}.jpg"
            os.replace(result[0], new_path)
            photos.append(new_path)
            credits.append(result[1])

    return photos, credits


def get_media(idx, item, news):
    news_type = item.get("type", "general")
    video_query = item.get("video_query", "")

    image_queries = [
        query for query in (item.get("image_queries") or [])
        if query
    ]

    if not image_queries and item.get("image_query"):
        image_queries = [item["image_query"]]

    try:
        news_item = news[int(item["ref"]) - 1]
    except Exception:
        news_item = None

    def stock_video():
        return (
            pixabay_video(video_query, idx)
            or pexels_video(video_query, idx)
        )

    if news_type == "sensitive":
        result = pixabay_image(video_query, idx)

        if result:
            return "photo", [result[0]], result[1]

        result = stock_video()

        if result:
            return "video", [result[0]], result[1]

        return None, [], ""

    if news_type == "accident":
        result = stock_video()

        if result:
            return "video", [result[0]], result[1]

        result = pixabay_image(video_query, idx)

        if result:
            return "photo", [result[0]], result[1]

        return None, [], ""

    if ALLOW_ARTICLE_PHOTOS and news_item:
        media = article_media(news_item, idx)

        if media and media[0] == "video":
            return media

        if media and media[0] == "photo":
            photos = list(media[1])
            credits = []

            if len(photos) < 2:
                photos, credits = top_up_photos(
                    photos,
                    credits,
                    image_queries,
                    video_query,
                    idx
                )

            return "photo", photos, "\n".join(credits)

    if news_type == "person_event":
        result = commons_video_any(image_queries, idx)

        if result:
            return "video", [result[0]], result[1]

        result = commons_photo(image_queries, idx)

        if result:
            photos, credits = top_up_photos(
                [result[0]],
                [result[1]],
                image_queries,
                video_query,
                idx
            )

            return "photo", photos, "\n".join(credits)

        result = stock_video()

        if result:
            return "video", [result[0]], result[1]

    else:
        result = stock_video() or commons_video_any(
            [video_query] + image_queries,
            idx
        )

        if result:
            return "video", [result[0]], result[1]

        result = commons_photo(image_queries, idx)

        if result:
            photos, credits = top_up_photos(
                [result[0]],
                [result[1]],
                image_queries,
                video_query,
                idx
            )

            return "photo", photos, "\n".join(credits)

    return None, [], ""


# ---------------------------------------------------------------- नेपाली फन्ट र लोगो

def font(size):
    font_path = os.environ.get("FONT_PATH")

    if not font_path:
        paths = glob.glob(
            "/usr/share/fonts/**/NotoSansDevanagari-Bold.ttf",
            recursive=True
        )

        if not paths:
            raise SystemExit("नेपाली Devanagari font भेटिएन।")

        font_path = paths[0]

    try:
        return ImageFont.truetype(
            font_path,
            size,
            layout_engine=ImageFont.Layout.RAQM
        )
    except Exception:
        print("WARNING: RAQM उपलब्ध छैन।")
        return ImageFont.truetype(font_path, size)


def wrap(draw, text, font_obj, max_width):
    lines = []
    current = ""

    for word in text.split():
        candidate = (current + " " + word).strip()

        if draw.textlength(candidate, font=font_obj) <= max_width:
            current = candidate
        else:
            if current:
                lines.append(current)
            current = word

    if current:
        lines.append(current)

    return lines


def find_logo():
    env = os.environ.get("LOGO_FILE")

    if env and os.path.exists(env):
        return env

    pngs = sorted(
        f for f in os.listdir(".")
        if f.lower().endswith(".png")
    )

    print("Repository PNG files:", pngs)

    for key in ("hamrai", "khabar", "hamr", "logo", "hk"):
        for filename in pngs:
            if key in filename.lower():
                return filename

    return pngs[0] if pngs else None


LOGO_PATH = find_logo()
print("Logo:", LOGO_PATH)

_LOGO_CACHE = {}


def raw_logo():
    if "raw" in _LOGO_CACHE:
        return _LOGO_CACHE["raw"].copy()

    if LOGO_PATH:
        image_obj = Image.open(LOGO_PATH).convert("RGBA")
    else:
        image_font = font(150)
        image_obj = Image.new(
            "RGBA",
            (1100, 260),
            (0, 0, 0, 0)
        )

        ImageDraw.Draw(image_obj).text(
            (20, 30),
            "हाम्रै खबर",
            font=image_font,
            fill=(215, 0, 10, 255)
        )

    if image_obj.getchannel("A").getextrema()[0] == 255:
        for point in (
            (0, 0),
            (image_obj.width - 1, 0),
            (0, image_obj.height - 1),
            (image_obj.width - 1, image_obj.height - 1)
        ):
            try:
                ImageDraw.floodfill(
                    image_obj,
                    point,
                    (0, 0, 0, 0),
                    thresh=40
                )
            except Exception:
                pass

    bounds = image_obj.getchannel("A").getbbox()

    if bounds:
        image_obj = image_obj.crop(bounds)

    _LOGO_CACHE["raw"] = image_obj
    return image_obj.copy()


def load_logo(height, max_width=None):
    image_obj = raw_logo()
    ratio = height / image_obj.height

    if max_width and image_obj.width * ratio > max_width:
        ratio = max_width / image_obj.width

    return image_obj.resize(
        (
            max(1, int(image_obj.width * ratio)),
            max(1, int(image_obj.height * ratio))
        ),
        Image.LANCZOS
    )


def logo_badge(height, max_width, padx=0, pady=0):
    return load_logo(height, max_width)


def fallback_bg(path):
    image_obj = Image.new(
        "RGBA",
        (W, H),
        (11, 31, 92, 255)
    )

    logo = logo_badge(220, 1100)

    image_obj.alpha_composite(
        logo,
        (
            (W - logo.width) // 2,
            (H - logo.height) // 2 - 40
        )
    )

    image_obj.convert("RGB").save(path)
    return path

# ---------------------------------------------------------------- स्रोत, लोगो फ्रेम र समाचार शीर्षक पट्टी

SRC_LABELS = {
    "online khabar": "अनलाइनखबर",
    "onlinekhabar": "अनलाइनखबर",
    "अनलाइनखबर": "अनलाइनखबर",
    "setopati": "सेतोपाटी",
    "ujyaalo": "उज्यालो अनलाइन",
    "bbc": "बीबीसी नेपाली",
    "ekantipur": "कान्तिपुर",
    "kantipur": "कान्तिपुर",
    "kathmandu post": "The Kathmandu Post",
    "himalayan": "The Himalayan Times",
    "annapurna": "अन्नपूर्ण पोस्ट",
    "rastriya samachar": "रासस",
    "rss": "रासस",
}


def source_label(src):
    low = (src or "").lower()

    for key, value in SRC_LABELS.items():
        if key in low:
            return value

    return re.sub(
        r"\s*[-–|]\s*Google News.*$",
        "",
        src or ""
    ).strip('" ') or "समाचार स्रोत"


def credit_site(credit):
    for name in ("Pixabay", "Pexels", "Wikimedia Commons"):
        if name in (credit or ""):
            return name
    return ""


def latin_font(size):
    path = os.environ.get("LATIN_FONT_PATH")

    if not path:
        for pattern in (
            "/usr/share/fonts/**/NotoSans-Regular.ttf",
            "/usr/share/fonts/**/DejaVuSans.ttf"
        ):
            matches = glob.glob(pattern, recursive=True)

            if matches:
                path = matches[0]
                break

    return (
        ImageFont.truetype(path, size)
        if path else ImageFont.load_default()
    )


def draw_mixed(draw, right, y, text, size, fill):
    runs = re.findall(
        r"[A-Za-z0-9 .,&'\-/:@]+|[^A-Za-z0-9 .,&'\-/:@]+",
        text
    )

    parts = []
    total_width = 0

    for run_text in runs:
        selected_font = (
            latin_font(size)
            if re.match(r"[A-Za-z0-9 .,&'\-/:@]", run_text[0])
            else font(size)
        )

        width = draw.textlength(run_text, font=selected_font)
        parts.append((run_text, selected_font, width))
        total_width += width

    x = right - total_width

    for run_text, selected_font, width in parts:
        draw.text(
            (x, y),
            run_text,
            font=selected_font,
            fill=fill
        )
        x += width

    return total_width


def frame_png(path, label=None):
    frame = Image.new(
        "RGBA",
        (W, H),
        (0, 0, 0, 0)
    )

    logo = logo_badge(78, 460)

    shadow = Image.new(
        "RGBA",
        (logo.width + 40, logo.height + 40),
        (0, 0, 0, 0)
    )

    shadow.paste(
        (0, 0, 0, 110),
        (20, 24),
        logo.getchannel("A")
    )

    shadow = shadow.filter(
        ImageFilter.GaussianBlur(7)
    )

    frame.alpha_composite(shadow, (30, 20))
    frame.alpha_composite(logo, (40, 34))

    if label:
        temp_draw = ImageDraw.Draw(
            Image.new("RGB", (10, 10))
        )

        size = 30
        text_width = draw_mixed(
            temp_draw,
            0,
            0,
            label,
            size,
            (0, 0, 0)
        )

        pill = Image.new(
            "RGBA",
            (W, H),
            (0, 0, 0, 0)
        )

        pill_draw = ImageDraw.Draw(pill)

        pill_draw.rounded_rectangle(
            (
                W - 40 - text_width - 36,
                34,
                W - 40,
                34 + size + 28
            ),
            radius=14,
            fill=(0, 0, 0, 120)
        )

        frame = Image.alpha_composite(frame, pill)

        draw_mixed(
            ImageDraw.Draw(frame),
            W - 58,
            44,
            label,
            size,
            (255, 255, 255, 235)
        )

    frame.save(path)
    return path


def video_label(credit):
    if (credit or "").startswith("भिडियो साभार:"):
        return credit

    site = credit_site(credit)

    return f"भिडियो साभार: {site}" if site else None


def media_label(kind, media, credit):
    lines = [
        line for line in (credit or "").split("\n")
        if line.strip()
    ]

    symbolic = [
        line for line in lines
        if "Pixabay" in line or "Pexels" in line
    ]

    if symbolic:
        if len(symbolic) >= len(media):
            return (
                "साङ्केतिक भिडियो"
                if kind == "video"
                else "साङ्केतिक तस्बिर"
            )

        return "केही साङ्केतिक तस्बिर"

    return video_label(credit) if kind == "video" else None


# ---------------------------------------------------------------- रातो समाचार शीर्षक पट्टी र chevron

BW, CW = 1400, 240

BAR_C0 = (215, 0, 10)
BAR_C1 = (170, 0, 15)

SW_C0 = (16, 42, 118)
SW_C1 = (6, 16, 52)


def chev(height, index):
    center_y = height // 2
    half_height = int(height * 0.30)
    x0 = 62 + index * 38

    return [
        (x0, center_y - half_height),
        (x0 + 30, center_y),
        (x0, center_y + half_height)
    ]


def bar_pngs(prefix, headline):
    temp_draw = ImageDraw.Draw(
        Image.new("RGB", (10, 10))
    )

    max_width = BW - CW - 90
    size = 66
    selected_font = None

    while size >= 44:
        selected_font = font(size)

        if temp_draw.textlength(
            headline,
            font=selected_font
        ) <= max_width:
            break

        size -= 4

    if size < 44:
        size = 50
        selected_font = font(size)
        lines = wrap(
            temp_draw,
            headline,
            selected_font,
            max_width
        )[:2]
    else:
        lines = [headline]

    line_height = int(size * 1.4)
    bar_height = max(
        96,
        line_height * len(lines) + 34
    )

    bar = Image.new(
        "RGBA",
        (BW, bar_height),
        (0, 0, 0, 0)
    )

    draw = ImageDraw.Draw(bar)

    for x in range(CW - 40, BW):
        t = (x - CW) / (BW - CW)

        color = tuple(
            int(
                BAR_C0[k]
                + (BAR_C1[k] - BAR_C0[k]) * t
            )
            for k in range(3)
        ) + (255,)

        draw.line(
            (x, 0, x, bar_height),
            fill=color
        )

    draw.polygon(
        [
            (0, 0),
            (CW, 0),
            (CW - 42, bar_height),
            (0, bar_height)
        ],
        fill=(240, 240, 240, 255)
    )

    colors = [
        (220, 30, 30),
        (245, 130, 20),
        (250, 190, 20)
    ]

    for index, color in enumerate(colors):
        draw.line(
            chev(bar_height, index),
            fill=color + (255,),
            width=17,
            joint="curve"
        )

    y = (
        bar_height - line_height * len(lines)
    ) // 2

    for line in lines:
        text_width = draw.textlength(
            line,
            font=selected_font
        )

        draw.text(
            (
                CW + (BW - CW - text_width) / 2 - 10,
                y
            ),
            line,
            font=selected_font,
            fill="white"
        )

        y += line_height

    bar_path = f"{prefix}_bar.png"
    bar.save(bar_path)

    whites = []

    for index in range(3):
        white = Image.new(
            "RGBA",
            (BW, bar_height),
            (0, 0, 0, 0)
        )

        ImageDraw.Draw(white).line(
            chev(bar_height, index),
            fill=(255, 255, 255, 255),
            width=19,
            joint="curve"
        )

        glow = white.filter(
            ImageFilter.GaussianBlur(6)
        )

        white = Image.alpha_composite(glow, white)

        white_path = f"{prefix}_w{index}.png"
        white.save(white_path)
        whites.append(white_path)

    return bar_path, whites


# ---------------------------------------------------------------- तीन तहको TV transition

RW, AW, NW, SL = W + 900, 30, 16, 170

X0 = -(RW + AW + SL + 150)
SPAN = W + NW + 100 - X0

TT = 0.9

LAYERS = [
    ("white", AW, RW, 0.0),
    ("red", RW, 0, 0.025),
    ("navy", NW, -NW, 0.06)
]


def band_png(path, width, kind):
    image_obj = Image.new(
        "RGBA",
        (width + SL, H),
        (0, 0, 0, 0)
    )

    mask = Image.new(
        "L",
        (width + SL, H),
        0
    )

    ImageDraw.Draw(mask).polygon(
        [
            (SL, 0),
            (width + SL, 0),
            (width, H),
            (0, H)
        ],
        fill=255
    )

    fill = Image.new(
        "RGBA",
        (width + SL, H),
        (0, 0, 0, 255)
    )

    draw = ImageDraw.Draw(fill)

    if kind == "white":
        draw.rectangle(
            (0, 0, width + SL, H),
            fill=(215, 0, 10, 255)
        )

    elif kind == "navy":
        draw.rectangle(
            (0, 0, width + SL, H),
            fill=(255, 255, 255, 235)
        )

    else:
        for x in range(width + SL):
            t = x / (width + SL)

            color = tuple(
                int(
                    SW_C0[k]
                    + (SW_C1[k] - SW_C0[k]) * t
                )
                for k in range(3)
            ) + (255,)

            draw.line(
                (x, 0, x, H),
                fill=color
            )

        draw.polygon(
            [
                (width - 60, 0),
                (width - 20, 0),
                (width - 20 - SL, H),
                (width - 60 - SL, H)
            ],
            fill=(255, 255, 255, 40)
        )

    image_obj.paste(fill, (0, 0), mask)
    image_obj.save(path)

    return path


def sweep_layers(prefix):
    return [
        band_png(
            f"{prefix}_{kind}.png",
            width,
            kind
        )
        for kind, width, _, _ in LAYERS
    ]


# ---------------------------------------------------------------- Stinger transition

F_HOLD = 0.5
T_IN = 0.55
T_HOLD = 0.22
T_OUT = 0.55


def layer_x(offset, delay, duration_value, first, last):
    q_in = (
        f"clip((t-({duration_value - T_IN:.3f})"
        f"-{delay})/{T_IN},0,1)"
    )

    q_out = (
        f"clip((t-{T_HOLD}-{delay})/{T_OUT},0,1)"
    )

    end_fraction = (
        f"{F_HOLD}*(1-pow(1-{q_in},3))"
    )

    start_fraction = (
        f"({F_HOLD}+{1-F_HOLD}*pow({q_out},3))"
    )

    fraction = (
        f"if(lt(t,{duration_value/2:.3f}),"
        f"{'1' if first else start_fraction},"
        f"{'0' if last else end_fraction})"
    )

    return f"{offset}+({X0})+{SPAN}*{fraction}"


def _vgrad(width, height, color0, color1):
    image_obj = Image.new(
        "RGBA",
        (width, height)
    )

    draw = ImageDraw.Draw(image_obj)

    for y in range(height):
        t = y / max(1, height - 1)

        color = tuple(
            int(color0[k] + (color1[k] - color0[k]) * t)
            for k in range(3)
        ) + (255,)

        draw.line(
            (0, y, width, y),
            fill=color
        )

    return image_obj


# ---------------------------------------------------------------- भिडियो thumbnail

def thumbnail(path, imgs):
    imgs = [image for image in imgs if image][:3]

    count = len(imgs)
    photo_height = 660
    seam_size = 90

    base = _vgrad(
        W,
        H,
        (10, 28, 120),
        (4, 10, 50)
    )

    if count == 0:
        logo = logo_badge(240, 1100)

        base.alpha_composite(
            logo,
            (
                (W - logo.width) // 2,
                170
            )
        )

    seams = [
        W * index // max(count, 1)
        for index in range(1, count)
    ]

    for index, image_path in enumerate(imgs):
        left = 0 if index == 0 else seams[index - 1]
        right = W if index == count - 1 else seams[index]

        left_top, left_bottom = (
            (0, 0)
            if index == 0
            else (
                left + seam_size // 2,
                left - seam_size // 2
            )
        )

        right_top, right_bottom = (
            (W, W)
            if index == count - 1
            else (
                right + seam_size // 2,
                right - seam_size // 2
            )
        )

        x0 = min(left_top, left_bottom)
        x1 = max(right_top, right_bottom)
        width = x1 - x0

        image_obj = Image.open(image_path).convert("RGB")

        ratio = max(
            width / image_obj.width,
            photo_height / image_obj.height
        )

        image_obj = image_obj.resize(
            (
                int(image_obj.width * ratio) + 1,
                int(image_obj.height * ratio) + 1
            )
        )

        crop_x = (image_obj.width - width) // 2
        crop_y = int(
            (image_obj.height - photo_height) * 0.3
        )

        image_obj = image_obj.crop(
            (
                crop_x,
                crop_y,
                crop_x + width,
                crop_y + photo_height
            )
        )

        canvas = Image.new("RGB", (W, H))
        canvas.paste(image_obj, (x0, 0))

        mask = Image.new("L", (W, H), 0)

        ImageDraw.Draw(mask).polygon(
            [
                (left_top, 0),
                (right_top, 0),
                (right_bottom, photo_height),
                (left_bottom, photo_height)
            ],
            fill=255
        )

        base.paste(canvas, (0, 0), mask)

    glow = Image.new(
        "RGBA",
        (W, H),
        (0, 0, 0, 0)
    )

    glow_draw = ImageDraw.Draw(glow)

    for x in seams:
        glow_draw.line(
            (
                x + seam_size // 2,
                0,
                x - seam_size // 2,
                photo_height
            ),
            fill=(255, 255, 255, 255),
            width=9
        )

    base = Image.alpha_composite(
        base,
        glow.filter(ImageFilter.GaussianBlur(8))
    )

    base = Image.alpha_composite(base, glow)

    top = Image.new(
        "RGBA",
        (W, 230),
        (0, 0, 0, 0)
    )

    top_draw = ImageDraw.Draw(top)

    for y in range(230):
        top_draw.line(
            (0, y, W, y),
            fill=(0, 0, 0, int(120 * (1 - y / 230)))
        )

    base.alpha_composite(top, (0, 0))

    logo = logo_badge(150, 640)

    shadow = Image.new(
        "RGBA",
        (logo.width + 60, logo.height + 60),
        (0, 0, 0, 0)
    )

    shadow.paste(
        (0, 0, 0, 170),
        (30, 36),
        logo.getchannel("A")
    )

    shadow = shadow.filter(
        ImageFilter.GaussianBlur(9)
    )

    base.alpha_composite(shadow, (20, 14))
    base.alpha_composite(logo, (50, 44))

    line1 = "आजका प्रमुख"
    line2 = "समाचार"

    box_x0, box_y0 = 60, 545
    box_x1, box_y1 = W - 60, 715

    band = _vgrad(
        box_x1 - box_x0,
        box_y1 - box_y0,
        (240, 25, 30),
        (165, 0, 12)
    )

    mask = Image.new("L", band.size, 0)

    ImageDraw.Draw(mask).rounded_rectangle(
        (0, 0, band.width - 1, band.height - 1),
        radius=22,
        fill=255
    )

    base.paste(
        band,
        (box_x0, box_y0),
        mask
    )

    draw = ImageDraw.Draw(base)

    draw.rounded_rectangle(
        (box_x0, box_y0, box_x1, box_y1),
        radius=22,
        outline=(255, 255, 255, 200),
        width=4
    )

    first_font = font(140)

    draw.text(
        (
            W // 2 + 4,
            (box_y0 + box_y1) // 2 + 8
        ),
        line1,
        font=first_font,
        fill=(0, 0, 0, 150),
        anchor="mm"
    )

    draw.text(
        (
            W // 2,
            (box_y0 + box_y1) // 2 + 4
        ),
        line1,
        font=first_font,
        fill="white",
        anchor="mm"
    )

    second_font = font(205)

    draw.text(
        (W // 2, 832),
        line2,
        font=second_font,
        fill=(255, 235, 20),
        anchor="mm",
        stroke_width=12,
        stroke_fill=(0, 0, 0)
    )

    date_x0, date_y0 = 360, 950
    date_x1, date_y1 = W - 360, 1056

    date_band = _vgrad(
        date_x1 - date_x0,
        date_y1 - date_y0,
        (255, 240, 60),
        (250, 195, 15)
    )

    date_mask = Image.new(
        "L",
        date_band.size,
        0
    )

    ImageDraw.Draw(date_mask).rounded_rectangle(
        (
            0,
            0,
            date_band.width - 1,
            date_band.height - 1
        ),
        radius=26,
        fill=255
    )

    base.paste(
        date_band,
        (date_x0, date_y0),
        date_mask
    )

    draw = ImageDraw.Draw(base)

    draw.text(
        (
            W // 2,
            (date_y0 + date_y1) // 2 + 4
        ),
        bs_date_str(),
        font=font(80),
        fill=(10, 10, 10),
        anchor="mm"
    )

    base.convert("RGB").resize(
        (1280, 720),
        Image.LANCZOS
    ).save(path, quality=90)

    return path

# ----------------------------------------------------------------
# AUDIO: transition sound र background music
# ----------------------------------------------------------------

AUDIO_EXT = (".mp3", ".wav", ".m4a", ".ogg", ".aac", ".flac")


def audio_info(path):
    p = subprocess.run(
        [FFMPEG, "-hide_banner", "-i", path, "-af", "volumedetect", "-f", "null", "-"],
        capture_output=True, text=True
    )
    txt = p.stderr
    dur, mean = 0.0, -30.0
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", txt)
    if m:
        dur = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    m = re.search(r"mean_volume: (-?[\d.]+) dB", txt)
    if m:
        mean = float(m.group(1))
    return dur, mean


def scan_assets():
    files = [
        f for f in sorted(os.listdir("."))
        if f.lower().endswith(AUDIO_EXT)
    ]
    info = {f: audio_info(f) for f in files}
    trans = None

    for f, (d, _) in info.items():
        if any(k in f.lower() for k in ("transition", "whoosh", "swoosh", "effect")):
            trans = f

    if trans is None:
        short = [f for f, (d, _) in info.items() if 0 < d <= 10]
        if short:
            trans = min(short, key=lambda f: info[f][0])

    # प्राथमिकता: प्रयोगकर्ताले थपेको नयाँ music file
    preferred = [
        f for f in files
        if f.lower().strip() == "for news .mp3"
    ]
    music = preferred or [
        f for f, (d, _) in info.items()
        if f != trans and d > 10
    ]

    print("Audio files:", info)
    print("Transition:", trans)
    print("Selected music:", music)
    return trans, music, info


def gain_to(mean_db, target):
    return max(-25.0, min(25.0, target - mean_db))


def make_whoosh(path):
    trans, _, info = ASSETS
    if trans:
        g = gain_to(info[trans][1], -24.0)
        run([
            FFMPEG, "-y", "-i", trans, "-t", "1.6",
            "-af", f"volume={g:.1f}dB,afade=t=out:st=1.2:d=0.4",
            "-ar", "44100", "-ac", "2", path
        ])
    else:
        run([
            FFMPEG, "-y", "-f", "lavfi", "-i",
            "anoisesrc=d=0.7:c=pink:a=0.6,highpass=f=500,lowpass=f=4500,"
            "afade=t=in:d=0.3,afade=t=out:st=0.35:d=0.35,volume=1.5",
            "-ar", "44100", "-ac", "2", path
        ])
    return path


def make_music(path, style="news", pick=0):
    _, music, info = ASSETS

    if music:
        selected = music[pick % len(music)]
        print("Background music:", selected)
        return selected, gain_to(info[selected][1], -30.0)

    # Music file नभए मौन राख्ने; कृत्रिम संगीत नबनाउने
    run([
        FFMPEG, "-y", "-f", "lavfi", "-i",
        "anullsrc=r=44100:cl=stereo",
        "-t", "60", "-q:a", "9", "-acodec", "libmp3lame", path
    ])
    return path, 0.0

# ----------------------------------------------------------------
# VIDEO CLIPS: 1920x1080, 30 FPS
# ----------------------------------------------------------------

FG_SCALE = 0.78
SLIDE_FADE = 0.6
ZW, ZH = 2400, 1350


def photo_branch(j, k, mode, nf):
    cy = "y='(ih-ih/zoom)/2'"

    if mode == 0:
        zp = f"z='1+0.12*on/{nf}':x='iw/2-(iw/zoom/2)':{cy}"
    elif mode == 1:
        zp = f"z='1.12':x='(iw-iw/zoom)*on/{nf}':{cy}"
    elif mode == 2:
        zp = f"z='1.12-0.12*on/{nf}':x='iw/2-(iw/zoom/2)':{cy}"
    else:
        zp = f"z='1.12':x='(iw-iw/zoom)*(1-on/{nf})':{cy}"

    return (
        f"[{j}:v]scale={ZW}:{ZH}:force_original_aspect_ratio=increase,"
        f"crop={ZW}:{ZH},zoompan={zp}:d={nf}:s=1920x1080:fps=30,"
        f"setsar=1,format=yuv420p[z{j}];"
    )


def make_clip(
    idx, kind, media, audio, dur, bar, whites, frame,
    layers, whoosh, first, last, lead, simple=False
):
    imgs = list(media or [])
    pre, fc = [], ""

    if simple:
        if kind == "video" and imgs:
            pre = ["-stream_loop", "-1", "-i", imgs[0]]
        else:
            src = imgs[0] if imgs else fallback_bg(f"{OUT}/bg.png")
            pre = ["-loop", "1", "-framerate", "30", "-i", src]

        m = 1
        fc = (
            "[0:v]fps=30,scale=1920:1080:"
            "force_original_aspect_ratio=increase,"
            "crop=1920:1080,setsar=1,format=yuv420p[bg];"
        )

    elif kind == "video" and imgs:
        pre = ["-stream_loop", "-1", "-i", imgs[0]]
        m = 1
        fw = int(W * FG_SCALE) // 2 * 2
        fh = int(H * FG_SCALE) // 2 * 2

        fc = (
            "[0:v]fps=30,setsar=1,split=2[va][vb];"
            "[va]scale=1920:1080:force_original_aspect_ratio=increase,"
            "crop=1920:1080,scale=480:270,boxblur=7:2,"
            "scale=1920:1080,eq=brightness=-0.10:saturation=1.1[vbg];"
            f"[vb]scale={fw}:{fh}:force_original_aspect_ratio=decrease,"
            "pad=iw+8:ih+8:4:4:color=white@0.9[vfg];"
            "[vbg][vfg]overlay=(W-w)/2:(H-h)/2-10,"
            "format=yuv420p[bg];"
        )

    else:
        if not imgs:
            imgs = [fallback_bg(f"{OUT}/bg.png")]

        imgs = imgs[:3]
        k = len(imgs)
        m = k
        L = (dur + (k - 1) * SLIDE_FADE) / k
        nf = int(L * 30) + 2

        for j, p in enumerate(imgs):
            pre += ["-i", p]
            fc += photo_branch(j, k, (idx + j) % 4, nf)

        if k == 1:
            fc += "[z0]null[bg];"
        else:
            cur = "z0"
            for j in range(1, k):
                off = j * (L - SLIDE_FADE)
                out = "bg" if j == k - 1 else f"x{j}"
                transition = "slideleft" if j % 2 else "slideright"
                fc += (
                    f"[{cur}][z{j}]xfade=transition={transition}:"
                    f"duration={SLIDE_FADE}:offset={off:.3f}[{out}];"
                )
                cur = out

    iA, iF, iB = m, m + 1, m + 2
    iW0, iNavy, iRed, iWhite, iWh = m + 3, m + 6, m + 7, m + 8, m + 9

    cmd = [FFMPEG, "-y"] + pre + ["-i", audio]

    for p in [frame, bar] + whites + layers[::-1]:
        cmd += ["-loop", "1", "-framerate", "30", "-i", p]

    if not last:
        cmd += ["-i", whoosh]

    s0 = 0.15 if first else (T_HOLD + 0.45)
    bx = (
        f"if(lt(t,{s0}),-3000,"
        f"if(lt(t,{s0 + 0.5}),-w+(260+w)*(t-{s0})/0.5,260))"
    )

    lx = {
        name: layer_x(ox, dl, dur, first, last)
        for name, _, ox, dl in LAYERS
    }

    en = (
        f":enable='lt(t,1.0)+gte(t,"
        f"{max(dur - T_IN - 0.2, 0):.3f})'"
    )

    fc += (
        f"[bg][{iF}:v]overlay=0:0:format=auto[v1];"
        f"[{iB}:v][{iW0}:v]overlay=0:0:format=auto:"
        "enable='between(mod(t,1.8),0.15,0.45)'[b1];"
        f"[b1][{iW0 + 1}:v]overlay=0:0:format=auto:"
        "enable='between(mod(t,1.8),0.35,0.65)'[b2];"
        f"[b2][{iW0 + 2}:v]overlay=0:0:format=auto:"
        "enable='between(mod(t,1.8),0.55,0.85)'[b3];"
        f"[v1][b3]overlay=x='{bx}':y=H-h-45:format=auto[v2];"
        f"[v2][{iNavy}:v]overlay=x='{lx['navy']}':y=0:"
        f"format=auto{en}[v3];"
        f"[v3][{iRed}:v]overlay=x='{lx['red']}':y=0:"
        f"format=auto{en}[v4];"
        f"[v4][{iWhite}:v]overlay=x='{lx['white']}':y=0:"
        f"format=auto{en}[v];"
    )

    lead_ms = int(lead * 1000)
    fc += f"[{iA}:a]"
    if lead_ms:
        fc += f"adelay={lead_ms}|{lead_ms},"
    fc += "apad[nar]"

    if last:
        amap = "[nar]"
    else:
        ms = max(0, int((dur - T_IN) * 1000))
        fc += (
            f";[{iWh}:a]adelay={ms}|{ms}[wh];"
            "[nar][wh]amix=inputs=2:duration=first:normalize=0[a]"
        )
        amap = "[a]"

    clip = f"{OUT}/clip{idx}.mp4"

    cmd += [
        "-filter_complex", fc,
        "-map", "[v]", "-map", amap,
        "-c:v", "libx264", "-preset", "veryfast",
        "-threads", "0", "-r", "30",
        "-c:a", "aac", "-b:a", "160k",
        "-ar", "44100", "-ac", "2",
        "-pix_fmt", "yuv420p",
        "-t", f"{dur:.2f}",
        "-movflags", "+faststart",
        clip
    ]

    run(cmd, timeout=(300 if simple else CLIP_TIMEOUT))
    return os.path.basename(clip)


def concat(clips, final, music, gain_db):
    list_file = f"{OUT}/list.txt"

    with open(list_file, "w", encoding="utf-8") as f:
        for clip in clips:
            f.write(f"file '{clip}'\n")

    raw = f"{OUT}/_nomusic.mp4"

    run([
        FFMPEG, "-y",
        "-f", "concat", "-safe", "0",
        "-i", list_file,
        "-c", "copy",
        raw
    ])

    # वाचन अगाडि, संगीत निकै कम आवाजमा पछाडि
    run([
        FFMPEG, "-y",
        "-i", raw,
        "-stream_loop", "-1", "-i", music,
        "-filter_complex",
        (
            f"[1:a]volume={gain_db:.1f}dB[m];"
            f"[0:a][m]amix=inputs=2:duration=first:normalize=0,"
            f"loudnorm=I={VOICE_LUFS}:TP=-1.5:LRA=9[a]"
        ),
        "-map", "0:v",
        "-map", "[a]",
        "-c:v", "copy",
        "-c:a", "aac", "-b:a", "192k",
        "-ar", "44100", "-ac", "2",
        "-movflags", "+faststart",
        final
    ])

# ----------------------------------------------------------------
# OPTIONAL INTRO / OUTRO VIDEO
# ----------------------------------------------------------------

def find_optional_video(keywords):
    extensions = (".mp4", ".mov", ".mkv", ".webm")
    candidates = []

    for name in os.listdir("."):
        low = name.lower()
        if low.endswith(extensions) and any(k in low for k in keywords):
            candidates.append(name)

    return sorted(candidates)[0] if candidates else None


def normalize_extra_video(src, dst):
    probe = subprocess.run(
        [FFMPEG, "-hide_banner", "-i", src],
        capture_output=True, text=True
    )
    has_audio = "Audio:" in probe.stderr

    base = [
        FFMPEG, "-y", "-i", src
    ]

    if has_audio:
        base += [
            "-vf",
            "scale=1920:1080:force_original_aspect_ratio=increase,"
            "crop=1920:1080,fps=30,setsar=1,format=yuv420p",
            "-map", "0:v:0", "-map", "0:a:0",
            "-af", "apad",
        ]
    else:
        base += [
            "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
            "-vf",
            "scale=1920:1080:force_original_aspect_ratio=increase,"
            "crop=1920:1080,fps=30,setsar=1,format=yuv420p",
            "-map", "0:v:0", "-map", "1:a:0",
            "-shortest",
        ]

    base += [
        "-c:v", "libx264", "-preset", "veryfast",
        "-r", "30", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "160k",
        "-ar", "44100", "-ac", "2",
        "-movflags", "+faststart", dst
    ]

    run(base, timeout=300)


def attach_intro_outro(video):
    intro = find_optional_video(("intro",))
    outro = find_optional_video(("outro",))

    if not intro and not outro:
        print("Intro/Outro भिडियो भेटिएन; मुख्य समाचार भिडियो प्रयोग हुन्छ।")
        return video

    parts = []

    if intro:
        intro_out = f"{OUT}/_intro_normalized.mp4"
        normalize_extra_video(intro, intro_out)
        parts.append(intro_out)

    parts.append(video)

    if outro:
        outro_out = f"{OUT}/_outro_normalized.mp4"
        normalize_extra_video(outro, outro_out)
        parts.append(outro_out)

    list_file = f"{OUT}/_full_video_list.txt"
    with open(list_file, "w", encoding="utf-8") as f:
        for part in parts:
            full = os.path.abspath(part).replace("'", "'\\''")
            f.write(f"file '{full}'\n")

    combined = f"{OUT}/_with_intro_outro.mp4"

    run([
    FFMPEG, "-y",
    "-f", "concat", "-safe", "0",
    "-i", list_file,
    "-c:v", "libx264",
    "-preset", "veryfast",
    "-r", "30",
    "-pix_fmt", "yuv420p",
    "-c:a", "aac",
    "-b:a", "160k",
    "-ar", "44100",
    "-ac", "2",
    "-movflags", "+faststart",
    combined
])

    os.replace(combined, video)
    print("Intro/Outro जोडियो।")
    return video


# ----------------------------------------------------------------
# MAIN: १० समाचारको भिडियो बनाउने
# ----------------------------------------------------------------

def main():
    print("=" * 55)
    print("HAMRO CHITWAN RAMRO CHITWAN - NEWS VIDEO")
    print("Edition:", MODE)
    print("Nepal time:", NOW.strftime("%Y-%m-%d %H:%M"))
    print("=" * 55)

    if not GEMINI_KEY:
        raise SystemExit("GEMINI_API_KEY भेटिएन। GitHub Secrets जाँच गर्नुहोस्।")

    news = fetch_news()

    if len(news) < 10:
        raise SystemExit(
            f"१० वटा समाचारका लागि पर्याप्त सामग्री छैन। भेटिएका: {len(news)}"
        )

    # समाचारको सूची Gemini लाई दिने
    news = news[:90]
    listing = "\n".join(
        f"{i + 1}. {n['title']} — {n.get('summary', '')}"
        for i, n in enumerate(news)
    )

    data = gemini(make_prompt(listing))
    items = data.get("items", [])

    # ठीक १० वटा समाचार हुनैपर्छ
    if len(items) != 10:
        raise SystemExit(
            f"Gemini ले १० समाचार दिएन। प्राप्त: {len(items)}"
        )

    # स्रोतका ref दोहोरिनु हुँदैन र वैध हुनुपर्छ
    refs = []
    for item in items:
        try:
            ref = int(item.get("ref", 0))
        except (TypeError, ValueError):
            raise SystemExit("समाचारको ref अमान्य छ। भिडियो रोकियो।")

        if ref < 1 or ref > len(news):
            raise SystemExit(f"अवैध समाचार ref: {ref}")

        if not item.get("headline") or not item.get("script"):
            raise SystemExit("समाचारको headline वा narration खाली छ।")

        refs.append(ref)

    if len(set(refs)) != 10:
        raise SystemExit("१० समाचारमा दोहोरिएका स्रोत छन्। भिडियो रोकियो।")

    print("१० फरक समाचार जाँच सफल।")
    print("शीर्षक:", data.get("title", "आजका प्रमुख समाचार"))

    global ASSETS
    ASSETS = scan_assets()

    layers = sweep_layers(f"{OUT}/sw")
    whoosh = make_whoosh(f"{OUT}/whoosh.wav")

    music, music_gain = make_music(
        f"{OUT}/music_bed.mp3",
        pick=(0 if MODE == "morning" else 1)
    )

    # सबै समाचारको Charon आवाज तयार गर्ने
    start_voice = time.time()
    voices = make_voices(items)

    if len(voices) != 10:
        raise SystemExit("१० वटै समाचारको आवाज तयार भएन।")

    for voice in voices:
        if not os.path.exists(voice) or os.path.getsize(voice) < 1000:
            raise SystemExit(f"आवाज फाइल खाली वा अपूर्ण छ: {voice}")

    print(f"१० समाचारको आवाज तयार: {time.time() - start_voice:.0f}s")

    clips = []
    credits = []
    thumb_imgs = []
    total_duration = 0.0

    for i, item in enumerate(items, 1):
        print("-" * 45)
        print(f"समाचार {i}/10:", item["headline"])

        start = time.time()

        kind, media, credit = get_media(i, item, news)

        if credit:
            credits.append(credit)

        label = media_label(kind, media, credit)
        frame = frame_png(f"{OUT}/frame_{i}.png", label)

        # Thumbnail का लागि पहिलो ३ समाचारका दृश्य
        if (
            len(thumb_imgs) < 3
            and media
            and item.get("type") not in ("sensitive", "accident")
        ):
            if kind == "photo":
                thumb_imgs.append(media[0])
            else:
                image_path = f"{OUT}/vf_{i}.jpg"
                try:
                    run([
                        FFMPEG, "-y",
                        "-ss", "1", "-i", media[0],
                        "-frames:v", "1",
                        image_path
                    ], timeout=60)
                    if os.path.exists(image_path):
                        thumb_imgs.append(image_path)
                except Exception as ex:
                    print("Thumbnail frame skip:", ex)

        first = (i == 1)
        last = (i == 10)

        # पहिलो समाचार तुरुन्तै सुरु हुन्छ
        lead = 0.0 if first else 0.3
        clip_duration = duration(voices[i - 1]) + 0.6 + lead

        bar, whites = bar_pngs(
            f"{OUT}/headline_{i}",
            item["headline"]
        )

        args = (
            i, kind, media, voices[i - 1],
            clip_duration, bar, whites, frame,
            layers, whoosh, first, last, lead
        )

        try:
            clip_name = make_clip(*args)
        except FFError:
            print("मुख्य भिडियो प्रक्रिया असफल; सरल प्रक्रिया प्रयास गर्दैछ।")
            clip_name = make_clip(*args, simple=True)

        clip_path = f"{OUT}/{clip_name}"

        if not os.path.exists(clip_path) or os.path.getsize(clip_path) < 1000:
            raise SystemExit(f"समाचार {i} को भिडियो बनेन।")

        clips.append(clip_name)
        total_duration += clip_duration

        print(
            f"समाचार {i} तयार: {clip_duration:.1f}s | "
            f"समय: {time.time() - start:.0f}s"
        )

    if len(clips) != 10:
        raise SystemExit("१० वटै भिडियो क्लिप तयार भएनन्।")

    print("=" * 55)
    print(f"१० समाचारका क्लिप तयार। कुल अवधि: {total_duration / 60:.1f} मिनेट")
    print("=" * 55)

    # सबै क्लिप जोड्ने र संगीत मिसाउने
    final = f"{OUT}/final_{MODE}.mp4"
    concat(clips, final, music, music_gain)

    if not os.path.exists(final) or os.path.getsize(final) < 100000:
        raise SystemExit("अन्तिम भिडियो बनेन वा फाइल अपूर्ण छ।")

    # Intro र Outro उपलब्ध भए जोड्ने
    attach_intro_outro(final)

    # Thumbnail
    thumb = f"{OUT}/thumb_{MODE}.jpg"
    thumbnail(thumb, thumb_imgs)

    # स्रोत सूची
    source_lines = []
    for ref in refs:
        article = news[ref - 1]
        source_lines.append(
            f"- {article.get('source', 'समाचार स्रोत')}: "
            f"{article.get('link', '')}"
        )

    description = (
        data.get("description", "आजका प्रमुख समाचार")
        + "\n\nसमाचार स्रोतहरू:\n"
        + "\n".join(dict.fromkeys(source_lines))
    )

    if credits:
        description += (
            "\n\nफोटो/भिडियो स्रोतहरू:\n"
            + "\n".join(dict.fromkeys(credits))
        )

    description += (
        "\n\nनोट: यस भिडियोमा AI आवाज प्रयोग गरिएको छ। "
        "समाचारका स्रोतमा आधारित सारांश प्रस्तुत गरिएको हो।"
        "\nहाम्रो चितवन राम्रो चितवन - सधै समाचार, सत्य समाचार"
    )

    with open(f"{OUT}/description_{MODE}.txt", "w", encoding="utf-8") as f:
        f.write(description)

    print("=" * 55)
    print("भिडियो सफलतापूर्वक तयार भयो।")
    print("Edition:", MODE)
    print("Video:", final)
    print("Thumbnail:", thumb)
    print("Stories:", len(items))
    print("FPS: 30")
    print("Resolution: 1920x1080")
    print("=" * 55)


if __name__ == "__main__":
    main()
