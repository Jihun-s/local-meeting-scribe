# Using the app

**English** · [한국어](app.ko.md)

The app shows a page served only on your own computer, in its own window. Mac: “Meeting Scribe” in Spotlight or your Applications folder. Windows: “Meeting Scribe” in the Start menu.

You can also use it in a browser, from the program folder (`scribe.cmd` on Windows). Stop it with Ctrl-C.

```
./scribe.sh app                     start it and open the browser
./scribe.sh app --no-browser        only print the address
./scribe.sh app --library <folder>  one more folder to look for meetings in (can be repeated)
```

In a narrow window (under 860 px wide) the left column folds away; “Menu” at the top left opens it. While recording, the bar at the top shows the time and any warning.

## Record

“Record audio only…” and “With screen…” at the top left both open “New recording”. Choose what to capture, a title, what happens when the recording ends, a term list and a microphone, then click “Start recording”.

- **What to capture on screen**: one window, one app (Mac only), or an entire screen. Windows that look like meetings are marked “Suggested”. The app never chooses for you or starts by itself. When you choose one, its place flashes blue on your real screen.
- **Audio**: everything your computer plays. On a Mac you can choose the audio of one app instead. It is captured separately from the screen, so it continues if you minimize the window (the picture waits until the window is back, and the recording card says so). If the window being recorded closes, the recording ends and is saved after 30 seconds, unless you click “Keep recording sound”.
- **Microphone**: choose which one to record. If it is unplugged, its track is filled with silence, and recording picks up again when you plug it back in. If another microphone picks up clearly more sound, the app tells you. It never switches by itself: to switch while recording, click the microphone’s name on the recording card.
- **While recording**, you see the time and a level for each track. Click the speaker or microphone icon to turn that track off and on. A track that is off is recorded as silence. If no computer audio comes in for 30 seconds, the app warns you.
- **Sound check**: before you start, listen to the microphone and play a test sound. On Windows you also choose which speaker to record here.

If recording is not allowed yet, the “Recording setup” screen opens first and guides you through it. On a Mac, macOS gives the permission to “Meeting Scribe”; a permission you gave to a terminal does not count for the app.

## Import a recording

“Import file…” opens the file chooser of your system. The file is used where it is: it is not copied, and nothing is written to its folder. Turn on “Move to the recording folder” to move the file into its own folder in the recording folder instead (straight into the recording folder if you have set a meeting library). It is then no longer in its original place; if it cannot be moved, it stays where it was. To move a file you already use in place, turn this on and import the same file again.

A file you drag onto the window is copied into its own folder in the recording folder, because the page cannot see where a dragged file came from.

## Transcribe and create minutes

Open a meeting and click “Transcribe and create minutes”. You can set a term list, the language and the number of speakers. Jobs run one at a time, with progress, and can be cancelled. Without a model for the minutes, click “Transcribe only”; you can create the minutes later.

