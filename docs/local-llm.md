# Choosing a local model

**English** · [한국어](local-llm.ko.md)

This page helps you choose a local model for writing the minutes. How to set one up is in [minutes.md](minutes.md).

## Recommendation

| Computer | Model | Memory while running |
|---|---|---|
| Apple Silicon, 24 GB or more | `gemma4:12b` | 9.0 GB |
| Apple Silicon, 16 GB | `qwen3.5:4b` | 5.4 GB (**not tried on a 16 GB Mac**) |
| Windows, NVIDIA with 16 GB | `gemma4:12b` | about 9.3 GB of graphics memory |
| Windows, NVIDIA with 8 GB | `qwen3.5:4b` | about 4.1 GB of graphics memory (**not tried on an 8 GB card**) |

With `qwen3.5:4b` the minutes were usable, but its term suggestions were not reliable.

```
ollama pull gemma4:12b
```

## What was measured

The comparison used one recording of about 40 minutes, in Japanese. “Facts found” counts how many of 10 numbers, deadlines and owners chosen beforehand appear in the minutes. “Known errors” counts how many of 6 known transcription errors were found.

**Mac mini M4, 24 GB** (one run each)

| Model | Download | Memory | Time | Facts found (10) | Known errors (6) |
|---|---|---|---|---|---|
| `gemma4:12b` | 7.7 GB | 9.0 GB | 5 min 11 s | 10 | 4 |
| `qwen3.5:9b` | 7.6 GB | 7.9 GB | 5 min 24 s | 9 | 0 |
| `qwen3.5:4b` | 4.0 GB | 5.4 GB | 5 min 16 s | 9 | 0 |
| `qwen3:14b` | 9.3 GB | 9.2 GB | 16 min 43 s | 7 | 1 |

The Mac table was measured with an earlier prompt. With the current one, `gemma4:12b` again found all 10 facts and 2 of the known errors.

**Windows, RTX 5080, 16 GB** (two runs each, with the current prompt)

| Model | Graphics memory | Time | Facts found (10) | Known errors (6) |
|---|---|---|---|---|
| `gemma4:12b` | 9.3 GB | 28 s, 32 s | 10, 10 | 1, 2 |
| `qwen3.5:4b` | 4.1 GB | 67 s, 43 s | 10, 8 | 0, 1 |

If `gemma4:12b` is still loaded when transcription starts, both fit in 16 GB, but only just (a peak of 15.6 GB).

These are small samples (one recording, one language, one or two runs), so treat the numbers as a rough guide. Korean and English meetings, longer meetings, and computers without a graphics card were not measured.

## Things to know

- **Term suggestions always contain some mistakes**, with every model. Read them before accepting. The program drops the obvious ones: words that are not in the transcript, rewrites of whole sentences, and terms you already have or have rejected.
- **An answer sometimes never ends.** A model that is forced to answer in a fixed format can start producing nothing but blank space. The program cuts an answer at 3,000 tokens and asks once more.

## Try another model

On Windows, use `scribe.cmd` instead of `./scribe.sh`.

```
ollama pull <model>
./scribe.sh brain check --model <model>
./scribe.sh minutes <transcript.txt> --terms <list> --model <model> --out <folder for comparison>
ollama ps          # memory while running
```

`--model` changes the model for this run only.
