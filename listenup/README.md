# 🎧 ListenUp

Turn PDF, DOCX and TXT documents into audiobooks read aloud in natural neural voices.
Drop in a case study, pick a voice and a mood, and listen. It's free: no paid APIs, no API keys, no accounts.

> **Internet required:** ListenUp uses the free [edge-tts](https://github.com/rany2/edge-tts) library,
> which sends text to Microsoft Edge's online "Read aloud" speech service. You need an internet connection
> to list voices and generate speech. Audio you have already listened to is cached on disk and replays
> offline. Your documents are processed on your computer, and only the text being spoken is sent to the
> speech service.

## Features

- Drag-and-drop or browse for a **PDF, DOCX or TXT** file (up to 25 MB)
- Text cleanup removes page numbers, repeated headers and footers, broken line breaks and
  hyphenation at line ends. Scanned (image-only) PDFs get a clear message.
- **6 emotion presets**: Calm, Warm and friendly, Enthusiastic, Serious and professional,
  Dramatic storyteller, Soothing and slow
- **All 47 English neural voices** (US, UK, India, Australia, Canada, Ireland and more), grouped by
  accent and gender, each with a description and a **Preview** button
- Speed control from 0.75× to 1.5×
- Smart chunking into ~800–1,200 character paragraphs that never cut a sentence. Headings are read
  slightly slower and deeper, followed by a short pause.
- The player highlights and auto-scrolls the current paragraph. Click any paragraph to jump to it.
  There's a progress bar with time remaining, and changing voice, emotion or speed mid-way applies
  from the next paragraph.
- The next 2 paragraphs are generated in the background, so there are no gaps
- Generated audio is cached on disk, so replays are instant
- **Download audiobook**: one MP3 for the whole document, with progress shown
- Your 10 most recent documents and reading positions are saved in the browser, so you can resume
- Dark mode, a mobile-friendly layout, and keyboard shortcuts: **Space** to play/pause,
  **← / →** for previous/next

---

## Quick start (after Python is installed)

- **Windows:** double-click **`Start ListenUp (Windows).bat`** in the `listenup` folder.
- **Mac:** double-click **`Start ListenUp (Mac).command`**. The first time, right-click it → **Open** → **Open**,
  because macOS blocks downloaded scripts by default.

The first run installs the requirements automatically; after that it starts in a few seconds and opens
your browser. Keep the window open while listening. The manual steps are below.

## Setup on Windows

1. **Install Python 3.10 or newer** from <https://www.python.org/downloads/windows/>.
   On the first installer screen, tick **"Add python.exe to PATH"**, then click *Install Now*.
2. Open **Command Prompt** (press `Win`, type `cmd`, press Enter) and go to the `listenup` folder, for example:
   ```bat
   cd %USERPROFILE%\Downloads\aluminium-yield-loss-estimation\listenup
   ```
3. Create a virtual environment and install the dependencies (you only do this once):
   ```bat
   python -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   ```
4. Start the app:
   ```bat
   python main.py
   ```
   Your browser opens at **http://127.0.0.1:8000**. Keep the Command Prompt window open while you
   listen, and press `Ctrl + C` to stop.

To start it again later:
```bat
cd %USERPROFILE%\Downloads\aluminium-yield-loss-estimation\listenup
.venv\Scripts\activate
python main.py
```

*(Optional)* For better-structured downloaded MP3s, install ffmpeg with `winget install ffmpeg` and
restart Command Prompt. Without ffmpeg the download still works: the chunks are joined directly.

## Setup on Mac

1. **Install Python 3.10 or newer.** The easiest way is the installer from
   <https://www.python.org/downloads/macos/>. Or, if you use Homebrew: `brew install python`.
2. Open **Terminal** (press `Cmd + Space`, type `Terminal`) and go to the `listenup` folder, for example:
   ```bash
   cd ~/Downloads/aluminium-yield-loss-estimation/listenup
   ```
3. Create a virtual environment and install the dependencies (you only do this once):
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```
4. Start the app:
   ```bash
   python main.py
   ```
   Your browser opens at **http://127.0.0.1:8000**. Press `Ctrl + C` in Terminal to stop.

To start it again later:
```bash
cd ~/Downloads/aluminium-yield-loss-estimation/listenup
source .venv/bin/activate
python main.py
```

*(Optional)* `brew install ffmpeg` lets ListenUp use ffmpeg for joining the downloaded MP3.

### Command-line options

```
python main.py --port 8080        # use another port if 8000 is busy
python main.py --no-browser       # don't open a browser tab automatically
python main.py --host 0.0.0.0     # let phones/tablets on your Wi-Fi connect (http://<your-PC-IP>:8000)
```

---

## How to use

1. Drop a file onto the big box, or click **Browse files**.
2. Choose an **emotion**, a **voice** (use the accent and gender filters, and **Preview** to hear it)
   and a **speed**.
3. Click **Start listening**. Click any paragraph to jump to it. Open **Voice & style** to change
   settings while listening.
4. Click **Download audiobook** to save the whole document as one MP3.
5. Next time, your document appears under **Continue listening** on the home screen. Uploading the same
   file again also resumes where you stopped.

## Troubleshooting

| Problem | Fix |
|---|---|
| "Couldn't reach the Microsoft speech service" | Check your internet connection and press **Retry**. ListenUp already retries automatically with backoff. Corporate networks or VPNs may block `speech.platform.bing.com`. If you're behind a proxy, set the `HTTPS_PROXY` environment variable before starting. |
| "This PDF has no selectable text" | The PDF is a scan. Make it searchable first, for example by opening it with Google Docs from Google Drive or using your PDF app's "Recognize text / OCR" feature, then upload that version. |
| Old `.doc` file | Open it in Word and use *Save as → Word Document (.docx)*. |
| Port 8000 already in use | `python main.py --port 8080` |
| `python` not found (Windows) | Reinstall Python with "Add python.exe to PATH" ticked, or use `py main.py`. |

## Where things are stored

- `data/docs/`: extracted text of uploaded documents (so you can resume)
- `data/audio_cache/`: generated audio, keyed by a hash of text + voice + settings
  (files older than 30 days are removed automatically)
- `data/exports/`: downloaded audiobooks (removed after 2 days)

Delete the `data` folder at any time to free space. Recent documents and positions live in your
browser's localStorage.

## Project layout

```
listenup/
├── main.py            # FastAPI server + API routes (python main.py)
├── textproc.py        # PDF/DOCX/TXT extraction, cleaning, heading detection, chunking
├── tts.py             # edge-tts: emotion presets, voices, retries, caching, MP3 joining
├── static/            # single-page frontend (index.html, app.css, app.js)
├── tests/
│   ├── make_samples.py   # builds sample TXT / PDF / DOCX / scanned PDF (needs reportlab)
│   ├── test_textproc.py  # offline tests for cleaning and chunking
│   ├── smoke_test.py     # end-to-end API test against the running app (needs internet)
│   └── emotion_check.py  # measures duration / loudness / pitch of each emotion preset
└── requirements.txt
```

### Running the tests

```bash
pip install reportlab numpy          # only needed for the tests
python tests/make_samples.py
python tests/test_textproc.py
python main.py --no-browser          # in a second terminal
python tests/smoke_test.py
python tests/emotion_check.py        # optional
```

## Emotion presets

Each preset is a combination of edge-tts rate, pitch and volume, applied on top of the speed slider.
Measured with `tests/emotion_check.py` (en-GB-SoniaNeural, same passage):

| Emotion | Rate | Pitch | Volume | Length | Avg pitch |
|---|---|---|---|---|---|
| Calm | −10% | −2 Hz | −5% | 10.9 s | 193 Hz |
| Warm and friendly | 0% | +6 Hz | 0% | 9.8 s | 205 Hz |
| Enthusiastic | +18% | +16 Hz | +15% | 8.3 s | 216 Hz |
| Serious and professional | −3% | −8 Hz | +5% | 10.1 s | 186 Hz |
| Dramatic storyteller | −18% | −16 Hz | +20% | 12.0 s | 174 Hz |
| Soothing and slow | −30% | −6 Hz | −25% | 14.0 s | 188 Hz |

edge-tts does not support speaking styles (such as "cheerful" SSML styles) through the free endpoint,
so emotions are made from prosody: pace, pitch and loudness.
