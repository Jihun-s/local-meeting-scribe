# local-meeting-scribe

**English** · [한국어](README.ko.md) · [日本語](README.ja.md) · [中文](README.zh-CN.md)

Record a meeting — audio only, or screen + audio — and get a transcript, a transcript split by speaker, and minutes. It runs on macOS (Apple Silicon) and Windows (64-bit).

- **Works with any meeting tool.** It records what your computer plays and your microphone on separate tracks, so you do not need to be the host.
- **Local by default.** Recording, transcription and speaker separation run on your computer. Minutes are written by a model you choose. If you use an external AI instead of a local LLM, the meeting content passes through that server.
- **Transcripts in Korean, Japanese and English**, with a term list for the names and jargon Whisper gets wrong.
- **Minutes with timestamps.** Decisions, action items and open questions each link back to the moment in the recording.
- **Works with recordings you already have.** Import an mp4, mov, m4a or wav file and transcribe it.

## Install

Usually nothing needs to be installed beforehand. The installer does not change the Python on your computer and never asks for administrator rights. (A new Windows PC may lack Microsoft’s Visual C++ runtime; the installer then stops and shows where to get it.)

| | Mac | Windows |
|---|---|---|
| System | Apple Silicon, macOS 15 or later | Windows 10 (1809) or later, 64-bit (x64) |
| Memory | 8 GB minimum (close other apps when transcribing long meetings), 16 GB recommended | Same as Mac |
| Graphics | Nothing extra needed | An NVIDIA card with 6 GB or more is recommended. Without one it works, but much more slowly |
| Disk | About 5 GB free | About 10 GB free (downloads about 4.5 GB) |
| How to install | [Double-click a dmg file, or one line in Terminal](#mac) | [One line in PowerShell](#windows) |

Intel and AMD built-in graphics are not used for transcription; those computers use the CPU. Recording alone needs less than this, and writing minutes with a local model needs more memory. Details: [Mac](docs/install.md#requirements), [Windows](docs/install-windows.md#requirements).

Get the files only from this repository’s [releases page](https://github.com/Jihun-s/local-meeting-scribe/releases/latest) or with the install lines below. Official files are not distributed anywhere else.

The installer is in Korean only for now. Below, its buttons are written as they appear on screen, followed by their meaning.

### Mac

There are two ways to install. The result is the same, so pick whichever is easier for you.

#### Option 1. Install from the dmg file

1. Get `Meeting-Scribe-mac-arm64.dmg` from the [releases page](https://github.com/Jihun-s/local-meeting-scribe/releases/latest) and open it.
2. Double-click “Meeting Scribe” in the window that opens. (The window shows these steps as a picture.)
3. **macOS blocks it the first time**, because the app is not signed with a paid Apple developer certificate. To allow it:
   1. Click “Done” in the warning.
   2. In the disk image window, double-click **“Open Security Settings”** and click “Open”. System Settings opens at Privacy & Security.
   3. Under “Security” at the bottom, click **“Open Anyway”**. When asked, click “Open Anyway” once more and enter your Mac password.

   The button appears only after macOS has blocked the app, and is shown for about an hour. If it is not there, double-click the app once more.
4. When the app opens, click 「설치 시작」 (Start installation). It downloads the program and the speech models (about 3.5 GB), puts the app in the Applications folder of your home folder (`~/Applications`) and reopens it from there, then guides you through the recording permissions. After that you can eject and delete the disk image.
   If an older version is installed, the button reads 「업데이트 시작」 (Start update). Your meetings, settings and downloaded models stay as they are.

#### Option 2. Install from Terminal (no macOS warning)

Open Terminal (Applications → Utilities → Terminal), paste this line and press Return.

```
curl -fsSL https://raw.githubusercontent.com/Jihun-s/local-meeting-scribe/main/get.sh | bash
```

- The program is installed in `~/.local/share/local-meeting-scribe` and the app in `~/Applications/Meeting Scribe.app`.
- The speech models (about 3.1 GB) are downloaded too, so it can take a while, depending on your connection.
- When the installation is done, the app opens by itself. After that, search for “Meeting Scribe” in Spotlight or open it from the Applications folder in your home folder (`~/Applications`).

### Windows

Open PowerShell from the Start menu, paste this line and press Enter.

```
powershell -c "irm https://github.com/Jihun-s/local-meeting-scribe/releases/latest/download/get.ps1 | iex"
```

- The first installation downloads about 4.5 GB (1.4 GB of packages, 3.1 GB of models).
- It does not change the registry, PATH or security settings.
- When the installation is done, the app opens by itself. After that, open “Meeting Scribe” from the Start menu.

### The first time you open it

The “Recording setup” screen appears.

- **Mac**: on macOS you have to turn on the permission yourself for an app that records the screen or audio. The screen walks you through it, and you only do it once.

  1. **Screen & System Audio Recording**: click “Turn on”, choose “Open System Settings” when macOS asks, and turn on Meeting Scribe in the list. (Recording audio only needs this too: it is how the app receives your computer’s audio.)
  2. **Microphone**: click “Request access”. It is used to record your own voice. You can skip it.
  3. **Test recording, 5 seconds**: checks that audio is really being recorded.

- **Windows**: there are no permissions to turn on. If the microphone is blocked in Windows settings, the app tells you; choose “Open Settings” in the app to go to that settings page.

If you only want to transcribe files you already have, you need no permissions. Choose the file with “Import file…”.

### Choose a model for the minutes

Transcription and speaker separation work as soon as the app is installed. Minutes also need an AI model that writes them. Choose one of these under Settings → “Model connections” in the app. If you already use one of them, choose that.

| Choice | What you need |
|---|---|
| **Ollama (recommended)** | Install [Ollama](https://ollama.com), then download the recommended model **`gemma4:12b`** (about 8 GB) from the app |
| Claude, Codex | The Claude or Codex command-line tool, installed and signed in on this computer. On Windows, the Claude or Codex desktop app works too |
| A service with an API key | An API key for OpenAI, Claude, Gemini or Grok |
| OpenAI-compatible server | The address of a server such as LM Studio or llama.cpp |

Details: [Minutes and models](docs/minutes.md).

### Update and uninstall

Updating keeps your settings, data, recordings and models. Uninstalling removes only the program and the app. Your settings, data, recordings, models and saved API keys are kept, and the uninstaller tells you where the folders are. To remove the settings as well, add `--all` to the uninstall command.

| | Mac | Windows |
|---|---|---|
| Update | Click “Check for updates” at the bottom left of the app, or run the install line again | Same as Mac |
| Uninstall | `~/.local/share/local-meeting-scribe/uninstall.sh` | `& "$env:LOCALAPPDATA\local-meeting-scribe\uninstall.cmd"` (PowerShell) |
| Details | [docs/install.md](docs/install.md) | [docs/install-windows.md](docs/install-windows.md) |

If a new version changes the Mac app itself, macOS may ask you to turn the recording permission on again. The installer tells you when that happens.

### Common questions

- **When does the app use the network?** To install, to check for a new version and to download models. The app checks for a new version by itself: it only looks up the release address on GitHub and sends nothing about your meetings or your computer. You can turn this off with “Check for new versions automatically” in Settings. On Windows the app window uses Microsoft Edge WebView2, which may contact Microsoft on its own, for example to update itself.
  If you use an external AI instead of a local LLM, the meeting content (the transcribed text, the speakers’ names and the term list you chose) passes through that server. Audio and video are never sent.
- **Can I use OpenAI, Grok or another service with an API key?** Yes. In Settings, choose “A service with an API key”, pick OpenAI, Claude, Gemini or Grok, and paste a key you created there. The key is kept in your computer’s password store, and the service bills you for what you use. See [docs/minutes.md](docs/minutes.md).
- **I want to read the script before running it.** Mac: `curl -fsSL <the address above> -o get.sh`, read it, then `bash get.sh`. Windows: download `get.ps1` from the releases page and read it.
- **(Mac) Meeting Scribe is not in the permission list.** Use “Show app in Finder” on the setup screen, then add it with the `+` under the list or drag it in.
- **(Mac) It is turned on but still shows “Not working”.** This can happen after an update or a reinstall changed the app: the old permission record is left behind. Switching it off and on again does not help. On the “Recording setup” screen, click “Turn on” once; a “Clear the old record and ask again” button then appears. Click it, turn Meeting Scribe on again as the screen says, then quit the app and reopen it.
- **I found a problem.** Open an issue on this repository. Issues are public, so do not paste meeting content or keys. Report a security problem privately: the repository’s Security tab → “Report a vulnerability”.

More: [Mac](docs/install.md#troubleshooting) · [Windows](docs/install-windows.md#troubleshooting).

### Install from source (Mac, for development)

```
git clone https://github.com/Jihun-s/local-meeting-scribe.git
cd local-meeting-scribe
./install.sh
```

This builds the recorder and the app on your Mac, so it needs the Xcode command line tools (`xcode-select --install`).

## How to use

**In the app**: click “Record audio only…” or “With screen…” at the top left (in a narrow window, “New recording” in the bar at the top; “Menu” opens the rest of the left column). When you stop, transcription, speaker separation and minutes follow if you chose them. Past meetings, playback, speaker names, term suggestions, translation and settings are all in the same window. [Guide to the app](docs/app.md)

**On the command line** (in the program folder; on Windows use the `.cmd` of the same name: `record.cmd`, `transcribe.cmd`, `scribe.cmd`):

```
./record.sh --name "Weekly meeting"              # audio only; add --video for the screen; Ctrl-C to stop
./transcribe.sh <recording> --diarize --minutes --terms <term list>
./record.sh --then minutes --terms <term list>   # all of it in one go
```

Each meeting gets its own folder, sorted by month: `2026-12/<name>/` inside the recording folder. It holds the recording and all the results. If you set a meeting library, the results go into the same kind of folder there instead. The endings of the file names are in English in every app language. [Folders and file names](docs/app.md#folders-and-file-names)

| File | Contents |
|---|---|
| `<name>.txt`, `<name>.srt` | Transcript, with a time on every line |
| `<name>_speakers.txt` | Transcript by speaker |
| `<name>_minutes.md` | Minutes: summary, topics, decisions, action items, open questions |
| `<name>_minutes.<language>.md` | A translation of the minutes, if you saved one in the app |
| `<name>_term-suggestions.txt` | Terms the model thinks were transcribed wrongly. Nothing is added to your term list until you accept it |

Guides: [the app](docs/app.md) · [recording](docs/record.md) · [transcription and term lists](docs/transcribe.md) · [minutes and models](docs/minutes.md) · [speaker names](docs/speakers.md) · [choosing a local model](docs/local-llm.md)

> Transcripts and minutes are drafts made automatically. Check numbers, names and decisions against the recording.
>
> **Tell the people in the meeting that you are recording.** This program does not notify them. Whether you may record, and whose consent you need, depends on where you are and on your organization’s rules.

## Languages

- The app’s screens: English, Korean, Japanese and Simplified Chinese. It opens in your system language (English if it is none of these). Change it with the box at the top right; your choice is remembered.
- Still Korean only: the installer and uninstaller, the menu bar / notification area menu, the update window, the title of the file chooser, command-line messages and command output shown in the app.
- These documents: English and Korean. This page is also in Japanese and Chinese.

## Known limitations

- It does not start recording by itself when a call begins. You start and stop recording yourself.
- Whisper can write sentences nobody said, especially over noise or long silences.
- Speaker separation groups similar voices. It can split one person in two or merge two people. Names it guesses can be wrong.
- Not yet tested: computers with 8 GB of memory (Mac or Windows), low-power laptops, and NVIDIA cards with 4 GB of graphics memory. Recording the screen and the microphone together on a real call has not been tried on a Mac yet.
- The app and the installer are not code-signed. That is why macOS blocks the app from the dmg the first time you open it, and why Windows Smart App Control may block some files.

## How it is built

| Part | What it uses |
|---|---|
| Recording | Mac: ScreenCaptureKit. Windows: WASAPI (audio) and GDI (screen). No drivers or virtual audio devices |
| Transcription | Whisper large-v3. Mac: mlx-whisper. Windows: faster-whisper (CUDA with an NVIDIA card, otherwise CPU) |
| Speaker separation | Silero VAD and WeSpeaker, on the CPU |
| Minutes, term suggestions, translation | A model you choose: Ollama, an OpenAI-compatible server, the Claude / Codex command-line tools, or a service with an API key (OpenAI, Claude, Gemini, Grok) |
| App | A local web page served only on `127.0.0.1`, shown in a window |

Models are downloaded once from Hugging Face into `~/.cache/huggingface/hub`.

## License

[GPL-3.0-or-later](LICENSE), with the additional terms in [NOTICE](NOTICE). Copyright (c) 2026 Jihun-s.

You may use, change and share it, at work too. If you give a copy or a changed version to others, pass it on under the same license with its source code, keep the author’s name and the link to this page, and say what you changed. Do not present a changed version as the official one. There is no warranty.

Notices for third-party code and models: [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).

This project is not affiliated with or endorsed by the companies whose products it mentions. Product names belong to their owners.
