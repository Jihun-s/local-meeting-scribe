# Install, update, uninstall (Windows)

**English** · [한국어](install-windows.ko.md)

For Mac, see [install.md](install.md).

The program is distributed without a code signature. The installer’s own messages and buttons are in Korean; this page gives each button as it appears, with its meaning.

## One-line install

```
powershell -c "irm https://github.com/Jihun-s/local-meeting-scribe/releases/latest/download/get.ps1 | iex"
```

What it does, in order:

1. Checks the computer: 64-bit, the Windows version, and that the app is not already open.
2. Downloads the program bundle (`local-meeting-scribe-win-x64.zip`) and its `.sha256`, and compares the checksum.
3. Downloads Python: a fixed version signed by python.org (about 15 MB). It checks the checksum and the signature and keeps it inside the program folder.
   **It does not look for or run any Python already on your computer.**
4. Installs in six steps: program → Python environment → packages (1.4 GB downloaded, 2.2 GB unpacked) → files for the app window (WebView2) → models (about 3.1 GB) → shortcuts. Then it opens the app.

It does not use administrator rights. It does not touch the registry, PATH, the PowerShell execution policy or security settings (Smart App Control, Defender). It puts nothing outside your user folder.

- The checksum detects a damaged download. It does not prove who made the file; the release is not signed.
- The bundle holds the files of the release’s tag, without the tests, the Mac files and the development tools, plus a list of them (`MANIFEST`). It contains no `.exe` or `.dll`. Run `python tools\win\make_release.py --out <folder>` in a clone of the repository at that tag and you get the same zip, so you can compare it with the `.sha256`.

### Requirements

| | Minimum | Recommended |
|---|---|---|
| Windows | 10 (1809, build 17763) or later, 64-bit (x64) | 11 |
| Memory | 8 GB, with other programs closed | 16 GB |
| Graphics card | Not required. Without one, the CPU transcribes, much more slowly | NVIDIA with 6 GB of graphics memory or more |
| Disk | About 10 GB free | The same, plus room for recordings |

- Memory used by transcription, measured: without a GPU, a peak of 3.2 GB for 2 minutes of audio and 4.2 GB for three hours. With a GPU, 3.1 GB of memory and about 4 GB of graphics memory.
- Time without a GPU, measured on a recent desktop CPU (4 threads): 45–55 seconds for 2 min 18 s of audio, including loading the model.
  On a laptop (Intel Core i7-1360P, 16 GB of memory, plugged in) one 77-minute meeting took about half its length. Memory was watched only until about halfway, with a peak of 5.2 GB up to then.
  **Not measured:** slower, low-power CPUs, running on battery, PCs with 8 GB of memory, and NVIDIA cards with 4 GB. On a slow CPU, transcription may take longer than the meeting itself.
- Intel and AMD built-in graphics are not used for transcription.
- Writing minutes with a local model needs more memory ([local-llm.md](local-llm.md)). Recording alone needs less than this.

