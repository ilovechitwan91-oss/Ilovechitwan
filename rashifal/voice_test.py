"""हरेक आवाजको नमुना (sample) बनाउँछ - छिटो सुनेर छान्न।"""
from pathlib import Path

from make_video import VOICE_OPTIONS, tts

OUT = Path(__file__).resolve().parent.parent / "output" / "voice_samples"
OUT.mkdir(parents=True, exist_ok=True)
TEXT = ("नमस्कार, आजको राशिफलमा स्वागत छ। मेष राशि। "
        "आत्मविश्वास उच्च रहनेछ। नयाँ अवसर आउन सक्छ, तर हतार नगर्नुहोला।")

for key in VOICE_OPTIONS:
    try:
        tts(TEXT, OUT / f"{key}.mp3", key, strict=True)
        print("ok  ", key)
    except Exception as e:
        print("fail", key, e)
