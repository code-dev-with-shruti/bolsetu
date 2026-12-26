"""Make the Sarvam voice lines for the 15-second story video in video/story.mp4.

    python story_voices.py

Lines already made are kept, so only new or changed lines use credits.
"""
import base64
import hashlib
import sys

from bolsetu import config, sarvam

FRIEND, OWNER = "ritu_hi_conversation", "aparna_hi_customer"
LINES = [
    (FRIEND, "दीदी, बिज़नेस करना है, पर खाते की झंझट? हिसाब न मिला तो?"),
    (OWNER, "पहले होती थी, अब नहीं!"),
    (OWNER, "किसने कितना उधार लिया,"),
    (OWNER, "कितना सामान बचा,"),
    (OWNER, "कमाई और खर्च, सब डैशबोर्ड पर!"),
    (OWNER, "अब तो दूसरी दुकान भी है!"),
    (OWNER, "बस बोलिए, बोलसेतु लिख देगा!"),
]


def path(voice, words):
    return config.DATA / "story" / (hashlib.sha1(f"{voice}{words}".encode()).hexdigest()[:12] + ".wav")


def main():
    missing = [line for line in LINES if not path(*line).exists()]
    if missing:
        if not config.SARVAM_API_KEY:
            raise SystemExit("No Sarvam key found. Put SARVAM_API_KEY in your .env file.")
        credits = sum(len(words) for _, words in missing) * sarvam.TTS_PER_CHARACTER
        print(f"This makes {len(missing)} voice lines and uses about {credits:.2f} credits.")
        if input("Type yes to continue: ").strip().lower() != "yes":
            raise SystemExit("Nothing was sent.")
        (config.DATA / "story").mkdir(parents=True, exist_ok=True)
        for voice, words in missing:
            result = sarvam.client().text_to_speech.convert(
                text=words, language_code="hi-IN", model=sarvam.TTS_MODEL, speaker=voice)
            path(voice, words).write_bytes(base64.b64decode("".join(result.audios)))
            print("ok", words)
    print("All voice lines are ready in", config.DATA / "story")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    main()
