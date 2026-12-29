# Install, update, uninstall (Windows)

**English** · [한국어](install-windows.ko.md)

For Mac, see [install.md](install.md).

The program is distributed without a code signature. The installer’s own messages and buttons are in Korean; this page gives each button as it appears, with its meaning.

## One-line install

```
powershell -c "irm https://github.com/Jihun-s/local-meeting-scribe/releases/latest/download/get.ps1 | iex"
```

The installation runs in this order:

1. Checks the computer: 64-bit, the Windows version, and that the app is not already open.
2. Downloads the program bundle (`local-meeting-scribe-win-x64.zip`) and its `.sha256`, and compares the checksum.
3. Downloads Python: a fixed version signed by python.org (about 15 MB). It checks the checksum and the signature and keeps it inside the program folder.
   **It does not look for or run any Python already on your computer.**
4. Installs in six steps: program → Python environment → packages (1.4 GB to download, 2.2 GB once installed) → files for the app window (WebView2) → models (about 3.1 GB) → shortcuts. Then it opens the app.

It does not need administrator rights. It does not change the registry, PATH, the PowerShell execution policy or security settings (Smart App Control, Defender), and it stores nothing outside your user folder.

- The checksum shows whether the download was damaged. It does not prove who made the file; the release is not signed.
- The zip contains the files of the release’s tag, except the tests, the Mac files and the development tools, plus a list of its files (`MANIFEST`). It contains no `.exe` or `.dll`. If you clone the repository and run `python tools\win\make_release.py --out <folder>` at that tag, you get exactly the same zip, so you can check it against the `.sha256`.

### Requirements

| | Minimum | Recommended |
|---|---|---|
| Windows | 10 (1809, build 17763) or later, 64-bit (x64) | 11 |
| Memory | 8 GB, with other programs closed | 16 GB |
| Graphics card | Not required. Without one, the CPU transcribes, much more slowly | NVIDIA with 6 GB of graphics memory or more |
| Disk | About 10 GB free | The same, plus room for recordings |

- Memory used by transcription, measured: without a GPU, a peak of 3.2 GB for 2 minutes of audio and 4.2 GB for three hours. With a GPU, 3.1 GB of memory and about 4 GB of graphics memory.
- Time without a GPU, measured on a recent desktop CPU (4 threads): 45–55 seconds for 2 min 18 s of audio, including loading the model.
  On a laptop (Intel Core i7-1360P, 16 GB of memory, plugged in), transcribing a 77-minute meeting took about half as long as the meeting itself. Memory was monitored only until about halfway through; the peak up to that point was 5.2 GB.
  **Not measured:** slower, low-power CPUs, running on battery, PCs with 8 GB of memory, and NVIDIA cards with 4 GB. On a slow CPU, transcription may take longer than the meeting itself.
- Intel and AMD built-in graphics are not used for transcription.
- Writing minutes with a local model needs more memory ([local-llm.md](local-llm.md)). A less powerful PC is enough if you only record.