- **Minutes** show which model wrote them. “Create minutes again” can use another model just once. The previous version is kept as `<name>_minutes.previous.md`. If you corrected the file by hand, your version is never lost when the app writes the minutes anew: it is kept as `<name>_minutes.edited.md` ([minutes.md](minutes.md)).
- **Transcript**: click a time to listen from there. The current line is marked while it plays. “Show screen” opens the video if there is one. The first time you play a meeting, the app makes a small copy of its audio in the [app’s cache](#the-apps-cache).
- **Speakers**: listen to a sample of each voice and type the name. The voice is remembered in your data folder and used to guess names in later meetings ([speakers.md](speakers.md)). Names in the minutes change too.
- **Term suggestions**: accept or reject what the model suggests. What you accept is applied to this meeting straight away.
- **Translation**: choose Korean, Japanese, English or Simplified Chinese on the right of the tabs, then click “Start translation”. The minutes are shown in that language, and each line of the transcript gets its translation underneath. Your files are not changed; translations are kept in the [app’s cache](#the-apps-cache). When the minutes are fully translated, “Save as .md file” writes them next to the minutes as `<name>_minutes.<language>.md`. You can choose a different model for translation; Claude, Codex and the API services appear there after you connect them in Settings.

## Organize meetings

Group meetings into projects and pin the ones you use most. Projects are only labels: no files are moved. The `⋯` next to a meeting, or a right-click, opens its menu. “Open folder” shows the meeting’s files in Explorer or Finder. “Delete meeting” moves the results to the Trash (Recycle Bin on Windows) and asks whether to move the original recording too.

## Settings

- **Model connections**: which model writes the minutes ([minutes.md](minutes.md)). If you use an external AI instead of a local LLM, the meeting content passes through that server.
- **Storage locations**: the data folder, the meeting library and the recording folder.
- **Default behavior**: what happens when a recording ends, the term list, and whether to stop Ollama when you quit.
- **Term lists** (bottom left): edit them as a table or as text ([transcribe.md](transcribe.md)).
- **Language**: the box at the top right. The app opens in your system language if it is English, Korean, Japanese or Chinese, and in English otherwise. Your choice is remembered on this computer. Still Korean only: the installer and uninstaller, the menu bar / notification area menu, the update window, the title of the file chooser, command-line messages and command output shown in the app.

## Closing and quitting

Closing the window does not stop a recording: the app stays in the menu bar (Mac) or the notification area (Windows). The menu there also starts an audio-only recording straight away: 「소리만 녹음 시작」 (Mac), 「녹화 시작 (소리만)」 (Windows). When you quit, it asks first if something is running, and finishes the recording file. If the app started Ollama, it asks whether to stop that too.

Shortcuts on a Mac: Cmd-0 opens the window, Cmd-R reloads the page, Cmd-W closes the window, Cmd-Q quits.

## Where meetings are found and results are kept

| Order | Folder | Setting (`machine.toml` of this computer) |
|---|---|---|
| 1 | Meeting library | `[library] dir` (skipped if empty) |
| 2 | Recording folder | `[recording] dir` |
| 3 | More folders to search | `[recording] search = ["…", "…"]` |
| 4 | Files imported where they are | `recordings.json` in the settings folder (written by the app) |
| 5 | Folders given with `--library` | Command line |

- Folders are searched two levels deep. Files with the same name (`<name>.srt`, `<name>_speakers.txt`, `<name>_minutes.md`, …) are one meeting.
- Each meeting has its own folder: in the meeting library, or in the recording folder if you have not set a library. See [Folders and file names](#folders-and-file-names).
- If the recording is not on this computer, you can read the results but not play or transcribe them.
- Meetings outside the monthly folders, for example files you put there yourself, work too. If there are any, “Tidy up meeting folders” appears under Settings → Storage locations. Loose files of meetings and whole meeting folders are moved, the app’s own files go into `app-data`, other files stay, and nothing is overwritten.
- The library may be a synced folder, since it holds only text. Keep the recording folder on this computer.
- There is no database. If you move or delete files, the list follows.
- A file imported where it is on an external disk leaves the list while the disk is not connected and comes back when it is.
- If a line in `machine.toml` cannot be read, only that line is skipped (if it is a `[table]` name, the lines under it too). `./scribe.sh where` tells you which ones.

To move a location:

```
./scribe.sh locations                          where data, library and recording are now
./scribe.sh locations move library <folder>    move the meetings and use the new place
./scribe.sh locations use recording <folder>   use the new place and leave the contents where they are
```

- You can do the same in the app, under Settings → Storage locations. It is not possible while a recording or a job is running.
- **Only what belongs to the app is moved**, so a shared folder such as Desktop or Documents keeps your other files. You are told how many files stayed.
  - Recording folder and library: recordings named `<YYYY-MM-DD HHmmss>…`, meetings with results, and everything inside a meeting’s own folder. A recording that could be any video or audio file (another name, no folder of its own, no results yet) stays, unless the folder is the app’s default recording folder. If meetings or recordings stay, the app keeps searching the old folder.
  - Data folder: everything in it if it holds nothing but the app’s data or is named `meeting-scribe-data`, otherwise only the app’s files. A library or recording folder inside it moves along in the first case, and the settings follow.
  - Anything that contains links (an app, for example) stays whole.
- You cannot move out of your home folder or the top of a disk. Use `use` there and move the meeting folders yourself.
- Moving checks that everything arrived before it removes the originals. If it is interrupted, run it again to continue.
- Nothing is overwritten. If the new place has a file with the same name but different contents, nothing is moved and you see the names.
- After `use recording`, recordings in the old folder still appear in the app.

## Folders and file names

```
<recording folder>/
  2026-12/                                    one folder per month
    2026-12-10 093000 Weekly meeting/         one folder per meeting
      2026-12-10 093000 Weekly meeting.mov
      2026-12-10 093000 Weekly meeting.txt    … and the other results
      app-data/                               files only the app reads
```

If you set a meeting library, the results use the same folders inside the library, and recordings lie directly in the recording folder. A recording made with `--out` goes straight into the folder you gave.

- **Order**: sorting by name is sorting by date. The month comes from the date at the start of the name. A file without a date goes by the day you dragged it in, or, if it is used where it is or moved in, by the day it was saved.
- **Name of a recording**: `<YYYY-MM-DD HHmmss>[ <title>]`, with the title you typed before starting (up to 80 characters; characters that file names cannot contain become spaces). An imported file keeps its own name.
- **Very long names**: the name appears twice, in the folder and in the file. If the path would be longer than the system allows, no folder is made and the files go directly into the recording folder (or the library). A Mac counts each Korean letter separately, so this can start at about 50 Korean characters, and a title made only of syllables with a final consonant is cut at 71.
- **One name is one meeting.** Files with the same name belong together, and capital letters make no difference. If you drag or move in a different recording whose name is taken, it gets a number: `<name> (2)`. If the size is the same too, the contents are compared, and only a recording that is really the same is not stored twice. A file used where it is cannot be renamed, so the app asks you to rename it or drag it in.
- **The endings are in English in every app language** (see the tables below), so a folder can be shared between computers.
- **Titles you change later, projects and pins** are written to `<name>_info.json`. They never rename or move files: a move would disturb open files and make a synced folder upload everything again. To get from a title or project to its files, click “Open folder” in the app.

| Ending after the name | Contents |
|---|---|
| `.mov` (or the type of the imported file) | Recording |
| `.txt`, `.srt` | Transcript, with a time on every line |
| `_speakers.txt` | Transcript by speaker |
| `_minutes.md` | Minutes |
| `_minutes.previous.md` | The minutes before you last created them again |
| `_minutes.edited.md` (`.edited.2.md`, …) | Minutes you had corrected by hand, kept before the app wrote them anew |
| `_minutes.<ko, en, ja or zh>.md` | A translation of the minutes you saved |
| `_term-suggestions.txt` | Suggested terms |
| `_set-aside.txt`, `_set-aside.srt` | Not a result: a file that already had the name of the transcript. It was renamed instead of overwritten. The app does not count it as part of the meeting and does not delete it |

Files only the app reads are in `app-data/` inside the folder of the meeting. If you delete them, you lose what is listed here.

| In `app-data/` | Contents |
|---|---|
| `_info.json` | Title, project, pin, the language and term list used, and the last run |
| `_speakers.json` | The voices of this meeting. They can identify people, so leave this out when you send a meeting folder to someone |
| `_minutes.json` | The structure of the minutes, used to rewrite them when you change a speaker’s name or accept a term, and to notice that you corrected them by hand |

## The app’s cache

| | |
|---|---|
| Mac | `~/Library/Caches/local-meeting-scribe` |
| Windows | `%LOCALAPPDATA%\local-meeting-scribe\Cache` |

- It holds the audio copies for playback, your translations and the model names of connected services; on Windows also the app window’s data (WebView2) and a log. Nothing of it goes into the data folder or the meeting library.
- You can delete it while the app is closed. Audio copies are made again when needed; translations have to be done again.
- “Delete meeting” also deletes the translations, and the audio copy if you delete the original recording too. If you delete a recording outside the app, its copy is removed the next time the app opens.

## Security

- The server listens on `127.0.0.1` only. Other devices cannot reach it.
- It makes a new key every time it starts. You enter through an address with that key, and a cookie takes over from there. Do not send that address to anyone.
- Requests with another `Host` or `Origin` are refused.
- The page loads nothing from the internet (`Content-Security-Policy`). On Windows the app window is drawn by Microsoft Edge WebView2, a Microsoft component that may contact Microsoft on its own, for example to update itself.
- An API key is kept only in the computer’s password store (Windows Credential Manager, macOS Keychain). The page never gets it back, and it is sent only over `https` or to a server on this computer.
- A command to run cannot be entered on the page.
- The `config.toml` in the data folder can change only settings for the minutes. A folder you sync or receive from someone cannot set a command or a server address.
- An address other than this computer is saved only after you tick the box saying that the meeting content passes through that server.
