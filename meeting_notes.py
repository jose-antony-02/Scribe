"""Scribe: a meeting-notes agent. Records a Teams (or any) meeting from this PC,
transcribes it locally, and turns it into notes.

Usage:
    python meeting_notes.py                      # start recording, press Ctrl+C when the meeting ends
    python meeting_notes.py --title "Standup"    # same, with a title for the notes
    python meeting_notes.py --redo <folder>      # re-run transcription + notes on an earlier recording
    python meeting_notes.py --test               # record 5 seconds to check audio capture

Audio never leaves the PC: Whisper runs locally. Only the text transcript goes to Claude
(or nowhere at all, with NOTES_ENGINE=ollama).
"""

__version__ = "1.0.0"

import argparse
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import warnings
from datetime import datetime
from pathlib import Path

import numpy as np
import soundfile as sf
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
MEETINGS_DIR = BASE_DIR / "meetings"
SAMPLE_RATE = 16000  # Whisper works at 16 kHz mono
CHUNK_SECONDS = 0.5

load_dotenv(BASE_DIR / ".env")
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")  # Whisper model download noise on Windows

# How the notes get written:
#   claude-code  - your logged-in Claude Code (Claude subscription, no API key)   [default]
#   api          - the Claude API (needs ANTHROPIC_API_KEY)
#   ollama       - a local Ollama model (fully offline, lower quality on small models)
NOTES_ENGINE = os.getenv("NOTES_ENGINE", "claude-code")
CLAUDE_MODEL = os.getenv("CLAUDE_MODEL", "claude-opus-5-5")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "phi3:mini")
WHISPER_MODEL = os.getenv("WHISPER_MODEL", "small")
# "en" handles mostly-English meetings with occasional Hindi words best; set to "auto" to let Whisper detect.
WHISPER_LANGUAGE = os.getenv("WHISPER_LANGUAGE", "en")


# ---------------------------------------------------------------- recording

def _record_source(device, path, stop, start_time, errors):
    """Record one audio source to a WAV file until `stop` is set.

    WASAPI loopback delivers no frames while nothing is playing, so the writer pads with
    silence to keep each file in step with the wall clock. That keeps the two tracks aligned.
    """
    try:
        block = int(SAMPLE_RATE * CHUNK_SECONDS)
        with sf.SoundFile(path, "w", SAMPLE_RATE, 1, "PCM_16") as out, \
                device.recorder(samplerate=SAMPLE_RATE, channels=1) as rec:
            written = 0
            while not stop.is_set():
                data = rec.record(numframes=block).reshape(-1)
                behind = int((time.monotonic() - start_time) * SAMPLE_RATE) - written - len(data)
                if behind > SAMPLE_RATE:
                    out.write(np.zeros(behind, dtype="float32"))
                    written += behind
                out.write(data)
                written += len(data)
    except Exception as exc:  # surfaced by the main thread
        errors.append(f"{path.name}: {exc}")


def record(folder, max_seconds=None):
    """Record the speakers (other people) and the microphone (you) into two files."""
    import soundcard as sc

    # Loopback reports a "discontinuity" whenever playback starts or stops; it's harmless.
    warnings.filterwarnings("ignore", category=sc.SoundcardRuntimeWarning)
    speaker = sc.default_speaker()
    loopback = sc.get_microphone(id=str(speaker.name), include_loopback=True)
    mic = sc.default_microphone()
    print(f"  Others  <- {speaker.name}")
    print(f"  You     <- {mic.name}")

    stop = threading.Event()
    errors = []
    start = time.monotonic()
    threads = [
        threading.Thread(target=_record_source, args=(loopback, folder / "others.wav", stop, start, errors)),
        threading.Thread(target=_record_source, args=(mic, folder / "me.wav", stop, start, errors)),
    ]
    for t in threads:
        t.start()

    print("\nScribe is listening... press Ctrl+C when the meeting ends.\n")
    try:
        while not stop.is_set():
            elapsed = time.monotonic() - start
            print(f"\r  {int(elapsed // 60):02d}:{int(elapsed % 60):02d} recorded", end="", flush=True)
            if errors or (max_seconds and elapsed >= max_seconds):
                break
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    stop.set()
    for t in threads:
        t.join()
    print("\n\nRecording stopped.")
    if errors:
        raise RuntimeError("Audio capture failed: " + "; ".join(errors))


# ------------------------------------------------------------ transcription

def _add_cuda_dll_dirs():
    """Make the pip-installed NVIDIA libraries (cuBLAS, cuDNN) findable on Windows."""
    try:
        import nvidia
    except ImportError:
        return
    for root in nvidia.__path__:
        for bin_dir in Path(root).glob("*/bin"):
            os.add_dll_directory(str(bin_dir))
            os.environ["PATH"] = str(bin_dir) + os.pathsep + os.environ["PATH"]