Usually nothing has to be installed beforehand. If the Microsoft Visual C++ Redistributable (x64) is missing, the installer stops before it starts and shows where to get it. See [Troubleshooting](#troubleshooting).

### Options

`irm … | iex` cannot take arguments, so options are given as environment variables. Set them first, in the same PowerShell window.

```
$env:SCRIBE_ARGS = "--no-models --no-open --desktop"
```

| Option | Meaning |
|---|---|
| `--no-models` | Do not download the models now. Later: `scribe.cmd models`, or the “Recording setup” screen |
| `--no-open` | Do not open the app at the end |
| `--desktop` | Make a desktop shortcut too |

| Environment variable | Meaning |
|---|---|
| `SCRIBE_DIR` | Program folder (default `%LOCALAPPDATA%\local-meeting-scribe`). It must be empty or already hold this program |
| `SCRIBE_PACKAGE` | Use this zip instead of downloading one (its `.sha256` must be next to it) |
| `SCRIBE_PYTHON_PACKAGE` | Use this file (the `.nupkg` of the fixed version) instead of downloading Python. The checksum and signature are still checked |

## Where things go

| What | Where | When you uninstall |
|---|---|---|
| Program (source, `.venv`, Python and WebView2 files in `.tools`, the app’s cache) | `%LOCALAPPDATA%\local-meeting-scribe` | Removed, except files you put there yourself |
| Start menu shortcut | `%APPDATA%\Microsoft\Windows\Start Menu\Programs\Meeting Scribe.lnk` (and on the desktop with `--desktop`) | Removed |
| The installer’s note | `%APPDATA%\local-meeting-scribe\install.json` | Removed |
| Settings of this computer | `%APPDATA%\local-meeting-scribe\machine.toml` | Removed only with `--all` |
| API keys you saved | Windows Credential Manager, under `local-meeting-scribe` | Kept. Disconnect the service in Settings before you uninstall |
| Your data (term lists, voices) | `%USERPROFILE%\meeting-scribe-data` by default. Change it in Settings | Kept; you are told where it is |
| Recordings and results | `%USERPROFILE%\Videos\meeting-scribe` by default. Change it in Settings | Kept; you are told where they are |
| Models | `%USERPROFILE%\.cache\huggingface\hub` (shared with other tools) | Kept; you are told where they are |

`<program folder>\scribe.cmd locations` shows where they are now.

## Open the app

Start menu → “Meeting Scribe”. If you close the window, the app stays in the notification area next to the clock and keeps recording. To quit, right-click its icon → 「끝내기」 (Quit).

- If the app window cannot be shown (WebView2 is missing, or a company policy blocks PowerShell), the app opens in a browser tab with the notification area icon.
- Command line: `scribe.cmd`, `transcribe.cmd`, `record.cmd` and `diarize.cmd` in the program folder. They are the same commands as the Mac’s `*.sh`.

## Update

“Check for updates” at the bottom of the side column, or “Update…” at the bottom of the “Recording setup” screen. A small window tells you whether there is a newer version before anything is downloaded.

- If there is a newer version: 「업데이트 시작」 (Start update). The app quits, a PowerShell window runs the same installer, and the app opens again.
- If you have the latest version, it says so and the app stays open. 「다시 설치」 (Install again) installs the same version again if the program is damaged.
- If it cannot check, 「GitHub에서 확인」 (Check on GitHub) opens the releases page. It installs nothing.
- It does not update while you are recording. If transcription or minutes are in progress, updating stops them.

In PowerShell: run the install line again. If the app is open, it asks you to quit it first.

- Settings, data, recordings and models stay as they are. Only program files that the new version no longer has are removed.
- Python and packages are downloaded again only when their fixed versions change.
- If the program folder is a git repository, the installer stops instead of overwriting it. Use `git pull`.
- Your version is shown at the bottom of the side column, and by `<program folder>\scribe.cmd version`.

## Uninstall

In PowerShell:

```powershell
& "$env:LOCALAPPDATA\local-meeting-scribe\uninstall.cmd"          # program, shortcuts, note
& "$env:LOCALAPPDATA\local-meeting-scribe\uninstall.cmd" --all    # and this computer's settings
```

It asks before removing anything (`--yes` skips the question). Quit the app first. In the program folder it removes only what the installer put there: if you keep files of your own in it, such as a recording folder, they and the folder stay, and it tells you where. Your data, recordings and models are kept, and it tells you where they are. Remove these yourself: API keys (see the table above), and Ollama if you installed it.

## Troubleshooting

- **Windows security blocked a file.** Smart App Control or a company policy blocked a file inside a package. The installer tries three times, because a file seen for the first time is sometimes blocked once and then allowed. If it is still blocked, it names the package and stops. It never turns off or changes a security setting.
- **You unzipped the bundle yourself and nothing starts.** The zip is what the installer downloads; unzipping it does not install the app. Run the one-line install instead.
- **Windows asks whether to open a `.cmd` file.** Windows marks files that came from a zip downloaded with a browser. The installer does not remove the mark; it only tells you.
- **I want to read the script before running it.** Download it with `irm <the address above> -OutFile get.ps1`, read it, then run `iex (Get-Content -Raw get.ps1)`. (On some computers the execution policy blocks `.\get.ps1`. Passing the text runs it without changing the policy.)
- **The Microsoft Visual C++ Redistributable (x64) is missing.** The transcription packages need this Microsoft runtime. Many computers already have it, but a new one may not. Get it from <https://aka.ms/vc14/vc_redist.x64.exe> (Microsoft’s permanent address), install it, and run the installer again. It needs administrator rights, so this installer does not install it for you.
- **The app does not open.** A message says why; choose “Yes” there to install the latest version again. If no message appears either, run the one-line install again. Your meetings and settings are kept.
- **Transcription is slow.** Without an NVIDIA card, the CPU does the work. The program says so when it starts.
- **Recording does not work.** Run `<program folder>\record.cmd --check`, or `record.cmd --setup` to be guided step by step.
