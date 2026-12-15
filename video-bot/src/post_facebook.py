"""Upload a video to a Facebook Page via Graph API."""
import os, sys, requests
API = "https://graph-video.facebook.com/v21.0"

def post_video(path, description, title=None):
    page, token = os.environ["FB_PAGE_ID"], os.environ["FB_PAGE_TOKEN"]
    data = {"description": description, "access_token": token, "published": "true"}
    if title: data["title"] = title
    with open(path, "rb") as f:
        r = requests.post(f"{API}/{page}/videos", data=data, files={"source": f}, timeout=900)
    if r.status_code != 200:
        sys.exit(f"Facebook error {r.status_code}: {r.text}")
    print("Posted! video id:", r.json().get("id")); return r.json()

if __name__ == "__main__":
    post_video(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "")