Usually you do not need to install anything beforehand. If the Microsoft Visual C++ Redistributable (x64) is missing, the installer stops before downloading anything else and shows where to get it. See [Troubleshooting](#troubleshooting).

### Options

`irm … | iex` cannot take arguments, so options are set as environment variables. Set them in the same PowerShell window before you run the install line.

```
$env:SCRIBE_ARGS = "--no-models --no-open --desktop"
```

| Option | Meaning |
|---|---|
| `--no-models` | Do not download the models now. Later: `scribe.cmd models`, or the “Recording setup” screen |
| `--no-open` | Do not open the app when the installation is done |
| `--desktop` | Also create a desktop shortcut |

| Environment variable | Meaning |
|---|---|
| `SCRIBE_DIR` | Program folder (default `%LOCALAPPDATA%\local-meeting-scribe`). It must be empty or already hold this program |
| `SCRIBE_PACKAGE` | Use this zip instead of downloading one (its `.sha256` must be next to it) |
| `SCRIBE_PYTHON_PACKAGE` | Use this file (the `.nupkg` of the fixed version) instead of downloading Python. The checksum and signature are still checked |

## Where files are stored

| What | Where | When you uninstall |
|---|---|---|
| Program (source, `.venv`, Python and WebView2 files in `.tools`, the app’s cache) | `%LOCALAPPDATA%\local-meeting-scribe` | Removed, except files you put there yourself |
| Start menu shortcut | `%APPDATA%\Microsoft\Windows\Start Menu\Programs\Meeting Scribe.lnk` (and on the desktop with `--desktop`) | Removed |
| Installation record | `%APPDATA%\local-meeting-scribe\install.json` | Removed |
| Settings of this computer | `%APPDATA%\local-meeting-scribe\machine.toml` | Removed only with `--all` |
| API keys you saved | Windows Credential Manager, under `local-meeting-scribe` | Kept. Disconnect the service in Settings before you uninstall |
| Your data (term lists, voices) | `%USERPROFILE%\meeting-scribe-data` by default. Change it in Settings | Kept; you are told where it is |
| Recordings and results | `%USERPROFILE%\Videos\meeting-scribe` by default. Change it in Settings | Kept; you are told where they are |
| Models | `%USERPROFILE%\.cache\huggingface\hub` (shared with other tools) | Kept; you are told where they are |

Run `<program folder>\scribe.cmd locations` to see the current locations.

## Open the app

Open “Meeting Scribe” from the Start menu. If you close the window, the app stays in the notification area next to the clock and keeps recording. To quit, right-click its icon and choose 「끝내기」 (Quit).

- If the app window cannot be shown (WebView2 is missing, or a company policy blocks PowerShell), the app opens in a browser tab instead, with an icon in the notification area.
- Command line: `scribe.cmd`, `transcribe.cmd`, `record.cmd` and `diarize.cmd` in the program folder. They are the same commands as the Mac’s `*.sh`.

## Update

Click “Check for updates” at the bottom left of the app, or “Update…” at the bottom of the “Recording setup” screen. Before anything is downloaded, a small window tells you whether there is a newer version.

- If there is a newer version, click 「업데이트 시작」 (Start update). The app quits, the installation runs in a PowerShell window, and the app opens again.
- If you already have the latest version, the window says so and the app stays open. If the app is not working properly, 「다시 설치」 (Reinstall) installs the same version again.
- If it cannot check for a newer version, nothing is installed. 「GitHub에서 확인」 (Check on GitHub) opens the releases page.
- You cannot update while recording. Updating stops any transcription or minutes in progress.

To update from PowerShell, run the install line again. If the app is open, you are asked to quit it first.

- Settings, data, recordings and models stay as they are. Only program files that the new version no longer has are removed.
- Python and packages are downloaded again only when the required versions change.
- If the program folder is a git repository, the installer stops instead of overwriting it. Use `git pull`.
- Your version is shown at the bottom left of the app. You can also run `<program folder>\scribe.cmd version`.

## Uninstall

Quit the app first, then run this in PowerShell:

```powershell
& "$env:LOCALAPPDATA\local-meeting-scribe\uninstall.cmd"          # program, shortcuts, installation record
& "$env:LOCALAPPDATA\local-meeting-scribe\uninstall.cmd" --all    # also this computer's settings
```

It asks before removing anything (`--yes` skips the question). In the program folder, it removes only what the installer put there. If you keep files of your own in it, such as a recording folder, they are kept and you are told where they are. Your data, recordings and models are kept too, and you are told where they are. You have to remove API keys (see the table above) and Ollama, if you installed it, yourself.

## Troubleshooting

- **Windows security blocked a file.** Smart App Control or a company policy blocked a file inside a package. The installer tries three times, because a file seen for the first time is sometimes blocked once and then allowed. If it is still blocked, it names the package and stops. It never turns off or changes a security setting.
- **I unzipped the file myself, but the app does not open.** The zip is the file that the install line downloads. Unzipping it does not install the app. Run the install line instead.
- **Windows asks whether to open a `.cmd` file.** Windows marks files downloaded with a browser. The installer does not remove the mark; it only tells you about it.
- **I want to read the script before running it.** Download it with `irm <the address above> -OutFile get.ps1`, read it, then run `iex (Get-Content -Raw get.ps1)`. (On some computers the execution policy blocks `.\get.ps1`. Passing the text runs it without changing the policy.)
- **The Microsoft Visual C++ Redistributable (x64) is missing.** The transcription packages need this Microsoft runtime. Many computers already have it, but a new one may not. Get it from <https://aka.ms/vc14/vc_redist.x64.exe> (Microsoft’s official address), install it, and run the install line again. It needs administrator rights, so this installer does not install it for you.
- **The app does not open.** If a message explains why, choose “Yes” in it to reinstall the latest version. If no message appears, run the install line again. Your meetings and settings are kept.
- **Transcription is slow.** Without an NVIDIA card, the CPU does the work, which takes much longer. The app tells you this when transcription starts.
- **Recording does not work.** Run `<program folder>\record.cmd --check` to see what is wrong, or `record.cmd --setup` to be guided step by step.
