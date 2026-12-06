"""Generate the same passage with every emotion preset and measure how different they are.

Needs internet (edge-tts) and ffmpeg (for decoding). numpy is used for pitch estimation.
Run: python tests/emotion_check.py [voice]
"""

import asyncio
import subprocess
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import tts  # noqa: E402

TEXT = ("The company had grown quickly, but the founders knew something had to change. "
        "Margins were falling, staff were leaving, and customers had started to notice.")
OUT = Path(__file__).resolve().parent / "samples" / "emotions"


def decode(path: Path) -> np.ndarray:
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", "s16le", "-ac", "1", "-ar", "16000", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768


def median_pitch(x: np.ndarray, sr: int = 16000) -> float:
    """Median F0 of voiced frames via autocorrelation (rough, but fine for comparison)."""
    f0s = []
    frame, hop = 640, 320
    for i in range(0, len(x) - frame, hop):
        w = x[i:i + frame] * np.hanning(frame)
        if np.sqrt(np.mean(w ** 2)) < 0.02:
            continue
        ac = np.correlate(w, w, "full")[frame - 1:]
        lo, hi = sr // 400, sr // 70
        lag = lo + int(np.argmax(ac[lo:hi]))
        if ac[lag] > 0.35 * ac[0]:
            f0s.append(sr / lag)
    return float(np.median(f0s)) if f0s else float("nan")


async def main(voice: str) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    print(f"voice: {voice}\n{'emotion':<26}{'rate/pitch/vol':<22}{'secs':>6}{'RMS dB':>8}{'F0 Hz':>8}")
    for eid, e in tts.EMOTIONS.items():
        rate, pitch, vol = tts.prosody(eid, 1.0)
        audio = await tts.synthesize(TEXT, voice, rate, pitch, vol)
        path = OUT / f"{eid}.mp3"
        path.write_bytes(audio)
        x = decode(path)
        voiced = x[np.abs(x) > 0.01]
        rms_db = 20 * np.log10(np.sqrt(np.mean(voiced ** 2)) + 1e-9)
        print(f"{e['label']:<26}{rate + ' ' + pitch + ' ' + vol:<22}{len(x) / 16000:>6.2f}{rms_db:>8.1f}{median_pitch(x):>8.0f}")


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "en-US-AriaNeural"))