def _transcribe_with(device, compute_type, tracks):
    from faster_whisper import WhisperModel

    model = WhisperModel(WHISPER_MODEL, device=device, compute_type=compute_type)
    language = None if WHISPER_LANGUAGE == "auto" else WHISPER_LANGUAGE
    lines = []
    for label, path in tracks:
        segments, _ = model.transcribe(
            str(path),
            language=language,
            vad_filter=True,  # skip silence, which also stops Whisper inventing text in quiet parts
            beam_size=5,
            initial_prompt="Work meeting in English. Some Hindi words may be mixed in.",
        )
        for seg in segments:  # a generator: the actual decoding happens here
            text = seg.text.strip()
            if text:
                lines.append((seg.start, label, text))
            print(f"\r  {label}: {seg.end / 60:.1f} min transcribed", end="", flush=True)
        print()
    lines.sort(key=lambda line: line[0])
    return "\n".join(f"[{int(s // 60):02d}:{int(s % 60):02d}] {label}: {text}" for s, label, text in lines)


def transcribe(folder):
    tracks = [(label, folder / name) for label, name in (("Others", "others.wav"), ("Me", "me.wav"))
              if (folder / name).exists()]
    if not tracks:
        raise FileNotFoundError(f"No recordings found in {folder}")

    _add_cuda_dll_dirs()
    print(f"\nTranscribing with Whisper '{WHISPER_MODEL}'...")
    try:
        transcript = _transcribe_with("cuda", "float16", tracks)
    except Exception as exc:
        print(f"\n  GPU not usable ({exc.__class__.__name__}: {exc}); using CPU, which is slower.")
        transcript = _transcribe_with("cpu", "int8", tracks)

    (folder / "transcript.txt").write_text(transcript, encoding="utf-8")
    return transcript


# -------------------------------------------------------------------- notes

NOTES_SYSTEM_PROMPT = """You are Scribe, a meeting-notes agent. You turn meeting transcripts into notes for the person who recorded the meeting.

The transcript was produced by speech recognition from two audio tracks:
- "Me" is the person reading these notes (their microphone).
- "Others" is everyone else on the call (the computer's audio), so different speakers are merged under that one label. Infer who is speaking from context (names, "I'll take that", replies) where you can, and say when you're unsure.
The meeting is mostly in English with occasional Hindi words. Speech recognition often mis-spells these as English-looking words (for example "theek hai" as "thick hi", "accha" as "acha"/"ahcha", "haan" as "han", "chalo" as "chello"); read them as the Hindi phrase, not as names or jargon. Speech recognition also makes other mistakes: when a word looks wrong, interpret it sensibly from context rather than repeating the error, and flag anything important that you couldn't make sense of.

The reader sometimes misses points or doesn't fully follow technical discussion, so the notes should help them catch up and understand, not just record what was said.

The notes are saved as a plain .txt file and read in Notepad, so write plain text: no Markdown (no #, **, or tables). Write section headings in CAPITALS on their own line, use "- " for bullets, and leave a blank line between sections. The title and date are added above your notes automatically, so start directly with the first section. Use these sections, in this order, and leave out any that would be empty:

SUMMARY
3-5 sentences: what the meeting was about and what came out of it.

KEY POINTS
The important things discussed, grouped by topic. Short bullets.

DECISIONS
What was agreed or decided.

ACTION ITEMS
"[ ] " checklist lines. For each item give the owner and any deadline mentioned. List the reader's own items ("Me") first and mark them "(YOU)".

EXPLAINED
Jargon, acronyms, tools, and any idea that was discussed quickly or assumed background knowledge. Explain each in plain, simple language, and say how it relates to this meeting. This section matters most to the reader.

THINGS TO FOLLOW UP
Open questions, unclear points, or things the reader may want to ask about or confirm.

Be concise and specific. Use names, numbers, and dates from the transcript. Don't invent anything that isn't supported by the transcript."""


def _notes_via_claude_code(user_message):
    """Use the logged-in Claude Code CLI in print mode, so no API key is needed."""
    claude = shutil.which("claude")
    if not claude:
        raise RuntimeError("Claude Code ('claude') isn't installed or isn't on PATH.")
    cmd = [claude, "-p", "--output-format", "text", "--no-session-persistence",
           "--tools", "",  # no tools: it only reads the transcript and writes text
           "--system-prompt", NOTES_SYSTEM_PROMPT]
    if os.getenv("CLAUDE_CODE_MODEL"):
        cmd += ["--model", os.environ["CLAUDE_CODE_MODEL"]]
    result = subprocess.run(cmd, input=user_message, capture_output=True, text=True,
                            encoding="utf-8", timeout=900)
    if result.returncode != 0 or not result.stdout.strip():
        raise RuntimeError(f"Claude Code failed: {(result.stderr or result.stdout).strip()[:500]}")
    return result.stdout.strip()


