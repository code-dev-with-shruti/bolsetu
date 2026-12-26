"""Add Sarvam voices to the 15-second story video.

    pip install imageio-ffmpeg
    python make_story.py

Uses about 0.5 credits the first time. The voices are kept, so later runs are free.
To hear a line again in a new way, change it below: only changed lines are bought again.
"""
import base64
import hashlib
import subprocess
import sys
import wave

from bolsetu import config, sarvam

try:
    from imageio_ffmpeg import get_ffmpeg_exe
except ImportError:
    raise SystemExit("Please run this first: pip install imageio-ffmpeg")

PICTURE = config.ROOT / "video" / "story-silent.mp4"
FRIEND, OWNER = "ritu_hi_conversation", "aparna_hi_customer"
# start and end in the video in seconds, voice, words
LINES = [
    (0.30, 4.85, FRIEND, "दीदी, बिज़नेस करना है, पर खाता लिखने की झंझट? हिसाब न मिला तो?"),
    (5.00, 6.50, OWNER, "पहले होती थी, अब नहीं!"),
    (6.65, 8.55, OWNER, "किसने कितना उधार लिया,"),
    (8.60, 10.20, OWNER, "दुकान में कितना सामान है,"),
    (10.25, 12.50, OWNER, "और धंधा कैसा चल रहा है, सब ध्यान में!"),
    (12.65, 14.75, OWNER, "अब एक से दूसरी दुकान खोल सकते हैं!"),
]
TRIM = "silenceremove=start_periods=1:start_threshold=-45dB"


def ffmpeg(*args):
    subprocess.run([get_ffmpeg_exe(), "-v", "error", "-y", *map(str, args)], check=True)


def say(voice, words):
    result = sarvam.client().text_to_speech.convert(
        text=words, language_code="hi-IN", model=sarvam.TTS_MODEL, speaker=voice)
    return base64.b64decode("".join(result.audios))


def main():
    folder = config.DATA / "story"
    folder.mkdir(parents=True, exist_ok=True)
    voices = [folder / (hashlib.sha1(f"{voice}{words}".encode()).hexdigest()[:12] + ".wav")
              for _, _, voice, words in LINES]
    missing = [(path, line) for path, line in zip(voices, LINES) if not path.exists()]
    if missing:
        if not config.SARVAM_API_KEY:
            raise SystemExit("No Sarvam key found. Put SARVAM_API_KEY in your .env file.")
        credits = sum(len(words) for _, (*_, words) in missing) * sarvam.TTS_PER_CHARACTER
        print(f"This makes {len(missing)} voice lines and uses about {credits:.2f} credits.")
        if input("Type yes to continue: ").strip().lower() != "yes":
            raise SystemExit("Nothing was sent.")
        for path, (_, _, voice, words) in missing:
            path.write_bytes(say(voice, words))
            print("ok", words)

    inputs, filters = [], []
    for i, (path, (start, end, _, words)) in enumerate(zip(voices, LINES), 1):
        clean = path.with_suffix(".clean.wav")  # No silence at either end, so it starts on time.
        ffmpeg("-i", path, "-af", f"{TRIM},areverse,{TRIM},areverse", "-ar", 48000, "-ac", 1, clean)
        with wave.open(str(clean)) as sound:
            seconds = sound.getnframes() / sound.getframerate()
        speed = max(1, seconds / (end - start))
        if speed > 1.35:
            print(f"This line is {speed:.1f} times too long and may sound rushed: {words}")
        inputs += ["-i", clean]
        filters.append(f"[{i}]atempo={speed:.3f},adelay={round(start * 1000)}[v{i}]")
    mix = "".join(f"[v{i}]" for i in range(1, len(LINES) + 1))
    filters.append(f"{mix}amix={len(LINES)}:normalize=0,loudnorm=I=-16:TP=-1.5,apad[sound]")
    video = config.DATA / "BolSetu_story.mp4"
    ffmpeg("-i", PICTURE, *inputs, "-filter_complex", ";".join(filters), "-map", "0:v",
           "-map", "[sound]", "-c:v", "copy", "-c:a", "aac", "-ar", 48000, "-t", 15,
           "-movflags", "+faststart", video)
    print("Your video:", video)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    main()
