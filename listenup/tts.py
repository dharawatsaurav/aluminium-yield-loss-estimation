"""Speech generation with edge-tts: emotion presets, voices, retries and disk cache."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import random
import re
import time
from pathlib import Path

import edge_tts

DATA_DIR = Path(__file__).resolve().parent / "data"
AUDIO_DIR = DATA_DIR / "audio_cache"
VOICES_FILE = DATA_DIR / "voices.json"
for _d in (DATA_DIR, AUDIO_DIR):
    _d.mkdir(parents=True, exist_ok=True)

# edge-tts does not read proxy settings from the environment by itself.
PROXY = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy") or None

CACHE_VERSION = "4"
MAX_PARALLEL = 6  # concurrent requests to the speech service
_sem: asyncio.Semaphore | None = None
_locks: dict[str, asyncio.Lock] = {}


def _semaphore() -> asyncio.Semaphore:
    global _sem
    if _sem is None:
        _sem = asyncio.Semaphore(MAX_PARALLEL)
    return _sem


class TTSError(Exception):
    pass


# --------------------------------------------------------------------------
# Emotion presets
# --------------------------------------------------------------------------
# rate/volume are percentages, pitch is in Hz, all relative to the voice's
# default. Tuned by ear and checked with tests/emotion_check.py (duration,
# loudness and average pitch all differ clearly between presets).
EMOTIONS: dict[str, dict] = {
    "calm": {
        "label": "Calm", "icon": "\U0001f33f",
        "desc": "Relaxed, even pace",
        "rate": -10, "pitch": -2, "volume": -5,
    },
    "warm": {
        "label": "Warm and friendly", "icon": "☀️",
        "desc": "Bright, natural, conversational",
        "rate": 0, "pitch": 6, "volume": 0,
    },
    "enthusiastic": {
        "label": "Enthusiastic", "icon": "⚡",
        "desc": "Fast, upbeat, high energy",
        "rate": 18, "pitch": 16, "volume": 15,
    },
    "serious": {
        "label": "Serious and professional", "icon": "\U0001f4bc",
        "desc": "Steady, lower, businesslike",
        "rate": -3, "pitch": -8, "volume": 5,
    },
    "dramatic": {
        "label": "Dramatic storyteller", "icon": "\U0001f3ad",
        "desc": "Slow, deep and bold",
        "rate": -18, "pitch": -16, "volume": 20,
    },
    "soothing": {
        "label": "Soothing and slow", "icon": "\U0001f319",
        "desc": "Very slow and gentle",
        "rate": -30, "pitch": -6, "volume": -25,
    },
}
DEFAULT_EMOTION = "warm"

# Headings: a touch slower, lower and louder than the body, then a pause.
HEADING_RATE_FACTOR = 0.9
HEADING_PITCH_DELTA = -5
HEADING_VOLUME_DELTA = 10
HEADING_PAUSE_SECONDS = 0.6
# seconds of silence kept after the last word of a clip
HEADING_TAIL = 0.45
JOIN_TAIL = 0.7        # between pieces of one chunk: matches the voices' own ~0.9 s sentence pause
CHUNK_END_TAIL = 0.75  # at the end of a chunk (a paragraph pause)


def _clamp(v: float, lo: int, hi: int) -> int:
    return int(max(lo, min(hi, round(v))))


def prosody(emotion: str, speed: float, heading: bool = False) -> tuple[str, str, str]:
    """Return (rate, pitch, volume) strings for edge-tts."""
    e = EMOTIONS.get(emotion) or EMOTIONS[DEFAULT_EMOTION]
    mult = (1 + e["rate"] / 100) * speed * (HEADING_RATE_FACTOR if heading else 1)
    rate = _clamp((mult - 1) * 100, -50, 100)
    pitch = _clamp(e["pitch"] + (HEADING_PITCH_DELTA if heading else 0), -50, 50)
    volume = _clamp(e["volume"] + (HEADING_VOLUME_DELTA if heading else 0), -50, 50)
    return f"{rate:+d}%", f"{pitch:+d}Hz", f"{volume:+d}%"


def clamp_speed(speed: float) -> float:
    try:
        speed = float(speed)
    except (TypeError, ValueError):
        return 1.0
    return max(0.75, min(1.5, round(speed, 2)))


# --------------------------------------------------------------------------
# Silence (hand-built MPEG-2 Layer III frames: 24 kHz, 48 kbps, mono)
# These match edge-tts's own output format, so plain byte concatenation works.
# --------------------------------------------------------------------------
_SILENT_FRAME = bytes([0xFF, 0xF3, 0x64, 0xC4]) + bytes(140)  # 576 samples = 24 ms


def silence(seconds: float) -> bytes:
    return _SILENT_FRAME * max(1, round(seconds / 0.024))


# --------------------------------------------------------------------------
# Synthesis with retry / backoff
# --------------------------------------------------------------------------

_BITRATES = {  # kbps for Layer III: MPEG-1, and MPEG-2/2.5
    1: [0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320],
    2: [0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160],
}
_SAMPLE_RATES = {3: [44100, 48000, 32000], 2: [22050, 24000, 16000], 0: [11025, 12000, 8000]}


def trim_mp3(data: bytes, keep_seconds: float) -> bytes:
    """Cut an MP3 (Layer III) stream after `keep_seconds`, on a frame boundary.

    Used to remove the ~1 s of silence edge-tts appends to every clip. Returns the
    input unchanged if the stream can't be parsed.
    """
    pos, t = 0, 0.0
    while pos + 4 <= len(data):
        if t >= keep_seconds:
            return data[:pos]
        h = data[pos:pos + 4]
        if h[0] != 0xFF or (h[1] & 0xE0) != 0xE0:
            return data
        version = (h[1] >> 3) & 3  # 3 = MPEG-1, 2 = MPEG-2, 0 = MPEG-2.5
        layer = (h[1] >> 1) & 3
        br_idx, sr_idx, padding = h[2] >> 4, (h[2] >> 2) & 3, (h[2] >> 1) & 1
        if version == 1 or layer != 1 or br_idx in (0, 15) or sr_idx == 3:
            return data
        bitrate = _BITRATES[1 if version == 3 else 2][br_idx] * 1000
        sr = _SAMPLE_RATES[version][sr_idx]
        samples = 1152 if version == 3 else 576
        size = samples // 8 * bitrate // sr + padding
        pos += size
        t += samples / sr
    return data


async def synthesize_timed(text: str, voice: str, rate: str, pitch: str, volume: str,
                           attempts: int = 4) -> tuple[bytes, float | None]:
    """Return (mp3 bytes, seconds at which speech ends) - the clip has trailing silence after that."""
    last_err: Exception | None = None
    for attempt in range(attempts):
        try:
            async with _semaphore():
                comm = edge_tts.Communicate(
                    text, voice, rate=rate, pitch=pitch, volume=volume, boundary="WordBoundary",
                    proxy=PROXY, connect_timeout=15, receive_timeout=60,
                )
                buf = bytearray()
                speech_end = None
                async for item in comm.stream():
                    if item["type"] == "audio":
                        buf += item["data"]
                    elif item["type"] == "WordBoundary":
                        speech_end = (item["offset"] + item["duration"]) / 1e7
            if not buf:
                raise TTSError("The speech service returned no audio.")
            return bytes(buf), speech_end
        except ValueError as e:  # invalid voice/rate/pitch - retrying won't help
            raise TTSError(f"Invalid speech settings: {e}") from e
        except Exception as e:  # noqa: BLE001 - network errors, NoAudioReceived, etc.
            last_err = e
            if attempt < attempts - 1:
                await asyncio.sleep(0.75 * (2 ** attempt) + random.random() * 0.4)
    raise TTSError(
        "Couldn't reach the Microsoft speech service after several tries. "
        "Check your internet connection and try again. "
        f"({type(last_err).__name__}: {str(last_err)[:150]})"
    )


async def synthesize(text: str, voice: str, rate: str, pitch: str, volume: str, tail: float | None = None) -> bytes:
    """Generate speech. With `tail`, keep only that many seconds of silence after the last word."""
    audio, speech_end = await synthesize_timed(text, voice, rate, pitch, volume)
    if tail is not None and speech_end:
        audio = trim_mp3(audio, speech_end + tail)
    return audio


PARALLEL_PIECE_CHARS = 450


def split_for_parallel(body: str) -> list[str]:
    """Split text into ~450-char pieces at sentence (or paragraph) boundaries."""
    from textproc import split_sentences

    pieces: list[str] = []
    cur = ""
    for para in body.split("\n"):
        for sent in split_sentences(para):
            if cur and len(cur) + len(sent) > PARALLEL_PIECE_CHARS:
                pieces.append(cur)
                cur = sent
            else:
                cur = f"{cur} {sent}".strip()
    if cur:
        if pieces and len(cur) < 120:  # avoid a tiny last piece
            pieces[-1] += " " + cur
        else:
            pieces.append(cur)
    return [p for p in pieces if p.strip()]


def _cache_key(payload: dict) -> str:
    raw = json.dumps({"v": CACHE_VERSION, **payload}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:40]


def cache_path_for(heading: str | None, body: str, voice: str, emotion: str, speed: float) -> Path:
    key = _cache_key({
        "heading": heading or "", "body": body, "voice": voice,
        "body_prosody": prosody(emotion, speed), "head_prosody": prosody(emotion, speed, True),
    })
    return AUDIO_DIR / f"{key}.mp3"


async def render(heading: str | None, body: str, voice: str, emotion: str, speed: float) -> Path:
    """Generate (or fetch from cache) audio for a heading + body. Returns the MP3 path."""
    path = cache_path_for(heading, body, voice, emotion, speed)
    if path.exists() and path.stat().st_size > 0:
        return path
    lock = _locks.setdefault(path.name, asyncio.Lock())
    async with lock:
        if path.exists() and path.stat().st_size > 0:
            return path
        # The body is split at sentence boundaries and the pieces are generated in
        # parallel: the speech service is only ~3x faster than real time per request.
        # Trailing silence is trimmed so joins sound like normal sentence pauses.
        jobs = []
        if heading:
            jobs.append(synthesize(heading, voice, *prosody(emotion, speed, heading=True), tail=HEADING_TAIL))
        pieces = split_for_parallel(body)
        jobs += [
            synthesize(p, voice, *prosody(emotion, speed), tail=JOIN_TAIL if i < len(pieces) - 1 else CHUNK_END_TAIL)
            for i, p in enumerate(pieces)
        ]
        parts = await asyncio.gather(*jobs)
        audio = b""
        if heading:
            audio += parts[0] + silence(HEADING_PAUSE_SECONDS)
            parts = parts[1:]
        audio += b"".join(parts)
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(audio)
        tmp.replace(path)
    _locks.pop(path.name, None)
    return path


def prune_cache(max_age_days: int = 30) -> None:
    cutoff = time.time() - max_age_days * 86400
    for f in AUDIO_DIR.glob("*"):
        try:
            if f.stat().st_mtime < cutoff or f.suffix == ".tmp":
                f.unlink()
        except OSError:
            pass


# --------------------------------------------------------------------------
# Voices
# --------------------------------------------------------------------------

ACCENTS = {
    "en-US": "American", "en-GB": "British", "en-IN": "Indian", "en-AU": "Australian",
    "en-CA": "Canadian", "en-IE": "Irish", "en-NZ": "New Zealand", "en-ZA": "South African",
    "en-SG": "Singaporean", "en-HK": "Hong Kong", "en-PH": "Filipino", "en-KE": "Kenyan",
    "en-NG": "Nigerian", "en-TZ": "Tanzanian",
}
LOCALE_ORDER = ["en-US", "en-GB", "en-IN", "en-AU"]
_voices_mem: tuple[float, list[dict]] | None = None


def _describe(v: dict, accent: str) -> str:
    tag = v.get("VoiceTag") or {}
    pers = [p.lower() for p in tag.get("VoicePersonalities") or []]
    cats = [c.lower() for c in tag.get("ContentCategories") or [] if c.lower() != "general"]
    gender = (v.get("Gender") or "").lower()
    first = (", ".join(pers[:3]) + " " if pers else "natural ") + f"{accent} {gender} voice"
    first = first[0].upper() + first[1:]
    extra = []
    if cats:
        extra.append("great for " + ", ".join(cats[:3]))
    if "Multilingual" in v["ShortName"]:
        extra.append("multilingual")
    return first + (" · " + "; ".join(extra) if extra else "")


def _format_voice(v: dict) -> dict:
    locale = v["Locale"]
    accent = ACCENTS.get(locale, v.get("LocaleName") or locale)
    name = v["ShortName"].split("-", 2)[-1].replace("Neural", "")
    m = re.match(r"^([A-Z][a-z]+)([A-Z]\w+)$", name)  # "NeerjaExpressive" -> "Neerja (Expressive)"
    if m:
        name = f"{m.group(1)} ({m.group(2)})"
    return {
        "id": v["ShortName"], "name": name, "gender": v.get("Gender", "Unknown"),
        "locale": locale, "accent": accent, "description": _describe(v, accent),
    }


async def list_english_voices() -> list[dict]:
    global _voices_mem
    if _voices_mem and time.time() - _voices_mem[0] < 24 * 3600:
        return _voices_mem[1]
    try:
        raw = None
        for attempt in range(3):
            try:
                raw = await edge_tts.list_voices(proxy=PROXY)
                break
            except Exception:  # noqa: BLE001
                if attempt == 2:
                    raise
                await asyncio.sleep(0.75 * (2 ** attempt))
        voices = [_format_voice(v) for v in raw if v["Locale"].startswith("en-")]
        VOICES_FILE.write_text(json.dumps(voices, indent=1), encoding="utf-8")
    except Exception as e:  # noqa: BLE001
        if VOICES_FILE.exists():  # offline: fall back to the last list we saw
            voices = json.loads(VOICES_FILE.read_text(encoding="utf-8"))
        else:
            raise TTSError(
                "Couldn't load the voice list from Microsoft's speech service. "
                f"Check your internet connection and try again. ({type(e).__name__})"
            ) from e

    def order(v: dict):
        loc = v["locale"]
        return (LOCALE_ORDER.index(loc) if loc in LOCALE_ORDER else 99, v["accent"], v["gender"], v["name"])

    voices.sort(key=order)
    _voices_mem = (time.time(), voices)
    return voices
