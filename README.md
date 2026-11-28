# 📝 Scribe: your meeting-notes agent

Scribe listens to your Teams, Zoom or Google Meet meetings on your Windows PC and writes the notes for you. You start it before the meeting and press **Ctrl+C** when the meeting ends. A minute later, your notes open in Notepad.

- **Nothing joins the call.** Scribe records what your PC hears, so no bot appears in the meeting.
- **Your audio stays on your PC.** Transcription runs locally. Only the text transcript is sent to Claude to write the notes, and with the offline option nothing leaves your PC at all.
- **Helps you catch what you missed.** Besides the summary, the notes explain jargon and anything that was discussed too quickly.

## What the notes look like

```
Daily Standup - Mon 23 Nov 2026
===============================

SUMMARY
Short status update on the payments project. Yesterday's staging deployment failed because ...

KEY POINTS
- Staging deployment failed: the CI pipeline hit a rate limit on the container registry.
- The release moves to next Monday.

DECISIONS
- Move the release to next Monday.

ACTION ITEMS
[ ] (YOU) Send the updated test plan to QA by Tuesday.
[ ] Priya: Add caching to the CI pipeline by Wednesday.

EXPLAINED
- Rate limit: a cap on how many requests you can make to a service in a given time. The pipeline
  made too many requests to the registry and got blocked, which caused the failure.

THINGS TO FOLLOW UP
- Confirm who owns the Thursday SLA review.
```

## How it works

```
 Teams audio (speakers) ──► others.wav ─┐
                                        ├─► Whisper (local) ─► transcript.txt ─► Claude ─► notes.txt
 Your microphone ─────────► me.wav ─────┘    GPU if available     "Me" / "Others"
```

1. **Record.** Two tracks are captured at once: the computer's audio (everyone else) and your microphone (you). This is how the transcript knows which lines are yours.
2. **Transcribe.** [faster-whisper](https://github.com/SYSTRAN/faster-whisper) turns the audio into timestamped text on your PC.
3. **Write notes.** The transcript goes to the notes engine you choose (see [Settings](#settings)), which writes plain-text notes in a fixed format.

## Quick start

You need **Windows 10 or 11** and **Python 3.10+**. When installing Python, tick *"Add python.exe to PATH"*.

1. Install [Claude Code](https://claude.com/claude-code), then run `claude` in a terminal once and log in. This needs a Claude Pro or Max plan. No plan? Use the [offline option](#settings).
2. Download this repo (**Code → Download ZIP**, or a zip from **Releases**) and unzip it somewhere permanent, such as `Documents\Scribe`.
3. Double-click **`Setup Scribe.bat`**. It installs everything, downloads the speech model (about 500 MB) and adds a **Scribe** shortcut to your desktop.

Non-technical friends can follow **[HOW TO SET UP.txt](HOW%20TO%20SET%20UP.txt)**, which has the same steps in plain language.

## Using it

| When | What to do |
|---|---|
| Before the meeting | Put on **headphones** and join the call |
| Meeting starts | Double-click **Scribe** on the desktop and type a title, or press Enter |
| During the meeting | Leave the black window open. You can minimise it, but don't close it with the ❌ |
| Meeting ends | Click the Scribe window and press **Ctrl+C** |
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
| `NOTES_ENGINE` | `claude-code` | `claude-code`: your logged-in Claude Code, no API key.<br>`api`: the Claude API, needs `ANTHROPIC_API_KEY`.<br>`ollama`: a local model, fully offline. |
| `CLAUDE_CODE_MODEL` | *(your default)* | e.g. `opus`, `sonnet` |
| `ANTHROPIC_API_KEY`, `CLAUDE_MODEL` | `claude-opus-5-5` | For `NOTES_ENGINE=api` |
| `OLLAMA_MODEL` | `phi3:mini` | Any model from `ollama list`. `qwen2.5:3b` or larger is recommended |
| `WHISPER_MODEL` | `small` | `tiny`, `base`, `small`, `medium`, `large-v3`. Bigger is more accurate but slower |
| `WHISPER_LANGUAGE` | `en` | `en` for English with some Hindi, or `auto` |

## Troubleshooting

| Problem | Fix |
|---|---|
| "No speech was found" | Make sure Teams uses your **default** speakers and microphone (Windows Settings → System → Sound). Run `--test` while a video plays. |
| Other people appear twice in the transcript | Use headphones, so your mic doesn't pick up the speakers. |
| Transcription is slow | No NVIDIA GPU means CPU transcription. Use `WHISPER_MODEL=base` for speed. |
| "Claude Code failed" | Run `claude` in a terminal and check that you're logged in. Your recording is saved, so re-run with `--redo`. |
| Wrong words or names | Try `WHISPER_MODEL=medium`. |

## Sharing with someone

Run `powershell -ExecutionPolicy Bypass -File build_release.ps1`. It builds `dist\Scribe-v<version>.zip` with only the program files, never your `.env` or `meetings`. Send them that zip.

## Privacy and consent

Recording a meeting can be subject to company policy and local law. **Tell the people in the meeting that you're recording**, and check that your company allows it. Recordings, transcripts and notes stay in `meetings/` on your PC, which git ignores.

## Project layout

```
meeting_notes.py       the whole agent: record → transcribe → notes
Setup Scribe.bat       one-click installer (packages, model, desktop shortcut)
Start Scribe.bat       launcher used by the desktop shortcut
HOW TO SET UP.txt      plain-language guide for non-technical users
build_release.ps1      builds the shareable zip
requirements*.txt      Python dependencies (GPU extras are separate)
.env.example           settings template
```
