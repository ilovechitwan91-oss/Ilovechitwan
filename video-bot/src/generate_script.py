"""Optional: auto-write a new script JSON with Claude API when the queue is empty.
Needs ANTHROPIC_API_KEY secret + content/topics.txt (one topic per line)."""
import json, os, re, requests
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent

def generate(topic_id):
    topics = [t.strip() for t in (ROOT / "content/topics.txt").read_text(encoding="utf-8").splitlines() if t.strip()]
    state = json.loads((ROOT / "state/posted.json").read_text())
    used = set(state.get("topics", []))
    topic = next((t for t in topics if t not in used), None)
    if not topic: return None
    example = (ROOT / "content/queue/001_usb_forensics.json").read_text(encoding="utf-8")
    prompt = (f"Write a 60-75 second vertical explainer video script on this topic: {topic}\n"
              "Return ONLY valid JSON in exactly the same schema as this example (12-14 scenes, short Hinglish/Nepali-friendly "
              "narration, original facts, no copied text):\n" + example)
    r = requests.post("https://api.anthropic.com/v1/messages", timeout=120, headers={
        "x-api-key": os.environ["ANTHROPIC_API_KEY"], "anthropic-version": "2023-06-01", "content-type": "application/json"},
        json={"model": os.getenv("CLAUDE_MODEL", "claude-sonnet-4-6"), "max_tokens": 6000,
              "messages": [{"role": "user", "content": prompt}]})
    r.raise_for_status()
    txt = r.json()["content"][0]["text"]; txt = re.sub(r"^```(?:json)?|```$", "", txt.strip(), flags=re.M).strip()
    data = json.loads(txt); data["id"] = topic_id
    path = ROOT / f"content/queue/{topic_id}.json"
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    state.setdefault("topics", []).append(topic); (ROOT / "state/posted.json").write_text(json.dumps(state, indent=2))
    return path
