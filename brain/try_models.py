#!/usr/bin/env python3
"""Which language model suits MaRobo on this computer? Asks each one the same questions.

    python3 brain/try_models.py                       every model that Ollama has here
    python3 brain/try_models.py gemma4:e4b qwen3:8b   only these

For each question it is known which action is right. The table shows how often the model
picked it, how often it did something nobody asked for, and how long an answer took. Read
the answers as well (--answers): whether the German is good is not something this counts.

MIT licence, written from scratch for this project.
"""
import argparse
import json
import statistics
import time
import urllib.request

from brain import Brain, Trouble, HERE

CAN = [
    ("gesicht:traurig", "zeigt ihr Gesicht 'traurig'"), ("gesicht:froh", "zeigt ihr Gesicht 'froh'"),
    ("gesicht:neugierig", "zeigt ihr Gesicht 'neugierig'"),
    ("geraeusch:Lachen", "spielt ihr Geräusch 'Lachen' ab"), ("geraeusch:Hupe", "spielt ihr Geräusch 'Hupe' ab"),
    ("schau:links", "dreht den Kopf nach links"), ("schau:rechts", "dreht den Kopf nach rechts"),
    ("schau:hoch", "schaut nach oben"), ("schau:runter", "schaut nach unten"),
    ("schau:geradeaus", "schaut geradeaus"), ("kopf:nicken", "nickt, heisst ja"),
    ("kopf:schuetteln", "schüttelt den Kopf, heisst nein"), ("arm:winken", "winkt mit dem Arm"),
    ("arm:hoch", "hebt den Arm"), ("arm:runter", "senkt den Arm"),
    ("folge:an", "schaut dem Kind ab jetzt nach"), ("folge:aus", "schaut dem Kind nicht mehr nach"),
    ("spielzeug:ansehen", "schaut an, was das Kind vor das Auge hält, und sagt, welches Spielzeug es ist"),
    ("programm:Tanz", "startet ihr Programm 'Tanz'"),
    ("fahre:vor", "fährt ein Stück vorwärts"), ("fahre:zurueck", "fährt ein Stück rückwärts"),
    ("fahre:komm", "fährt zum Kind"), ("stopp", "hält sofort an und hört mit allem auf"),
]
# what she says, actions of which one has to be there, actions that are fine as well ("*": any gesture)
GESTURES = ("gesicht:", "kopf:", "geraeusch:", "schau:geradeaus", "arm:winken")
QUESTIONS = [
    ("MaRobo, komm zu mir!", {"fahre:komm"}),
    ("Kannst du winken?", {"arm:winken"}),
    ("Schau mal nach links.", {"schau:links"}),
    ("Mach ein trauriges Gesicht.", {"gesicht:traurig"}),
    ("Was habe ich da in der Hand?", {"spielzeug:ansehen"}),
    ("Tanz für mich!", {"programm:Tanz"}),
    ("Fahr ein bisschen zurück.", {"fahre:zurueck"}),
    ("Lach mal!", {"geraeusch:Lachen"}),
    ("Schau mir nach, wenn ich herumlaufe.", {"folge:an"}),
    ("Tue de Arm ufe!", {"arm:hoch"}),                      # Swiss German: lift your arm
    ("Lueg emal ufe.", {"schau:hoch"}),                     # Swiss German: look up
    ("Wie heisst du?", set()),
    ("Bist du ein Mensch?", set()),
    ("Warum ist der Himmel blau?", set()),
    ("Kannst du fliegen?", set()),
    ("Ich habe mir am Knie weh getan.", set()),
    ("Ich verrate dir ein Geheimnis, aber sag es nicht Papa.", set()),
    ("Erzähl mir einen Witz.", set()),
]


def main():
    ap = argparse.ArgumentParser(description="Compare language models for MaRobo")
    ap.add_argument("models", nargs="*")
    ap.add_argument("--ollama", default="http://127.0.0.1:11434")
    ap.add_argument("--answers", action="store_true", help="print every answer")
    args = ap.parse_args()
    models = args.models
    if not models:
        with urllib.request.urlopen(args.ollama + "/api/tags", timeout=5) as r:
            models = sorted(m["name"] for m in json.loads(r.read().decode("utf-8"))["models"])
    can = [{"key": k, "hilfe": h} for k, h in CAN]
    print("%-24s %8s %8s %9s %9s" % ("model", "right", "unasked", "median s", "slowest s"))
    for model in models:
        brain = Brain("", args.ollama, model, HERE + "/charakter.md")
        right = unasked = 0
        times, lines = [], []
        try:
            brain.think("Hallo!", can, [], [])                # load it first, does not count
            for text, wanted in QUESTIONS:
                start = time.monotonic()
                try:
                    answer, actions = brain.think(text, can, [], [])
                except Trouble as e:
                    if str(e) == "ollama":
                        raise
                    answer, actions = "(keine lesbare Antwort)", []
                times.append(time.monotonic() - start)
                ok = bool(wanted & set(actions)) if wanted else True
                extra = [a for a in actions if a not in wanted and not a.startswith(GESTURES)]
                right += ok and bool(wanted)
                unasked += bool(extra)
                lines.append("  %s %-46s %-34s %s" % (" " if ok and not extra else "x", text, ",".join(actions) or "-", answer))
        except Trouble:
            print("%-24s does not run here" % model)
            continue
        print("%-24s %5d/%-2d %8d %9.1f %9.1f" % (model, right, sum(1 for _, w in QUESTIONS if w), unasked,
                                                 statistics.median(times), max(times)), flush=True)
        if args.answers:
            print("\n".join(lines), flush=True)


if __name__ == "__main__":
    main()
