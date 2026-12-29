# Minutes and models

**English** · [한국어](minutes.ko.md)

This step turns a transcript into minutes and term suggestions. It uses a large language model (LLM), and you choose which one. Without a model, transcription, speaker separation and term replacement still work.

In the app, choose the model under Settings → “Model connections”. On the command line (`scribe.cmd` and `transcribe.cmd` on Windows):

```
./scribe.sh minutes <file> [--terms <name>] [--lang ko|ja|en] [--model <model>] [--out <folder>]
./transcribe.sh <file> --diarize --terms <name> --minutes     # from the recording to the minutes in one go
```

`<file>` can be the recording or a transcript (`.txt`, `_speakers.txt`). Results go next to the transcript.

| File | Contents |
|---|---|
| `<name>_minutes.md` | Summary, topics in order, decisions, action items, open questions, notes on terms. Every item has a `[hh:mm:ss]` time |
| `<name>_term-suggestions.txt` | Candidates for your term list. See [Term suggestions](#term-suggestions) |

- The transcript is never changed.
- Minutes are written in the language most of the transcript is in: Korean, Japanese or English. A meeting in any other language gets English minutes. You can also choose one of the three yourself, with `--lang` or in the settings.
- A speaker is written as a voice group (Speaker A, B, …), as a name once you confirm it, or as `name?` when it was guessed from the voice ([speakers.md](speakers.md)).
- Minutes are a draft. Use the times to check numbers, names and decisions against the recording.
- You can correct the `.md` file by hand. It is rewritten when you name a speaker or accept a term suggestion in the app and that changes the minutes, or when you create the minutes again. If you had corrected it, your version is first kept next to it as `<name>_minutes.edited.md` (the next one as `.edited.2.md`, …), and the program tells you so. The new file does not contain your corrections.

## Choosing a model

| Choice in the app | `provider` | What it uses | Where the text is processed |
|---|---|---|---|
| None | `none` (default) | No model | – |
| Ollama | `ollama` | [Ollama](https://ollama.com/) on this computer | On this computer |
| OpenAI-compatible server | `openai` | A server such as LM Studio or llama.cpp, or another address that is called the same way | On the server at that address |
| Claude | `claude` | The Claude command-line tool installed and signed in on this computer | Anthropic’s servers, under the account signed in there |
| Codex | `codex` | The Codex command-line tool installed and signed in on this computer | OpenAI’s servers, under the account signed in there |
| A service with an API key | `openai-api`, `claude-api`, `gemini-api`, `grok-api` | The company’s API, with a key you created there | That company’s servers |
| Command (settings file only) | `command` | Any command. It gets the prompt on standard input and answers on standard output | Depends on that command |

### What “Model” and “Address” mean

An AI program can run as a small server that waits for questions at an address, just as a web page has one. The app sends the text to the **address** and names the **model** that should answer.

- **Ollama**: leave the address blank. The app already knows it (`http://127.0.0.1:11434`) and lists the models you downloaded. Ollama’s cloud models (names ending in `-cloud` or `:cloud`) are not listed: they run on Ollama’s servers, so the meeting content passes through them. To use one anyway, write its name and `allow_remote = true` in the settings file.
- **LM Studio, llama.cpp and similar**: start the server in that program, then, in the app, enter the address it shows (for example `http://127.0.0.1:1234/v1`) and the name of the model you loaded.
- `127.0.0.1` means “this computer”. For any other address, the app asks you to confirm that the meeting content passes through that server (in the settings file: `allow_remote = true`).

“Connect” saves your choice and sends one short test sentence to check that an answer comes back.

### Local model (Ollama)

This is the recommended way. Install Ollama, then in the app choose Ollama and click the button that downloads the recommended model. On the command line:

```
brew install ollama            # Windows, Linux: see ollama.com
ollama serve                   # start the server
./scribe.sh brain setup        # download the recommended model (gemma4:12b, about 8 GB), save the setting, test it
./scribe.sh brain check        # test the connection again later
```

For another model, use `./scribe.sh brain setup --model <model>`. To see which one suits your computer, read [local-llm.md](local-llm.md).

### OpenAI-compatible server

```toml
[brain]
provider = "openai"
base_url = "http://127.0.0.1:1234/v1"
model = "name of the model loaded in the server"
```

Set the context length in the server to 8,000 tokens or more. If the server needs an API key, enter it in the app; it is kept for that address only and sent only over `https` (or to this computer).

### Claude and Codex

You can use these too, but a local model is recommended. If you use an external AI instead of a local LLM, the meeting content passes through that server. Using them needs an internet connection and counts against your account’s usage. First check that your organization’s rules allow it for meeting content.

- This choice needs no API key, and the program does not read your login. It runs the company’s own command-line tool, unmodified, and that tool uses its own sign-in.
- Check that the terms of your plan allow this use. Both companies recommend API keys for automated use; see the next section.
- Sign in once in a terminal: `claude auth login` or `codex login`. On a Mac, signing in to the desktop app is not enough. On Windows, a tool that came with the desktop app is found too.
- A sign-in can expire. If the connection fails later, sign in again.
- A transcript contains what other people said, so both tools are called without the means to act on it, even if a sentence in it looks like an instruction. Claude is called with its tools turned off. Codex is called with its shell, web search, connected apps and plugins turned off, in a read-only sandbox, in an empty folder, and without your Codex settings or history. A Codex version whose shell cannot be turned off is not used. The exact call is fixed in `scribe/vendors.py`.

### Services that need an API key

In Settings → “Model connections”, choose “A service with an API key”.

1. Choose the service and open the link for creating a key. Create a key and copy it.
2. Paste it, choose a model and click “Connect”. One short test sentence is sent. The key is saved only if an answer comes back.
3. From then on, the service appears where you choose the minutes model and the translation model.

| Service | Create a key | Models offered first |
|---|---|---|
| OpenAI API | [platform.openai.com](https://platform.openai.com/api-keys) | `gpt-6.2-sol` (default), `gpt-6.3-astra`, `gpt-6.1-terra`, `gpt-6-luna` |
| Claude API | [platform.claude.com](https://platform.claude.com/keys/api-keys) | `claude-sonnet-5-6` (default), `claude-opus-5-6`, `claude-haiku-5-5` |
| Gemini API | [aistudio.google.com](https://aistudio.google.com/apikey) | `gemini-3.8-flash` (default), `gemini-helium`, `gemini-3.5-flash-lite` |
| Grok API | [console.x.ai](https://console.x.ai) | `grok-4.7` (default), `grok-4.3` |

- When you connect, the app also asks the service which models your key can use and offers those. You can type any other model name.
- **Cost**: the service bills you for what you use. A monthly subscription such as ChatGPT or Claude does not cover API use.
- **Where the key is kept**: Windows Credential Manager or the macOS Keychain, under `local-meeting-scribe`. It is never written to a settings file or a log, and the app’s screen is only told that one is saved. “Disconnect” deletes it. Uninstalling the app does not, so disconnect first or delete it from Credential Manager or Keychain yourself.
- **What is sent**: for minutes, the transcribed text, the speakers’ names, the term list you chose (the correct spellings and your notes after `#`) and the instructions. For a translation, the lines to translate and the instructions. Audio and video are never sent. OpenAI and Grok are asked not to store the answers. Each company still has its own rules on how long it keeps requests.
- **Gemini’s free tier**: Google may use what you enter to improve its products, and people may review it. For meetings, use a key on the paid tier.
- The connections follow each company’s official documentation as of December 2026. They were tested with a stand-in server and with invalid keys, not with a real paid key. If something does not work, please open an issue with the message you see.

For a service that is not listed, choose “OpenAI-compatible server” if it offers such an address, or write a command in the settings file that calls it for you:

```toml
[brain]
provider = "command"
command = ["your-command", "its-option"]
```

### All settings

```toml
[brain]                     # machine.toml of this computer (./scribe.sh where shows its place)
provider = "ollama"         # none | ollama | openai | command | claude | codex | openai-api | claude-api | gemini-api | grok-api
model = "gemma4:12b"        # claude: haiku | sonnet | opus / claude, codex, *-api: blank for the default
base_url = ""               # ollama: http://127.0.0.1:11434 if blank / openai: required
num_ctx = 8192              # ollama: context length in tokens
think = false               # ollama: let a thinking model think (slower)
max_tokens = 3000           # longest single answer, in tokens
options = { }               # extra values added to the request (ollama, openai)
command = []                # for provider = "command"
allow_remote = false        # allow an address other than this computer
timeout = 600               # seconds for one request

[minutes]                   # config.toml in the data folder (machine.toml wins)
language = "same"           # same as the transcript | ko | ja | en
chunk_chars = 3000          # how much transcript the model gets at a time, in characters
```

The `config.toml` in the data folder can set only `[minutes]`. Everything else is read only from the `machine.toml` of this computer, so a data folder you copied or received cannot choose a model, an address or a command.

## How the minutes are made

1. The transcript is cut into pieces of about 3,000 characters.
2. For each piece, the model lists topics, decisions, action items, open questions and terms that look wrong.
3. The program checks the list: times must exist in that piece, and suggestions about words that are not in the transcript are dropped. If an answer cannot be read or comes too late, the program asks once more. If that fails too, the stretch is listed at the end of the minutes as not processed, and the rest continues.
4. The program puts everything together, and the model writes the title and the summary.

The model only ever sees a small piece, so a small local model can handle a long meeting.

## Term suggestions

Each time minutes are made, the model suggests terms and you decide. In the app, use the “Term suggestions” tab. In the file:

```text
Kubernetes = クバネティス   # 3 times, first at [00:10:06] “…クバネティスの設定は…”
- ステージング   # new term, 5 times, first at [00:02:11] “…”
```

- Leave a line as it is to accept it, put `-` in front to reject it, or delete it to skip it this time.
- `correct spelling = spelling in the transcript` corrects a word. A line without `=` is a new term.
- The counts, times and examples are found in the transcript by the program, not claimed by the model.

```
./scribe.sh terms accept --terms <list> <name>_term-suggestions.txt     # add what you left to the term list
./scribe.sh terms apply  --terms <list> <transcript>…          # apply the list to existing transcripts
```

Rejected lines are kept in `<list>.rejected.txt` and are not suggested again.
