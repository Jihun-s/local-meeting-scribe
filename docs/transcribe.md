# Transcription, speakers and term lists

**English** · [한국어](transcribe.ko.md)

Transcription and speaker separation run on your own computer. Minutes are a separate step that uses the model you choose ([minutes.md](minutes.md)).

| Step | Mac | Windows | Model |
|---|---|---|---|
| Find speech | Silero VAD, on the CPU | Silero VAD (part of faster-whisper), on the CPU | Silero VAD, MIT |
| Transcribe | mlx-whisper, on the Apple GPU | faster-whisper, on an NVIDIA GPU or the CPU | Whisper large-v3, about 3.1 GB |
| Separate speakers | WeSpeaker, on the CPU | Same as Mac | WeSpeaker ResNet34, 26.5 MB, CC-BY-4.0 |

Models are downloaded once into `~/.cache/huggingface/hub`. ffmpeg is not needed.

## Run

In the app, open a meeting and click “Transcribe and create minutes”. On the command line (`transcribe.cmd`, `diarize.cmd` and `scribe.cmd` on Windows):

```
./transcribe.sh <file> [--lang ko|ja|en] [--out <folder>] [--diarize] [--speakers N] [--terms <list>] [--minutes] [--no-replace] [--no-vad]
./diarize.sh <recording> [--srt <file>] [--speakers N] [--threshold 0.5]
```

- Results: `<name>.txt` (`[hh:mm:ss] text` on each line), `<name>.srt`, and with `--diarize` also `<name>_speakers.txt`. If a `<name>.txt` or `<name>.srt` that is not exactly what this program wrote is already there (your own notes, or a transcript you corrected), it is not overwritten: it is renamed to `<name>_set-aside.txt` or `.srt`, and you are told.
- `--lang`: if you leave it out, the language is detected from the first 30 seconds of speech.
- `--speakers N`: give the number of people if you know it. The N voice groups that speak most are kept and the rest are joined to the closest one. Without it the number is estimated, and a group with less than 2% of the speaking time is joined to the closest speaker.
- `--minutes`: also make minutes and term suggestions ([minutes.md](minutes.md)).
- `--no-vad`: use it only when quiet voices were left out entirely. Without speech detection, Whisper may invent sentences over long, noisy silences.

## Term lists (`--terms`)

A term list holds the product names and jargon of your meetings. Create it in the app under “Term lists”, or as a text file. `--terms <value>` is looked up in this order:

1. The name of a list: `terms/<value>.txt` in your data folder (`./scribe.sh where` shows it, `./scribe.sh init <folder>` chooses it)
2. A file path
3. Terms separated by commas: `--terms "term 1,term 2"`

One term per line, in UTF-8. Lines higher up matter more. `#` starts a note only at the start of a line or after a space. Separate wrong spellings with `,` or `、`.

```text
Kubernetes = クバネティス, クーベネティス   # after "=": wrong spellings. After "#": a note
ステージング
C#
```

It is used in three ways:

- **Hints.** The correct spellings are given to Whisper from the top until 223 tokens are used up. A term is never cut in the middle. The output shows how many fitted.
- **Replacement.** Wrong spellings after `=` are replaced with the correct one in the results (`.txt`, `.srt`, `_speakers.txt`). Only exact matches are replaced, longest first, and a word in Latin letters is not changed when it is part of another word. `--no-replace` turns this off.
- **Minutes.** The model that writes the minutes is given the correct spellings and your notes after `#`.

```
./scribe.sh terms check <list>                        # what fits as hints, and possible problems
./scribe.sh terms apply --terms <list> <transcript>…  # apply the list to existing transcripts
```

It is better not to list people’s names or document numbers: as hints, they can turn up in places where nobody said them.

## Differences between Mac and Windows

The results have the same format, but the text can differ a little, because the transcription engines are different. Windows uses beam search (it compares several candidates and picks one); the Mac engine does not have it, so names and numbers may be wrong slightly more often on a Mac.
