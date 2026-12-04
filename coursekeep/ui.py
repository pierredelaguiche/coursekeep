import os
import shutil
import sys
import threading
import time

FRAMES = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
CODES = {"bold": "1", "dim": "2", "red": "31", "green": "32", "yellow": "33", "blue": "34", "magenta": "35", "cyan": "36"}


def live(stream=None):
    stream = stream or sys.stdout
    return stream.isatty() and os.environ.get("TERM") != "dumb"


def colour(stream=None):
    return live(stream) and "NO_COLOR" not in os.environ


def paint(text, *styles, stream=None):
    if not styles or not colour(stream):
        return text
    return "\033[" + ";".join(CODES[s] for s in styles) + "m" + text + "\033[0m"


def width():
    return max(40, min(shutil.get_terminal_size((80, 24)).columns, 100))


def ok(text):
    print(paint("✓", "green") + " " + text)


def warn(text):
    print(paint("!", "yellow", "bold") + " " + text)


def note(text):
    print(paint(text, "dim"))


def intro(version):
    word = "coursekeep"
    if not live() or (os.environ.get("COURSEKEEP_QUIET") or os.environ.get("MOODLE_TOOL_QUIET")):
        print(f"{word} {version}")
        return
    palette = ("dim", "cyan", "blue", "magenta")
    for step in range(len(word) + len(palette)):
        line = ""
        for i, ch in enumerate(word):
            age = step - i
            line += paint(ch, palette[age], "bold") if 0 <= age < len(palette) else (paint(ch, "bold") if age >= len(palette) else " ")
        sys.stdout.write("\r" + line)
        sys.stdout.flush()
        time.sleep(0.022)
    sys.stdout.write("\r" + paint(word, "bold") + " " + paint(version, "dim") + "\n")
    sys.stdout.flush()


_active = []


def say(text):
    if _active and live():
        sys.stdout.write("\r\033[K")
    print(text)


class Spinner:
    def __init__(self, text):
        self.text, self.stop, self.thread = text, threading.Event(), None

    def __enter__(self):
        _active.append(self)
        if live():
            self.thread = threading.Thread(target=self._spin, daemon=True)
            self.thread.start()
        return self

    def update(self, text):
        self.text = text

    def _spin(self):
        i = 0
        while not self.stop.wait(0.08):
            sys.stdout.write("\r\033[K" + paint(FRAMES[i % len(FRAMES)], "cyan") + " " + self.text[: width() - 3])
            sys.stdout.flush()
            i += 1

    def __exit__(self, *exc):
        _active.remove(self)
        self.stop.set()
        if self.thread:
            self.thread.join()
            sys.stdout.write("\r\033[K")
            sys.stdout.flush()
        return False


class Progress:
    def __init__(self, total):
        self.total, self.done, self.label = total, 0, ""
        self.on = live()

    def _bar(self):
        size = 24
        fill = round(size * self.done / self.total) if self.total else size
        bar = paint("█" * fill, "cyan") + paint("░" * (size - fill), "dim")
        text = f"{bar} {self.done}/{self.total}  {self.label}"
        return text[: width() + 20]

    def draw(self):
        if self.on:
            sys.stdout.write("\r\033[K" + self._bar())
            sys.stdout.flush()

    def start(self, label):
        self.label = label
        self.draw()

    def line(self, text):
        if self.on:
            sys.stdout.write("\r\033[K")
        print(text)
        self.draw()

    def step(self):
        self.done += 1
        self.draw()

    def close(self):
        if self.on:
            sys.stdout.write("\r\033[K")
            sys.stdout.flush()


def chart(rows):
    if not rows:
        return
    name_w = min(max(len(name) for name, _, _ in rows), 28)
    bar_w = max(10, min(32, width() - name_w - 24))
    print()
    for name, have, pending in rows:
        total = have + pending
        fill = round(bar_w * have / total) if total else 0
        bar = paint("█" * fill, "green") + paint("▒" * (bar_w - fill), "yellow")
        tail = paint(f"{pending} new", "yellow", "bold") if pending else paint("up to date", "dim")
        print(f"  {name[:name_w].ljust(name_w)}  {bar}  {have:>3} here  {tail}")
    print()