def _notes_via_api(user_message):
    import anthropic

    client = anthropic.Anthropic()
    # Streaming so long transcripts don't hit request timeouts. `fallbacks="default"` lets the API
    # retry on another model if a safety classifier declines the request.
    with client.beta.messages.stream(
        model=CLAUDE_MODEL,
        max_tokens=32000,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        output_config={"effort": "medium"},
        system=NOTES_SYSTEM_PROMPT,
        messages=[{"role": "user", "content": user_message}],
    ) as stream:
        message = stream.get_final_message()

    if message.stop_reason == "refusal":
        raise RuntimeError("Claude declined to process this transcript.")
    notes = "".join(block.text for block in message.content if block.type == "text").strip()
    if message.stop_reason == "max_tokens":
        notes += "\n\n(Notes were cut off because they hit the length limit.)"
    return notes


def _notes_via_ollama(user_message):
    """Use a local Ollama model. Free and offline, but small models give weaker notes."""
    body = json.dumps({
        "model": OLLAMA_MODEL,
        "stream": False,
        "options": {"num_ctx": 16384},  # room for a ~1 hour transcript
        "messages": [{"role": "system", "content": NOTES_SYSTEM_PROMPT},
                     {"role": "user", "content": user_message}],
    }).encode("utf-8")
    request = urllib.request.Request("http://localhost:11434/api/chat", data=body,
                                     headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=1800) as response:
            return json.loads(response.read())["message"]["content"].strip()
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Couldn't reach Ollama - is it running? ({exc.reason})") from exc


NOTE_ENGINES = {"claude-code": _notes_via_claude_code, "api": _notes_via_api, "ollama": _notes_via_ollama}


def make_notes(transcript, title, date_str):
    if NOTES_ENGINE not in NOTE_ENGINES:
        raise ValueError(f"NOTES_ENGINE must be one of {', '.join(NOTE_ENGINES)}, not '{NOTES_ENGINE}'")
    print(f"\nScribe is writing your notes ({NOTES_ENGINE})...")
    user_message = f"Meeting: {title}\nDate: {date_str}\n\n<transcript>\n{transcript}\n</transcript>"
    return NOTE_ENGINES[NOTES_ENGINE](user_message)


# --------------------------------------------------------------------- main

def process(folder, title, date_str):
    transcript = transcribe(folder)
    if not transcript.strip():
        print("\nNo speech was found in the recording, so there's nothing to write notes from.")
        return

    notes = make_notes(transcript, title, date_str)
    heading = f"{title} - {date_str}"
    notes_path = folder / "notes.txt"
    notes_path.write_text(f"{heading}\n{'=' * len(heading)}\n\n{notes}\n\n- Taken by Scribe\n", encoding="utf-8")
    print(f"\nNotes saved: {notes_path}")
    os.startfile(notes_path)  # open in Notepad


def main():
    parser = argparse.ArgumentParser(description="Record a meeting and turn it into notes.")
    parser.add_argument("--title", default="Meeting", help="title used in the notes and folder name")
    parser.add_argument("--redo", metavar="FOLDER", help="re-process an earlier recording folder")
    parser.add_argument("--test", action="store_true", help="record 5 seconds to check audio capture")
    parser.add_argument("--version", action="version", version=f"Scribe {__version__}")
    args = parser.parse_args()

    if args.redo:
        folder = Path(args.redo).resolve()
        title = args.title if args.title != "Meeting" else folder.name.split("_", 2)[-1].replace("-", " ")
        date_str = datetime.fromtimestamp((folder / "others.wav").stat().st_mtime).strftime("%a %d %b %Y")
        process(folder, title, date_str)
        return

    now = datetime.now()
    safe_title = "".join(c if c.isalnum() else "-" for c in args.title).strip("-") or "Meeting"
    folder = MEETINGS_DIR / f"{now:%Y-%m-%d_%H%M}_{safe_title}"
    folder.mkdir(parents=True, exist_ok=True)
    print(f"Saving to {folder}")

    if args.test:
        record(folder, max_seconds=5)
        for name in ("others.wav", "me.wav"):
            data, _ = sf.read(folder / name)
            level = float(np.abs(data).max()) if len(data) else 0.0
            print(f"  {name}: {len(data) / SAMPLE_RATE:.1f}s, peak level {level:.3f}"
                  + ("  (silent - was anything playing / were you speaking?)" if level < 0.01 else ""))
        return

    record(folder)
    process(folder, args.title, now.strftime("%a %d %b %Y"))


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(1)
