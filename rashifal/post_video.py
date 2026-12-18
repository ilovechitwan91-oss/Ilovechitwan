"""Post output/rashifal_latest.mp4 to the Facebook Page."""
import os
from pathlib import Path

import requests

OUT = Path(__file__).resolve().parent.parent / "output"
caption = (OUT / "caption.txt").read_text(encoding="utf-8")
page_id, token = os.environ["FB_PAGE_ID"], os.environ["FB_PAGE_TOKEN"]

with open(OUT / "rashifal_latest.mp4", "rb") as f:
    r = requests.post(
        f"https://graph-video.facebook.com/{page_id}/videos",
        data={"access_token": token, "description": caption},
        files={"source": f},
        timeout=900,
    )
print(r.status_code, r.text)
r.raise_for_status()
