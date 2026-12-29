# Speaker names

**English** · [한국어](speakers.ko.md)

Speaker separation groups voices as `Speaker A`, `Speaker B` and so on. It does not know who they are. You name a voice once, and when the same voice appears again, the program puts the name there as a **guess**.

In the app, use the “Speakers” tab: listen to a sample and type the name. On the command line (`transcribe.cmd` and `scribe.cmd` on Windows):

```
./transcribe.sh meeting.mov --diarize
./scribe.sh speakers name meeting.mov A=Alice C=Bob
./scribe.sh minutes meeting.mov                      # the names appear in the minutes
```

| Command | What it does |
|---|---|
| `speakers name <file> A=name …` | Confirms names and remembers the voices. `--no-learn` only writes the names |
| `speakers match <file>` | Compares with the remembered voices again (this also happens during speaker separation) |
| `speakers list` | Lists the people remembered |
| `speakers forget <name>` | Deletes that person’s voice |

`<file>` can be the recording, the `.txt`, the `.srt` or the `_speakers.txt`.

## What you see in the results

Names are written only in the first lines of `_speakers.txt`. The lines below keep `Speaker A:`.

```text
# Speaker separation (estimated) — speakers: 3 / source: meeting.mov
# Speaking time: Speaker A 00:12:40, Speaker B 00:08:15, Speaker C 00:03:30
# Names: Speaker A=Alice
# Names (guessed): Speaker B=Bob 0.72
```

- `# Names:` are the names you confirmed.
- `# Names (guessed):` are the names the program put there because the voice is similar. The number is the similarity (closer to 1 is more similar). If a guess is right, confirm it. If it is wrong, confirm the right name.

In minutes, a confirmed name is written as it is, and a guess gets a question mark (`Bob?`). The speaker line at the top of the minutes also shows the voice group: `Alice(Speaker A)`, `Bob?(Speaker B)`.

## How voices are recognized

- Speaker separation writes a voice vector (256 numbers) for each group into `app-data/<name>_speakers.json` in the results folder.
- The vectors of people you confirm are collected in `speakers/voices.json` in your data folder, one for each meeting. Guesses are never remembered.
- A name is guessed only when the similarity is 0.6 or more and at least 0.05 higher than the next person’s. One person gets at most one group in a meeting.

## Limitations

- The threshold was set on a single recording, split in two. The same people scored 0.73–0.97 and different people at most 0.54. A recording from another day or with another microphone is harder, and this has not been measured.
- If speaker separation itself is wrong, the names are wrong too.
- People who speak only briefly are often not recognized.
- Where it matters who said something, check the recording.

## Treat voices as personal data

A voice vector can identify a person, so treat it as personal data.

- To share term lists, give only the `terms/` folder of your data folder: `speakers/voices.json` holds the voices, and `projects.json` the names of your projects.
- Before you send someone a meeting folder, leave out `app-data/<name>_speakers.json`.
- `speakers forget` deletes a voice.
- When you tell people that you are recording, tell them that voice data is kept too.

On a Mac, other accounts on the same computer cannot read the `speakers/` folder. If `voices.json` is damaged, the app goes on without the remembered voices, and the next time you confirm a name it keeps the damaged file as `voices.damaged.json` in the same folder and starts a new one. `speakers forget` does not change that copy: delete it when you no longer need it.
