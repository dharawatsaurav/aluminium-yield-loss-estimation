"""ListenUp - turn PDF / DOCX / TXT documents into audiobooks with free edge-tts voices.

Start with:  python main.py      then open http://127.0.0.1:8000
Options:     --port 8000  --host 127.0.0.1  --no-browser
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import re
import shutil
import threading
import time
import uuid
import webbrowser
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import textproc
import tts

BASE = Path(__file__).resolve().parent
STATIC = BASE / "static"
DOCS_DIR = tts.DATA_DIR / "docs"
EXPORT_DIR = tts.DATA_DIR / "exports"
for _d in (DOCS_DIR, EXPORT_DIR):
    _d.mkdir(parents=True, exist_ok=True)

MAX_UPLOAD = 25 * 1024 * 1024
FFMPEG = shutil.which("ffmpeg")

@asynccontextmanager
async def lifespan(_app: FastAPI):
    tts.prune_cache()
    cutoff = time.time() - 2 * 86400
    for f in EXPORT_DIR.glob("*"):
        if f.stat().st_mtime < cutoff:
            f.unlink(missing_ok=True)
    yield


app = FastAPI(title="ListenUp", lifespan=lifespan)


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------

def error(status: int, message: str) -> HTTPException:
    return HTTPException(status_code=status, detail=message)


def load_doc(doc_id: str) -> dict:
    if not re.fullmatch(r"[0-9a-f]{16,64}", doc_id):
        raise error(400, "Invalid document id.")
    path = DOCS_DIR / f"{doc_id}.json"
    if not path.exists():
        raise error(404, "This document is no longer on the server. Please upload the file again.")
    return json.loads(path.read_text(encoding="utf-8"))


def check_settings(voice: str, emotion: str, speed: float) -> float:
    if not re.fullmatch(r"[a-z]{2}-[A-Z]{2}-[A-Za-z]+Neural", voice or ""):
        raise error(400, "Unknown voice.")
    if emotion not in tts.EMOTIONS:
        raise error(400, "Unknown emotion.")
    return tts.clamp_speed(speed)


async def render_chunk(chunk: dict, voice: str, emotion: str, speed: float) -> Path:
    heading = chunk.get("heading")
    if heading:  # stacked headings are read as separate phrases
        heading = ". ".join(h.rstrip(".:") for h in heading.split("\n"))
    return await tts.render(heading, "\n".join(chunk["paras"]), voice, emotion, speed)


def safe_filename(title: str) -> str:
    name = re.sub(r"[^\w\- ]+", "", title).strip() or "audiobook"
    return name[:80] + ".mp3"


def tts_failure(e: Exception) -> HTTPException:
    return error(502, str(e) if isinstance(e, tts.TTSError) else f"Speech generation failed: {e}")


# --------------------------------------------------------------------------
# API
# --------------------------------------------------------------------------

@app.get("/api/config")
async def config():
    return {
        "emotions": [{"id": k, **{f: v[f] for f in ("label", "icon", "desc", "rate")}} for k, v in tts.EMOTIONS.items()],
        "default_emotion": tts.DEFAULT_EMOTION,
        "max_upload_mb": MAX_UPLOAD // (1024 * 1024),
        "ffmpeg": bool(FFMPEG),
    }


@app.get("/api/voices")
async def voices():
    try:
        return {"voices": await tts.list_english_voices()}
    except tts.TTSError as e:
        raise error(503, str(e))


@app.post("/api/upload")
async def upload(file: UploadFile = File(...)):
    name = file.filename or "document"
    ext = name.lower().rsplit(".", 1)[-1] if "." in name else ""
    if ext not in ("pdf", "docx", "txt", "doc"):
        raise error(415, "Unsupported file type. Please upload a PDF, DOCX or TXT file.")
    data = bytearray()
    while True:
        part = await file.read(1024 * 1024)
        if not part:
            break
        data += part
        if len(data) > MAX_UPLOAD:
            raise error(413, "That file is larger than 25 MB. Please choose a smaller file.")
    if not data:
        raise error(400, "The file is empty.")

    try:
        blocks = await asyncio.to_thread(textproc.extract, name, bytes(data))
    except textproc.ExtractionError as e:
        raise error(422, str(e))
    chunks = textproc.chunk_blocks(blocks)
    if not chunks:
        raise error(422, "No readable text was found in this file.")

    doc_id = hashlib.sha256(bytes(data)).hexdigest()[:24]
    title = Path(name).stem.replace("_", " ").strip() or "Document"
    doc = {
        "id": doc_id, "title": title, "filename": name, "created": time.time(),
        "chunks": chunks,
        "chars": sum(textproc.chunk_text_length(c) for c in chunks),
        "headings": sum(1 for c in chunks if c.get("heading")),
    }
    (DOCS_DIR / f"{doc_id}.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    return doc


@app.get("/api/doc/{doc_id}")
async def get_doc(doc_id: str):
    return load_doc(doc_id)


@app.get("/api/doc/{doc_id}/chunk/{index}/audio")
async def chunk_audio(doc_id: str, index: int, voice: str, emotion: str, speed: float = 1.0):
    doc = load_doc(doc_id)
    speed = check_settings(voice, emotion, speed)
    if not 0 <= index < len(doc["chunks"]):
        raise error(404, "Chunk not found.")
    try:
        path = await render_chunk(doc["chunks"][index], voice, emotion, speed)
    except Exception as e:  # noqa: BLE001
        raise tts_failure(e)
    return FileResponse(path, media_type="audio/mpeg", headers={"Cache-Control": "private, max-age=86400"})


@app.get("/api/preview")
async def preview(voice: str, emotion: str, speed: float = 1.0, name: str = Query("", max_length=40)):
    speed = check_settings(voice, emotion, speed)
    label = tts.EMOTIONS[emotion]["label"].lower()
    who = re.sub(r"[^A-Za-z ]", "", name).strip() or "your narrator"
    text = (f"Hi, I'm {who}. This is how your case study will sound in a {label} style. "
            "Sit back, relax, and let me read it to you.")
    try:
        path = await tts.render(None, text, voice, emotion, speed)
    except Exception as e:  # noqa: BLE001
        raise tts_failure(e)
    return FileResponse(path, media_type="audio/mpeg")


# ---- full audiobook export ------------------------------------------------

class ExportRequest(BaseModel):
    doc_id: str
    voice: str
    emotion: str
    speed: float = 1.0


JOBS: dict[str, dict] = {}


async def run_export(job: dict, doc: dict) -> None:
    total = len(doc["chunks"])
    try:
        paths: list[Path | None] = [None] * total

        async def one(i: int) -> None:
            paths[i] = await render_chunk(doc["chunks"][i], job["voice"], job["emotion"], job["speed"])
            job["done"] += 1

        await asyncio.gather(*(one(i) for i in range(total)))
        job["stage"] = "combining"
        out = EXPORT_DIR / f"{job['id']}.mp3"
        combined = False
        if FFMPEG:
            listfile = EXPORT_DIR / f"{job['id']}.txt"
            listfile.write_text("".join(f"file '{p.as_posix()}'\n" for p in paths), encoding="utf-8")
            proc = await asyncio.create_subprocess_exec(
                FFMPEG, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(listfile),
                "-c", "copy", "-metadata", f"title={doc['title']}", str(out),
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
            )
            _, err = await proc.communicate()
            listfile.unlink(missing_ok=True)
            combined = proc.returncode == 0 and out.exists()
            job["method"] = "ffmpeg" if combined else "concat"
        if not combined:
            # MP3 frames can simply be joined end to end.
            with open(out, "wb") as f:
                for p in paths:
                    f.write(p.read_bytes())
            job["method"] = "concat"
        job["file"] = str(out)
        job["size"] = out.stat().st_size
        job["status"] = "done"
        job["stage"] = "done"
    except Exception as e:  # noqa: BLE001
        job["status"] = "error"
        job["error"] = str(e) if isinstance(e, tts.TTSError) else f"Export failed: {e}"


@app.post("/api/export")
async def start_export(req: ExportRequest):
    doc = load_doc(req.doc_id)
    speed = check_settings(req.voice, req.emotion, req.speed)
    key = f"{doc['id']}|{req.voice}|{req.emotion}|{speed}"
    for job in JOBS.values():
        if job["key"] == key and job["status"] in ("running", "done"):
            if job["status"] == "running" or Path(job.get("file", "")).exists():
                return public_job(job)
    job = {
        "id": uuid.uuid4().hex, "key": key, "doc_id": doc["id"], "title": doc["title"],
        "voice": req.voice, "emotion": req.emotion, "speed": speed,
        "status": "running", "stage": "generating", "done": 0, "total": len(doc["chunks"]),
        "error": None, "created": time.time(),
    }
    JOBS[job["id"]] = job
    job["task"] = asyncio.create_task(run_export(job, doc))
    return public_job(job)


def public_job(job: dict) -> dict:
    return {k: job.get(k) for k in ("id", "status", "stage", "done", "total", "error", "size", "method")}


@app.get("/api/export/{job_id}")
async def export_status(job_id: str):
    job = JOBS.get(job_id)
    if not job:
        raise error(404, "Export job not found.")
    return public_job(job)


@app.get("/api/export/{job_id}/file")
async def export_file(job_id: str):
    job = JOBS.get(job_id)
    if not job or job["status"] != "done" or not Path(job["file"]).exists():
        raise error(404, "The audiobook file is not ready.")
    return FileResponse(job["file"], media_type="audio/mpeg", filename=safe_filename(job["title"]))


# --------------------------------------------------------------------------
# Frontend
# --------------------------------------------------------------------------

@app.exception_handler(HTTPException)
async def http_error(_, exc: HTTPException):
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})


@app.get("/")
async def index():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})


@app.get("/favicon.ico")
async def favicon():
    return Response(status_code=204)


app.mount("/static", StaticFiles(directory=STATIC), name="static")


def main() -> None:
    import uvicorn

    parser = argparse.ArgumentParser(description="ListenUp - documents to audiobooks")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--no-browser", action="store_true", help="don't open a browser tab")
    args = parser.parse_args()
    url = f"http://{'127.0.0.1' if args.host in ('0.0.0.0', '::') else args.host}:{args.port}"
    print(f"\n  ListenUp is running at {url}\n  (press Ctrl+C to stop)\n")
    if not args.no_browser:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
