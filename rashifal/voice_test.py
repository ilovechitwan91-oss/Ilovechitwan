"""आवाजका नमुना बनाउँछ। Gemini को नेपाली Voice Library बाट महिला/पुरुष आवाज सुनेर छान्न।"""
import os
from pathlib import Path

import make_video as mv

OUT = Path(__file__).resolve().parent.parent / "output" / "voice_samples"
OUT.mkdir(parents=True, exist_ok=True)
TEXT = ("नमस्कार, आजको राशिफलमा स्वागत छ। मेष राशि। "
        "आत्मविश्वास उच्च रहनेछ। नयाँ अवसर आउन सक्छ, तर हतार नगर्नुहोला।")

if os.environ.get("GEMINI_API_KEY"):
    for gender, count in (("female", 5), ("male", 3)):
        voices = mv.nepali_voices(gender)
        print(f"== {gender}: {len(voices)} नेपाली आवाज भेटिए")
        for i, v in enumerate(voices[:count]):
            path = OUT / f"gemini_{gender}_{i}_{v['name']}.wav"
            try:
                mv._gemini(TEXT, path, dict(kind="gemini", name=v["id"]))
                mv.speed_up(path, mv.VOICE_SPEED)
                print("ok  ", path.name)
            except Exception as e:
                print("fail", path.name, e)
else:
    print("GEMINI_API_KEY छैन - Gemini आवाज छोडियो")

for key in ("google", "nepali_female_calm"):
    opt = mv.VOICE_OPTIONS[key]
    path = OUT / f"{key}.mp3"
    try:
        mv.tts(TEXT, path, key, strict=True)
        mv.speed_up(path, mv.VOICE_SPEED)
        print("ok  ", path.name)
    except Exception as e:
        print("fail", key, e)
