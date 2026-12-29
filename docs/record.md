# Recording

**English** · [한국어](record.ko.md)

Recording is done on your own computer, not with the meeting tool’s recording feature, so it works even when someone else hosts the meeting. It uses only what the system provides (Mac: ScreenCaptureKit; Windows: WASAPI and GDI) and installs no drivers or virtual audio devices.

> **The other participants are not notified.** Tell them at the start of the meeting that you are recording. If another company takes part, check first that recording is allowed.

In the app, use “Record audio only…” or “With screen…” ([app.md](app.md)). On the command line (`record.cmd` on Windows):

```
./record.sh --setup              # once: guides you through permissions and makes a test recording
./record.sh                      # audio only
./record.sh --video              # screen + audio
./record.sh --name "Weekly"      # add a title to the file name
./record.sh --check              # only show the state of the permissions
./record.sh --then minutes --terms proj   # then transcribe, separate speakers and make minutes
```

- **Stop with Ctrl-C.** It shows the length, size and tracks, and the next command to run.
- File: `<folder>/<YYYY-MM>/<name>/<name>.mov`, where `<name>` is `<YYYY-MM-DD HHmmss>[ <title>]`. The transcript and minutes go into the same folder. With `--out`, or when a meeting library is set, the file goes straight into `<folder>`. All the names: [Folders and file names](app.md#folders-and-file-names).
- Folder: `--out <folder>`, or `[recording] dir` in `machine.toml`, or the default (Mac: `~/Movies/meeting-scribe`, Windows: `%USERPROFILE%\Videos\meeting-scribe`).
- Other options: `--no-mic` (do not record your microphone), `--seconds N` (stop after N seconds). The microphone is the system’s default input when you start.
- If you close the terminal window, the recording so far is still finished and saved.

Recordings are large and contain the whole meeting, so keep them in a folder on this computer and not in a synced one.

## From recording to minutes in one go

| `--then` | What follows the recording |
|---|---|
| `none` (default) | Nothing. It shows the next command |
| `transcribe` | Transcription and speaker separation |
| `minutes` | The same, plus minutes and term suggestions. Needs a model ([minutes.md](minutes.md)) |

You can add `--terms <list>`, `--lang <language>` and `--speakers <number>`. To avoid typing them each time, write them in `machine.toml`:

```toml
[recording]
dir = "~/Movies/meeting-scribe"
then = "minutes"
terms = "proj"
```

If a later step fails, the recording is still there.

## What is recorded

| Track | Contents | Format |
|---|---|---|
| Audio 1 | What your computer plays (the other participants) | AAC 48 kHz mono, 64 kbps |
| Audio 2 | Your microphone | AAC, one or two channels, 64 kbps each |
| Screen (`--video`) | The main display, up to 1920 pixels wide, 5 frames per second | H.264, about 800 kbps |

- One hour takes about 60 MB for audio only (about 90 MB with a two-channel microphone) and about 400 MB with the screen.
- The two audio tracks are kept separate, and transcription reads both. Most players play only the first track. To hear your own voice, choose the second one, for example in VLC.
- The file is written every 10 seconds, so if the program or the power fails, what was recorded until then remains.
- The microphone stays the one you started with, unless you switch it on the recording card in the app. If it is disconnected, its track is filled with silence until it comes back, and computer audio continues.

## One window or one app

`--video` records the whole main display. To record one window, one app or another display, use “With screen…” in the app.

| Choice | What is captured |
|---|---|
| One window | Only that window, even when others cover it. Notifications are not captured. While the window is minimized (on a Mac also while it is hidden, on another desktop or behind a full-screen app), the picture stops; it continues when the window is back. To keep the window out of the way, cover it with another window instead of minimizing it |
| One app (Mac only) | All windows of that app |
| Entire screen | Everything visible on that display |

- **Mac**: you can also record the audio of one app only. Audio cannot be split by window: if you choose a browser, its other tabs are heard too.
- **Windows**: everything played on the speaker you choose is recorded (the default speaker, unless you choose another in the app).

## Permissions

**Mac.** On macOS, you have to turn on the permission yourself for every program that records the screen or audio. `./record.sh --setup` and the “Recording setup” screen in the app guide you through it.

| Step | What to do |
|---|---|
| 1. Screen & System Audio Recording | Turn on the app named in the instructions. This is needed for audio only, too |
| 2. Microphone | Click “Allow” when macOS asks. If you refused before, it opens the settings. You can skip it and record without a microphone |
| 3. Test recording, 5 seconds | It plays a sound, records, and tells you which tracks have sound. The test file is deleted |

The permission belongs to **the app that runs the command** (Terminal, iTerm, or Meeting Scribe itself), so each one needs it once. If macOS quits the app and reopens it in step 1, run the same command once more.

**Windows.** There are no permissions to turn on, but the microphone may be blocked under Settings → Privacy & security → Microphone.

## Troubleshooting

Command-line messages are in Korean. These are the common ones.

- `담지 못한 트랙: mic` (track not recorded: mic): there is no microphone permission or no input device. Run `--setup`. On a Mac, `--check` also shows the microphone in use.
- `[마이크] … 연결이 끊겼습니다` (microphone disconnected): reconnect it and recording picks up again.
- `소리가 한 번도 들어오지 않아 파일을 만들지 않았습니다` (no sound came in, so no file was made): you stopped immediately, or audio is not allowed. Run `--setup`.
- `녹화 도구가 비정상 종료했습니다` (the recording tool ended unexpectedly): what was recorded until then may be at the path it shows.
- `[녹화 중단] …` (recording interrupted): the reason follows, for example a full disk. What was recorded until then is saved.
- `놓친 샘플 N개` (N samples missed): the disk or CPU was too busy, so some audio was not recorded. If the number is large, close other programs.
- If a message says the recording tool is missing, install the program again.
