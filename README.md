<p align="center"><img src="assets/kenbun.svg" width="110" alt="Kenbun logo: an ear inside a gate"></p>

# Kenbun: your meeting-notes agent

*Kenbun* (見聞) is Japanese for "seeing and hearing". The logo is an ear inside a gate, the two parts of 聞, "to hear".

![Platform: Windows](https://img.shields.io/badge/platform-Windows%2010%2F11-0078D4?style=flat-square)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776AB?style=flat-square)
![Transcription: local](https://img.shields.io/badge/transcription-local%20(Whisper)-2EA44F?style=flat-square)
[![CI](https://github.com/jose-antony-02/Kenbun/actions/workflows/ci.yml/badge.svg)](https://github.com/jose-antony-02/Kenbun/actions/workflows/ci.yml)
![Offline option](https://img.shields.io/badge/offline%20option-available-8957E5?style=flat-square)


Kenbun listens to your meetings on your Windows PC and writes the notes for you. You start it before the meeting and press **Ctrl+C** when the meeting ends. A minute later, your notes open in Notepad.

- **Nothing joins the call.** Kenbun records what your PC hears, so no bot appears in the meeting.
- **Your audio stays on your PC.** Transcription runs locally. Only the text transcript is sent to an AI model to write the notes, and with the offline option nothing leaves your PC at all.
- **Short, and nothing of yours is missed.** Your own tasks come first and are never cut. The notes are double-checked against the whole transcript, and they explain jargon in plain words.

## What the notes look like

```
Meeting - Mon 23 Nov 2026
===============================

SUMMARY
Short status update on the payments project. The release moves to next Monday because
yesterday's staging deployment failed.

MY TO-DO
[ ] Send the updated test plan to QA by Tuesday (asked by Ravi).

DECISIONS
- Move the release to next Monday.

KEY POINTS
- Staging deployment failed: the CI pipeline hit a rate limit on the container registry.

OTHERS WILL DO
- Priya: add caching to the CI pipeline by Wednesday.

EXPLAINED
- Rate limit: a cap on how many requests you can make to a service in a given time.

ASK ABOUT
- Who owns the Thursday SLA review.
```

## How it works

```
 Meeting audio (speakers) ► others.wav ─┐
                                        ├─► Whisper (local) ─► transcript.txt ─► AI agent ─► check ─► notes.txt
 Your microphone ─────────► me.wav ─────┘    GPU if available     "Me" / "Others"
```

1. **Record.** Two tracks are captured at once: the computer's audio (everyone else) and your microphone (you). This is how the transcript knows which lines are yours.
2. **Transcribe.** [faster-whisper](https://github.com/SYSTRAN/faster-whisper) turns the audio into timestamped text on your PC.
3. **Write notes.** The transcript goes to the notes engine you choose (see [Settings](#settings)), which writes plain-text notes in a fixed format. The notes grow with the meeting: a 10-minute call gets a few lines, an hour gets more.
4. **Double-check.** A second pass reads the whole transcript again and adds any of your tasks or decisions the first draft missed. Questions that were answered later in the meeting are shown as decisions, not as open questions.

## Quick start

You need **Windows 10 or 11** and **Python 3.10+**. When installing Python, tick *"Add python.exe to PATH"*.

1. Install [Claude Code](https://claude.com/claude-code), then run `claude` in a terminal once and log in. This needs a Claude Pro or Max plan. No plan? Use the [offline option](#settings).
2. Download this repo (**Code → Download ZIP**, or a zip from **Releases**) and unzip it somewhere permanent, such as `Documents\Kenbun`.
3. Double-click **`Setup Kenbun.bat`**. It installs everything, downloads the speech model (about 500 MB) and adds a **Kenbun** shortcut to your desktop.
4. Copy `.env.example` to `.env` and set `READER_NAME` to your first name, so tasks people give you by name land in your to-do list.

Non-technical friends can follow **[HOW TO SET UP.txt](HOW%20TO%20SET%20UP.txt)**, which has the same steps in plain language.

## Using it

| When | What to do |
|---|---|
| Before the meeting | Put on **headphones** and join the call |
| Meeting starts | Double-click **Kenbun** on the desktop and type a title, or press Enter |
| During the meeting | Leave the black window open. You can minimise it, but don't close it with the ❌ |
| Meeting ends | Click the Kenbun window and press **Ctrl+C** |
| 1-2 minutes later | `notes.txt` opens in Notepad |

Each meeting is saved in its own folder, `meetings\<date>_<time>_<title>\`:

| File | Contents |
|---|---|
| `notes.txt` | The notes |
| `transcript.txt` | Everything said, with timestamps and Me / Others labels |
| `me.wav`, `others.wav` | The raw recordings |

### Command line

```
python meeting_notes.py                          # record, then Ctrl+C to finish
python meeting_notes.py --title "Sprint review"  # with a title
python meeting_notes.py --redo "meetings\..."    # re-run transcription and notes for an earlier recording
python meeting_notes.py --test                   # record 5 s and check audio is captured
python meeting_notes.py --version
```

## Settings

To change settings, copy `.env.example` to `.env` and edit it.

| Setting | Default | Options |
|---|---|---|
| `READER_NAME` | *(empty)* | Your first name. Tasks given to you by name, even when speech recognition mis-spells it, go in your to-do list |
| `NOTES_ENGINE` | `claude-code` | `claude-code`: your logged-in AI agent, no API key.<br>`api`: the AI model's API, needs `ANTHROPIC_API_KEY`.<br>`ollama`: a local model, fully offline. |
| `CLAUDE_CODE_MODEL` | *(your default)* | e.g. `opus`, `sonnet` |
| `ANTHROPIC_API_KEY`, `CLAUDE_MODEL` | `claude-opus-5-5` | For `NOTES_ENGINE=api` |
| `OLLAMA_MODEL` | `qwen3:4b` | Any model from `ollama list`. Smaller models such as `phi4-mini` are faster but miss tasks and owners. On 8 GB of RAM, `qwen3:4b` can take 30+ minutes per meeting |
| `WHISPER_MODEL` | `small` | `tiny`, `base`, `small`, `medium`, `large-v3`. Bigger is more accurate but slower |
| `WHISPER_LANGUAGE` | `en` | `en` for English with some Hindi, or `auto` |

## Troubleshooting

| Problem | Fix |
|---|---|
| "No speech was found" | Make sure your meeting app uses your **default** speakers and microphone (Windows Settings → System → Sound). Run `--test` while a video plays. |
| Other people appear twice in the transcript | Use headphones, so your mic doesn't pick up the speakers. The notes already ignore these echo lines. |
| Transcription is slow | No NVIDIA GPU means CPU transcription. Use `WHISPER_MODEL=base` for speed. |
| "The AI agent failed" or "didn't return notes" | Run `claude` in a terminal and check that you're logged in. Your recording is saved, so re-run with `--redo`. |
| "failed to allocate memory" | Your PC is low on memory. Restart it, then re-run with `--redo`. |
| Recording crashes as soon as sound plays | Run `Setup Kenbun.bat` again, so the current audio package (PyAudioWPatch) is installed. |
| Wrong words or names | Try `WHISPER_MODEL=medium`. |

## Sharing with someone

Run `powershell -ExecutionPolicy Bypass -File build_release.ps1`. It builds `dist\Kenbun-v<version>.zip` with only the program files, never your `.env` or `meetings`. Send them that zip.

## Privacy and consent

Recording a meeting can be subject to company policy and local law. **Tell the people in the meeting that you're recording**, and check that your company allows it. Recordings, transcripts and notes stay in `meetings/` on your PC, which git ignores.

## Project layout

```
meeting_notes.py       the whole agent: record → transcribe → notes
Setup Kenbun.bat       one-click installer (packages, model, desktop shortcut)
Start Kenbun.bat       launcher used by the desktop shortcut
HOW TO SET UP.txt      plain-language guide for non-technical users
build_release.ps1      builds the shareable zip
requirements*.txt      Python dependencies (GPU extras are separate)
.env.example           settings template
assets\                the logo and the shortcut icon
```
