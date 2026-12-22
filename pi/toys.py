#!/usr/bin/env python3
"""MaRobo learns her toys (mission 7, "Teach him your toys"). Used by eye_stream.py.

How it works, in three steps:
  1. A small network that has seen a million photos (MobileNetV2) turns the middle of the
     camera picture into a list of 1280 numbers. Similar things get similar numbers. This
     network is finished and never changes.
  2. Teaching means: keep her pictures, each with its numbers. No training, no waiting.
  3. Recognising means: which of her pictures are the most similar? A toy's score is the
     average of its three best pictures. How sure he is depends on how similar they are and
     on how far the second toy is behind. Below a line he says he does not know it.

So he learns only from what she shows him. Twenty pictures from one side teach him one side.
Her pictures are JPEG files in data/toys/<toy>/, and the numbers are computed from exactly
these files: what she sees on the page is what he learned from. Delete a bad picture and he
has forgotten it.

    data/toys/toys.json          {"toys": [{"id": "t1", "name": "Hase"}], "last": 1}
    data/toys/t1/001.jpg         the square in the middle of the picture, 320 x 320
The toy "t0" is the empty place: pictures without a toy, so that he does not take the
wallpaper for a bear.

Try it on a computer, with a folder of pictures for each thing:
    python3 toys.py folder-with-one-folder-per-thing test-picture.jpg

MIT licence, written from scratch for this project. The network: models/README.md.
"""
import glob
import logging
import os
import re
import shutil
import threading
import time

import cv2
import numpy as np

from store import load_json, save_bytes, save_json

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL = os.path.join(HERE, "models", "toy_eye_mobilenetv2.onnx")
AVERAGE = os.path.join(HERE, "models", "toy_eye_average.npy")

EMPTY = "t0"
MAX_TOYS = 8               # plus the empty place
MAX_PICTURES = 40          # per toy
PICTURE = 320              # pixels, square
WINDOW = 0.62              # the square he looks at, as a share of the picture's height
KNOWS = 0.4                # below this he says he does not know it

BEST = 3                   # a toy's score: average similarity of its best pictures
FLOOR, SPAN = 0.10, 0.25   # similarity from which he begins to know it, and until he is certain
SHARP = 12.0               # how much a lead over the second toy counts
AVERAGE_WEIGHT = 40        # the average picture counts as much as this many of hers


def window(frame):
    """The square in the middle of a picture."""
    h, w = frame.shape[:2]
    side = int(min(h, w) * WINDOW)
    y, x = (h - side) // 2, (w - side) // 2
    return frame[y:y + side, x:x + side]


class Numbers:
    """Step 1: a picture becomes 1280 numbers."""

    def __init__(self, model=MODEL):
        if not os.path.isfile(model):
            raise RuntimeError("model file not found: %s" % model)
        self.net = cv2.dnn.readNet(model)
        self.lock = threading.Lock()

    def of(self, bgr):
        small = cv2.resize(bgr, (224, 224), interpolation=cv2.INTER_AREA)
        rgb = small[:, :, ::-1].astype(np.float32) / 255
        rgb = (rgb - np.float32([0.485, 0.456, 0.406])) / np.float32([0.229, 0.224, 0.225])
        with self.lock:
            self.net.setInput(rgb.transpose(2, 0, 1)[None].copy())
            v = self.net.forward().reshape(-1).copy()
        return v / (np.linalg.norm(v) + 1e-9)


def compare(numbers, taught, average):
    """Step 3. `taught`: toy -> its pictures as rows of numbers. Returns [(toy, sure)], best first.

    `average` is what any picture looks like. It is taken off first, so that only the
    differences count: that this is a toy in a hand is true for all of them."""
    taught = {toy: rows for toy, rows in taught.items() if len(rows)}
    if not taught:
        return []
    every = np.concatenate(list(taught.values()))
    middle = (average * AVERAGE_WEIGHT + every.sum(0)) / (AVERAGE_WEIGHT + len(every))

    def centred(x):
        x = x - middle
        return x / (np.linalg.norm(x, axis=-1, keepdims=True) + 1e-9)
    q = centred(numbers)
    names = list(taught)
    scores = np.array([np.sort(centred(taught[t]) @ q)[-BEST:].mean() for t in names])
    share = np.exp((scores - scores.max()) * SHARP)
    share /= share.sum()
    sure = share * np.clip((scores - FLOOR) / SPAN, 0, 1)
    return sorted(((n, round(float(s), 3)) for n, s in zip(names, sure)), key=lambda x: -x[1])


