"""Piper TTS voices download karta hai (one-time, ~63 MB per voice).

Use:
    .venv\\Scripts\\python.exe scripts\\download_voices.py            # en + ur
    .venv\\Scripts\\python.exe scripts\\download_voices.py en         # sirf English

Files voices/ mein aati hain, jo .gitignore mein hai (repo mein 63 MB model nahi jata).
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

VOICES = {
    "en": "en_US-lessac-medium",
    "ur": "ur_PK-aegis_female-medium",
}


def main() -> int:
    try:
        from piper.download_voices import download_voice
    except ImportError:
        from piper_tts.download_voices import download_voice

    wanted = sys.argv[1:] or list(VOICES)
    unknown = [lang for lang in wanted if lang not in VOICES]
    if unknown:
        print(f"Unknown voice(s): {', '.join(unknown)}. Options: {', '.join(VOICES)}")
        return 1

    out_dir = ROOT / "voices"
    out_dir.mkdir(exist_ok=True)
    for lang in wanted:
        name = VOICES[lang]
        print(f"Downloading {name} -> {out_dir} ...")
        path = download_voice(name, out_dir)
        print(f"  {lang}: {path}")

    print("\nAb .env mein TTS_ENGINE=piper set karein.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
