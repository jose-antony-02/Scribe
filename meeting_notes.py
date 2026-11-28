"""Scribe: a meeting-notes agent. Records a meeting from this PC,
transcribes it locally, and turns it into notes.

Usage:
    python meeting_notes.py                      # start recording, press Ctrl+C when the meeting ends
    python meeting_notes.py --title "Standup"    # same, with a title for the notes
    python meeting_notes.py --redo <folder>      # re-run transcription + notes on an earlier recording
    python meeting_notes.py --test               # record 5 seconds to check audio capture

Audio never leaves the PC: Whisper runs locally. Only the text transcript goes to the notes
engine (or nowhere at all, with NOTES_ENGINE=ollama).
"""

__version__ = "1.0.1"

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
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
# Your first name, so tasks given to you by name ("Jose, can you...") land in your to-do list.
READER_NAME = os.getenv("READER_NAME", "")


# ---------------------------------------------------------------- recording

def _to_mono_16k(samples, channels, rate):
    """Downmix interleaved float32 audio to mono and resample it to SAMPLE_RATE."""
    mono = samples.reshape(-1, channels).mean(axis=1) if channels > 1 else samples
    if rate == SAMPLE_RATE or not len(mono):
        return mono.astype("float32")
    n_out = int(round(len(mono) * SAMPLE_RATE / rate))
    return np.interp(np.linspace(0, len(mono) - 1, n_out), np.arange(len(mono)), mono).astype("float32")


def _open_stream(pa, device, chunks):
    """Open a WASAPI input stream that pushes raw audio blocks into the `chunks` queue."""
    import pyaudiowpatch as pyaudio

    rate, channels = int(device["defaultSampleRate"]), int(device["maxInputChannels"])

    def on_audio(data, frame_count, time_info, status):
        chunks.put(data)
        return (None, pyaudio.paContinue)

    stream = pa.open(format=pyaudio.paFloat32, channels=channels, rate=rate, input=True,
                     input_device_index=device["index"], frames_per_buffer=int(rate * CHUNK_SECONDS),
                     stream_callback=on_audio)
    return stream, rate, channels


def _write_track(chunks, channels, rate, path, stop, start_time, errors):
    """Write the audio from `chunks` to a 16 kHz mono WAV file until `stop` is set.

    WASAPI loopback delivers no audio while nothing is playing, so silence is padded in to
    keep each file in step with the wall clock. That keeps the two tracks aligned.
    This thread only writes files; all audio-device calls stay on the main thread.
    """
    import queue

    try:
        with sf.SoundFile(path, "w", SAMPLE_RATE, 1, "PCM_16") as out:
            written = 0
            while True:
                try:
                    raw = chunks.get(timeout=CHUNK_SECONDS)
                except queue.Empty:
                    if stop.is_set():
                        break
                    raw = b""
                data = _to_mono_16k(np.frombuffer(raw, dtype="float32"), channels, rate)
                behind = int((time.monotonic() - start_time) * SAMPLE_RATE) - written - len(data)
                if behind > SAMPLE_RATE and not stop.is_set():
                    out.write(np.zeros(behind, dtype="float32"))
                    written += behind
                if len(data):
                    out.write(data)
                    written += len(data)
    except Exception as exc:  # surfaced by the main thread
        errors.append(f"{path.name}: {exc}")


