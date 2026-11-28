# Changelog

## 1.0.1 - 2026-11-28

- Docs refer to meetings generically, since Scribe works with any meeting app.
- Docs describe the notes step as an AI model. The tool to install is named only in the setup steps.

## 1.0.0 - 2026-11-28

First release.

- Records the meeting from your PC as two tracks: your microphone ("Me") and the computer's audio ("Others"). Nothing joins the call.
- Transcribes locally with Whisper (faster-whisper). Uses an NVIDIA GPU when there is one, and falls back to the CPU.
- Writes the notes to `notes.txt` with these sections: summary, key points, decisions, action items (yours first), plain-language explanations of jargon, and things to follow up.
- Three ways to write the notes: a logged-in AI assistant (default, no API key), an API key, or a local Ollama model (fully offline).
- Handles mostly-English meetings with occasional Hindi words.
- One-click setup (`Setup Scribe.bat`) with a desktop shortcut, and `--redo` to re-run the notes for an earlier recording.
