"""Pick next script -> pick a DIFFERENT template than yesterday -> render -> post -> save state."""
import datetime, json, os, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from make_video import build, pick_template
from post_facebook import post_video
from generate_script import generate
ROOT = Path(__file__).resolve().parent.parent
STATE = ROOT / "state/posted.json"

def main():
    state = json.loads(STATE.read_text()) if STATE.exists() else {"posted": []}
    queue = sorted((ROOT / "content/queue").glob("*.json"))
    todo = [q for q in queue if q.stem not in state["posted"]]
    if not todo and (os.getenv("GEMINI_API_KEY") or os.getenv("ANTHROPIC_API_KEY")):
        p = generate(datetime.date.today().strftime("auto_%Y%m%d"))
        state = json.loads(STATE.read_text()); todo = [p] if p else []
    if not todo: sys.exit("Queue empty: add JSON files in content/queue/")
    script_path = todo[0]; out = ROOT / "out" / f"{script_path.stem}.mp4"
    tpl = os.getenv("TEMPLATE") or json.loads(script_path.read_text(encoding="utf-8")).get("template")
    if not tpl or tpl == "auto": tpl = pick_template(state.get("last_template"))   # never the same as the previous video
    script = build(script_path, str(out), template=tpl)
    if os.getenv("DRY_RUN") == "1": print("DRY_RUN: skipping Facebook post"); return
    post_video(str(out), script.get("fb_description", "Follow @ilovechitwan"), script.get("title"))
    state["posted"].append(script_path.stem); state["last_template"] = tpl
    STATE.write_text(json.dumps(state, indent=2))

if __name__ == "__main__": main()
