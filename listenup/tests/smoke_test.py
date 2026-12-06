"""End-to-end test against a running ListenUp server (needs internet for edge-tts).

Start the app first (python main.py), then:  python tests/smoke_test.py [http://127.0.0.1:8000]
Uses only the standard library.
"""

import json
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
SAMPLES = Path(__file__).resolve().parent / "samples"
OUT = SAMPLES / "out"
OUT.mkdir(parents=True, exist_ok=True)
# talk to localhost directly, never through a proxy
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def req(method, path, body=None, headers=None):
    r = urllib.request.Request(BASE + path, data=body, method=method, headers=headers or {})
    try:
        with OPENER.open(r, timeout=300) as resp:
            return resp.status, resp.headers, resp.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read()


def upload(name, data):
    boundary = uuid.uuid4().hex
    body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{name}\"\r\n"
            "Content-Type: application/octet-stream\r\n\r\n").encode() + data + f"\r\n--{boundary}--\r\n".encode()
    return req("POST", "/api/upload", body, {"Content-Type": f"multipart/form-data; boundary={boundary}"})


def duration(path):
    if not shutil.which("ffprobe"):
        return None
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True).stdout.strip()
    return float(out) if out else None


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        global failures
        failures += 1


failures = 0

# ---- voices ----
st, _, body = req("GET", "/api/voices")
voices = json.loads(body)["voices"] if st == 200 else []
locales = {v["locale"] for v in voices}
check(st == 200 and len(voices) > 30, f"voice list: {len(voices)} English voices")
check({"en-US", "en-GB", "en-IN", "en-AU"} <= locales, f"accents include US/GB/IN/AU ({len(locales)} locales)")
check({v["gender"] for v in voices} >= {"Male", "Female"}, "both genders present")
print("     e.g.", voices[0]["name"], "-", voices[0]["description"])

# ---- uploads ----
docs = {}
for name in ("sample_case_study.txt", "sample_case_study.pdf", "sample_case_study.docx"):
    st, _, body = upload(name, (SAMPLES / name).read_bytes())
    doc = json.loads(body)
    docs[name] = doc
    check(st == 200 and len(doc["chunks"]) >= 4, f"upload {name}: {len(doc.get('chunks', []))} chunks, {doc.get('headings')} headings")

st, _, body = upload("scanned.pdf", (SAMPLES / "scanned.pdf").read_bytes())
check(st == 422 and "scanned" in json.loads(body)["detail"], "scanned PDF gives a clear message")
st, _, body = upload("notes.rtf", b"{\\rtf1 hello}")
check(st == 415, "unsupported type rejected")
st, _, body = upload("big.txt", b"a" * (25 * 1024 * 1024 + 10))
check(st == 413, "file over 25 MB rejected")
st, _, body = upload("empty.txt", b"")
check(st == 400, "empty file rejected")

doc = docs["sample_case_study.txt"]
st, _, body = req("GET", f"/api/doc/{doc['id']}")
check(st == 200 and json.loads(body)["id"] == doc["id"], "document can be re-fetched (resume)")
st, _, _ = req("GET", "/api/doc/" + "0" * 24)
check(st == 404, "unknown document gives 404")

# ---- preview ----
q = urllib.parse.urlencode({"voice": "en-IN-NeerjaNeural", "emotion": "enthusiastic", "speed": 1.0, "name": "Neerja"})
t0 = time.time()
st, h, body = req("GET", f"/api/preview?{q}")
(OUT / "preview.mp3").write_bytes(body)
check(st == 200 and h["content-type"] == "audio/mpeg" and body[:2] == b"\xff\xf3" and len(body) > 10000,
      f"preview audio ({len(body)} bytes, {time.time() - t0:.1f}s, {duration(OUT / 'preview.mp3') or '?'}s long)")
st, _, body = req("GET", "/api/preview?voice=bad&emotion=calm")
check(st == 400, "bad voice rejected")

# ---- chunk audio + cache ----
settings = {"voice": "en-GB-RyanNeural", "emotion": "serious", "speed": 1.25}
q = urllib.parse.urlencode(settings)
t0 = time.time()
st, h, body = req("GET", f"/api/doc/{doc['id']}/chunk/0/audio?{q}")
first = time.time() - t0
(OUT / "chunk0.mp3").write_bytes(body)
check(st == 200 and len(body) > 20000, f"chunk 0 audio generated ({len(body)} bytes in {first:.1f}s, {duration(OUT / 'chunk0.mp3')}s)")
t0 = time.time()
st, _, body2 = req("GET", f"/api/doc/{doc['id']}/chunk/0/audio?{q}")
second = time.time() - t0
check(body2 == body and second < 0.5, f"cached replay is instant ({second * 1000:.0f} ms)")
st, _, _ = req("GET", f"/api/doc/{doc['id']}/chunk/999/audio?{q}")
check(st == 404, "out-of-range chunk gives 404")

# ---- export ----
st, _, body = req("POST", "/api/export", json.dumps({"doc_id": doc["id"], **settings}).encode(),
                  {"Content-Type": "application/json"})
job = json.loads(body)
check(st == 200 and job["status"] in ("running", "done"), "export started")
seen = set()
while job["status"] == "running":
    time.sleep(0.5)
    job = json.loads(req("GET", f"/api/export/{job['id']}")[2])
    seen.add(f"{job['stage']}:{job['done']}/{job['total']}")
check(job["status"] == "done", f"export finished via {job.get('method')} (progress seen: {sorted(seen)[:6]})")
st, h, body = req("GET", f"/api/export/{job['id']}/file")
(OUT / "audiobook.mp3").write_bytes(body)
check(st == 200 and "attachment" in h.get("content-disposition", ""), f"audiobook download ({len(body) / 1024:.0f} KB)")
total = duration(OUT / "audiobook.mp3")
if total:
    parts = 0
    for i in range(len(doc["chunks"])):
        st, _, b = req("GET", f"/api/doc/{doc['id']}/chunk/{i}/audio?{q}")
        (OUT / "tmp.mp3").write_bytes(b)
        parts += duration(OUT / "tmp.mp3")
    check(abs(total - parts) < 1.0, f"audiobook length {total:.1f}s = sum of chunks {parts:.1f}s")

print(f"\n{'ALL PASSED' if not failures else f'{failures} FAILED'}  (audio saved in {OUT})")
sys.exit(1 if failures else 0)
