# Install, update, uninstall (Mac)

**English** · [한국어](install.ko.md)

For Windows, see [install-windows.md](install-windows.md).

The app is distributed without an Apple developer signature. The installer’s own messages and buttons are in Korean; this page gives each button as it appears, with its meaning.

## One-line install

```
curl -fsSL https://raw.githubusercontent.com/Jihun-s/local-meeting-scribe/main/get.sh | bash
```

You need an Apple Silicon Mac with macOS 15 or later. Nothing has to be installed beforehand (not Python, Xcode or Homebrew).

What it does, in order:

1. Downloads the release bundle (`local-meeting-scribe-mac-arm64.tar.gz`, about 1.1 MB) and compares its checksum (sha256). If the checksum is missing or different, nothing is installed.
2. Unpacks it into the program folder. The recorder and the app are already built, so no compiler is needed.
3. Creates a Python environment. If this Mac has Python 3.12–3.14 for Apple Silicon it uses that. Otherwise it downloads a fixed version of [uv](https://docs.astral.sh/uv/) and Python into the program folder (`.tools`, about 105 MB together), where uninstalling removes them. PATH and shell settings are not touched. What ends up in your home folder is listed under [Where things go](#where-things-go).
4. Installs packages at fixed versions (`requirements-mac.txt`, `--no-deps`).
5. Downloads three models: transcription (about 3.1 GB), speaker separation (26.5 MB) and speech detection (2.2 MB). Any you already have are skipped.
6. Puts the app in `~/Applications` and opens it.

It never asks for an administrator password and puts nothing outside your user folder.

The checksum detects a damaged download. It does not prove who made the file; the release is not signed.

### Requirements

| | Minimum | Recommended |
|---|---|---|
| Mac | Apple Silicon, macOS 15 | The same |
| Memory | 8 GB, with other apps closed | 16 GB |
| Disk | About 5 GB free | The same, plus room for recordings |

- Memory used by transcription, measured on a 24 GB Mac: a peak of 4.7 GB for 2 min 30 s of audio, and 7.8 GB for three hours (computer audio and microphone, two tracks). It does not keep growing while it transcribes.
  **An 8 GB Mac has not been measured.** With a long meeting it may use the disk as memory and slow down.
- Writing minutes with a local model needs more memory ([local-llm.md](local-llm.md)). Recording alone needs less than this.

### Options

Options go after `bash -s --`. Environment variables go before `bash`.

```
curl -fsSL <address> | bash -s -- --no-models          # download the models when you first transcribe
curl -fsSL <address> | SCRIBE_DIR=~/tools/scribe bash   # put the program in another folder
```

| Option / variable | Meaning |
|---|---|
| `--no-models` | Do not download the models now |
| `--no-open` | Do not open the app at the end |
| `SCRIBE_DIR` | Program folder (default `~/.local/share/local-meeting-scribe`) |
| `SCRIBE_APP_DIR` | Folder for the app (default `~/Applications`) |
| `SCRIBE_PACKAGE` | Address or path of the bundle to install (default: the latest release) |
| `SCRIBE_NO_UV=1` | Stop instead of downloading Python when there is none |
| `PYTHON` | The Python to use (3.12–3.14, for Apple Silicon) |

## Download and double-click (DMG)

This way needs no Terminal. `Meeting-Scribe-mac-arm64.dmg` is small (about 0.7 MB): it holds the app, a shortcut that opens the security settings, and a short note. The app downloads the program and the models the first time it opens.

1. Open the DMG and double-click the app in its window. The window shows the steps as a picture.
2. macOS blocks it once, because it is an unsigned app downloaded with a browser. Click “Done” → double-click “Open Security Settings” in the disk image window → “Open” (it opens System Settings → Privacy & Security) → “Security” at the bottom → “Open Anyway” → “Open Anyway” again → your login password. The button appears only after macOS has blocked the app, and is shown for about an hour: if it is missing, double-click the app once more.
3. The app shows an **install screen**. 「설치 시작」 (Start installation) runs the `get.sh` inside the app, which is the same file as the one-line install, and shows each step and the download progress. While it installs, the only button is 「그만두고 끝내기」 (Stop and quit); there is nothing to press. If it fails, it shows the reason and 「다시 시도」 (Try again). If you quit partway, what was downloaded is kept and it continues the next time.
4. The “Recording setup” screen then guides you through the permissions.

The app does not work from inside the DMG: macOS ties permissions to where an app is, so it hands over to the copy that the installer puts in `~/Applications`. After that you can eject and delete the DMG. You may also drag the app into `/Applications` yourself and open it from there; it then stays where you put it.

## Where things go

| What | Where | When you uninstall |
|---|---|---|
| Program (source, `.venv`, executables, `.tools`) | `~/.local/share/local-meeting-scribe` | Removed, except files you put there yourself |
| App | `~/Applications/Meeting Scribe.app`, or where you dragged it from the DMG (usually `/Applications`) | Removed |
| Notes that tell the app where the program is | `~/.config/local-meeting-scribe/program-path`, `app-dir` | Removed |
| Settings of this computer | `~/.config/local-meeting-scribe/machine.toml` | Removed only with `--all` |
| The app’s cache (audio copies for playback, translations) | `~/Library/Caches/local-meeting-scribe` | Removed |
| API keys you saved | Keychain, under `local-meeting-scribe` | Kept; you are told where they are. To remove them, disconnect the service in Settings before you uninstall |
| Your data (term lists, voices) | `~/meeting-scribe-data` by default. Change it in Settings | Kept; you are told where it is |
| Recordings and results | `~/Movies/meeting-scribe` by default. Change it in Settings | Kept; you are told where they are |
| Models | `~/.cache/huggingface/hub` (shared with other tools) | Kept; you are told where they are |
| Written by macOS and pip: the app’s window position, a small web view folder, the cache of downloaded Python packages | `~/Library/Preferences/io.github.local-meeting-scribe.app.plist`, `~/Library/WebKit/io.github.local-meeting-scribe.app`, `~/Library/Caches/pip` (shared with other tools) | Kept. No meeting content is in them |

`<program folder>/scribe.sh locations` shows where they are now.

## Update

In the app: “Check for updates” at the bottom of the side column, “Update…” at the bottom of the “Recording setup” screen, or 「업데이트…」 (Update…) in the app menu. The app reopens with an update screen that first asks GitHub for the latest version.

- If there is a newer version, it shows the number and 「업데이트 시작」 (Start update). Nothing is downloaded until you click it.
- If you have the latest version, it says so and offers 「다시 설치」 (Install again), which helps if the program is damaged.
- If it cannot check, for example without internet, it installs nothing, and 「GitHub에서 확인」 (Check on GitHub) opens the releases page.
- It does not update while you are recording.

In Terminal: run the install line again. If the app is open, it asks you to quit it first. Opening the DMG of a newer version also starts the update screen.

- Settings, data, recordings, models and the Python environment stay as they are. Only program files that the new version no longer has are removed.
- **The app’s executable is replaced only in versions where its source changed.** The app has only an ad-hoc signature, so macOS may treat a changed executable as a different app and forget its recording permission. The installer tells you when it changed. If recording then fails, remove Meeting Scribe (−) from System Settings → Privacy & Security → “Screen & System Audio Recording” and allow it again from the “Recording setup” screen.
- If you installed from source (the program folder is a git repository), update with `git pull`, then `./install.sh` in that folder. The app’s update screen only runs that `install.sh` again. Do not use the one-line install: it installs a second copy or stops.
- Your version is shown at the bottom of the side column, and by `<program folder>/scribe.sh version`.

## Uninstall

```
~/.local/share/local-meeting-scribe/uninstall.sh          # program, app, notes, cache
~/.local/share/local-meeting-scribe/uninstall.sh --all    # and this computer's settings
```

Quit the app first (Cmd-Q, or the menu bar item; closing the window leaves it running). It asks before removing anything (`--yes` skips the question). In the program folder it removes only what the installer put there: if you keep files of your own in it, such as a recording folder, they and the folder stay, and it tells you where. Your data, recordings, models and API keys are kept, and it tells you where they are. Remove these yourself: API keys (look for `local-meeting-scribe` in the Keychain Access app), the entries in the macOS permission lists, and Ollama if you installed it.

## Download and install by hand

If the one-line install does not work, get `local-meeting-scribe-mac-arm64.tar.gz` from the releases page and run these three lines.

```
mkdir -p ~/Downloads/meeting-scribe
tar -xzf ~/Downloads/local-meeting-scribe-mac-arm64.tar.gz -C ~/Downloads/meeting-scribe
zsh ~/Downloads/meeting-scribe/tools/setup.sh
```

You can delete `~/Downloads/meeting-scribe` afterwards.

macOS marks files downloaded with a browser, and blocks unsigned executables that carry the mark. The installer does not remove the mark or open a blocked app for you. It tells you at the end and shows the command that removes it. If you trust what you downloaded, run that command and then open the app.

```
xattr -dr com.apple.quarantine ~/.local/share/local-meeting-scribe ~/Applications/"Meeting Scribe.app"
```

The one-line install downloads the same bundle with `curl`, which does not add the mark.

## Install from source

```
git clone https://github.com/Jihun-s/local-meeting-scribe.git
cd local-meeting-scribe
./install.sh [--no-models] [--open]
```

The recorder and the app are built on your Mac, so you need the Xcode command line tools (`xcode-select --install`). The program folder is the folder you cloned. To update, run `git pull` and then `./install.sh`. If you move the folder, run `./install.sh` again from the new place.

## Troubleshooting

| What you see | What to do |
|---|---|
| The app shows the install screen again | The program folder was moved or deleted, or an installation was interrupted. Click 「설치 시작」 (Start installation). It continues with what was downloaded |
| macOS says the app cannot be opened or cannot be verified | It is an unsigned app downloaded with a browser. Click “Done” → System Settings → Privacy & Security (the “Open Security Settings” shortcut in the disk image opens it) → “Security” → “Open Anyway”. If the button is missing, open the app once more and look again |
| macOS says the app is damaged | The download was corrupted, or a file in the app changed. Download the DMG again (you can check it against the `.sha256`). If you installed from the tar.gz, use the `xattr` command above |
| 「설치를 끝내지 못했습니다」 (could not finish) on the install screen | Read the reason and 「자세히」 (Details). It is usually the network. 「다시 시도」 (Try again) continues with what was downloaded |
| A message says the server stopped (「Meeting Scribe의 서버가 멈췄습니다」) and the app closes | Open the app again. If it happens every time, click 「업데이트 · 다시 설치…」 (Update or reinstall) in that message. Meetings and settings are kept |
| About once a month macOS asks again about access to the screen and audio | Since macOS 15 it asks this for every app that records the screen. Choose the option to continue allowing it. The app cannot prevent the question |
| Meeting Scribe is not in the permission list | “Recording setup” → “Show app in Finder”, then add it with the `+` under the list or drag it in |
| It is on in the list but shows “Not working” | Remove it from the list (−), turn it on again, quit the app and reopen it |
| A message asks for Python 3.12–3.14 | Run it again without `SCRIBE_NO_UV=1`, or install Python 3.12–3.14 and pass `PYTHON=<path>` |
| A model download was interrupted | `<program folder>/scribe.sh models` downloads only what is missing |
| The recording tool is missing | If you installed from a bundle, install again. If from source, run `xcode-select --install`, then `./install.sh` |
