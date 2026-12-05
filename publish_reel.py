
import os
import sys
import requests
from pathlib import Path

API_VERSION = "v27.0"

PAGE_ID = os.getenv("FB_PAGE_ID")
PAGE_TOKEN = os.getenv("FB_PAGE_TOKEN")

MODE = sys.argv[1] if len(sys.argv) > 1 else "morning"

if MODE not in ("morning", "evening"):
    raise SystemExit("MODE morning वा evening हुनुपर्छ।")

EDITION = "बिहान" if MODE == "morning" else "बेलुका"
VIDEO_FILE = Path(f"out/final_{MODE}.mp4")

TITLE = f"{EDITION}का १० प्रमुख समाचार | हाम्रो चितवन राम्रो चितवन"

DESCRIPTION = f"""आजका १० प्रमुख समाचार — {EDITION} संस्करण।

चितवनका स्थानीय समाचारदेखि राष्ट्रिय राजनीति, दुर्घटना, अन्तर्राष्ट्रिय घटनाक्रम र खेलकुदसम्मका ताजा समाचार एउटै भिडियोमा।

समाचार हेर्नुहोस्, जानकारी प्राप्त गर्नुहोस् र अरूसँग पनि शेयर गर्नुहोस्।

#ILoveChitwan #HamroChitwan #ChitwanNews #NepalNews #DailyNews #समाचार
"""

TIMEOUT = 1800


def check_settings():
    if not PAGE_ID:
        raise RuntimeError("FB_PAGE_ID GitHub Secrets मा भेटिएन।")

    if not PAGE_TOKEN:
        raise RuntimeError("FB_PAGE_TOKEN GitHub Secrets मा भेटिएन।")

    print("Facebook Page configuration OK.")


def find_video():
    possible_paths = [
        VIDEO_FILE,
        Path("out/final_morning.mp4"),
        Path("out/final_evening.mp4"),
    ]

    print("\nभिडियो खोजिँदैछ...")

    for path in possible_paths:
        print("Checking:", path)

        if path.is_file():
            print("भिडियो भेटियो:", path)
            return path

    raise FileNotFoundError(
        "भिडियो भेटिएन। make_video.py सफल भएको जाँच गर्नुहोस्।"
    )


def validate_video(video_file):
    if not video_file.exists():
        raise FileNotFoundError("भिडियो फाइल उपलब्ध छैन।")

    size = video_file.stat().st_size

    if size < 1000:
        raise RuntimeError("भिडियो फाइल खाली वा धेरै सानो छ।")

    print(f"Video Size: {size / (1024 * 1024):.2f} MB")

    with open(video_file, "rb") as f:
        header = f.read(12)

    if len(header) < 8 or header[4:8] != b"ftyp":
        raise RuntimeError("मान्य MP4 भिडियो फाइल होइन।")

    print("MP4 validation successful.")


def publish_video(video_file):
    url = (
        f"https://graph-video.facebook.com/"
        f"{API_VERSION}/{PAGE_ID}/videos"
    )

    data = {
        "access_token": PAGE_TOKEN,
        "title": TITLE,
        "description": DESCRIPTION,
        "published": "true",
    }

    print("\nFacebook Page मा भिडियो अपलोड हुँदैछ...")
    print("Page ID:", PAGE_ID)
    print("Video:", video_file)

    with open(video_file, "rb") as video:
        response = requests.post(
            url,
            data=data,
            files={
                "source": (
                    video_file.name,
                    video,
                    "video/mp4"
                )
            },
            timeout=TIMEOUT
        )

    try:
        result = response.json()
    except ValueError:
        raise RuntimeError(
            "Facebook बाट JSON जवाफ आएन: "
            + response.text[:1000]
        )

    if response.status_code not in (200, 201):
        raise RuntimeError("Facebook Upload Error: " + str(result))

    if "id" not in result:
        raise RuntimeError("Facebook ले Video ID दिएन: " + str(result))

    video_id = result["id"]

    print("\n====================================")
    print("VIDEO SUCCESSFULLY PUBLISHED!")
    print("Facebook Video ID:", video_id)
    print("====================================")

    return video_id


def verify_video(video_id):
    url = f"https://graph.facebook.com/{API_VERSION}/{video_id}"

    params = {
        "fields": "id,status",
        "access_token": PAGE_TOKEN
    }

    try:
        response = requests.get(url, params=params, timeout=60)
        print("\nFacebook Video Status:")
        print(response.json())

        if response.status_code != 200:
            print("Status जाँच हुन सकेन। Video ID सुरक्षित राख्नुहोस्।")

    except Exception as exc:
        print("Verification warning:", exc)


def main():
    print("=" * 50)
    print("I LOVE CHITWAN FACEBOOK VIDEO PUBLISHER")
    print("Edition:", EDITION)
    print("=" * 50)

    check_settings()

    video_file = find_video()
    validate_video(video_file)

    video_id = publish_video(video_file)
    verify_video(video_id)

    print("\nकाम सम्पन्न भयो।")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print("\nPUBLISH FAILED!")
        print("Error:", str(error))
        sys.exit(1)
