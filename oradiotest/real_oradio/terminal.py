#!/usr/bin/env python3
"""
  ####   #####     ##    #####      #     ####
 #    #  #    #   #  #   #    #     #    #    #
 #    #  #    #  #    #  #    #     #    #    #
 #    #  #####   ######  #    #     #    #    #
 #    #  #   #   #    #  #    #     #    #    #
  ####   #    #  #    #  #####      #     ####

Created on December 9, 2026
@author:        Henk Stevens & Olaf Mastenbroek & Onno Janssen
@copyright:     Copyright 2026, Oradio Stichting
@license:       GNU General Public License (GPL)
@organization:  Oradio Stichting
@version:       1
@email:         oradioinfo@stichtingoradio.nl
@status:        Development
@summary:       Input and progress in the terminal of the test computer.
"""

from __future__ import annotations

import getpass
import os
import shutil
import sys
import threading
import time


def read_line(prompt: str, secret: bool = False) -> str:
    """Read one line from the tester, character by character, so that backspace always works,
    whatever the terminal sends for it (DEL or Ctrl-H). With secret=True every character shows
    as *, as in the password prompt of tools/USB_sync.sh; otherwise the text is shown as typed.
    Arrow keys and other escape sequences are ignored. Reads and writes via the terminal
    (/dev/tty); without a terminal it falls back to getpass/input."""
    try:
        fd = os.open("/dev/tty", os.O_RDWR | os.O_NOCTTY)
    except OSError:
        return getpass.getpass(prompt) if secret else input(prompt)
    # Only here: termios and tty exist on Linux and macOS only, so importing this module stays
    # possible elsewhere (for example the regression test on any platform)
    import codecs  # pylint: disable=import-outside-toplevel
    import termios  # pylint: disable=import-outside-toplevel
    import tty  # pylint: disable=import-outside-toplevel
    old = termios.tcgetattr(fd)
    decoder = codecs.getincrementaldecoder("utf-8")(errors="ignore")
    text = ""
    escape = ""  # part of an escape sequence (arrow keys etc.) being skipped

    def write(out):
        os.write(fd, out.encode("utf-8"))

    try:
        write(prompt)
        tty.setcbreak(fd)  # character by character, no echo; Ctrl-C keeps working
        while True:
            b = os.read(fd, 1)
            if not b:                                   # end of input
                break
            for ch in decoder.decode(b):
                if escape:
                    escape += ch
                    # an escape sequence ends with a letter or ~ (after ESC [ or ESC O)
                    if len(escape) > 2 and (ch.isalpha() or ch == "~") or len(escape) == 2 and ch not in "[O":
                        escape = ""
                    continue
                if ch == "\x1b":
                    escape = ch
                elif ch in ("\r", "\n", "\x04"):         # Enter (or Ctrl-D)
                    write("\n")
                    return text
                elif ch in ("\x7f", "\x08"):              # backspace
                    if text:
                        text = text[:-1]
                        write("\b \b")
                elif ch >= " ":                         # ignore other control characters
                    text += ch
                    write("*" if secret else ch)
        write("\n")
        return text
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)
        os.close(fd)


def password_input(prompt: str) -> str:
    """Password prompt: one * per character, backspace erases the last character."""
    return read_line(prompt, secret=True)


class Ticker:
    """A status line that keeps moving while a long remote command runs, so the tester sees the test
    is still going: a spinner, the elapsed time and a text that the command can update (.text).
    It appears only after a second (quick commands stay quiet), only on a terminal, and removes itself
    when the command ends. say() prints a normal line without garbling the status line."""
    FRAMES = "|/-\\"

    def __init__(self, text: str, limit: float | None = None):
        self.text, self.limit = text, limit
        self.t0 = time.monotonic()
        self.on_screen = False
        self.lock = threading.Lock()
        self.done = threading.Event()
        self.thread = threading.Thread(target=self._loop, daemon=True)

    def __enter__(self):
        if sys.stdout.isatty():
            self.thread.start()
        return self

    def __exit__(self, *exc):
        self.done.set()
        if self.thread.is_alive():
            self.thread.join()
        self._clear()
        return False

    def _clear(self):
        with self.lock:
            if self.on_screen:
                sys.stdout.write("\r\033[K")
                sys.stdout.flush()
                self.on_screen = False

    def _loop(self):
        frame = 0
        if self.done.wait(1.0):
            return
        while not self.done.is_set():
            s = int(time.monotonic() - self.t0)
            limit = f" (max {int(self.limit)} s)" if self.limit else ""
            line = f"{self.FRAMES[frame % 4]} {self.text}  {s} s{limit}"
            with self.lock:
                sys.stdout.write("\r\033[K" + line[:shutil.get_terminal_size((100, 20)).columns - 1])
                sys.stdout.flush()
                self.on_screen = True
            frame += 1
            self.done.wait(0.25)

    def say(self, line: str):
        """Print a line above the ticker."""
        self._clear()
        print(line, flush=True)


def progress_bar(fraction: float, width: int = 20) -> str:
    """A text progress bar, for example "[#####---------------]  25%"."""
    n = max(0, min(width, int(fraction * width)))
    return "[" + "#" * n + "-" * (width - n) + f"] {int(fraction * 100):3d}%"
