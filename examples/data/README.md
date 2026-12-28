# Your data folder

Meeting Scribe reads your own data from this folder: term lists, remembered voices and shared settings. Keep it apart from the program, and do not publish it.

| Here | Contents |
|---|---|
| `terms/<name>.txt` | A term list. Use it with `--terms <name>` |
| `terms/<name>.rejected.txt` | Term suggestions you rejected. The program writes it so that they are not suggested again |
| `speakers/voices.json` | Voice vectors of the people whose names you confirmed. The program writes it |
| `projects.json` | The names of the projects you made in the app. The program writes it |
| `meeting_apps.toml` | Optional. Your own rules for which windows look like meetings |
| `config.toml` | Minutes settings shared by your computers. Only `[minutes]` is read from it |

On Windows, use `scribe.cmd` where this page says `scribe.sh`.

## Term lists

```text
# Lines higher up matter more. Only the first 223 tokens are given to Whisper as hints.
Kubernetes = クバネティス, クーベネティス   # after "=": wrong spellings. After "#": a note
ステージング
```

- One term per line. The part after `=` is optional.
- Check a list with `scribe.sh terms check <name>`.
- After you add wrong spellings, `scribe.sh terms apply --terms <name> <transcript>` applies them to existing transcripts.
- It is better not to list people’s names or reference numbers: as hints, they can turn up in places where nobody said them.
- You do not have to write everything yourself. When minutes are made, candidates are written to `<name>_term-suggestions.txt`, and `scribe.sh terms accept --terms <list> <that file>` adds the ones you accept.

## Moving to another computer

Copy or sync the whole folder, then tell the other computer where it is: `scribe.sh init <this folder>`. Do not keep large files such as recordings here.

The model, its address and the folders of each computer are not in this folder. They are in that computer’s `machine.toml` (`scribe.sh where` shows its place), and nothing in this folder can change them.

To share term lists with someone, give them only the `terms/` folder. `speakers/voices.json` can identify people, and `projects.json` holds the names of your projects, which may be your customers’ names.