def record(folder, max_seconds=None):
    """Record the speakers (other people) and the microphone (you) into two files.

    Both are recorded with PyAudioWPatch (WASAPI). soundcard is not used: its loopback, and
    running it alongside PortAudio, crash the process with heap corruption on Realtek drivers.
    """
    import queue
    import pyaudiowpatch as pyaudio

    pa = pyaudio.PyAudio()
    try:
        wasapi = pa.get_host_api_info_by_type(pyaudio.paWASAPI)
        if wasapi["defaultInputDevice"] < 0:
            raise RuntimeError("no microphone found")
        mic = pa.get_device_info_by_index(wasapi["defaultInputDevice"])
        loopback = pa.get_default_wasapi_loopback()
    except Exception as exc:
        pa.terminate()
        raise RuntimeError(f"Couldn't find your audio devices for recording ({exc})") from exc
    print(f"  Others  <- {loopback['name']}")
    print(f"  You     <- {mic['name']}")

    stop = threading.Event()
    errors = []
    streams, threads = [], []
    start = time.monotonic()
    try:
        # Open the devices one at a time, here on the main thread.
        for device, name in ((loopback, "others.wav"), (mic, "me.wav")):
            chunks = queue.Queue()
            stream, rate, channels = _open_stream(pa, device, chunks)
            streams.append(stream)
            threads.append(threading.Thread(target=_write_track,
                                            args=(chunks, channels, rate, folder / name, stop, start, errors)))
        for t in threads:
            t.start()

        print("\nScribe is listening... press Ctrl+C when the meeting ends.\n")
        try:
            while True:
                elapsed = time.monotonic() - start
                print(f"\r  {int(elapsed // 60):02d}:{int(elapsed % 60):02d} recorded", end="", flush=True)
                if errors or (max_seconds and elapsed >= max_seconds):
                    break
                time.sleep(1)
        except KeyboardInterrupt:
            pass
    finally:
        for stream in streams:  # stop the audio first, so the writers can drain and finish
            stream.stop_stream()
            stream.close()
        stop.set()
        for t in threads:
            t.join()
        pa.terminate()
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
The microphone sometimes picks up the speakers too. When a "Me" line has the same or nearly the same words as an "Others" line at about the same time, it is that echo, not the reader speaking: treat it as said by Others, and never give the reader a task or point because of it.
The meeting is mostly in English with occasional Hindi words. Speech recognition often mis-spells these as English-looking words (for example "theek hai" as "thick hi", "accha" as "acha"/"ahcha", "haan" as "han", "chalo" as "chello"); read them as the Hindi phrase, not as names or jargon. Speech recognition also makes other mistakes: when a word looks wrong, interpret it sensibly from context rather than repeating the error, and flag anything important that you couldn't make sense of.

THE READER'S TASKS COME FIRST. A task belongs to the reader when they say they'll do it ("Me" lines), or when someone else asks or assigns it to them by name. The reader's name is given with the meeting details, and speech recognition often mis-spells it (for example "Jose" may appear as "Jos", "Josh", "Joe's" or "Jose's"), so treat close spellings as the reader. Never leave out, shorten away, or merge one of the reader's tasks, however long the notes get.

The reader wants short, easy notes. Use simple everyday words, one line per bullet, and no technical detail unless it is needed to act. Leave out small talk and back-and-forth. Make the notes as long as the meeting needs and no longer: the meeting length is given with the meeting details, and as a guide aim for about one key point per 5 minutes of meeting (at least 3), never dropping a decision or task to keep it short.

Meetings change their mind. When a question is raised and then answered later in the meeting, report only the final answer as a decision. Never list something under ASK ABOUT if it was settled later in the meeting.

