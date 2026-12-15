"""Auto-write a NEW Nepali video script (new topic every day) with Claude API.
Needs secret GEMINI_API_KEY (or ANTHROPIC_API_KEY). topics.txt is optional: your own topics are used first,
then Claude invents fresh ones (never repeating posted topics)."""
import datetime, json, os, re, time, requests
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
NICHE = os.getenv("CHANNEL_NICHE", "cybersecurity, digital forensics, Windows/Android tech tricks, AI tools, internet safety for Nepali people")

def _call(prompt):
    """Uses Claude if ANTHROPIC_API_KEY is set, otherwise Gemini (GEMINI_API_KEY)."""
    if os.getenv("ANTHROPIC_API_KEY"):
        r = requests.post("https://api.anthropic.com/v1/messages", timeout=180, headers={
            "x-api-key": os.environ["ANTHROPIC_API_KEY"], "anthropic-version": "2023-06-01", "content-type": "application/json"},
            json={"model": os.getenv("CLAUDE_MODEL", "claude-sonnet-5-5"), "max_tokens": 8000,
                  "messages": [{"role": "user", "content": prompt}]})
        r.raise_for_status()
        return r.json()["content"][0]["text"]
    key = os.environ["GEMINI_API_KEY"]; last = ""
    for model in [m for m in [os.getenv("GEMINI_TEXT_MODEL"), "gemini-3.8-flash", "gemini-3.5-flash-lite", "gemini-3.5-flash"] if m]:
        for attempt in range(4):
            r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                              headers={"x-goog-api-key": key, "Content-Type": "application/json"}, timeout=180,
                              json={"contents": [{"parts": [{"text": prompt}]}]})
            if r.status_code in (429, 500, 503):   # busy -> wait and retry
                last = f"{model} {r.status_code} busy"; time.sleep(15 * (attempt + 1)); continue
            if r.status_code == 200:
                try: return "".join(p.get("text", "") for p in r.json()["candidates"][0]["content"]["parts"])
                except Exception as e: last = f"{model} parse: {e}"
            else: last = f"{model} {r.status_code}: {r.text[:200]}"
            break
        print("Gemini text problem:", last, flush=True)
    raise RuntimeError(last)

def _json(txt):
    txt = re.sub(r"^```(?:json)?|```$", "", txt.strip(), flags=re.M).strip()
    return json.loads(txt)

def _valid(d):
    sc = d.get("scenes", [])
    return (10 <= len(sc) <= 16 and d.get("hook_top") and d.get("hook_bottom")
            and all(s.get("narration") and s.get("caption") and s.get("visual") for s in sc))

def generate(topic_id):
    state = json.loads((ROOT / "state/posted.json").read_text())
    used = state.setdefault("topics", [])
    tf = ROOT / "content/topics.txt"
    mine = [t.strip() for t in tf.read_text(encoding="utf-8").splitlines() if t.strip()] if tf.exists() else []
    topic = next((t for t in mine if t not in used), None)
    if topic is None:   # let Claude pick a fresh topic
        topic = _call(f"Channel niche: {NICHE}. Already covered topics: {used[-60:]}.\n"
                      "Give ONE new, specific, interesting video topic (not covered). Reply with the topic only, one line, in Roman Nepali/English.").strip().splitlines()[0]
    example = (ROOT / "content/queue/002_usb_forensics_nepali.json").read_text(encoding="utf-8")
    prompt = (f"Write a 60-75 second vertical explainer video script in NEPALI on this topic: {topic}\n"
              "Rules:\n- Return ONLY valid JSON, same schema as the example, 12-14 scenes.\n"
              "- 'narration' = pure natural Nepali in DEVANAGARI (spoken by TTS). Write English tech terms phonetically in Devanagari. No digits; spell numbers in words.\n"
              "- 'caption' = the same sentence in ROMAN Nepali (subtitle), words in the same order.\n"
              "- On-screen text (hook, footer, rows, lines) in Roman Nepali / English tech terms.\n"
              "- visual types allowed: lines, rows, keys, check, outro. Last scene = outro, second-last = teaser or check.\n"
              "- Add 'image_prompt' (English, one vivid sentence describing a relevant photo/illustration, NO text in the image) on 7-9 scenes spread across the video; other scenes may omit it.\n"
              "- Facts must be accurate and original. Include 'fb_description' with hashtags.\n\nEXAMPLE:\n" + example)
    data = None
    for _ in range(3):
        try:
            data = _json(_call(prompt))
            if _valid(data): break
        except Exception as e: print("script try failed:", e, flush=True); time.sleep(3)
        data = None
    if not data: raise SystemExit("Script generation failed (see log above)")
    tid = f"{topic_id}_{datetime.datetime.utcnow():%H%M}"; data["id"] = tid
    path = ROOT / f"content/queue/{tid}.json"
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    used.append(topic); (ROOT / "state/posted.json").write_text(json.dumps(state, indent=2))
    print("New topic:", topic, flush=True)
    return path
