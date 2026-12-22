# MaRobo's brain on the Mac mini

MaRobo's Pi is too slow to understand speech and to run a good language model at the same time. Both run on the Mac mini at home, which is always on. Nothing goes to the internet.

```
talk button -> Pi records -> Mac mini: speech to text (Whisper) -> language model (Ollama)
               Pi speaks (Piper) and moves <- what to say, what to do <-'
```

| File | Content |
|---|---|
| `brain.py` | The one door from the home network. Asks Whisper and Ollama, which both listen on the Mac mini only |
| `charakter.md` | Who MaRobo is, in German. Change it together with her. It is read again for every question |
| `install.sh` | Sets everything up on the Mac mini, starts it at login |
| `try_models.py` | Asks every installed language model the same 18 questions and counts |
| `tests/test_brain.py` | Checks, without Whisper and Ollama |

## Install

On the Mac mini, in a copy of this repository. Needs Homebrew and a running [Ollama](https://ollama.com).

```
./brain/install.sh
```

It installs `whisper-cpp` with Homebrew, downloads the Whisper model (574 MB, checked against its checksum) and a language model, makes a token, and starts two services. At the end it prints one line that hands address and token to the Pi. Then restart the bridge: `ssh marobo 'sudo systemctl restart marobo-bridge'`.

`./brain/install.sh --remove` stops and removes the services.

## Which language model

`install.sh` takes `gemma4:e4b` (6.6 GB) from 24 GB of memory up, else `gemma4:e2b` (4.6 GB). To choose another one: `./brain/install.sh --model <name>`. The model stays in memory for two hours after the last question. That matters if the Mac mini has other heavy work.

Compare models on the machine itself:

```
python3 brain/try_models.py --answers
```

Result of 22 December 2026, on a computer with two processor cores and no graphics chip, so the times say nothing about the Mac mini. "Right": the action a question asks for was chosen, of 11. "Unasked": an action nobody asked for, of 18.

| Model | Right | Unasked | Impression |
|---|---|---|---|
| `gemma4:e4b` | 10 | 1 | Better answers. Says when it does not know something |
| `gemma4:e2b` | 10 | 2 | Good enough, sometimes explains wrongly |

Both understood two sentences written in Swiss German. A child's spoken Swiss German has not been tried.

## What keeps it safe

- **The model picks from a list.** With each question the Pi sends what MaRobo can do right now, for example `schau:links`. Ollama gets this list as a grammar, so nothing else can come out. How far, how fast and how long is fixed on the robot.
- **"Stopp" does not need the model.** A short sentence with stopp, halt or hör auf ends everything at once, also when the model is slow or missing.
- **Fixed rules** stand in `brain.py` (`REGELN`), apart from the character: short sentences, no secrets from the parents, get Mama or Papa when something hurts. They guide the model. They are not a guarantee, so stay near when she talks to him.
- **Nothing is kept.** No sound and no text is written anywhere. The log has times and lengths. `--verbose` shows the words, for finding a mistake.
- **The door has a token.** The connection itself is not encrypted: it relies on the home Wi-Fi. Do not forward port 8090 to the internet.

## When something does not work

The page `voice.html` on the Pi lists what is missing under "For adults". On the Mac mini:

| What | Command |
|---|---|
| Is everything there? | `curl -H "Authorization: Bearer $(cat ~/.marobo/token)" http://127.0.0.1:8090/health` |
| Logs | `tail ~/.marobo/log/brain.log ~/.marobo/log/whisper.log` |
| Restart | `launchctl kickstart -k gui/$(id -u)/co.vonallmen.marobo.brain` |

The services start when you log in, not when the Mac mini boots to the login screen.

MIT licence, written from scratch for this project. Whisper and whisper.cpp are MIT. Ollama is MIT. The language model has its own licence, shown by `ollama show <name> --license`.