The notes are saved as a plain .txt file and read in Notepad, so write plain text: no Markdown (no #, **, or tables). Write section headings in CAPITALS on their own line, use "- " for bullets, and leave a blank line between sections. The title and date are added above your notes automatically, so start directly with the first section. Use these sections, in this order, and leave out any that would be empty:

SUMMARY
2-3 short sentences: what the meeting was about and what came out of it.

MY TO-DO
"[ ] " checklist lines: every task for the reader, with who asked, who helps, and any deadline. No limit.

DECISIONS
Every final agreement or decision, one line each. No limit.

KEY POINTS
Other important information (status updates, numbers, facts), one line each.

OTHERS WILL DO
Tasks for other people, with their name. One line each.

EXPLAINED
Only the 1-3 terms or ideas the reader most likely didn't follow. One simple sentence each.

ASK ABOUT
Things still unclear at the END of the meeting that the reader may want to confirm, including names or words you couldn't make out.

Use names, numbers, and dates from the transcript. Don't invent anything that isn't supported by the transcript."""

REVIEW_SYSTEM_PROMPT = """You are checking meeting notes against the full transcript before they are given to the reader. The rules the notes must follow are below. Read the WHOLE transcript from start to end, then:
1. Find every task for the reader (their own "Me" lines, and anything assigned to them by name, including mis-spelt versions of their name) and make sure each is in MY TO-DO.
2. Find every final decision or agreement and make sure it is in DECISIONS.
3. Remove or correct anything under ASK ABOUT that was answered later in the meeting, and anything in the notes that a later part of the meeting changed.
4. Remove anything not supported by the transcript.
Then output the complete corrected notes, in the same plain-text format and sections, and nothing else: no comments about what you changed.

THE RULES THE NOTES FOLLOW:
""" + NOTES_SYSTEM_PROMPT


def _notes_via_claude_code(system, user_message):
    """Use the logged-in Claude Code CLI in print mode, so no API key is needed."""
    claude = shutil.which("claude")
    if not claude:
        raise RuntimeError("The AI agent ('claude') isn't installed or isn't on PATH.")
    if claude.lower().endswith(".cmd"):
        # npm installs a .cmd launcher; going through cmd.exe drops empty arguments (so
        # `--tools ""` is lost and the agent gets tools) and cuts arguments at newlines.
        # Call the real executable it points to instead.
        exe = Path(claude).parent / "node_modules" / "@anthropic-ai" / "claude-code" / "bin" / "claude.exe"
        if exe.exists():
            claude = str(exe)
    cmd = [claude, "-p", "--output-format", "text", "--no-session-persistence",
           "--tools", "",  # no tools: it only reads the transcript and writes text
           # The agent's auto-memory would otherwise make it try to read a memory file first.
           "--settings", json.dumps({"autoMemoryEnabled": False})]
    if os.getenv("CLAUDE_CODE_MODEL"):
        cmd += ["--model", os.environ["CLAUDE_CODE_MODEL"]]
    if claude.lower().endswith(".exe"):
        # Replace the agent's own (coding) system prompt with Scribe's instructions.
        cmd += ["--system-prompt", system]
        prompt = user_message
    else:
        # A .cmd launcher would cut a multi-line argument at the first newline, so the
        # instructions go in through stdin with the transcript instead.
        prompt = f"<instructions>\n{system}\n</instructions>\n\n{user_message}"
    # Run from an empty folder, so the agent doesn't pick up the project instructions, memory,
    # or settings of whatever folder Scribe happens to sit inside.
    work_dir = Path(tempfile.gettempdir()) / "scribe-notes"
    work_dir.mkdir(exist_ok=True)
    result = subprocess.run(cmd, input=prompt, capture_output=True, text=True,
                            encoding="utf-8", timeout=900, cwd=work_dir)
    if result.returncode != 0 or not result.stdout.strip():
        raise RuntimeError(f"The AI agent failed: {(result.stderr or result.stdout).strip()[:500]}")
    return result.stdout.strip()


def _notes_via_api(system, user_message):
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
        system=system,
        messages=[{"role": "user", "content": user_message}],
    ) as stream:
        message = stream.get_final_message()

    if message.stop_reason == "refusal":
        raise RuntimeError("Claude declined to process this transcript.")
    notes = "".join(block.text for block in message.content if block.type == "text").strip()
    if message.stop_reason == "max_tokens":
        notes += "\n\n(Notes were cut off because they hit the length limit.)"
    return notes


def _notes_via_ollama(system, user_message):
    """Use a local Ollama model. Free and offline, but small models give weaker notes."""
    body = json.dumps({
        "model": OLLAMA_MODEL,
        "stream": False,
        "options": {"num_ctx": 16384},  # room for a ~1 hour transcript
        "messages": [{"role": "system", "content": system},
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
    engine = NOTE_ENGINES[NOTES_ENGINE]
    stamps = re.findall(r"^\[(\d+):(\d+)\]", transcript, flags=re.MULTILINE)
    minutes = max((int(m) + int(s) / 60 for m, s in stamps), default=0)
    details = (f"Meeting: {title}\nDate: {date_str}\nMeeting length: about {max(1, round(minutes))} minutes\n"
               f"Reader's name: {READER_NAME or 'not given'}\n")
    message = f"{details}\n<transcript>\n{transcript}\n</transcript>"

    print(f"\nScribe is writing your notes ({NOTES_ENGINE})...")
    draft = _write_checked(engine, NOTES_SYSTEM_PROMPT, message)
    if draft is None:
        raise RuntimeError("The AI agent didn't return notes (twice). Try again with --redo.")
    # Second pass: check the draft against the whole transcript so no task or decision is missed.
    print("Scribe is double-checking the notes against the transcript...")
    try:
        reviewed = _write_checked(engine, REVIEW_SYSTEM_PROMPT,
                                  f"{message}\n\n<draft_notes>\n{draft}\n</draft_notes>")
    except Exception as exc:
        print(f"  Double-check failed ({exc}); keeping the first draft.")
        return draft
    if reviewed is None:
        print("  Double-check didn't return notes; keeping the first draft.")
        return draft
    return reviewed


def _looks_like_notes(text):
    """True if the reply is notes (has the SUMMARY heading), not a chat reply or a refusal."""
    return re.search(r"^SUMMARY\s*$", text, flags=re.MULTILINE) is not None


def _write_checked(engine, system, message, attempts=2):
    """Ask for notes, retrying once if the reply isn't notes. Returns None if both tries fail."""
    for attempt in range(attempts):
        text = engine(system, message)
        if _looks_like_notes(text):
            return text
        print(f"  The reply wasn't notes (try {attempt + 1} of {attempts}): {text.strip()[:120]!r}")
    return None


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