class Toys:
    """Her toys and their pictures: on the card, and as numbers in memory."""

    def __init__(self, data_dir, numbers, average=None):
        self.folder = os.path.join(data_dir, "toys")
        self.file = os.path.join(self.folder, "toys.json")
        self.numbers = numbers
        self.average = np.load(AVERAGE).astype(np.float32) if average is None else average
        self.lock = threading.RLock()
        self.known = {}                 # toy -> {picture number: its 1280 numbers}
        self.ready = False              # False while the pictures are being read after a start
        self.change = 0                 # goes up with every change
        stored = load_json(self.file, {}, logging)
        stored, last = (stored.get("toys", []), stored.get("last", 0)) if isinstance(stored, dict) else ([], 0)
        self.toys = [{"id": t["id"], "name": str(t.get("name", ""))[:24]} for t in stored
                     if isinstance(t, dict) and re.fullmatch(r"t[1-9]\d{0,3}", str(t.get("id", "")))][:MAX_TOYS]
        self.last = max([last if isinstance(last, int) else 0] + [int(t["id"][1:]) for t in self.toys])
        for toy in self.ids():
            self.known[toy] = {}

    def ids(self):
        return [EMPTY] + [t["id"] for t in self.toys]

    def learn_again(self):
        """After a start: computes the numbers of all pictures. A second or two per toy on the Pi."""
        for toy in self.ids():
            for path in sorted(glob.glob(os.path.join(self.folder, toy, "*.jpg"))):
                m = re.fullmatch(r"(\d{3})\.jpg", os.path.basename(path))
                picture = cv2.imread(path) if m else None
                if picture is None:
                    continue
                v = self.numbers.of(picture)
                with self.lock:
                    if toy in self.known and os.path.exists(path):
                        self.known[toy][int(m.group(1))] = v
        self.ready = True
        self.change += 1

    def find(self, toy):
        if toy not in self.known:
            raise KeyError(toy)
        return toy

    def path(self, toy, n):
        return os.path.join(self.folder, self.find(toy), "%03d.jpg" % int(n))

    def state(self):
        with self.lock:
            names = {t["id"]: t["name"] for t in self.toys}
            return {"ready": self.ready, "change": self.change, "window": WINDOW, "most": MAX_PICTURES,
                    "room": len(self.toys) < MAX_TOYS,
                    "toys": [{"id": i, "name": names.get(i, ""), "pictures": sorted(self.known[i])} for i in self.ids()]}

    # ---- teaching

    def add_toy(self):
        with self.lock:
            if len(self.toys) >= MAX_TOYS:
                raise ValueError("no more room")
            self.last += 1                   # never the number of a toy that is gone
            toy = "t%d" % self.last
            shutil.rmtree(os.path.join(self.folder, toy), ignore_errors=True)
            self.toys.append({"id": toy, "name": ""})
            self.known[toy] = {}
            self.save()
            return toy

    def rename(self, toy, name):
        with self.lock:
            for t in self.toys:
                if t["id"] == self.find(toy):
                    t["name"] = " ".join(str(name).split())[:24]
            self.save()

    def save(self):
        save_json(self.file, {"toys": self.toys, "last": self.last})
        self.change += 1

    def forget_toy(self, toy):
        with self.lock:
            self.find(toy)
            shutil.rmtree(os.path.join(self.folder, toy), ignore_errors=True)
            if toy == EMPTY:
                self.known[EMPTY] = {}
            else:
                del self.known[toy]
                self.toys = [t for t in self.toys if t["id"] != toy]
            self.save()

    def add_picture(self, toy, frame):
        """Keeps the middle of the camera picture as an example of this toy. Returns its number."""
        with self.lock:
            taken = self.known[self.find(toy)]
            if len(taken) >= MAX_PICTURES:
                raise ValueError("enough pictures")
            n = max(taken, default=0) + 1
            if n > 999:
                raise ValueError("enough pictures")
            taken[n] = None                         # the place is taken while we compute
        try:
            small = cv2.resize(window(frame), (PICTURE, PICTURE), interpolation=cv2.INTER_AREA)
            ok, jpeg = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, 90])
            if not ok:
                raise RuntimeError("cannot save the picture")
            save_bytes(self.path(toy, n), jpeg.tobytes())
            v = self.numbers.of(cv2.imdecode(jpeg, cv2.IMREAD_COLOR))
        except Exception:
            with self.lock:
                self.known.get(toy, {}).pop(n, None)
            raise
        with self.lock:
            if toy in self.known:
                self.known[toy][n] = v
            self.change += 1
        return n

    def forget_picture(self, toy, n):
        with self.lock:
            if int(n) not in self.known[self.find(toy)]:
                raise KeyError(n)
            try:
                os.remove(self.path(toy, n))
            except FileNotFoundError:
                pass
            del self.known[toy][int(n)]
            self.change += 1

    # ---- recognising

    def guess(self, frame):
        """What is in the middle of this picture? [(toy, sure)], best first."""
        with self.lock:
            taught = {toy: np.array([v for v in rows.values() if v is not None]) for toy, rows in self.known.items()}
        if not any(len(rows) for rows in taught.values()):
            return []
        return compare(self.numbers.of(window(frame)), taught, self.average)

    def answer(self, guesses):
        """Several looks in a row become one calm answer."""
        total = {}
        for one in guesses:
            for toy, sure in one:
                total[toy] = total.get(toy, 0) + sure / len(guesses)
        order = sorted(total.items(), key=lambda x: -x[1])
        best, sure = order[0] if order else (None, 0.0)
        names = {t["id"]: t["name"] for t in self.toys}
        known = sure >= KNOWS and best != EMPTY
        return {"toy": best if known else None, "name": names.get(best, "") if known else "",
                "sure": round(sure, 2) if known else 0, "empty": best == EMPTY and sure >= KNOWS,
                "second": next(([t, round(s, 2)] for t, s in order if t not in (best, EMPTY)), None) if known else None}


