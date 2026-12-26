# Changelog

## 1.2.1 - 2026-12-26

- Kenbun has a logo, and the desktop shortcut now uses it as its icon. Run `Setup Kenbun.bat` once to get it.

## 1.2.0 - 2026-12-26

- The app is now called Kenbun.
- Updating from an earlier version: run `Setup Kenbun.bat` once to get the new desktop shortcut. Your `meetings` folder and `.env` keep working as they are.

## 1.1.1 - 2026-11-29

- The free offline option now uses `qwen3:4b` by default. Smaller models missed tasks and owners in testing.
- The setup guide warns that the offline option is slow on PCs with 8 GB of RAM or less.

## 1.1.0 - 2026-11-28

Fixes:

- Recording no longer crashes when sound is playing. Both tracks are now recorded with PyAudioWPatch.
- The notes no longer come out as chat, in Markdown, or with sections missing. The AI agent now gets the full instructions on Windows and runs with no tools, in an empty folder, with its memory off.
- A reply that isn't notes is never saved. Kenbun asks again, or keeps the first draft.

Better notes:

- New, shorter format: summary, my to-do, decisions, key points, others will do, explained, ask about.
- Your own tasks are never cut. Set `READER_NAME` so tasks given to you by name are recognised, even when mis-spelt.
- The length follows the meeting, so long meetings don't lose points.
- A second pass checks the notes against the whole transcript and adds anything missed.
- Questions answered later in the meeting show as decisions, not open questions.
- Speaker echo picked up by your microphone is no longer counted as you speaking.

## 1.0.1 - 2026-11-28

- Docs refer to meetings generically, since Kenbun works with any meeting app.
- Docs describe the notes step as an AI model. The tool to install is named only in the setup steps.

## 1.0.0 - 2026-11-28

First release.

- Records the meeting from your PC as two tracks: your microphone ("Me") and the computer's audio ("Others"). Nothing joins the call.
- Transcribes locally with Whisper (faster-whisper). Uses an NVIDIA GPU when there is one, and falls back to the CPU.
- Writes the notes to `notes.txt` with these sections: summary, key points, decisions, action items (yours first), plain-language explanations of jargon, and things to follow up.
- Three ways to write the notes: a logged-in AI assistant (default, no API key), an API key, or a local Ollama model (fully offline).
- Handles mostly-English meetings with occasional Hindi words.
- One-click setup (`Setup Kenbun.bat`) with a desktop shortcut, and `--redo` to re-run the notes for an earlier recording.