class ToyWatch(threading.Thread):
    """Looks at the middle of the picture while somebody listens."""
    PER_SECOND = 6
    LOOKS = 6                  # the answer is the average of this many looks, about one second

    def __init__(self, toys, take_picture):
        super().__init__(daemon=True)
        self.toys = toys
        self.take_picture = take_picture     # gives the newest camera picture, BGR
        self.condition = threading.Condition()
        self.listeners = 0
        self.n = 0
        self.event = None

    def listen(self, change):
        with self.condition:
            self.listeners += change
            self.condition.notify_all()

    def wait_for_event(self, after, timeout):
        with self.condition:
            if self.n <= after:
                self.condition.wait(timeout)
            return dict(self.event, n=self.n) if self.event and self.n > after else None

    def run(self):
        self.toys.learn_again()
        looks = []
        while True:
            with self.condition:
                if self.listeners <= 0:
                    looks = []
                while self.listeners <= 0:
                    self.condition.wait()
            start = time.monotonic()
            try:
                looks = (looks + [self.toys.guess(self.take_picture())])[-self.LOOKS:]
                event = self.toys.answer(looks)
            except Exception:
                logging.exception("looking at the toy failed, trying again in 2 s")
                time.sleep(2)
                continue
            with self.condition:
                self.n += 1
                self.event = dict(event, change=self.toys.change)
                self.condition.notify_all()
            time.sleep(max(0.0, 1 / self.PER_SECOND - (time.monotonic() - start)))

    def look(self):
        """One calm answer, for whoever asks "what is this?"."""
        return self.toys.answer([self.toys.guess(self.take_picture()) for _ in range(self.LOOKS)])


def _main():
    import sys
    if len(sys.argv) < 3:
        raise SystemExit(__doc__)
    numbers = Numbers()
    taught = {}
    for folder in sorted(glob.glob(os.path.join(sys.argv[1], "*", ""))):
        rows = [numbers.of(p) for p in map(cv2.imread, sorted(glob.glob(folder + "*"))) if p is not None]
        taught[os.path.basename(folder.rstrip("/"))] = np.array(rows)
    average = np.load(AVERAGE).astype(np.float32)
    for path in sys.argv[2:]:
        picture = cv2.imread(path)
        start = time.perf_counter()
        result = compare(numbers.of(picture), taught, average)
        print("%s  %.0f ms  %s" % (path, (time.perf_counter() - start) * 1000,
                                   "  ".join("%s %.2f" % r for r in result[:4])))


if __name__ == "__main__":
    _main()
