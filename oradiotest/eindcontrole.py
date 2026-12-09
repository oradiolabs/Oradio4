#!/usr/bin/env python3
"""
Eindcontrole en functionele test van de Oradio4 -- overgezet uit de Oradio3-eindcontrole
(eindcontrole.py, script 7.0 van 4 december 2026).

Wordt gestart via:
    python -m oradiotest run --suite eindcontrole [--host oradio.local]
    python -m oradiotest run --suite functioneel  [--host oradio.local]

Draait op de testcomputer: Linux, macOS of Windows met WSL (Python 3.9+ en ssh); niet in een
gewone Windows-opdrachtprompt. Controleert een Oradio4 over SSH met alleen wat al op de Oradio
staat: oradio.log, journalctl, systemctl, vcgencmd, findmnt, lsblk, df, dd, amixer, mpc, nmcli,
speaker-test, aplay, pinctrl en de smbus2 uit de Oradio-venv (alleen lezen op I2C). Er wordt niets
geïnstalleerd en geen Oradio-code veranderd.

Het adres komt uit de config of --host (standaard oradio.local). Bij een gewone .local-naam
zoekt het script alle Oradio's op het netwerk af (oradio.local, oradio-2.local ...) en houdt de
Oradio4's over; andere Oradio's worden genoemd en overgeslagen. Bij een IP-adres of een andere
naam wordt alleen dat apparaat gebruikt. In beide gevallen knipperen de leds van elke gevonden
Oradio4 en antwoordt de tester j bij de Oradio die hij wil testen (ID-02). Stoppen kan altijd met
Ctrl-C of met q als antwoord op een vraag.

Wat veranderd is ten opzichte van de Oradio3-versie:
- ~/Oradio3 wordt ~/Oradio4; "Serving Oradio3 page" wordt "Serving Oradio4 page".
- De led-pinnen komen uit Main/gpio_service.py en constants.env van deze checkout.
- Ook bij een vast adres knippert de Oradio voordat de test begint.
- Een lege speellijst bevat in de Oradio4 een dummy-regel (https://dummy.mp3); die telt niet mee.
- De Python-versie op de Oradio moet gelijk zijn aan .python-version (SYS-02).
- Elke stap heeft een vaste check-ID; het rapport is het gemeenschappelijke oradiotest-formaat
  (JSON, txt, Excel). Rapport, logarchief en muziekoverzicht van een run beginnen met dezelfde
  naam: <suite>_<serienummer>_<starttijd>.
- Welke checks in welke suite draaien, en in welke volgorde, staat in de catalogus
  (tests/catalogus/<id>.yaml); de functionele test draait daarmee ook de checks met stappen.
- Het muziekoverzicht gebruikt tools/USB_Muziek2pdf.sh uit deze repo.

Status: de stappen, commando's en logmeldingen komen uit de Oradio3-eindcontrole en zijn
nagelopen tegen de Oradio4-code (commit 540c006). Ze moeten op een echte Oradio4 worden
uitgeprobeerd.
"""
from __future__ import annotations

import base64
import getpass
import json
import os
import queue
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime
from pathlib import Path

from oradiotest import catalogus
from oradiotest import testcases as tc
from oradiotest import apparaat
from oradiotest.bediening import ConsoleBediening, Stoppen
from oradiotest.rapport import Rapport, git_info

REPO = Path(__file__).resolve().parent.parent

PASSED, REJECTED, INCOMPLETE = "geslaagd", "afgekeurd", "onvolledig"

# Every setting with its default. eindcontrole_config.json holds only what differs from these
# (approved versions, test wifi, allowed system messages); eindcontrole_config.json.template lists
# all of them with these same values, to copy a setting from when it needs another value.
DEFAULT_CONFIG = {
    "host": "oradio.local",         # address of the Oradio under test
    "ssh_user": "pi",
    "approved_versions": [],        # empty = do not check (step becomes incomplete)
    "test_wifi_ssid": "",           # name of the NM profile of the test network
    "remove_test_wifi": False,      # after a passed test: remove the test wifi profile
    "i2c_bus": 1,
    "supply_voltage": 12,
    "max_temperature_c": 80,        # SoC temperature at the end of the test (the Pi throttles from 80 to 85 C)
    "min_free_disk_mb": 500,        # free space on the root file system
    # USB stick. timeout_s: maximum waiting time (s) for the content checks (presets, invalid files).
    # The Oradio4, like the Oradio3, is a Raspberry Pi 3A+: it has USB 2 and mounts the stick as
    # vfat; filesystem and speed_mbps are what the stick must show. Read test: read_blocks blocks of read_block_mb MB,
    # spread evenly over the whole stick (start to end), read directly from the device, nothing
    # written; the average must be at least min_read_mb_s. read_test false = skip it (it takes
    # about 40 s). kernel_patterns: kernel messages since the fresh start, below priority err, that
    # point to a stick or USB problem (a reset, a disconnect, a FAT warning); each one found makes
    # "04 USB communicatie" incomplete. Messages of priority err and higher (I/O and FAT errors) are
    # judged by the log checks of steps 05 and 12 only (log_lines), so one line never gets two verdicts.
    "usb": {
        "timeout_s": 10,
        "filesystem": "vfat",
        "speed_mbps": 480,
        "read_test": True,
        "read_blocks": 5,
        "read_block_mb": 256,
        "min_read_mb_s": 20,
        "kernel_patterns": ["reset high-speed USB", "reset full-speed USB", "USB disconnect", "FAT-fs"],
    },
    # Volume test: the knob is turned down and up once; the volume must follow it.
    # Range in the code: mixer 104 (knob low) to 207 (knob high); ADC 0 to 1023.
    # timeout_s: maximum time to wait for the knob to be turned down and up (normally a few seconds).
    # Test criteria only: how long and how far the tester turns the knob. The volume range itself
    # (VOL_MIN, VOL_MAX, ADC_MIN, ADC_MAX) comes from Main/volume_control.py on the Oradio, and the
    # light sensor limits (ALS_MIN, BACKLIGHT_*) from Main/backlight_service.py.
    "volume": {"timeout_s": 20, "min_range_adc": 300, "min_correlation": 0.8},
    "channel_test": True,
    # Which speaker (seen from the front) belongs to each ALSA channel: l or r.
    # Correct wiring (confirmed by Olaf): channel 1 -> left, channel 2 -> right.
    "channel_to_speaker": {"1": "l", "2": "r"},
    # Phase test: tone in phase and in antiphase; in phase must sound fuller.
    "phase_test": True,
    "phase_test_frequency_hz": 200,
    "phase_test_duration_s": 3,
    # Fresh start: logs to the test computer, stop Oradio and MPD, empty the logs, start them again.
    "fresh_start": True,
    "fresh_start_timeout_s": 30,     # maximum waiting time until the Oradio has booted after the restart
    "test_wifi_return_timeout_s": 30,  # maximum waiting time until the Oradio is back after the web interface
    "log_lines": {
        # Oradio (oradio.log): every ERROR or CRITICAL line is a rejection, unless it is listed here.
        "oradio_allowed": [],
        # System and kernel (journald, priority err and higher): lots of noise from Raspberry Pi OS.
        # Pattern in 'system_reject' -> rejection; in 'system_allowed' -> ignored; otherwise the tester assesses it.
        # Like all log patterns (also usb.kernel_patterns) they match anywhere in a line, case-insensitively.
        "system_reject": ["Undervoltage detected", "FAT-fs", "I/O error", "Out of memory",
                          "EXT4-fs error", "Remounting filesystem read-only", "mmc0: Timeout",
                          "rejecting I/O", "device descriptor read"],
        "system_allowed": [],
    },
    # RMS: checked automatically via GET <url>/serials/<serial>/status; Oradio Identifier, environment
    # and retention are read from and stored in RMS. url and key empty = taken from the Oradio itself
    # (RMS_SERVER_URL and RMS_SERVER_KEY in ~/Oradio4/constants.env), so normally nothing needs to be
    # set here. automatic false = the tester checks RMS by hand. timeout_s: maximum wait for a fresh SYS_INFO.
    "rms": {"automatic": True, "url": "", "key": "", "timeout_s": 30},
    # Music overview: after a passed test, Muziek_overzicht.pdf is made with tools/USB_Muziek2pdf.sh
    # from this repo and put on the stick. The PDF is built on the test computer from the
    # folder and file names on the stick, so nothing is installed on the Oradio; the test computer
    # needs reportlab (and fonts-dejavu-core for accented characters). When missing they are installed
    # at the start: with tools/pkg-helper.sh from the same place where there is apt (Debian, WSL),
    # elsewhere reportlab with pip into a folder of its own (macOS, Linux without apt).
    # "script" is a URL or a local path to USB_Muziek2pdf.sh; pkg-helper.sh is taken from beside it.
    "music_overview": {
        "enabled": True,
        "script": "tools/USB_Muziek2pdf.sh",  # relative = in this repo
        "timeout_s": 120,
    },
    "report_folder": "rapporten",
}

# HUSB238 PD_STATUS0 decoding (see Main/power_service.py)
PD_VOLT = {0b0001: 5, 0b0010: 9, 0b0011: 12}
PD_AMP = [0.5, 0.7, 1.0, 1.25, 1.5, 1.75, 2.0, 2.25, 2.5, 2.75, 3.0, 3.25, 3.5, 4.0, 4.5, 5.0]

# Read-only I2C readout, run with the smbus2 from the Oradio venv.
# 0x08 HUSB238 (PD contract), 0x29 TSL2591 (light), 0x60 MCP4725 (backlight DAC),
# 0x4D MCP3021 (volume knob ADC). No write actions at all.
I2C_PY = r'''
import json, sys
from smbus2 import SMBus, i2c_msg
o = {}
b = SMBus(int(sys.argv[1]))
def t(k, f):
    try: o[k] = f()
    except Exception as e: o[k + "_fout"] = str(e)
t("pd_status0", lambda: b.read_byte_data(0x08, 0x00))
def als():
    d = b.read_i2c_block_data(0x29, 0xA0 | 0x14, 2); return d[0] | (d[1] << 8)
t("licht", als)
def dac():
    m = i2c_msg.read(0x60, 3); b.i2c_rdwr(m); r = list(m); return (r[1] << 4) | (r[2] >> 4)
t("dac", dac)
def adc():
    d = b.read_i2c_block_data(0x4D, 0x00, 2); return ((d[0] & 0x3F) << 6) | (d[1] >> 2)
t("adc", adc)
print(json.dumps(o))
'''


# Oradio log lines from a point in time (0 = start of the current boot), without ANSI codes.
# Lines without a timestamp (tracebacks) belong to the line above them.
LOG_PY = r'''
import os, re, sys, time
since = float(sys.argv[1])
if since == 0:
    since = time.time() - float(open("/proc/uptime").read().split()[0])
d = os.path.expanduser("~/Oradio4/logging")
ansi = re.compile(r"\x1b\[[0-9;]*m")
ts = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)")
out = []
for f in ("oradio.log.1", "oradio.log"):
    try:
        data = open(os.path.join(d, f), encoding="utf-8", errors="replace").read()
    except OSError:
        continue
    keep = False
    for l in data.splitlines():
        l = ansi.sub("", l)
        m = ts.match(l)
        if m:
            keep = time.mktime(time.strptime(m.group(1), "%Y-%m-%d %H:%M:%S")) >= since - 1
        if keep and l.strip():
            out.append(l)
print("\n".join(out))
'''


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
    import codecs
    import termios
    import tty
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


# Measure the volume knob (MCP3021 at 0x4D) and the mixer value together, about 5 times per second.
# Per line: "<adc> <mixer>" (-1 if a measurement fails). Read only.
VOLUME_PY = r'''
import re, subprocess, sys, time
from smbus2 import SMBus
b = SMBus(int(sys.argv[1]))
end = time.monotonic() + float(sys.argv[2])
while time.monotonic() < end:
    try:
        d = b.read_i2c_block_data(0x4D, 0x00, 2); adc = ((d[0] & 0x3F) << 6) | (d[1] >> 2)
    except Exception:
        adc = -1
    o = subprocess.run(["amixer", "-c", "0", "cget", "name=Digital Playback Volume"],
                       capture_output=True, text=True).stdout
    m = re.search(r": values=(\d+)", o)
    print(adc, int(m.group(1)) if m else -1, flush=True)
    time.sleep(0.2)
'''


def matches(line: str, patterns: list[str]) -> bool:
    """Whether a log line contains one of the patterns: anywhere in the line, case-insensitively.
    The same rule for every pattern list in the config (log_lines and usb.kernel_patterns)."""
    low = line.lower()
    return any(p.lower() in low for p in patterns)


def rank_correlation(x: list[int], y: list[int]) -> float | None:
    """Spearman rank correlation: 1 = y always rises along with x, 0 = no relation."""
    def ranks(w):
        order = sorted(range(len(w)), key=lambda i: w[i])
        r = [0.0] * len(w)
        i = 0
        while i < len(w):
            j = i
            while j + 1 < len(w) and w[order[j + 1]] == w[order[i]]:
                j += 1
            for k in range(i, j + 1):
                r[order[k]] = (i + j) / 2
            i = j + 1
        return r
    rx, ry = ranks(x), ranks(y)
    n = len(rx)
    mx, my = sum(rx) / n, sum(ry) / n
    sx = sum((a - mx) ** 2 for a in rx) ** 0.5
    sy = sum((b - my) ** 2 for b in ry) ** 0.5
    if sx == 0 or sy == 0:
        return None
    return sum((a - mx) * (b - my) for a, b in zip(rx, ry)) / (sx * sy)


# Check the USB content, on the Oradio (system python3, read only). Returns JSON with:
# - presets: per button whether the name in presets.json belongs to a folder in Muziek or a
#   playlist in Speellijsten (same rule as mpd_control.validate_presets), and whether that
#   folder/playlist also contains something playable;
# - ongeldig: files and folders in Muziek that Muziek/.mpdignore excludes.
USB_CONTENT_PY = r'''
import fnmatch, json, os, subprocess, sys
root = sys.argv[1] if len(sys.argv) > 1 else "/media/oradio"
music, playlists = root + "/Muziek", root + "/Speellijsten"
o = {}

# ---- ignore rules ----
patterns = []
ignore_file = os.path.join(music, ".mpdignore")
try:
    with open(ignore_file, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()    # also strips \r from Windows line endings
            if line and not line.startswith("#"):
                patterns.append(line)
    o["mpdignore"] = True
except OSError as e:
    o["mpdignore"] = False
    o["mpdignore_fout"] = str(e)

def ignored(name):
    return any(fnmatch.fnmatchcase(name, p) for p in patterns)

invalid, extra_ignore, music_files = [], [], {}
for d, dirs, files in os.walk(music):
    rel = os.path.relpath(d, music)
    for sub in list(dirs):
        if ignored(sub):
            invalid.append(os.path.normpath(os.path.join(rel, sub)) + "/")
            dirs.remove(sub)       # do not descend into an ignored directory
    for name in files:
        path = os.path.normpath(os.path.join(rel, name))
        if name == ".mpdignore":
            if rel != ".":
                extra_ignore.append(path)
            continue
        if ignored(name):
            invalid.append(path)
        else:
            top = path.split(os.sep)[0] if os.sep in path else ""
            music_files[top] = music_files.get(top, 0) + 1
o["ongeldig_aantal"] = len(invalid)
o["ongeldig"] = sorted(invalid)[:50]
o["extra_mpdignore"] = extra_ignore

# ---- presets ----
try:
    with open(root + "/Systeem/presets.json", encoding="utf-8") as f:
        presets = json.load(f)
    if not isinstance(presets, dict):
        raise ValueError("geen JSON-object")
except Exception as e:
    presets = {}
    o["presets_fout"] = str(e)
dir_names = set(n for n in os.listdir(music) if os.path.isdir(os.path.join(music, n))) if os.path.isdir(music) else set()
list_names = set(n[:-4] for n in os.listdir(playlists) if n.lower().endswith(".m3u")) if os.path.isdir(playlists) else set()
try:
    mpd = set(subprocess.run(["mpc", "lsplaylists"], capture_output=True, text=True, timeout=5).stdout.split("\n")) - {""}
except Exception:
    mpd = set()
result = {}
for key in ("preset1", "preset2", "preset3"):
    value = presets.get(key, "")
    name = value.strip() if isinstance(value, str) else ""
    r = {"naam": name}
    if not name:
        r["fout"] = "geen naam ingesteld"
    elif name in dir_names:
        r["soort"] = "map"
        r["muziekbestanden"] = music_files.get(name, 0)
        if r["muziekbestanden"] == 0:
            r["fout"] = "map bevat geen afspeelbare bestanden"
    elif name in list_names:
        r["soort"] = "speellijst"
        r["mpd_kent"] = name in mpd
        entries = []
        for enc in ("utf-8", "latin-1"):
            try:
                with open(os.path.join(playlists, name + ".m3u"), encoding=enc) as f:
                    # Oradio4: een lege speellijst bevat een dummy-regel (mpd_control.py), die telt niet mee
                    entries = [x.strip() for x in f if x.strip() and not x.strip().startswith("#")
                               and x.strip() != "https://dummy.mp3"]
                break
            except UnicodeDecodeError:
                continue
        web = [x for x in entries if "://" in x]
        local = [x for x in entries if "://" not in x]
        missing = [x for x in local if not os.path.isfile(os.path.join(music, x))]
        # Report keys stay Dutch (the report is in Dutch)
        r.update({"regels": len(entries), "webradio": len(web), "lokaal": len(local),
                  "ontbreekt": missing[:10], "ontbreekt_aantal": len(missing)})
        if not entries:
            r["fout"] = "speellijst is leeg"
        elif missing:
            r["fout"] = "%d nummer(s) uit de speellijst ontbreken in Muziek" % len(missing)
        elif not r["mpd_kent"]:
            r["fout"] = "MPD kent de speellijst niet"
    else:
        r["fout"] = "geen map in Muziek en geen speellijst in Speellijsten met deze naam"
    result[key] = r
o["presets"] = result
print(json.dumps(o, ensure_ascii=False))
'''


def phase_wav(frequency: float, duration: float, polarity: int, rate: int = 48000) -> bytes:
    """Stereo WAV with a tone on both channels; polarity -1 puts the right channel in antiphase.
    Soft start and end (50 ms) to prevent clicks. Following Olaf's suggestion."""
    import io
    import math
    import struct
    import wave
    n = int(duration * rate)
    edge = int(0.05 * rate)
    data = bytearray()
    for i in range(n):
        fade = min(1.0, i / edge, (n - 1 - i) / edge)
        s = int(4000 * fade * math.sin(2 * math.pi * frequency * i / rate))
        data.extend(struct.pack("<hh", s, polarity * s))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setparams((2, 2, rate, 0, "NONE", "not compressed"))
        w.writeframes(bytes(data))
    return buf.getvalue()


def resolve_address(host: str, every: bool = False):
    """Convert the host from the config to an IP address that answers on the SSH port.

    A .local name can give an old address (a cached DNS entry, a previous DHCP lease) next to the
    current one, so every IPv4 address found is collected and the first one that accepts a
    connection on port 22 is used. Under WSL a .local name is looked up via Windows first:
    WSL2 does not pass mDNS through, and the lookup in Linux then waits seconds for a DNS
    timeout. Elsewhere (Linux, macOS) the system's own resolver is used.
    Returns (ip, method), or (None, explanation) if it fails. With every=True it returns
    ([(ip, method), ...], explanation): all addresses found that answer on port 22 (searching for
    several Oradios, where one name can point to more than one device)."""
    import ipaddress
    import socket
    try:
        ipaddress.ip_address(host)
        return ([(host, "IP-adres uit de config")], "") if every else (host, "IP-adres uit de config")
    except ValueError:
        pass

    attempts = []  # for the error message: what went wrong per method

    def via_windows() -> list[str]:
        exe = shutil.which("powershell.exe")
        if not exe:
            attempts.append("powershell.exe niet gevonden in PATH")
            return []
        try:
            # stdin closed: otherwise powershell.exe from WSL may keep waiting on the terminal
            p = subprocess.run(
                [exe, "-NoProfile", "-NonInteractive", "-Command",
                 f"[System.Net.Dns]::GetHostAddresses('{host}') | "
                 "Where-Object { $_.AddressFamily -eq 'InterNetwork' } | "
                 "ForEach-Object { $_.IPAddressToString }"],
                stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
            output = p.stdout.decode("utf-8", errors="replace").replace("\x00", "").replace("\ufeff", "")
            found = []
            for r in (r.strip() for r in output.splitlines()):
                try:
                    ipaddress.IPv4Address(r)
                    found.append(r)
                except ValueError:
                    continue
            if not found:
                error = p.stderr.decode("utf-8", errors="replace")
                if re.search(r"onbekend|No such host|not known|niet bekend", error, re.I):
                    attempts.append("Windows kent de naam niet")
                else:
                    first = (error.strip().splitlines() or [output.strip()] or [""])[0]
                    attempts.append(f"Windows gaf geen adres (code {p.returncode}{': ' + first[:80] if first else ''})")
            return found
        except subprocess.TimeoutExpired:
            attempts.append("Windows-opzoeking duurde langer dan 30 s")
        except OSError as e:
            attempts.append(f"powershell.exe niet te starten: {e}")
        return []

    def via_windows_ping() -> list[str]:
        # Windows ping can resolve a .local name differently from the .NET lookup above (that one
        # may return a cached old address); the address is between [ ] in any Windows language
        exe = shutil.which("ping.exe")
        if not exe:
            return []
        try:
            p = subprocess.run([exe, "-4", "-n", "1", host], stdin=subprocess.DEVNULL, capture_output=True, timeout=15)
        except (subprocess.TimeoutExpired, OSError):
            return []
        m = re.search(r"\[(\d+\.\d+\.\d+\.\d+)\]", p.stdout.decode("utf-8", errors="replace"))
        return [m.group(1)] if m else []

    def via_system() -> list[str]:
        try:
            return [a[4][0] for a in socket.getaddrinfo(host, 22, socket.AF_INET)]
        except OSError as e:
            if isinstance(e, socket.gaierror) and e.errno in (socket.EAI_NONAME, getattr(socket, "EAI_NODATA", -5)):
                attempts.append(f"{'Linux' if sys.platform.startswith('linux') else 'deze computer'} kent de naam niet")
            else:
                attempts.append(f"eigen naamopzoeking: {e.strerror or e}")
            return []

    def ssh_port_open(ip: str) -> bool:
        try:
            with socket.create_connection((ip, 22), timeout=3):
                return True
        except OSError:
            return False

    version_file = Path("/proc/version")
    is_wsl = version_file.exists() and "microsoft" in version_file.read_text(errors="ignore").lower()
    if is_wsl and host.endswith(".local"):
        order = ((via_windows, "via Windows (mDNS)"), (via_windows_ping, "via Windows-ping"),
                 (via_system, "eigen naamopzoeking"))
    else:
        order = ((via_system, "eigen naamopzoeking"),)
    tried = []
    if every:
        found = []
        for func, method in order:
            if found and func is via_system:
                break  # under WSL only a fallback: it waits seconds for a DNS timeout on .local
            for ip in dict.fromkeys(func()):
                if ip not in tried:
                    tried.append(ip)
                    if ssh_port_open(ip):
                        found.append((ip, method))
        if found or not tried:
            return found, "" if found else f"niet gevonden ({'; '.join(attempts)})"
        return found, f"gevonden als {', '.join(tried)}, maar SSH (poort 22) antwoordt niet"
    for func, method in order:
        candidates = list(dict.fromkeys(func()))
        for ip in candidates:
            if ip in tried:
                continue
            tried.append(ip)
            if ssh_port_open(ip):
                skipped = [t for t in tried if t != ip]
                note = f"; geen SSH op {', '.join(skipped)}" if skipped else ""
                others = [c for c in candidates if c != ip and c not in tried]
                note += f"; ook gevonden: {', '.join(others)}" if others else ""
                return ip, method + note
    if tried:
        return None, f"{host} gevonden als {', '.join(tried)}, maar SSH (poort 22) antwoordt niet"
    return None, f"{host} niet gevonden ({'; '.join(attempts)})"


def rms_call(base_url: str, key: str, path: str, body: dict | None = None) -> dict:
    """GET <base_url>/<path>, or PATCH with a JSON body; returns the 'data' part of RMS's
    JSON envelope. Raises urllib.error.URLError / HTTPError or ValueError on failure."""
    url = f"{base_url.rstrip('/')}/{path}"
    headers = {
        "X-Api-Key": key,
        "Accept": "application/vnd.api+json",
        "User-Agent": "oradio-eindcontrole",
    }
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method="PATCH" if body is not None else "GET")
    with urllib.request.urlopen(req, timeout=10) as resp:
        answer = json.loads(resp.read().decode("utf-8"))
    result = answer.get("data") if isinstance(answer, dict) else None
    if not isinstance(result, dict):
        raise ValueError("onverwacht antwoord van RMS")
    return result


def http_error_text(e: urllib.error.HTTPError) -> str:
    """RMS's own explanation from an error response (Joomla API format), if there is one."""
    try:
        body = json.loads(e.read().decode("utf-8", "replace"))
        err = (body.get("errors") or [{}])[0]
        return str(err.get("title") or err.get("detail") or body.get("message") or "")
    except (ValueError, AttributeError, OSError, TypeError, IndexError):
        return ""


def rms_check_key(base_url: str, key: str) -> tuple[bool, str]:
    """Checks address and key once, with the status of a serial that does not exist:
    a valid key gets an answer (known = false), an invalid one HTTP 401."""
    try:
        rms_call(base_url, key, "serials/00000000/status")
        return True, "bereikbaar, sleutel geaccepteerd"
    except urllib.error.HTTPError as e:
        detail = http_error_text(e)
        meaning = {401: "sleutel geweigerd (niet bekend of ingetrokken bij API-sleutels in RMS)",
                   404: "route niet gevonden (OradioRMS 3.2.0 niet geïnstalleerd?)"}.get(
                       e.code, f"HTTP {e.code}")
        return False, meaning + (f" — RMS: {detail}" if detail else "")
    except (urllib.error.URLError, OSError, ValueError) as e:
        return False, f"RMS niet bereikbaar: {getattr(e, 'reason', e)}"


def fetch_tool(script_source: str, filename: str) -> bytes:
    """A file from the tools folder, next to music_overview.script: the same URL with
    another file name, or the same local folder. Raises OSError/URLError when not available."""
    if re.match(r"https?://", script_source):
        url = script_source.rsplit("/", 1)[0] + "/" + filename
        req = urllib.request.Request(url, headers={"User-Agent": "oradio-eindcontrole"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.read()
    return (Path(os.path.expanduser(script_source)).parent / filename).read_bytes()


MUSIC_OVERVIEW_PACKAGES = ["python3-reportlab", "fonts-dejavu-core"]
SYSTEM_PYTHON = "/usr/bin/python3"   # the interpreter USB_Muziek2pdf.sh calls
DEJAVU = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"  # the font folder USB_Muziek2pdf.sh looks in
# Without apt (macOS, other Linux distributions) reportlab is installed with pip into a folder of
# its own, for /usr/bin/python3 only, without sudo; the music overview then runs with PYTHONPATH
# pointing there. 4.4.10 is the last reportlab that still runs on Python 3.9 (macOS).
REPORTLAB_PIP = "reportlab==4.4.10"
_music_pythonpath: str | None = None  # set when reportlab comes from that folder


def pip_folder() -> Path | None:
    """The folder for reportlab for this system Python, per Python version."""
    try:
        version = subprocess.run([SYSTEM_PYTHON, "-c", "import sys; print('%d.%d' % sys.version_info[:2])"],
                                 capture_output=True, text=True, timeout=30).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return None
    base = (Path.home() / "Library" / "Caches" if sys.platform == "darwin"
            else Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache"))
    return base / "oradio-eindcontrole" / f"python{version}" if version else None


def system_python_ok() -> bool:
    """Whether /usr/bin/python3 can be called. On a Mac without the command line tools it is
    only a stub that opens an install window, so check for those first."""
    if not Path(SYSTEM_PYTHON).exists():
        return False
    if sys.platform == "darwin":
        return subprocess.run(["xcode-select", "-p"], capture_output=True).returncode == 0
    return True


def reportlab_ready() -> bool:
    """Whether the system Python USB_Muziek2pdf.sh uses finds reportlab (from the system, or from
    our own pip folder, which is then remembered for the run)."""
    global _music_pythonpath
    if not system_python_ok():
        return False
    if subprocess.run([SYSTEM_PYTHON, "-c", "import reportlab"], capture_output=True).returncode == 0:
        _music_pythonpath = None
        return True
    folder = pip_folder()
    if folder and folder.is_dir() and subprocess.run(
            [SYSTEM_PYTHON, "-c", "import reportlab"], capture_output=True,
            env=dict(os.environ, PYTHONPATH=str(folder))).returncode == 0:
        _music_pythonpath = str(folder)
        return True
    return False


def music_overview_ready() -> bool:
    """Whether USB_Muziek2pdf.sh can build the PDF with everything it wants on this computer:
    reportlab, and (where apt can provide it) the DejaVu font for accented characters."""
    return reportlab_ready() and (Path(DEJAVU).exists() or not shutil.which("apt-get"))


def install_reportlab_pip() -> bool:
    """reportlab with pip, into our own folder, for /usr/bin/python3 only: no sudo, nothing
    changed in the system Python (also where pip refuses to touch it, PEP 668)."""
    folder = pip_folder()
    if folder is None:
        return False
    print(f"Muziekoverzicht: reportlab installeren in {folder} (eenmalig, zonder sudo)...")
    if subprocess.run([SYSTEM_PYTHON, "-m", "pip", "--version"], capture_output=True).returncode != 0:
        print("  pip ontbreekt bij /usr/bin/python3.")
        return False
    folder.mkdir(parents=True, exist_ok=True)
    code = subprocess.run([SYSTEM_PYTHON, "-m", "pip", "install", "--quiet", "--disable-pip-version-check",
                           "--upgrade", "--target", str(folder), REPORTLAB_PIP]).returncode
    return code == 0 and reportlab_ready()


def prepare_music_overview(cfg: dict):
    """Before the test: make sure this computer can build the music overview, so that a password
    prompt never comes in the middle of the test.
    - Debian, Ubuntu, WSL (apt): tools/pkg-helper.sh from this repo installs
      python3-reportlab and fonts-dejavu-core (may ask for the sudo password).
    - macOS and Linux without apt: reportlab with pip into a folder of our own (no sudo). The
      DejaVu font cannot be put where USB_Muziek2pdf.sh looks for it; the script then uses
      Helvetica, which has the common accents (é, ü, ø) but not for example ł or ő."""
    mo = cfg["music_overview"]
    if not mo["enabled"] or music_overview_ready():
        return
    if sys.platform == "darwin" and not system_python_ok():
        print("Muziekoverzicht: /usr/bin/python3 ontbreekt. Installeer de command line tools met"
              " 'xcode-select --install' en start de eindcontrole opnieuw; zonder wordt de stap"
              " Muziekoverzicht onvolledig.")
        return
    if shutil.which("apt-get"):
        print("Muziekoverzicht: python3-reportlab of fonts-dejavu-core ontbreekt op deze computer.")
        try:
            helper = fetch_tool(mo["script"], "pkg-helper.sh")
        except (urllib.error.URLError, OSError) as e:
            print(f"pkg-helper.sh niet op te halen ({getattr(e, 'reason', e)}); installeer zelf met:"
                  f" sudo apt install {' '.join(MUSIC_OVERVIEW_PACKAGES)}")
            return
        print("Installeren met tools/pkg-helper.sh (vraagt mogelijk om je sudo-wachtwoord)...")
        with tempfile.TemporaryDirectory(prefix="oradio_ec_pkg_") as tmp:
            path = Path(tmp) / "pkg-helper.sh"
            path.write_bytes(helper)
            # Interactive: sudo may ask for the password on this terminal
            code = subprocess.run(["bash", str(path), *MUSIC_OVERVIEW_PACKAGES]).returncode
        if code == 0 and music_overview_ready():
            print("Muziekoverzicht: pakketten geïnstalleerd.")
            return
        if reportlab_ready():
            return
        print("Installeren met apt mislukt; reportlab dan met pip proberen.")
    if install_reportlab_pip():
        print("Muziekoverzicht: reportlab geïnstalleerd."
              + ("" if Path(DEJAVU).exists() else " Zonder DejaVu-lettertype: tekens als ł of ő komen niet in de PDF."))
    else:
        print("Muziekoverzicht: reportlab niet te installeren; de stap Muziekoverzicht wordt onvolledig."
              f" Installeer zelf reportlab voor {SYSTEM_PYTHON}.")


# Searching for several Oradios: when the host in the config is a plain .local name (oradio.local),
# the names the Oradios give themselves on a network with more of them are tried as well:
# avahi on the Oradio renames oradio.local to oradio-2.local, oradio-3.local, ... on a name conflict.
SEARCH_MAX = 10

# Per address found: can we log in, and is it an Oradio4? Every Oradio version has its own folder
# in the home directory (Oradio3, Oradio4, ...), so only the folder tells.
# Oradio4: the LED pins come from Main/gpio_service.py and constants.env ON THAT ORADIO
# (oradiotest.apparaat), so each Oradio blinks with the pins of its own software version.
PROBE_SH = r'''
echo "ORADIO4=$([ -d ~/Oradio4 ] && echo ja || echo nee)"
echo "ORADIO_DIRS=$(cd ~ && ls -d Oradio* 2>/dev/null | tr '\n' ' ')"
echo "SERIAL=$(vcgencmd otp_dump 2>/dev/null | sed -n 's/^28://p')"
echo "HOSTNAME=$(hostname)"
echo "PINCTRL=$(command -v pinctrl >/dev/null && sudo -n pinctrl get >/dev/null 2>&1 && echo ja || echo nee)"
''' + apparaat.lees_bronnen_sh(("Main/gpio_service.py", "constants.env"))

# Blink all LEDs until the stop file appears, at most 60 s, then put every pin back as it was.
# pinctrl writes the GPIO registers directly, as install_resources/oradio-crash.sh does for the
# STOP LED; Oradio code is not touched, and the LEDs are as before once the question has been answered.
# Every blink has a stop file of its own (blink_script): with one fixed name, a quick answer could
# touch it before the script had started; the script's own "rm" at the start then removed it and
# the LEDs blinked on for 60 s, into the fresh start.
BLINK_STOP = "/tmp/oradio_ec_blink_stop"
BLINK_SH = (r'''
F=%s
P=%s
SAVED=$(sudo -n pinctrl get $P)
end=$((SECONDS + 60))
while [ ! -e "$F" ] && [ $SECONDS -lt $end ]; do
  sudo -n pinctrl set $P op dh; sleep 0.3
  sudo -n pinctrl set $P op dl; sleep 0.3
done
rm -f "$F"
echo "$SAVED" | while IFS= read -r line; do
  pin=${line%%%%:*}; pin=${pin// /}
  [ -n "$pin" ] || continue
  case "$line" in
    *" op "*"| hi"*) sudo -n pinctrl set "$pin" op dh ;;
    *" op "*) sudo -n pinctrl set "$pin" op dl ;;
    *) sudo -n pinctrl set "$pin" ip ;;
  esac
done
''')


def blink_script(stop_file: str, pins: list[int]) -> str:
    """BLINK_SH for one blink of these pins: it ends when stop_file appears (at most 60 s)."""
    return BLINK_SH % (shlex.quote(stop_file), ",".join(str(int(p)) for p in pins))


class Ticker:
    """A status line that keeps moving while a long remote step runs, so the tester sees the test
    is still going: a spinner, the elapsed time and a text that the step can update (.text).
    It appears only after a second (quick steps stay quiet), only on a terminal, and removes itself
    when the step ends. say() prints a normal line without garbling the status line."""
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
        self._clear()
        print(line, flush=True)


def progress_bar(fraction: float, width: int = 20) -> str:
    n = max(0, min(width, int(fraction * width)))
    return "[" + "#" * n + "-" * (width - n) + f"] {int(fraction * 100):3d}%"


def software_commit(gitinfo: str) -> str:
    """The commit of the software on the Oradio, from the gitinfo that oradio_install.sh writes in
    /var/log/oradio_sw_version.log:
      "Branch 'main' @ abc1234"           -> abc1234
      "Release 'v4.0.0-3-gabc1234'"       -> abc1234  (3 commits after the tag)
      "Release 'v4.0.0'"                  -> the commit of tag v4.0.0 in this checkout, if it has the tag
    Empty when it cannot be determined."""
    m = re.search(r"@ *([0-9a-f]{7,40})\b", gitinfo) or re.search(r"-g([0-9a-f]{7,40})'", gitinfo)
    if m:
        return m.group(1)
    m = re.fullmatch(r"Release '([^']+)'", gitinfo.strip())
    if m:
        try:
            out = subprocess.run(["git", "-C", str(REPO), "rev-parse", "--short", f"{m.group(1)}^{{commit}}"],
                                 capture_output=True, text=True, timeout=10, check=False)
            return out.stdout.strip() if out.returncode == 0 else ""
        except (OSError, subprocess.TimeoutExpired):
            return ""
    return ""


def sort_probes(probes: list[tuple[str, str, str, int, str]]) -> tuple[list[dict], list[dict], list[dict]]:
    """Sort the answers of PROBE_SH per address: (name, ip, method, exit code, output) ->
    (Oradio4s to blink, other devices, failed logins). Another Oradio version is skipped; an
    Oradio4 found under two addresses (same serial number) counts once."""
    oradio4s, others, failed, seen = [], [], [], {}
    for name, ip, method, code, out in probes:
        head = out.split(apparaat.SCHEIDING, 1)[0]  # the source files after it are not key=value lines
        info = dict(l.split("=", 1) for l in head.splitlines() if "=" in l)
        entry = {"naam": name, "ip": ip, "gevonden": method, "hostnaam": info.get("HOSTNAME"),
                 "serienummer": info.get("SERIAL", "").strip() or None}
        if code == 255 or "ORADIO4=" not in out:
            entry["resultaat"] = "SSH mislukt: " + (out.strip().splitlines() or ["geen melding"])[-1][:150]
            failed.append(entry)
        elif info["ORADIO4"].strip() != "ja":
            entry["resultaat"] = "geen Oradio4" + (f" ({info.get('ORADIO_DIRS', '').strip()})"
                                                   if info.get("ORADIO_DIRS", "").strip() else "")
            others.append(entry)
        elif entry["serienummer"] and entry["serienummer"] in seen:
            entry["resultaat"] = f"zelfde Oradio4 als {seen[entry['serienummer']]}"
            others.append(entry)
        else:
            entry["resultaat"] = "Oradio4"
            entry["knipperen"] = info.get("PINCTRL", "").strip() == "ja"
            try:
                bronnen = apparaat.splits_bronnen(out)
                entry["led_pins"] = apparaat.leds_uit(bronnen["Main/gpio_service.py"], bronnen["constants.env"])
                entry["led_pins_bron"] = "Oradio"
            except (KeyError, ValueError, SyntaxError):
                entry["led_pins"] = apparaat.led_pins()
                entry["led_pins_bron"] = "checkout (niet te lezen op de Oradio)"
            seen[entry["serienummer"]] = f"{name} ({ip})"
            oradio4s.append(entry)
    return oradio4s, others, failed


TIP_NOT_FOUND = ("Staat de Oradio aan en op het testnetwerk? Geef anders het IP-adres mee: --host <ip>"
                 " (op de Oradio: hostname -I)")


class TestcaseOradio:
    """What a step of a check may do on the Oradio (oradiotest.testcases): run a command,
    and wait for messages in oradio.log."""

    def __init__(self, check: "FinalCheck"):
        self.check = check

    def nu(self) -> int:
        try:
            return self.check.remote_now()
        except (ValueError, IndexError):  # no answer from the Oradio: then from this computer
            return int(time.time()) - 5

    def actie(self, script: str) -> tuple[int, str]:
        return self.check.r(script, 60)

    def wacht_op_log(self, meldingen: list[str], sinds: int, binnen: float) -> tuple[bool, list[str]]:
        return self.check.wait_for_log(meldingen, sinds, binnen)


class NotChosen(Exception):
    """Several Oradios found and the tester chose none of them: nothing is tested, no report."""


class Aborted(Exception):
    """Only for what makes every further test impossible: no SSH connection, the Oradio no longer
    reachable, or the device is not an Oradio4. The test stops and the report is written."""


class Oradio:
    """SSH connection with multiplexing: one password entry, fast successive commands."""

    def __init__(self, host: str, user: str, password: str | None):
        self.host, self.user = host, user
        self.tmp = Path(tempfile.mkdtemp(prefix="oradio_ec_"))
        self.ctl = self.tmp / "ctl"
        self.known_hosts = self.tmp / "known_hosts"
        self.env = os.environ.copy()
        if password:
            # Password via SSH_ASKPASS, so that after a dropped connection
            # (web interface test) it reconnects without new input.
            helper = self.tmp / "askpass.sh"
            helper.write_text('#!/bin/sh\nprintf "%s\\n" "$ORADIO_EC_PW"\n')
            helper.chmod(stat.S_IRWXU)
            self.env.update({"SSH_ASKPASS": str(helper), "SSH_ASKPASS_REQUIRE": "force",
                             "DISPLAY": self.env.get("DISPLAY", ":0"), "ORADIO_EC_PW": password})

    def _base(self) -> list[str]:
        return ["ssh", "-o", f"ControlPath={self.ctl}", "-o", "ControlMaster=auto",
                "-o", "ControlPersist=600", "-o", "ConnectTimeout=5",
                # Each device has its own host key on the same test network IP:
                # an empty known_hosts per test; the fingerprint goes into the report.
                "-o", f"UserKnownHostsFile={self.known_hosts}",
                "-o", "StrictHostKeyChecking=no", "-o", "LogLevel=ERROR",
                "-o", "ServerAliveInterval=2", "-o", "ServerAliveCountMax=2",
                f"{self.user}@{self.host}"]

    def run(self, script: str, timeout: float = 10, stdin: str | None = None) -> tuple[int, str]:
        cmd = self._base() + ["bash -c " + shlex.quote(script)]
        try:
            p = subprocess.run(cmd, input=stdin, capture_output=True, text=True,
                               timeout=timeout, env=self.env)
            return p.returncode, (p.stdout + p.stderr).strip()
        except subprocess.TimeoutExpired:
            return 124, f"time-out na {timeout}s"

    def run_stream(self, script: str, timeout: float, on_line) -> tuple[int, str]:
        """As run(), but hands every output line to on_line(line) as soon as it arrives, so a long
        command can show its progress. Lines end at a newline or a carriage return (dd progress)."""
        cmd = self._base() + ["bash -c " + shlex.quote(script)]
        p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, env=self.env)
        lines: queue.Queue = queue.Queue()

        def reader():
            buf = b""
            while True:
                chunk = os.read(p.stdout.fileno(), 4096)
                if not chunk:
                    break
                *parts, buf = re.split(rb"[\r\n]", buf + chunk)
                for part in parts:
                    if part.strip():
                        lines.put(part.decode(errors="replace"))
            if buf.strip():
                lines.put(buf.decode(errors="replace"))
            lines.put(None)

        threading.Thread(target=reader, daemon=True).start()
        end = time.monotonic() + timeout
        out: list[str] = []
        try:
            while True:
                try:
                    line = lines.get(timeout=0.2)
                except queue.Empty:
                    if time.monotonic() >= end:
                        return 124, "\n".join(out + [f"time-out na {timeout}s"])
                    continue
                if line is None:
                    break
                out.append(line)
                on_line(line)
            return p.wait(), "\n".join(out).strip()
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()

    def close(self):
        subprocess.run(["ssh", "-o", f"ControlPath={self.ctl}", "-O", "exit", self.host],
                       capture_output=True, env=self.env)
        shutil.rmtree(self.tmp, ignore_errors=True)


# The checks come from the catalogue (tests/catalogus/<id>.yaml): per check the ID, title, suites,
# the order on the Oradio, and the step name under which this script records the result.
CATALOGUS = catalogus.laad()
STAP_IDS = {c["stap"]: (c["id"], c["titel"]) for c in CATALOGUS if c.get("stap")}
TITELS = {c["id"]: c["titel"] for c in CATALOGUS}
# Code that is not a step of its own: choosing the Oradio happens before the test, run() is the test
NIET_IN_DE_LUS = {"choose_oradio", "run"}
NA_GESLAAGDE_TEST = {"s13_handover"}  # the handover only after a complete pass


def plan(suite: str, alleen: list[str] | None = None) -> list[tuple[int, str, object]]:
    """What runs on the Oradio in this suite, in order: (volgorde, "code", method name) once per
    method of the final check, and (volgorde, "stappen", check) per check with steps. With
    alleen, only those checks with steps run (the steps of the final check always run)."""
    code: dict[str, int] = {}
    stappen = []
    for c in catalogus.voor_suite(CATALOGUS, suite):
        for methode in catalogus.eindcontrole_code(c):
            if methode not in NIET_IN_DE_LUS:
                code[methode] = min(code.get(methode, 10**6), catalogus.volgorde(c))
        if c.get("stappen") and not catalogus.eindcontrole_code(c) and (not alleen or c["id"] in alleen):
            stappen.append((catalogus.volgorde(c), "stappen", c))
    items = [(v, "code", m) for m, v in code.items()] + stappen
    return sorted(items, key=lambda i: (i[0], 0 if i[1] == "code" else 1, str(i[2] if i[1] == "code" else i[2]["id"])))


def checks_van(methode: str, suite: str) -> list[dict]:
    """The checks that one method of the final check records in this suite."""
    return [c for c in catalogus.voor_suite(CATALOGUS, suite) if methode in catalogus.eindcontrole_code(c)]


def in_suite(check_id: str, suite: str) -> bool:
    return any(c["id"] == check_id and suite in c["suites"] for c in CATALOGUS)


def check_id(naam: str) -> tuple[str, str]:
    """Check-ID en titel voor een stapnaam; onbekende namen krijgen STAP-<naam>."""
    if naam in STAP_IDS:
        return STAP_IDS[naam]
    return "STAP-" + re.sub(r"[^A-Za-z0-9]+", "-", naam).strip("-").upper(), naam


class FinalCheck:
    def __init__(self, args, cfg, suite="eindcontrole"):
        self.args, self.cfg, self.suite = args, cfg, suite
        self.python_on_device = ""
        self.software_commit = ""  # commit of the software on the Oradio (from its version file)
        self.main: dict | None = None  # values from ~/Oradio4/Main on the Oradio (oradiotest.apparaat)
        self.main_fout = "niet gelezen"
        self.yaml_resultaten: list[dict] = []  # checks with steps (oradiotest.testcases)
        self.usb_device: str | None = None     # from s04_usb, for s04_usb_read_test
        self.ui = ConsoleBediening(invoer=read_line)
        self.tester_notes: list[dict] = []     # from judge(), for the next record_step
        self.start = time.monotonic()
        self.stamp = datetime.now()  # start of the test; the same for every file of this run
        self.steps: dict[str, dict] = {}
        self.report = {
            "test_id": str(uuid.uuid4()),
            "datum_tijd": datetime.now().astimezone().isoformat(timespec="seconds"),
            "host": cfg["host"],
            "script_versie": "7.0",
        }
        self.o: Oradio | None = None
        self.mark = 0  # remote epoch; log lines from this moment on
        self.start_epoch = 0  # remote epoch of the fresh start (0 = start of the current boot)
        self.rms_url = ""  # OradioRMS API base URL; empty = check RMS by hand
        self.rms_key = ""  # X-Api-Key for RMS
        self.handover_done = False  # step 13 (handover) was reached
        self.interrupted = False  # stopped with Ctrl-C or q
        self.created_files: list[Path] = []  # removed when the tester stops and cleans up (the log archive)

    # ---------- helpers ----------

    def file_name(self, suffix: str) -> Path:
        """A file in the report folder. Every file of one run starts with the same name as the
        report (oradiotest: <suite>_<serial>_<start time>, see Rapport.schrijf), so the report, log
        archive and music overview of a run sort together."""
        folder = Path(self.cfg["report_folder"])
        folder.mkdir(parents=True, exist_ok=True)
        serial = str(self.report.get("serienummer") or "onbekend").replace("/", "-")
        return folder / f"{self.suite}_{serial}_{self.stamp:%Y%m%d-%H%M%S}_{suffix}"

    def record_step(self, name: str, status: str, **evidence):
        # What the tester saw (judge() with n) goes with the step that asked it
        if self.tester_notes:
            notes = "\n".join(n["opmerking"] for n in self.tester_notes if n["opmerking"])
            issues = ", ".join(n["issue"] for n in self.tester_notes if n["issue"])
            if notes:
                evidence["opmerking"] = "\n".join(x for x in (evidence.get("opmerking"), notes) if x)
            if issues:
                evidence["issue"] = issues
            self.tester_notes = []
        self.steps[name] = {"status": status, "t_s": round(time.monotonic() - self.start, 1), **evidence}
        cid, _ = check_id(name)
        self.ui.status(status, cid, name, evidence.get("reden", ""), evidence.get("opmerking", ""))

    # All questions go through oradiotest.bediening, the same as in the checks with steps:
    # ">> question", answers j / n / q (q stops the test, exactly as Ctrl-C does).
    def ask(self, text: str) -> str:
        return self.ui.vraag(text)

    def yes_no(self, text: str) -> bool:
        """A choice (another Oradio, clean up, try again): j or n."""
        return self.ui.ja_nee(text)

    def judge(self, text: str) -> bool:
        """A verdict about the Oradio. With n the tester says what he saw and gives a GitHub issue;
        both go with the step that is recorded next (record_step)."""
        answer = self.ui.beoordeel(text)
        if not answer.ja:
            self.tester_notes.append({"opmerking": answer.opmerking, "issue": answer.issue})
        return answer.ja

    def r(self, script, timeout=10, stdin=None):
        return self.o.run(script, timeout=timeout, stdin=stdin)

    def log_lines_since(self, epoch: int) -> list[str]:
        # Oradio logs to ~/Oradio4/logging/oradio.log (with ANSI colours), not to journald:
        # in log_service.py syslog is only an emergency channel. logrotate runs every hour at
        # >250 kB (rotate 1, copytruncate), so oradio.log.1 is read as well.
        _, out = self.r(f"python3 -c {shlex.quote(LOG_PY)} {epoch}", 8)
        return out.splitlines()

    def wait_for_log(self, patterns: list[str], epoch: int, timeout: float) -> tuple[bool, list[str]]:
        """Wait until all patterns appear in the Oradio log (since epoch)."""
        end = time.monotonic() + timeout
        lines: list[str] = []
        while time.monotonic() < end:
            lines = self.log_lines_since(epoch)
            found = [p for p in patterns if any(p in r for r in lines)]
            if len(found) == len(patterns):
                return True, [r for r in lines if any(p in r for p in patterns)]
            time.sleep(0.4)
        return False, [r for r in lines if any(p in r for p in patterns)]

    def remote_now(self) -> int:
        _, out = self.r("date +%s", 5)
        return int(out.strip().splitlines()[-1])

    def i2c(self) -> dict:
        code, out = self.r(f"$HOME/.venv/bin/python3 -c {shlex.quote(I2C_PY)} {self.cfg['i2c_bus']}", 8)
        try:
            return json.loads(out.splitlines()[-1])
        except (ValueError, IndexError):
            return {"fout": out[-300:]}

    def failed_units(self) -> list[str]:
        _, out = self.r("systemctl --failed --no-legend --plain | awk '{print $1}'", 5)
        return [u for u in out.split() if u]

    def mpc_status(self) -> str:
        _, out = self.r("mpc status", 5)
        return out

    def mixer(self) -> int | None:
        _, out = self.r("amixer -c 0 cget name='Digital Playback Volume'", 5)
        m = re.search(r": values=(\d+)", out)
        return int(m.group(1)) if m else None

    # ---------- steps ----------
    def s01_connection_identity(self):
        code, out = self.r(r'''
echo "SERIAL=$(vcgencmd otp_dump | sed -n 's/^28://p')"
echo "VERSIE=$(cat /var/log/oradio_sw_version.log 2>/dev/null | tr -d '\n')"
echo "UPTIME=$(cut -d' ' -f1 /proc/uptime)"
echo "BOOT_ID=$(cat /proc/sys/kernel/random/boot_id)"
echo "WIFI=$(nmcli -t -f NAME,DEVICE connection show --active | grep -v ':lo$' | head -1)"
echo "WIFI_ACTIVE=$(nmcli -t -f NAME,TYPE connection show --active | awk -F: '$2 ~ /wireless/ {print $1; exit}')"
echo "HOSTKEY=$(ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub 2>/dev/null | cut -d' ' -f2)"
grep -E '^RMS_SERVER_(URL|KEY)=' ~/Oradio4/constants.env 2>/dev/null
# Is this an Oradio4? Every Oradio version has its own folder in the home directory (Oradio3,
# Oradio4, ...); service and version file have the same names in all of them, so only the folder tells
echo "ORADIO4=$([ -d ~/Oradio4 ] && echo ja || echo nee)"
echo "PYTHON=$(python3 --version 2>&1 | cut -d' ' -f2)"
echo "ORADIO_DIRS=$(cd ~ && ls -d Oradio* 2>/dev/null | tr '\n' ' ')"
echo "HOSTNAME=$(hostname)"
true  # the exit code must reflect the SSH connection, not whether the last lookup found something
''', 15)
        # ssh itself exits with 255 when it cannot connect or log in
        if code == 255 or "SERIAL=" not in out:
            last = (out.strip().splitlines() or ["geen melding"])[-1][:200]
            self.record_step("01 Verbinding", REJECTED, reden=f"SSH niet bereikbaar ({last})", uitvoer=out[-300:])
            raise Aborted("geen SSH-verbinding")
        info = dict(l.split("=", 1) for l in out.splitlines() if "=" in l)
        if info.get("ORADIO4", "").strip() != "ja":
            found = info.get("ORADIO_DIRS", "").split()
            self.record_step("01 Oradio4", REJECTED,
                             reden="dit apparaat is geen Oradio4 (geen map ~/Oradio4"
                                   + (f"; gevonden: {', '.join(found)}" if found else "") + ")",
                             hostnaam=info.get("HOSTNAME"), adres=self.report.get("adres"))
            raise Aborted(f"'{info.get('HOSTNAME', '?')}' op {self.o.host} is geen Oradio4; controleer --host")
        self.record_step("01 Oradio4", PASSED, hostnaam=info.get("HOSTNAME"))
        self.python_on_device = info.get("PYTHON", "").strip()
        self.s01_python()
        serial = info.get("SERIAL", "").strip()
        self.report.update({"serienummer": serial, "boot_id": info.get("BOOT_ID"),
                            "uptime_s": info.get("UPTIME"), "ssh_hostkey": info.get("HOSTKEY")})
        try:
            v = json.loads(info.get("VERSIE") or "{}")
            version = f'{v.get("dtstamp", "?")} ({v.get("gitinfo", "?")})'
            gitinfo = v.get("gitinfo", "")
        except ValueError:
            version, gitinfo = "ongeldig", ""
        self.report["softwareversie"] = version
        self.software_commit = software_commit(gitinfo)
        print(f"Serienummer: {serial}   Versie: {version}   Netwerk: {info.get('WIFI')}")
        # The serial number comes from the Oradio itself (OTP memory, same source as RMS)
        if re.fullmatch(r"[0-9a-fA-F]{8}", serial):
            self.record_step("01 Identiteit", PASSED, serienummer=serial)
        else:
            self.record_step("01 Identiteit", REJECTED, reden=f"serienummer niet leesbaar ({serial!r})")
        self.s01_software_version(version)
        self.read_main_values()
        self.test_wifi_check(info.get("WIFI_ACTIVE", "").strip())
        self.rms_setup(info)

    def s01_python(self):
        """SYS-02: the Oradio runs the same Python as the regression (.python-version in the repo)."""
        verwacht = (REPO / ".python-version").read_text(encoding="utf-8").strip()
        evidence = dict(oradio=self.python_on_device, verwacht=verwacht)
        if self.python_on_device == verwacht:
            self.record_step("01 Python", PASSED, **evidence)
        else:
            self.record_step("01 Python", REJECTED, reden=f"Python {self.python_on_device or '?'} op de Oradio,"
                             f" {verwacht} verwacht", **evidence)

    def s01_software_version(self, version: str):
        """SW-01. Eindcontrole: the version must be on the approved list (approved_versions).
        Functional test: it runs on whatever is being verified, often a fresh build of main that is
        on no list, so the version and commit only have to be readable; they go into the report.
        Both note when the tests come from another commit than the software on the Oradio."""
        tests = git_info(REPO).get("commit", "")
        evidence = dict(versie=version, commit=self.software_commit or "onbekend", tests_commit=tests)
        if self.software_commit and tests and not self.software_commit.startswith(tests[:7]) \
                and not tests.startswith(self.software_commit[:7]):
            evidence["opmerking"] = f"tests van commit {tests}, software van commit {self.software_commit}"
        if self.suite != "eindcontrole":
            if version == "ongeldig" or "?" in version:
                self.record_step("01 Softwareversie", INCOMPLETE, reden="softwareversie niet leesbaar", **evidence)
            else:
                self.record_step("01 Softwareversie", PASSED, **evidence)
            return
        approved = self.cfg["approved_versions"]
        if not approved:
            self.record_step("01 Softwareversie", INCOMPLETE, reden="geen goedgekeurde lijst ingesteld", **evidence)
        elif any(g in version for g in approved):
            self.record_step("01 Softwareversie", PASSED, **evidence)
        else:
            self.record_step("01 Softwareversie", REJECTED, reden="niet op goedgekeurde lijst", **evidence)

    def test_wifi_check(self, active: str):
        """Test wifi at the start. Always recorded in the report; with remove_test_wifi on, the
        profile to remove must be known and in use, otherwise the step is incomplete (and a test
        that is not complete never removes anything)."""
        ssid = self.cfg["test_wifi_ssid"]
        remove = self.cfg["remove_test_wifi"]
        self.report["testwifi"] = {"test_wifi_ssid": ssid, "verwijderen_ingesteld": remove,
                                   "actief_netwerk": active or None, "resultaat": "niet verwijderd"}
        if not remove:
            self.report["testwifi"]["resultaat"] = "niet verwijderd: remove_test_wifi staat uit"
            return
        if not ssid:
            reason = "remove_test_wifi staat aan, maar test_wifi_ssid is leeg"
            self.report["testwifi"]["resultaat"] = f"niet verwijderd: {reason}"
            self.record_step("01 Testwifi", INCOMPLETE, reden=reason)
        elif active != ssid:
            reason = f"Oradio niet verbonden met '{ssid}' (actief: {active or 'geen'})"
            self.report["testwifi"]["resultaat"] = f"niet verwijderd: {reason}"
            self.record_step("01 Testwifi", INCOMPLETE, reden=reason)
        else:
            self.record_step("01 Testwifi", PASSED, actief_netwerk=active)

    def rms_setup(self, info: dict):
        """RMS address and key: from the config, else as the Oradio itself uses them. Checked once
        here, so a problem shows at the start instead of at step 11; on failure RMS is checked by hand."""
        rms = self.cfg["rms"]
        if not rms["automatic"]:
            return
        url = rms["url"] or re.sub(r"/records/?$", "", info.get("RMS_SERVER_URL", "").strip())
        key = rms["key"] or info.get("RMS_SERVER_KEY", "").strip()
        if not (url and key):
            print(f"RMS: adres of sleutel niet gevonden; RMS wordt handmatig gecontroleerd")
            return
        ok, text = rms_check_key(url, key)
        self.report["rms_api"] = {"url": url, "controle": text}   # the key itself is not reported
        print(f"RMS: {text}" + ("" if ok else "; RMS wordt handmatig gecontroleerd"))
        if ok:
            self.rms_url, self.rms_key = url, key

    def s02_fresh_start(self):
        """Restart the Oradio service with empty logs, so the test begins from a clean start-up.

        Only the logs that the Oradio service writes itself are emptied. usb.log, mpd.log,
        boot.log, install.log and usb_sync.log are kept: the service does not rewrite those on a
        restart, and install/usb_sync are the history of the device.
        Everything first goes as an archive to the test computer; if that fails, nothing is erased."""
        if not self.cfg.get("fresh_start", True):
            return
        # 1. Archive of all logs to the test computer
        code, out = self.r("cd ~/Oradio4/logging && tar czf - --ignore-failed-read *.log *.log.* 2>/dev/null"
                           " | base64 -w0", 60)
        archive = self.file_name("logs_voor_test.tar.gz")
        try:
            data = base64.b64decode(out.strip().splitlines()[-1], validate=True)
            if len(data) < 20:
                raise ValueError("leeg archief")
            archive.write_bytes(data)
            self.created_files.append(archive)
            self.report["logs_voor_test"] = str(archive)
        except (ValueError, IndexError) as e:
            # Nothing is erased without a copy: no fresh start, the other tests use the logs since boot
            self.record_step("02 Verse start", REJECTED, reden=f"logs niet veiliggesteld ({e}); geen verse start, niets gewist")
            return
        # 2. Stop, empty, start
        print(f"Verse start: Oradio en MPD worden herstart, wacht op het startgeluid...")
        # Same order as tools/USB_sync.sh: stop oradio, mpd, mpd.socket (otherwise
        # the socket starts mpd again as soon as someone connects); start in reverse order,
        # so that mpd takes over its sockets from mpd.socket. This makes the Oradio really silent.
        script = "\n".join([
            "set -e",
            # Only stop what is running; record what was already not running
            'for u in oradio mpd mpd.socket; do',
            '  if systemctl is-active --quiet "$u"; then sudo -n systemctl stop "$u"; echo "GESTOPT=$u";',
            '  else echo "NIET_ACTIEF=$u"; fi',
            'done',
            "cd ~/Oradio4/logging",
            "rm -f oradio.log.1 traceback1.log traceback2.log",
            'for f in oradio.log traceback.log crash.log rms.log; do [ -e "$f" ] && : > "$f"; done',
            'echo "EPOCH=$(date +%s)"',
            # oradio.service allows 2 starts per 15 minutes (StartLimitBurst=2,
            # StartLimitIntervalSec=900). Boot + the fresh start of a first run use both; the
            # fresh start of a second run within 15 minutes would hit the limit, the unit goes
            # to FAILED and OnFailure= runs oradio-crash.sh, which reboots the Oradio and sends
            # a crash report to RMS. Our stop/start is deliberate, not a crash, so reset the
            # start counter first. A real crash during the test is still counted.
            "sudo -n systemctl reset-failed oradio",
            "sudo -n systemctl reset-failed mpd mpd.socket || true",
            "sudo -n systemctl start mpd.socket",
            "sudo -n systemctl start mpd",
            "sudo -n systemctl start oradio",
            "echo KLAAR",
        ])
        code, out = self.r(script, 60)
        m = re.search(r"EPOCH=(\d+)", out)
        if code != 0 or not m or "KLAAR" not in out:
            self.record_step("02 Verse start", REJECTED, reden="herstart mislukt", uitvoer=out[-300:])
            return
        self.start_epoch = int(m.group(1))
        not_active = re.findall(r"NIET_ACTIEF=(\S+)", out)
        self.report["diensten_voor_verse_start"] = {
            "gestopt": re.findall(r"GESTOPT=(\S+)", out), "draaiden_niet": not_active}
        if not_active:
            print(f"Let op: draaiden niet voor de verse start: {', '.join(not_active)}")
        # 3. Wait until start-up is complete (last STARTUP step in oradio_control.py)
        t0 = time.monotonic()
        limit = self.cfg["fresh_start_timeout_s"]
        ok, _ = self.wait_for_log(["STARTUP web service"], self.start_epoch, limit)
        duration = round(time.monotonic() - t0, 1)
        if ok:
            time.sleep(2)  # let the start sound and the transition to Idle finish
            self.record_step("02 Verse start", PASSED, opstartduur_s=duration, archief=str(archive))
        else:
            self.record_step("02 Verse start", REJECTED, reden=f"opstart niet binnen {limit} s afgerond", archief=str(archive))

    # Steps 03-05 used to be one method (s03_automatic). Each now has its own code, so that an error
    # in one does not make the others incomplete, and the catalogue decides per check in which suite
    # and order it runs (the read test only in the final check).
    def s03_power(self):
        """PWR-01: log line from the current boot + independent register readout + undervoltage."""
        lines = self.log_lines_since(self.start_epoch)  # since fresh start (or boot)
        pwr = [r for r in lines if "Power supply:" in r or "operating profiles" in r]
        i2c = self.i2c()
        _, thr = self.r("vcgencmd get_throttled", 5)
        m = re.search(r"0x([0-9a-fA-F]+)", thr)
        throttled = int(m.group(1), 16) if m else None
        pd = i2c.get("pd_status0")
        volt = PD_VOLT.get(pd >> 4) if isinstance(pd, int) else None
        amp = PD_AMP[pd & 0x0F] if isinstance(pd, int) else None
        want = self.cfg["supply_voltage"]
        log_ok = any(f"Power supply: {want}V" in r for r in pwr)
        log_error = any("operating profiles" in r for r in pwr)
        evidence = dict(logregels=pwr[-2:], pd_contract=f"{volt}V @ {amp}A", get_throttled=thr.strip(),
                        pd_fout=i2c.get("pd_status0_fout"), uptime_s=self.report.get("uptime_s"))
        # The PD register is the primary source: it gives the current contract. The start-up line
        # is extra evidence, but logrotate (250 kB, every hour, 1 copy) throws it away if the
        # Oradio has been on for longer. A missing log line is then not an error.
        if throttled is not None and throttled & 0x50005:
            self.record_step("03 Voeding", REJECTED, reden="onderspanning/throttling sinds boot", **evidence)
        elif log_error or (volt is not None and volt != want):
            self.record_step("03 Voeding", REJECTED, reden=f"contract {volt}V, verwacht {want}V", **evidence)
        elif volt == want or (volt is None and log_ok):
            remark = "" if log_ok else "opstartregel niet meer in log (geroteerd); register is leidend"
            self.record_step("03 Voeding", PASSED, opmerking=remark, **evidence)
        else:
            self.record_step("03 Voeding", INCOMPLETE, reden="PD-register niet leesbaar en geen 12V-logregel", **evidence)
        self.report["i2c_start"] = i2c

    def s03_services(self):
        """SVC-01: Oradio, MPD and NetworkManager active, no restarts, no StateError, no failed units."""
        lines = self.log_lines_since(self.start_epoch)
        code, out = self.r("for s in oradio mpd NetworkManager; do echo \"$s=$(systemctl is-active $s)\"; done;"
                           " echo NRESTART=$(systemctl show oradio -p NRestarts --value)", 8)
        d = dict(l.split("=", 1) for l in out.splitlines() if "=" in l)
        nok = [k for k in ("oradio", "mpd", "NetworkManager") if d.get(k) != "active"]
        state_err = [r for r in lines if "→ StateError" in r]
        failed = self.failed_units()
        if nok or state_err or failed or d.get("NRESTART", "0") not in ("0", ""):
            self.record_step("03 Diensten", REJECTED, reden=f"niet actief: {nok}, mislukt: {failed}, "
                             f"StateError: {len(state_err)}, herstarts: {d.get('NRESTART')}", diensten=d,
                             mislukte_diensten=failed)
        else:
            self.record_step("03 Diensten", PASSED, diensten=d)

    def s03_storage(self):
        """STO-01: root file system writable and enough free space."""
        _, out = self.r("echo \"OPTIONS=$(findmnt -no OPTIONS /)\"; echo \"FREE_KB=$(df -Pk / | awk 'NR==2{print $4}')\"", 5)
        d = dict(l.split("=", 1) for l in out.splitlines() if "=" in l)
        options = d.get("OPTIONS", "").split(",")
        free_mb = int(d["FREE_KB"]) // 1024 if d.get("FREE_KB", "").isdigit() else None
        evidence = dict(opties=d.get("OPTIONS"), vrij_mb=free_mb)
        if "rw" not in options:
            self.record_step("03 Opslag", REJECTED, reden="root-bestandssysteem niet schrijfbaar", **evidence)
        elif free_mb is None:
            self.record_step("03 Opslag", INCOMPLETE, reden="vrije ruimte niet leesbaar", **evidence)
        elif free_mb < self.cfg["min_free_disk_mb"]:
            self.record_step("03 Opslag", REJECTED, reden=f"te weinig vrije ruimte ({free_mb} MB)", **evidence)
        else:
            self.record_step("03 Opslag", PASSED, **evidence)

    def s04_usb(self):
        """STK-01/02 (presets, invalid files) and STK-03 (the stick itself)."""
        self.usb_content()
        self.usb_device = self.usb_hardware()

    def s04_usb_read_test(self):
        """STK-04, after s04_usb (needs the device) and before s04_usb_communication (which then also
        sees USB resets caused by reading)."""
        if self.usb_device:
            self.usb_read_test(self.usb_device)
        elif self.cfg["usb"]["read_test"]:
            self.record_step("04 USB leestest", INCOMPLETE, reden="niet uitgevoerd: geen stick gevonden (zie STK-03)")

    def s04_usb_communication(self):
        """STK-05: kernel messages about the stick since the fresh start."""
        self.usb_communication()

    def s05_logs_at_start(self):
        """LOG-01: system/kernel (journald, priority err+) and Oradio ERROR/CRITICAL from oradio.log."""
        lines = self.log_lines_since(self.start_epoch)
        _, sysout = self.r("sudo -n journalctl -b -p err -o cat --no-pager | grep -v '^$' | tail -200", 8)
        ora = [r for r in lines if re.search(r" - (ERROR|CRITICAL) - ", r)]
        self.classify_logs("05 Logs bij opstart", sysout.splitlines(), ora)

    def usb_content(self):
        """Two checks on the content of the stick, without a reference:
        1. presets: each button points to an existing folder or playlist with something playable;
           this shows the stick is readable and correctly configured;
        2. invalid files: nothing in Muziek that Muziek/.mpdignore excludes."""
        t0 = time.monotonic()
        with Ticker("USB-inhoud controleren (presets, ongeldige bestanden)", self.cfg["usb"]["timeout_s"]):
            code, out = self.r(f"python3 -c {shlex.quote(USB_CONTENT_PY)}", self.cfg["usb"]["timeout_s"])
        self.report["usb_controle_duur_s"] = round(time.monotonic() - t0, 1)
        try:
            o = json.loads(out.strip().splitlines()[-1])
        except (ValueError, IndexError):
            reason = (f"geen antwoord binnen {self.cfg['usb']['timeout_s']} s" if code == 124
                      else "controle niet uitgevoerd")
            self.record_step("04 USB presets", INCOMPLETE, reden=reason, uitvoer=out[-300:])
            self.record_step("04 USB ongeldige bestanden", INCOMPLETE, reden="controle niet uitgevoerd")
            return
        # 1. Presets
        p = o.get("presets", {})
        errors = [f"{k} '{v.get('naam')}': {v['fout']}" for k, v in p.items() if v.get("fout")]
        if o.get("presets_fout"):
            errors.insert(0, f"presets.json niet leesbaar: {o['presets_fout']}")
        if errors:
            self.record_step("04 USB presets", REJECTED, reden="; ".join(errors), presets=p)
        else:
            self.record_step("04 USB presets", PASSED, presets=p)
        # 2. Invalid files
        evidence = dict(aantal=o.get("ongeldig_aantal"), voorbeelden=o.get("ongeldig", [])[:20],
                        extra_mpdignore=o.get("extra_mpdignore", []))
        if not o.get("mpdignore"):
            self.record_step("04 USB ongeldige bestanden", REJECTED,
                             reden=f"Muziek/.mpdignore niet leesbaar: {o.get('mpdignore_fout')}", **evidence)
        elif o.get("ongeldig_aantal"):
            self.record_step("04 USB ongeldige bestanden", REJECTED,
                             reden=f"{o['ongeldig_aantal']} ongeldig(e) bestand(en), bv. {', '.join(o['ongeldig'][:5])}",
                             **evidence)
        else:
            self.record_step("04 USB ongeldige bestanden", PASSED, **evidence)

    def usb_hardware(self) -> str | None:
        """The device mounted on /media/oradio: a USB device, with the filesystem and USB speed the
        Oradio4 (also a Raspberry Pi 3A+) expects and a serial number of its own. Returns the device (/dev/sdX) for the read
        test, or None when it cannot be determined."""
        u = self.cfg["usb"]
        script = r'''
PART=$(findmnt -n -o SOURCE -M /media/oradio)
echo "PARTITION=$PART"
echo "FSTYPE=$(findmnt -n -o FSTYPE -M /media/oradio)"
PARENT=$(lsblk -ndo PKNAME "$PART" 2>/dev/null)
[ -n "$PARENT" ] || exit 0
echo "DEVICE=/dev/$PARENT"
echo "TRAN=$(lsblk -ndo TRAN "/dev/$PARENT")"
echo "MODEL=$(lsblk -ndo MODEL "/dev/$PARENT" | sed 's/ *$//')"
echo "SERIAL=$(lsblk -ndo SERIAL "/dev/$PARENT" | sed 's/ *$//')"
echo "SIZE=$(lsblk -bndo SIZE "/dev/$PARENT")"
echo "USAGE=$(df -P /media/oradio | awk 'NR==2{print $5}')"
echo "MPD_SONGS=$(mpc stats 2>/dev/null | awk '/Songs:/{print $2}')"
# The USB speed sits in the sysfs directory of the USB device, a few levels above the disk
SYS=$(readlink -f "/sys/class/block/$PARENT/device")
while [ -n "$SYS" ] && [ "$SYS" != "/" ]; do
    if [ -f "$SYS/idVendor" ] && [ -f "$SYS/speed" ]; then echo "SPEED=$(cat "$SYS/speed")"; break; fi
    SYS=$(dirname "$SYS")
done
true
'''
        with Ticker("USB-stick zelf controleren", 10):
            code, out = self.r(script, 10)
        info = dict(l.split("=", 1) for l in out.splitlines() if "=" in l)
        self.report["usb_hardware"] = info
        device = info.get("DEVICE", "")
        if not device:
            self.record_step("04 USB hardware", INCOMPLETE, reden="USB-stick niet als apparaat te vinden",
                             uitvoer=out[-300:], **info)
            return None
        problems = []
        if info.get("TRAN") != "usb":
            problems.append(f"geen USB-apparaat ({info.get('TRAN') or '?'})")
        if info.get("FSTYPE") != u["filesystem"]:
            problems.append(f"bestandssysteem {info.get('FSTYPE') or '?'} in plaats van {u['filesystem']}")
        if info.get("SPEED") != str(u["speed_mbps"]):
            problems.append(f"USB-snelheid {info.get('SPEED') or '?'} Mbps in plaats van {u['speed_mbps']}")
        if not info.get("SERIAL"):
            problems.append("stick heeft geen serienummer")
        if problems:
            self.record_step("04 USB hardware", INCOMPLETE, reden="; ".join(problems), **info)
        else:
            self.record_step("04 USB hardware", PASSED, **info)
        return device

    def usb_read_test(self, device: str):
        """Read test of the stick itself: blocks spread evenly from start to end, read straight from
        the device (O_DIRECT, so not from the cache), nothing written. An I/O error is a rejection;
        a test that does not finish or a stick that is too slow is incomplete."""
        u = self.cfg["usb"]
        if not u["read_test"]:
            return  # off in the config; in which suites it runs is in tests/catalogus/STK-04.yaml
        blocks, block_mb, min_speed = u["read_blocks"], u["read_block_mb"], u["min_read_mb_s"]
        # Per block: twice the time it takes at the minimum speed, at least 15 s
        per_block = max(15, int(2 * block_mb / min_speed))
        print(f"USB-leestest: {blocks} x {block_mb} MB lezen (hoogstens {blocks * per_block} s)...")
        count = block_mb // 4  # dd blocks of 4 MiB
        script = f'''
export LC_ALL=C
DEV={shlex.quote(device)}
SIZE=$(sudo -n blockdev --getsize64 "$DEV") || {{ echo "FOUT=blockdev"; exit 0; }}
TOTAL=$((SIZE / 4194304))
[ "$TOTAL" -ge {count * blocks} ] || {{ echo "FOUT=stick kleiner dan {block_mb * blocks} MB"; exit 0; }}
for I in $(seq 0 {blocks - 1}); do
    OFFSET=$(( (TOTAL - {count}) * I / {max(blocks - 1, 1)} ))
    echo "BLOCK=$I"
    sudo -n timeout {per_block} dd if="$DEV" of=/dev/null bs=4M count={count} skip=$OFFSET iflag=direct,fullblock status=progress 2>&1
    echo "RC=$?"
done
echo "KLAAR"
'''
        # Progress: dd reports the bytes read so far about once a second (status=progress);
        # after each block its speed is shown right away.
        total_mb = blocks * block_mb
        state = {"block": 0, "bytes": 0}

        def show(line: str):
            m = re.match(r"BLOCK=(\d+)", line)
            if m:
                state.update(block=int(m.group(1)), bytes=0)
            m = re.match(r"(\d+) bytes .*? copied,\s*([\d.]+) s", line)
            if m:
                state["bytes"] = int(m.group(1))
                state["secs"] = float(m.group(2))
            if line.startswith("RC=") and line != "RC=0":
                ticker.say(f"     | blok {state['block'] + 1}: niet goed gelezen")
            elif line == "RC=0" and state.get("secs"):
                position = round(state["block"] * 100 / max(blocks - 1, 1))
                ticker.say(f"     | {position:3}%: {state['bytes'] / state['secs'] / 1e6:.1f} MB/s")
            done_mb = state["block"] * block_mb + state["bytes"] / 1048576
            if line == "KLAAR":
                done_mb = total_mb
            ticker.text = (f"USB-leestest {progress_bar(done_mb / total_mb)}  blok {min(state['block'] + 1, blocks)}/{blocks}"
                           f"  {int(done_mb)}/{total_mb} MB")

        t0 = time.monotonic()
        with Ticker(f"USB-leestest {progress_bar(0)}  blok 1/{blocks}  0/{total_mb} MB",
                    blocks * per_block) as ticker:
            code, out = self.o.run_stream(script, blocks * per_block + 30, show)
        duration = round(time.monotonic() - t0, 1)
        results, failed = [], []
        for idx, section in re.findall(r"BLOCK=(\d+)\n(.*?)(?=BLOCK=|KLAAR|$)", out, re.S):
            # With status=progress dd prints interim lines in the same format; the last is the total.
            copied = re.findall(r"(\d+) bytes .*? copied,\s*([\d.]+) s", section)
            m = copied[-1] if copied else None
            rc = re.search(r"RC=(\d+)", section)
            position = round(int(idx) * 100 / max(blocks - 1, 1))
            if m and float(m[1]) > 0 and rc and rc.group(1) == "0":
                nbytes, secs = int(m[0]), float(m[1])
                results.append({"positie_pct": position, "bytes": nbytes, "duur_s": secs,
                                "MB_s": round(nbytes / secs / 1e6, 1)})
            else:
                failed.append({"positie_pct": position, "uitvoer": section.strip()[-200:]})
        total_bytes = sum(r["bytes"] for r in results)
        total_time = sum(r["duur_s"] for r in results)
        average = round(total_bytes / total_time / 1e6, 1) if total_time else None
        evidence = dict(meetpunten=results, mislukt=failed, gemiddelde_MB_s=average,
                        gelezen_MB=round(total_bytes / 1e6), testduur_s=duration)
        self.report["usb_leestest"] = evidence
        error = re.search(r"FOUT=(.*)", out)
        expected = block_mb * 1024 * 1024
        complete = len(results) == blocks and all(r["bytes"] == expected for r in results) and "KLAAR" in out
        if re.search(r"Input/output error|I/O error", out, re.I):
            self.record_step("04 USB leestest", REJECTED, reden="leesfout (I/O error) op de stick", **evidence)
        elif error or not complete:
            reason = error.group(1) if error else (f"time-out na {duration} s" if code == 124
                                                   else f"{len(failed)} van de {blocks} blokken niet gelezen")
            self.record_step("04 USB leestest", INCOMPLETE, reden=f"leestest niet afgerond: {reason}", **evidence)
        elif average < min_speed:
            self.record_step("04 USB leestest", INCOMPLETE,
                             reden=f"leessnelheid {average} MB/s, minder dan {min_speed} MB/s", **evidence)
        else:
            self.record_step("04 USB leestest", PASSED, **evidence)

    def usb_communication(self):
        """Kernel messages since the fresh start (or boot) that point to a problem with the stick or
        the USB connection, such as a reset or disconnect. Only messages below priority err: those
        of err and higher (I/O and FAT errors) belong to the log checks of steps 05 and 12, so a
        line is judged by one step only."""
        since = f"--since @{self.start_epoch}" if self.start_epoch else "-b"
        code, out = self.r(f"sudo -n journalctl -k -p warning..debug {since} -o cat --no-pager", 10)
        if code != 0:
            self.record_step("04 USB communicatie", INCOMPLETE, reden="kernelmeldingen niet leesbaar",
                             uitvoer=out[-300:])
            return
        patterns = self.cfg["usb"]["kernel_patterns"]
        found = list(dict.fromkeys(l for l in out.splitlines() if matches(l, patterns)))
        if found:
            self.record_step("04 USB communicatie", INCOMPLETE, reden=f"{len(found)} verdachte kernelmelding(en)",
                             meldingen=found[:20])
        else:
            self.record_step("04 USB communicatie", PASSED, vanaf="verse start" if self.start_epoch else "boot")

    def classify_logs(self, name: str, system: list[str], oradio: list[str]):
        """Oradio ERROR/CRITICAL = rejection, unless explicitly allowed.
        System messages: rejection pattern = rejection, allowed = ignore, rest = the tester assesses."""
        lr = self.cfg["log_lines"]
        system = list(dict.fromkeys(system))  # remove duplicate lines, keep the order
        oradio = list(dict.fromkeys(oradio))
        rejected = [r for r in oradio if not matches(r, lr.get("oradio_allowed", []))]
        rejected += [r for r in system if matches(r, lr.get("system_reject", []))]
        rest = [r for r in system if r not in rejected and not matches(r, lr.get("system_allowed", []))]
        if rejected:
            self.record_step(name, REJECTED, reden=f"{len(rejected)} afkeurmelding(en)", afkeur=rejected[:20], te_beoordelen=rest[:20])
        elif rest:
            print("\n".join("     | " + r[:160] for r in rest[:15]))
            verdict = self.judge(f"{len(rest)} onbekende foutmelding(en) hierboven. Zijn deze bekend en onschuldig?")
            self.record_step(name, PASSED if verdict else REJECTED,
                             reden="" if verdict else "onbekende logmeldingen niet vrijgegeven",
                             te_beoordelen=rest[:20], oordeel_testpersoon=verdict)
        else:
            self.record_step(name, PASSED)

    def s06_buttons(self):
        """All five buttons in one go: press Play, 1, 2, 3, Stop briefly one after another.
        The log must show the button press and the matching state for each button; then one question
        for the LEDs and the sound."""
        self.mark = self.remote_now()
        buttons = [("Play", "ButtonPlay", "StatePlay"),
                   ("1", "ButtonPreset1", "StatePreset1"),
                   ("2", "ButtonPreset2", "StatePreset2"),
                   ("3", "ButtonPreset3", "StatePreset3"),
                   ("Stop", "ButtonStop", "StateStop")]
        self.ask("Druk KORT na elkaar op Play, 1, 2, 3 en Stop (wacht bij elke knop tot je muziek hoort), "
                 "en druk daarna op Enter")
        patterns = [p for _, button, state in buttons for p in (f"Short press:{button}", f"→ {state}")]
        ok, lines = self.wait_for_log(patterns, self.mark, 8)
        per_button, missing = {}, []
        for label, button, state in buttons:
            pressed = any(f"Short press:{button}" in r for r in lines)
            state_seen = any(f"→ {state}" in r for r in lines)
            per_button[label] = {"knopdruk": pressed, "toestand": state_seen}
            if not (pressed and state_seen):
                missing.append(label)
        mpc = self.mpc_status()
        silent = "[playing]" not in mpc
        led = self.judge("Brandde bij elke knop de juiste LED, en hoorde je bij Play, 1, 2 en 3 muziek?")
        evidence = dict(knoppen=per_button, mpc_na_stop=mpc.splitlines()[:2], leds_bevestigd=led)
        if missing:
            self.record_step("06 Knoppen", REJECTED,
                             reden=f"geen knopdruk of toestand in de log voor: {', '.join(missing)}", **evidence)
        elif not silent:
            self.record_step("06 Knoppen", REJECTED, reden="muziek speelt nog na Stop", **evidence)
        elif not led:
            self.record_step("06 Knoppen", REJECTED, reden="LED of geluid niet in orde", **evidence)
        else:
            self.record_step("06 Knoppen", PASSED, **evidence)

    def read_main_values(self):
        """Read the limits the Oradio itself uses from ~/Oradio4 on the Oradio (VOL-01, LGT-01)."""
        _, out = self.r(apparaat.lees_bronnen_sh(), 15)
        try:
            self.main = apparaat.waarden_uit_main(apparaat.splits_bronnen(out))
            self.main_fout = ""
        except (ValueError, SyntaxError) as e:
            self.main, self.main_fout = None, str(e)
        self.report["waarden_uit_main"] = self.main or {"fout": self.main_fout}

    def volume_limits(self) -> dict:
        """The volume range from Main/volume_control.py, with the mixer maximum that amixer reports.
        Raises ValueError when they cannot be read."""
        if not self.main:
            raise ValueError(f"waarden uit Main/ niet te lezen ({self.main_fout})")
        _, out = self.r("amixer -c 0 cget name='Digital Playback Volume'", 10)
        m = re.search(r"max=(\d+)", out)
        if not m:
            raise ValueError("mixerbereik niet te lezen (amixer)")
        return self.limits_from_main(self.main["volume"], int(m.group(1)), self.cfg["volume"])

    @staticmethod
    def limits_from_main(volume: dict, mixer_max: int, v: dict) -> dict:
        """Mixer range for VOL_MIN..VOL_MAX, and the volume change that turning the knob
        min_range_adc should give along the line from Main/ (the old fixed 30)."""
        low, high = apparaat.mixer_bereik(volume, mixer_max)
        per_adc = (high - low) / (volume["ADC_MAX"] - volume["ADC_MIN"])
        return {"mixer_min": low, "mixer_max": high, "adc_min": volume["ADC_MIN"], "adc_max": volume["ADC_MAX"],
                "min_range_mixer": int(v["min_range_adc"] * per_adc)}

    def s07_volume(self):
        """Does the volume follow the knob? The tester turns the knob down and up once; the
        script follows the knob (ADC) and the set volume (mixer) live and stops by itself as
        soon as the volume has followed the knob in both directions, within a maximum waiting time."""
        try:
            limits = self.volume_limits()
        except ValueError as e:
            self.record_step("07 Volume", INCOMPLETE, reden=str(e))
            return
        v = {**self.cfg["volume"], **limits}
        limit = float(v.get("timeout_s", 20))
        step_min = v["min_range_mixer"]
        self.ask("Druk op Play en wacht tot je muziek hoort. Druk dan op Enter")
        print(f"Draai de volumeknop een keer flink zachter en weer harder (of andersom)")
        command = self.o._base() + ["bash -c " + shlex.quote(
            f"$HOME/.venv/bin/python3 -c {shlex.quote(VOLUME_PY)} {self.cfg['i2c_bus']} {limit}")]
        process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, text=True, env=self.o.env)
        points, raw = [], []
        down = up = False
        top = bottom = None
        followed = False
        deadline = time.monotonic() + limit + 5
        try:
            for line in process.stdout:
                raw.append(line)
                parts = line.split()
                if len(parts) != 2 or not all(d.lstrip("-").isdigit() for d in parts):
                    continue
                adc, mix = int(parts[0]), int(parts[1])
                points.append((adc, mix))
                if adc < 0 or mix < 0:
                    continue
                # A direction counts once the volume moved at least step_min away from the
                # highest (for down) or lowest (for up) value seen so far.
                top = mix if top is None else max(top, mix)
                bottom = mix if bottom is None else min(bottom, mix)
                if not down and top - mix >= step_min:
                    down = True
                    print(f"  zachter: gezien")
                if not up and mix - bottom >= step_min:
                    up = True
                    print(f"  harder: gezien")
                if down and up and self.volume_follows(points, v)[0]:
                    followed = True
                    break
                if time.monotonic() > deadline:
                    break
        finally:
            process.kill()
            process.wait()
        if followed:
            print(f"  volume volgt de knop, je kunt stoppen met draaien")
        else:
            print(f"  geen goede volumeverandering gezien binnen {int(limit)} s")
        ok, errors, measured = self.volume_follows(points, v)
        if not (down and up):
            errors.insert(0, "volume ging niet beide kanten op mee ("
                             + ", ".join(r for r, seen in (("zachter", down), ("harder", up)) if not seen)
                             + " niet gezien)")
        heard = self.judge("Volgde het hoorbare volume de knop, zonder vervorming?")
        evidence = dict(metingen=len(points), zachter_gezien=down, harder_gezien=up, gehoord=heard,
                        grenzen_uit_main=limits, **measured)
        if measured["metingen_geldig"] < 5:
            self.record_step("07 Volume", INCOMPLETE, reden="te weinig metingen",
                             uitvoer="".join(raw)[-300:], **evidence)
        elif not errors and followed and heard:
            self.record_step("07 Volume", PASSED, **evidence)
        else:
            self.record_step("07 Volume", REJECTED,
                             reden="; ".join(errors) or "hoorbaar volume volgde de knop niet, of vervormd", **evidence)

    @staticmethod
    def volume_follows(points: list[tuple[int, int]], v: dict) -> tuple[bool, list[str], dict]:
        """Judge the measured (adc, mixer) points: enough knob movement, enough volume change,
        and the volume moving with the knob. Returns (ok, reasons, report values)."""
        pairs = [p for p in points if p[0] >= 0 and p[1] >= 0]
        adc = [p[0] for p in pairs]
        mix = [p[1] for p in pairs]
        corr = rank_correlation(adc, mix) if len(pairs) >= 5 else None
        measured = dict(metingen_geldig=len(pairs),
                        adc_bereik=[min(adc), max(adc)] if adc else None,
                        mixer_bereik=[min(mix), max(mix)] if mix else None,
                        correlatie=round(corr, 2) if corr is not None else None)
        errors = []
        if not adc or max(adc) - min(adc) < v.get("min_range_adc", 300):
            errors.append("knop te weinig gedraaid of ADC reageert niet")
        if not mix or max(mix) - min(mix) < v["min_range_mixer"]:
            errors.append("volume veranderde te weinig")
        outside = [m for m in mix if not v["mixer_min"] - 1 <= m <= v["mixer_max"] + 1]
        if outside:
            errors.append(f"volume buiten het bereik uit Main/ ({v['mixer_min']}–{v['mixer_max']}): "
                          f"{min(outside)}–{max(outside)}")
        if corr is None or corr < v.get("min_correlation", 0.8):
            errors.append("volume volgt de knop niet")
        return not errors, errors, measured

    def play_until_answer(self, command: str, question: str, choices: tuple[str, ...]) -> str:
        """Play a sound on the Oradio over and over until the tester answers.
        The sound runs as a background loop on the Oradio and is stopped after the answer."""
        marker = "oradio_ec_geluid"
        loop = f"while true; do {command} >/dev/null 2>&1; sleep 0.7; done"
        process = subprocess.Popen(self.o._base() + ["bash -c " + shlex.quote(f"bash -c {shlex.quote(loop)} {marker}")],
                                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, env=self.o.env)
        try:
            while True:
                choice = self.ask(question).lower()
                if choice in choices:
                    return choice
        finally:
            self.r(f"pkill -f '[{marker[0]}]{marker[1:]}'; pkill -x speaker-test; pkill -x aplay; true", 5)
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()

    def s08_speakers(self):
        """Per channel the voice 'Front Left' or 'Front Right' (speaker-test -t wav), repeated
        until the tester answers. Both speakers sit in one cabinet and sound
        along; the speaker that receives the channel is clearly the loudest. Which side that is per
        channel is set in channel_to_speaker."""
        evidence = {}
        if self.cfg["channel_test"]:
            print(f"Druk op Stop (muziek uit) en ga VOOR de Oradio staan.")
            self.ask("Druk op Enter om te beginnen. Luister vlakbij elke luidspreker")
            answers = []
            mapping = self.cfg.get("channel_to_speaker", {"1": "l", "2": "r"})
            for channel, text in ((1, "'Front Left'"), (2, "'Front Right'")):
                command = f"speaker-test -D default -c 2 -s {channel} -t wav -l 1"
                expected = mapping[str(channel)]
                name = "links" if expected == "l" else "rechts"
                choice = self.play_until_answer(
                    command, f"Welke luidspreker speelt {text} het HARDST (vanaf de voorkant)?"
                             " [l=links / r=rechts / g=geen geluid / q=stoppen]", ("l", "r", "g"))
                # Expected side loudest = passed; no sound or the wrong side = rejection
                # (speaker defective or wired differently).
                a = choice == expected
                evidence[f"kanaal_{channel}"] = {"verwacht": name,
                                                 "gehoord": {"l": "links", "r": "rechts", "g": "geen"}[choice]}
                answers.append(a)
            all_answers = answers
        else:
            left = self.judge("Luister dicht bij de LINKER luidspreker. Hoorbaar en zonder vervorming?")
            right = self.judge("Luister dicht bij de RECHTER luidspreker. Hoorbaar en zonder vervorming?")
            evidence = {"links": left, "rechts": right}
            all_answers = [left, right]
        if all(all_answers):
            self.record_step("08 Luidsprekers", PASSED, **evidence)
        else:
            self.record_step("08 Luidsprekers", REJECTED, reden="luidspreker niet (correct) hoorbaar", **evidence)
        if self.cfg.get("phase_test", True):
            self.s08_phase()

    def s08_phase(self):
        """Antiphase: the same tone on both channels, first in phase, then in antiphase.
        With correctly wired speakers 'in phase' sounds fuller and stronger. If one speaker
        has reversed polarity, it is the other way round. The tone is generated on the test computer and
        played directly via SSH with aplay: no file ends up on the Oradio."""
        f = self.cfg.get("phase_test_frequency_hz", 200)
        duration = self.cfg.get("phase_test_duration_s", 3)
        results = {}
        while True:
            for name, polarity in (("in fase", 1), ("tegenfase", -1)):
                print(f"Speelt nu: {name}")
                code, _ = self.play_wav(phase_wav(f, duration, polarity), duration + 8)
                results[name] = code
                time.sleep(0.5)
            choice = self.ask("Klonk de EERSTE toon (in fase) voller en sterker dan de tweede (tegenfase)?"
                              " [j/n/h=herhaal/q=stoppen]").lower()
            if choice in ("j", "ja", "n", "nee"):
                break
        a = choice.startswith("j")
        evidence = dict(frequentie_hz=f, aplay_code=results, eerste_voller=a)
        if a:
            self.record_step("08 Fase luidsprekers", PASSED, **evidence)
        else:
            self.record_step("08 Fase luidsprekers", REJECTED, reden="luidsprekers mogelijk in tegenfase aangesloten",
                             **evidence)

    def play_wav(self, data: bytes, timeout: float) -> tuple[int, str]:
        """Play a WAV file from the test computer on the Oradio, via aplay's stdin."""
        try:
            p = subprocess.run(self.o._base() + ["aplay -q -D default -"], input=data,
                               capture_output=True, timeout=timeout, env=self.o.env)
            return p.returncode, (p.stdout + p.stderr).decode(errors="replace").strip()
        except subprocess.TimeoutExpired:
            return 124, "time-out"

    def s09_light_sensor(self):
        """The light sensor sees dark when covered, and the backlight dims (limits from
        Main/backlight_service.py on the Oradio)."""
        if not self.main:
            self.record_step("09 Lichtsensor", INCOMPLETE, reden=f"waarden uit Main/ niet te lezen ({self.main_fout})")
            return

        def measure(n=3):
            values = []
            for _ in range(n):
                x = self.i2c()
                if isinstance(x.get("licht"), int):
                    values.append(x["licht"])
                time.sleep(0.35)  # sensor integration time is 300 ms
            return sorted(values)[len(values) // 2] if values else None, x.get("dac")

        self.ask("Laat de lichtsensor VRIJ (normaal omgevingslicht) en druk op Enter")
        uncovered, dac_uncovered = measure()
        self.ask("Dek de lichtsensor VOLLEDIG af, houd afgedekt, en druk op Enter")
        time.sleep(0.7)
        covered, _ = measure()
        time.sleep(3)
        _, dac_covered = measure(1)
        seen = self.judge("Houd nog even afgedekt: werd het achtergrondlicht zwakker?")
        self.ask("Maak de lichtsensor weer vrij en druk op Enter")
        limits = self.main["licht"]
        status, reason = self.light_verdict(uncovered, covered, dac_uncovered, dac_covered, seen, limits)
        evidence = dict(licht_open=uncovered, licht_afgedekt=covered, dac_open=dac_uncovered, dac_afgedekt=dac_covered,
                        achtergrondlicht_gezien=seen, grenzen_uit_main=limits)
        self.record_step("09 Lichtsensor", status, **({"reden": reason} if reason else {}), **evidence)

    @staticmethod
    def light_verdict(uncovered, covered, dac_open, dac_covered, seen: bool, g: dict) -> tuple[str, str]:
        """Judge the light sensor with the limits from Main/backlight_service.py:
        below ALS_MIN the Oradio sees dark and turns the backlight down towards BACKLIGHT_OFF
        (a higher DAC value is a weaker light; BACKLIGHT_MAX is the brightest)."""
        als_min = g["ALS_MIN"]
        if uncovered is None or covered is None:
            return REJECTED, "sensor niet uitleesbaar"
        if uncovered < als_min:
            return INCOMPLETE, (f"te weinig omgevingslicht ({uncovered}, onder ALS_MIN {als_min}): "
                                "het achtergrondlicht staat dan al uit")
        if covered >= als_min:
            return REJECTED, f"afgedekt nog {covered}, niet onder ALS_MIN {als_min}: de Oradio ziet geen donker"
        if not isinstance(dac_open, int) or not isinstance(dac_covered, int):
            return INCOMPLETE, "achtergrondlicht (DAC) niet uitleesbaar"
        outside = [d for d in (dac_open, dac_covered) if not g["BACKLIGHT_MAX"] <= d <= g["BACKLIGHT_OFF"]]
        if outside:
            return REJECTED, (f"DAC {outside[0]} buiten het bereik uit Main/ "
                              f"({g['BACKLIGHT_MAX']}–{g['BACKLIGHT_OFF']})")
        if dac_covered <= dac_open:
            return REJECTED, f"achtergrondlicht werd niet zwakker (DAC open {dac_open}, afgedekt {dac_covered})"
        if not seen:
            return REJECTED, "achtergrondlicht werd niet zichtbaar zwakker"
        return PASSED, ""

    def s10_web_interface(self):
        """Long Play -> OradioAP + portal. SSH drops out; the tester uses a phone."""
        t0 = self.remote_now()
        print(f"Webinterface: de SSH-verbinding valt nu tijdelijk weg (Oradio schakelt naar OradioAP).")
        self.ask("Houd Play LANG ingedrukt tot de Play-LED knippert, en druk op Enter")
        self.ask("Verbind de testtelefoon met wifi 'OradioAP', wacht tot de 'Knoppen'-pagina opent, kies een speellijst,"
                 " klik op een nummer om af te spelen. Enter als je het hoort")
        heard = self.judge("Opende de pagina en speelt het gekozen nummer?")
        self.ask("Druk KORT op Stop (portal sluit, Oradio gaat terug naar testwifi) en druk op Enter")
        # Wait until the Oradio is reachable again via the test wifi
        limit = self.cfg["test_wifi_return_timeout_s"]
        wait_start = time.monotonic()
        end = wait_start + limit
        back = False
        while time.monotonic() < end:
            if self.o.run("true", timeout=4)[0] == 0:
                back = True
                break
            time.sleep(2)
        back_s = round(time.monotonic() - wait_start, 1)
        if not back:
            self.record_step("10 Webinterface", REJECTED, reden=f"Oradio niet binnen {limit} s terug op testwifi",
                             gehoord=heard)
            return
        patterns = ["WebService active is acknowledged", "Serving Oradio4 page",
                    "Executing 'play'", "WebService idle is acknowledged"]
        ok, evidence = self.wait_for_log(patterns, t0, 5)
        if ok and heard:
            self.record_step("10 Webinterface", PASSED, log=evidence, terug_op_testwifi_s=back_s)
        else:
            self.record_step("10 Webinterface", REJECTED if not heard else INCOMPLETE,
                             reden="portal/afspelen niet volledig aangetoond", log=evidence, gehoord=heard,
                             terug_op_testwifi_s=back_s)

    def rms_auto(self) -> bool:
        return bool(self.rms_url and self.rms_key)

    def rms_request(self, path: str, body: dict | None = None) -> dict:
        return rms_call(self.rms_url, self.rms_key, path, body)

    def s11_rms(self):
        # Device-side evidence: SYS_INFO sent and no failed POST this boot
        lines = self.log_lines_since(self.start_epoch)
        sent = any("system info sent" in r for r in lines)
        failed = [r for r in lines if "Failed to POST" in r]
        serial = self.report.get("serienummer")
        if not self.rms_auto():
            print(f"Open RMS en zoek serienummer {serial}.")
            confirmed = self.judge(f"Toont RMS {serial} met een SYS_INFO van vandaag?")
            evidence = dict(methode="handmatig", sys_info_verstuurd=sent, mislukte_posts=failed[-3:],
                            rms_bevestigd=confirmed)
            if sent and not failed and confirmed:
                self.record_step("11 RMS", PASSED, **evidence)
            elif not confirmed:
                self.record_step("11 RMS", REJECTED, reden="SYS_INFO niet zichtbaar in RMS", **evidence)
            else:
                self.record_step("11 RMS", INCOMPLETE, reden="RMS-bewijs onvolledig", **evidence)
            return
        # Automatic: RMS must have received a SYS_INFO from this serial after the fresh start
        # (server clock), with the software version read in step 01. Allowance for clock skew
        # between Oradio and server, both on NTP.
        if self.start_epoch:
            since = self.start_epoch
        else:
            _, out = self.r("echo $(( $(date +%s) - $(cut -d. -f1 /proc/uptime) ))", 5)
            since = int(out.strip() or 0)
        skew = 60
        version = self.report.get("softwareversie")
        evidence = dict(methode="automatisch", sys_info_verstuurd=sent, mislukte_posts=failed[-3:])
        print(f"RMS: wachten op SYS_INFO van {serial}...")
        limit = self.cfg["rms"]["timeout_s"]
        wait_start = time.monotonic()
        status, problem = None, None
        while True:
            try:
                status = self.rms_request(f"serials/{serial}/status")
                problem = None
            except urllib.error.HTTPError as e:
                problem = {401: "RMS-sleutel geweigerd"}.get(
                    e.code, f"RMS antwoordt HTTP {e.code}")
                detail = http_error_text(e)
                if detail:
                    problem += f" ({detail})"
                if e.code in (401, 403, 404):
                    break  # waiting does not help
            except (urllib.error.URLError, OSError, ValueError) as e:
                problem = f"RMS niet bereikbaar: {getattr(e, 'reason', e)}"
            if status:
                info = status.get("sysinfo") or {}
                try:
                    received = datetime.fromisoformat(info["received"]).timestamp()
                except (KeyError, TypeError, ValueError):
                    received = None
                if received is not None and received >= since - skew:
                    break
            remaining = limit - (time.monotonic() - wait_start)
            if remaining <= 0:
                break
            time.sleep(min(5, remaining))
        evidence["wachttijd_s"] = round(time.monotonic() - wait_start, 1)
        if problem and not status:
            self.record_step("11 RMS", INCOMPLETE, reden=problem, **evidence)
            return
        info = (status or {}).get("sysinfo") or {}
        evidence.update(rms_bekend=(status or {}).get("known"), rms_ontvangen=info.get("received"),
                        rms_generated=info.get("generated"), rms_sw_version=info.get("sw_version"),
                        rms_identification=(status or {}).get("identification") or "",
                        rms_environment=(status or {}).get("environment") or "",
                        rms_retention=(status or {}).get("retention") or "")
        try:
            received = datetime.fromisoformat(info["received"]).timestamp()
        except (KeyError, TypeError, ValueError):
            received = None
        if received is None or received < since - skew:
            self.record_step("11 RMS", REJECTED, reden=f"geen SYS_INFO in RMS sinds de start (gewacht {limit} s)",
                             **evidence)
        elif info.get("sw_version") != version:
            self.record_step("11 RMS", REJECTED, reden="softwareversie in RMS wijkt af", **evidence)
        elif failed:
            self.record_step("11 RMS", INCOMPLETE, reden="SYS_INFO in RMS, maar mislukte POST in de log", **evidence)
        else:
            self.record_step("11 RMS", PASSED, **evidence)

    def s12_logs_end(self):
        self.system_after_test()
        _, out = self.r(f"sudo -n journalctl -b -p err --since @{self.mark} -o cat --no-pager", 8)
        ora = [r for r in self.log_lines_since(self.mark) if re.search(r" - (ERROR|CRITICAL) - ", r)]
        self.classify_logs("12 Logs tijdens test", [l for l in out.splitlines() if l.strip()], ora)
        # Python tracebacks (stdout/stderr of the service) and crash reports should stay empty.
        # On a crash oradio-poststop.sh renames traceback.log to traceback1.log.
        _, out = self.r('cd ~/Oradio4/logging && for f in traceback.log traceback1.log traceback2.log crash.log; do '
                        '[ -s "$f" ] && { echo "== $f"; tail -n 5 "$f"; }; done; true', 8)
        if out.strip() and self.start_epoch:
            self.record_step("12 Geen crash of traceback", REJECTED, reden="traceback- of crashlog niet leeg",
                             inhoud=out.splitlines()[-20:])
        elif out.strip():
            self.record_step("12 Geen crash of traceback", INCOMPLETE,
                             reden="traceback- of crashlog niet leeg (geen verse start, kan oud zijn)",
                             inhoud=out.splitlines()[-20:])
        else:
            self.record_step("12 Geen crash of traceback", PASSED)

    def system_after_test(self):
        """After the load of volume and speaker tests: no undervoltage or throttling, temperature
        below the limit, and still no failed services."""
        _, thr = self.r("vcgencmd get_throttled", 5)
        _, temp = self.r("vcgencmd measure_temp", 5)
        m = re.search(r"0x([0-9a-fA-F]+)", thr)
        throttled = int(m.group(1), 16) if m else None
        t = re.search(r"temp=([\d.]+)", temp)
        celsius = float(t.group(1)) if t else None
        failed = self.failed_units()
        limit = self.cfg["max_temperature_c"]
        evidence = dict(get_throttled=thr.strip(), temperatuur_c=celsius, mislukte_diensten=failed)
        if throttled is not None and throttled & 0xF000F:
            self.record_step("12 Systeem na test", REJECTED, reden="onderspanning of throttling (nu of eerder)",
                             **evidence)
        elif celsius is not None and celsius >= limit:
            self.record_step("12 Systeem na test", REJECTED, reden=f"temperatuur {celsius} °C (grens {limit})", **evidence)
        elif failed:
            self.record_step("12 Systeem na test", REJECTED, reden=f"mislukte diensten: {', '.join(failed)}", **evidence)
        elif throttled is None or celsius is None:
            self.record_step("12 Systeem na test", INCOMPLETE, reden="throttling of temperatuur niet leesbaar", **evidence)
        else:
            self.record_step("12 Systeem na test", PASSED, **evidence)

    def s13_customer_wifi(self):
        """Optional, part of the handover after a passed test: save the customer's wifi profile, as
        wifi_service.networkmanager_add does (connection name = SSID), without activating it.
        Password via stdin, never in the report or log. Empty SSID = skip: the customer then sets up
        the wifi themselves via the portal (long Play, OradioAP), which was already tested in step 10."""
        ssid = self.ask("Wifi-netwerk (SSID) van de klant (leeg = overslaan):")
        if not ssid:
            self.report["klantwifi"] = "niet ingesteld (geen SSID opgegeven)"
            print(f"Klantwifi: overgeslagen")
            return
        password = read_line(f">> Wachtwoord van '{ssid}' (leeg = open netwerk): ")
        script = f'''IFS= read -r PW
S={shlex.quote(ssid)}
if nmcli -t -f NAME connection show | grep -Fxq -- "$S"; then
  if [ -n "$PW" ]; then sudo -n nmcli connection modify "$S" 802-11-wireless.ssid "$S" wifi-sec.key-mgmt wpa-psk wifi-sec.psk "$PW"
  else sudo -n nmcli connection modify "$S" 802-11-wireless.ssid "$S"; fi
else
  if [ -n "$PW" ]; then sudo -n nmcli connection add type wifi ifname '*' con-name "$S" autoconnect yes ssid "$S" wifi-sec.key-mgmt wpa-psk wifi-sec.psk "$PW" >/dev/null
  else sudo -n nmcli connection add type wifi ifname '*' con-name "$S" autoconnect yes ssid "$S" >/dev/null; fi
fi
echo RC=$?
echo "AUTOCONNECT=$(sudo -n nmcli -g connection.autoconnect connection show "$S")"
echo "SSID_OPGESLAGEN=$(sudo -n nmcli --escape no -g 802-11-wireless.ssid connection show "$S")"
echo "PSK_OK=$( [ "$(sudo -n nmcli --escape no -s -g 802-11-wireless-security.psk connection show "$S")" = "$PW" ] && echo ja || echo nee)"
echo "ACTIEF=$(nmcli -t -f NAME connection show --active | head -1)"
'''
        code, out = self.r(script, 15, stdin=password + "\n")
        d = dict(l.split("=", 1) for l in out.splitlines() if "=" in l)
        ssid_nm = d.get("SSID_OPGESLAGEN", "")
        evidence = dict(ssid=ssid, ssid_opgeslagen=ssid_nm, autoconnect=d.get("AUTOCONNECT"),
                        nmcli_rc=d.get("RC"), wachtwoord_gelijk=d.get("PSK_OK"), actief_netwerk=d.get("ACTIEF"),
                        opmerking="configuratie opgeslagen; verbinding niet getest")
        if d.get("RC") == "0" and d.get("PSK_OK") == "ja" and ssid_nm == ssid and d.get("AUTOCONNECT") == "yes":
            # De naam van het klantnetwerk komt niet in het rapport (zie rapport.maskeer)
            self.report["klantwifi"] = "ingesteld"
            self.record_step("13 Klantwifi", PASSED, **evidence)
        else:
            self.report["klantwifi"] = "opslaan mislukt"
            self.record_step("13 Klantwifi", REJECTED, reden="profiel niet (correct) opgeslagen", **evidence)

    # Environments and retentions as RMS offers them (site/forms/serial.xml), with the Dutch names
    # from its language file
    ENVIRONMENTS = {"p": ("production", "productie"), "e": ("staging", "evaluatie"),
                    "t": ("test", "test"), "o": ("development", "ontwikkeling")}
    RETENTIONS = {"a": ("all", "alles"), "j": ("year", "afgelopen jaar"),
                  "k": ("quarter", "afgelopen kwartaal"), "m": ("month", "afgelopen maand")}

    def s13_identifier(self):
        self.rms_setting("identification", "13 Oradio Identifier", "rms_id", lambda v: v,
                         lambda hint: self.ask(f"Oradio Identifier ({hint}):"))

    def s13_environment(self):
        self.rms_option("environment", "13 Omgeving", "rms_omgeving", self.ENVIRONMENTS)

    def s13_retention(self):
        self.rms_option("retention", "13 Bewaartermijn", "rms_bewaartermijn", self.RETENTIONS)

    def rms_option(self, field: str, label: str, report_key: str, options: dict):
        """A setting with fixed choices: asked by letter, stored as the RMS value."""
        names = {code: name for code, name in options.values()}
        letters = " / ".join(f"{k}={name}" for k, (_, name) in options.items())

        def ask(hint):
            while True:
                choice = self.ask(f"{label.split(' ', 1)[1]} [{letters} / q=stoppen] ({hint}):").lower()
                if choice == "" or choice in options:
                    return options[choice][0] if choice else ""

        self.rms_setting(field, label, report_key, lambda v: names.get(v, v), ask)

    def rms_setting(self, field: str, label: str, report_key: str, show, ask):
        """A setting of this Oradio in RMS (Oradio Identifier, environment, retention).

        With RMS access the question shows the current value in RMS; a new value replaces it,
        empty keeps it as it is. The report holds the value that is in RMS afterwards.
        Without RMS access the entered value only goes into the report.
        show() turns a stored value into the text for screen and report; ask(hint) asks the
        question and returns the entered value ("" = empty)."""
        name, label = label, label.split(" ", 1)[1]  # "13 Omgeving": step name, and the label without number
        noun = label if label.startswith("Oradio") else label.lower()
        not_set = f"niet ingesteld (geen {noun} opgegeven)"
        serial = self.report.get("serienummer")
        in_rms, problem = None, None
        if self.rms_auto():
            try:
                in_rms = (self.rms_request(f"serials/{serial}/status").get(field) or "").strip()
            except (urllib.error.URLError, OSError, ValueError) as e:
                problem = f"RMS niet bereikbaar: {getattr(e, 'reason', e)}"
        if in_rms is None:
            entered = ask("leeg = overslaan")
            self.report[report_key] = show(entered) if entered else not_set
            if problem and entered:
                self.report[report_key] += " (niet opgeslagen in RMS)"
                self.record_step(name, INCOMPLETE, reden=problem, ingevuld=entered)
            return
        now = show(in_rms) if in_rms else "niet ingesteld"
        entered = ask(f"nu in RMS: {now}; leeg = zo laten")
        if not entered or entered == in_rms:
            self.report[report_key] = show(in_rms) if in_rms else not_set
            return
        try:
            stored = (self.rms_request(f"serials/{serial}/{field}", {field: entered}).get(field) or "")
        except urllib.error.HTTPError as e:
            stored, reason = None, {401: "RMS-sleutel geweigerd", 404: "serienummer onbekend in RMS"}.get(
                e.code, f"RMS antwoordt HTTP {e.code}")
            detail = http_error_text(e)
            if detail:
                reason += f" ({detail})"
        except (urllib.error.URLError, OSError, ValueError) as e:
            stored, reason = None, f"RMS niet bereikbaar: {getattr(e, 'reason', e)}"
        evidence = dict(ingevuld=entered, in_rms_voor=in_rms or None)
        if stored == entered:
            self.report[report_key] = show(entered)
            self.record_step(name, PASSED, opmerking="opgeslagen in RMS", **evidence)
        else:
            self.report[report_key] = f"{show(entered)} (niet opgeslagen in RMS)"
            self.record_step(name, INCOMPLETE, reden=reason if stored is None else "RMS bevestigt de waarde niet",
                             **evidence)

    def s13_music_overview(self):
        """Muziek_overzicht.pdf on the stick, made with tools/USB_Muziek2pdf.sh without installing
        anything on the Oradio.

        The script is run unchanged on the test computer, in a temporary copy of the layout it
        expects: tools/USB_Muziek2pdf.sh, ../constants.env with USB_MOUNT_POINT pointing to a local
        copy of the stick's Muziek folder, and a pkg-helper.sh that only checks that reportlab is
        there instead of installing it. The local copy holds the real folder and mp3 names as empty
        files, which is all the script reads. The PDF then goes to the root of the stick, where
        the script would have put it, and a copy goes next to the report."""
        mo = self.cfg["music_overview"]
        name = "13 Muziekoverzicht"
        if not mo["enabled"]:
            self.report["muziekoverzicht"] = "niet gemaakt: music_overview staat uit"
            return
        print(f"Muziekoverzicht maken...")
        source = mo["script"]
        try:
            script = fetch_tool(source, os.path.basename(source.rstrip("/")))
        except (urllib.error.URLError, OSError) as e:
            self.report["muziekoverzicht"] = "niet gemaakt: script niet op te halen"
            self.record_step(name, INCOMPLETE, reden=f"USB_Muziek2pdf.sh niet op te halen: {getattr(e, 'reason', e)}",
                             bron=source)
            return
        # Folder and mp3 names from the stick, NUL-separated (names may hold any character)
        p = subprocess.run(self.o._base() + [
            "bash -c " + shlex.quote("cd /media/oradio/Muziek && find . -mindepth 1 "
                                     "\\( -type d -printf 'd/%P\\0' \\) -o "
                                     "\\( -type f -iname '*.mp3' -printf 'f/%P\\0' \\)")],
            capture_output=True, timeout=60, env=self.o.env)
        if p.returncode != 0:
            self.report["muziekoverzicht"] = "niet gemaakt: map Muziek niet leesbaar"
            self.record_step(name, INCOMPLETE, reden="map Muziek op de stick niet leesbaar",
                             uitvoer=p.stderr.decode(errors="replace")[-300:])
            return
        work = Path(tempfile.mkdtemp(prefix="oradio_ec_pdf_"))
        try:
            music = work / "stick" / "Muziek"
            music.mkdir(parents=True)
            for entry in p.stdout.decode("utf-8", errors="surrogateescape").split("\0"):
                if len(entry) < 3 or entry[1] != "/":
                    continue
                kind, rel = entry[0], entry[2:]
                target = (music / rel).resolve()
                if music.resolve() not in target.parents:
                    continue  # never outside the copy
                if kind == "d":
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.touch()
            tools = work / "tools"
            tools.mkdir()
            (tools / "USB_Muziek2pdf.sh").write_bytes(script)
            (work / "constants.env").write_text(f"USB_MOUNT_POINT={work / 'stick'}\n")
            (tools / "pkg-helper.sh").write_text(
                "#!/usr/bin/env bash\n"
                "# Stand-in for tools/pkg-helper.sh: nothing is installed here; that is done at the start.\n"
                "/usr/bin/python3 -c 'import reportlab' 2>/dev/null && exit 0\n"
                "echo 'reportlab ontbreekt op de testcomputer"
                " (zie de melding bij de start van de eindcontrole)'\n"
                "exit 1\n")
            # 'sync -f' at the end of the script is Linux-only; the local PDF needs no sync
            bindir = work / "bin"
            bindir.mkdir()
            (bindir / "sync").write_text("#!/bin/sh\nexit 0\n")
            (bindir / "sync").chmod(stat.S_IRWXU)
            env = dict(os.environ, PATH=f"{bindir}{os.pathsep}{os.environ.get('PATH', '')}")
            if _music_pythonpath:  # reportlab from our own pip folder (macOS, Linux without apt)
                env["PYTHONPATH"] = _music_pythonpath
            try:
                run = subprocess.run(["bash", str(tools / "USB_Muziek2pdf.sh")], capture_output=True, text=True,
                                     timeout=mo["timeout_s"], env=env, cwd=work)
                output = re.sub(r"\x1b\[[0-9;]*m", "", run.stdout + run.stderr).strip()
            except subprocess.TimeoutExpired:
                run, output = None, f"niet klaar binnen {mo['timeout_s']} s"
            pdf = work / "stick" / "Muziek_overzicht.pdf"
            if run is None or run.returncode != 0 or not pdf.exists():
                self.report["muziekoverzicht"] = "niet gemaakt: script mislukt"
                self.record_step(name, INCOMPLETE, reden="USB_Muziek2pdf.sh mislukt", uitvoer=output[-400:])
                return
            data = pdf.read_bytes()
            # Onto the stick, where the script itself would have put it; sync because the stick is
            # mounted without it and may be pulled right after the test
            put = subprocess.run(self.o._base() + [
                "bash -c " + shlex.quote("cat > /media/oradio/Muziek_overzicht.pdf && "
                                         "sync -f /media/oradio/Muziek_overzicht.pdf && "
                                         "stat -c %s /media/oradio/Muziek_overzicht.pdf")],
                input=data, capture_output=True, timeout=60, env=self.o.env)
            on_stick = put.stdout.decode(errors="replace").strip()
            copy = self.file_name("Muziek_overzicht.pdf")
            copy.write_bytes(data)
            # Not in created_files: the copy stays when the tester stops and cleans up, because the
            # PDF is already on the stick of a device that passed the test
            summary = output.splitlines()
            counts = next((l for l in summary if re.search(r"\d+ folders, \d+ mp3 files", l)), "")
            evidence = dict(bron=source, aantallen=counts, bytes=len(data), kopie=str(copy),
                            lettertype="DejaVu" if Path(DEJAVU).exists() else "Helvetica (geen DejaVu op de testcomputer)")
            if put.returncode == 0 and on_stick == str(len(data)):
                self.report["muziekoverzicht"] = f"op de stick gezet ({counts})"
                self.record_step(name, PASSED, **evidence)
            else:
                self.report["muziekoverzicht"] = "gemaakt, maar niet op de stick gezet"
                self.record_step(name, INCOMPLETE, reden="PDF niet op de stick gezet",
                                 uitvoer=put.stderr.decode(errors="replace")[-300:], **evidence)
        finally:
            shutil.rmtree(work, ignore_errors=True)

    def s13_handover(self):
        """Only after a passed test: customer wifi (optional), Oradio Identifier, environment and
        retention (stored in RMS when there is RMS access), the music overview on the stick, then
        remove the test wifi (optional)."""
        self.handover_done = True
        self.s13_customer_wifi()
        self.s13_identifier()
        self.s13_environment()
        self.s13_retention()
        self.s13_music_overview()
        _, out = self.r("nmcli -t -f NAME,TYPE,AUTOCONNECT connection show", 5)
        self.report["nm_profielen_voor_oplevering"] = [l for l in out.splitlines() if "wireless" in l]
        test = self.cfg["test_wifi_ssid"]
        tw = self.report.setdefault("testwifi", {})
        if not self.cfg["remove_test_wifi"]:
            tw["resultaat"] = "niet verwijderd: remove_test_wifi staat uit"
        elif not test:
            tw["resultaat"] = "niet verwijderd: test_wifi_ssid is leeg"
        elif self.r(f"nmcli -t -f NAME connection show | grep -Fxq -- {shlex.quote(test)}", 5)[0] != 0:
            tw["resultaat"] = f"niet verwijderd: profiel '{test}' niet gevonden op de Oradio"
        else:
            # Run delayed: the SSH connection goes through this profile, so afterwards it can no
            # longer be checked whether the removal succeeded.
            code, out = self.r(f"sudo -n systemd-run --collect --on-active=5 nmcli connection delete id {shlex.quote(test)}", 6)
            tw["resultaat"] = ("verwijderen gepland over 5 s (achteraf niet te controleren)" if code == 0
                               else f"verwijderen mislukt: {out.strip()[:200]}")

    # ---------- choosing the Oradio ----------
    def choose_oradio(self, password) -> Oradio | None:
        """The Oradio to test. A host that is an IP address or a specific name is the only candidate.
        For a plain .local name (oradio.local) all Oradios on the network are searched; only the
        Oradio4s count. They blink one by one, also when there is only one, and the tester says
        j for the one to test. Returns None when nothing usable was found (the reason is
        recorded); raises NotChosen when the tester chose none."""
        host, user = self.cfg["host"], self.cfg["ssh_user"]
        base = re.fullmatch(r"([A-Za-z0-9]+)\.local", host)
        addresses: dict[str, tuple[str, str]] = {}  # ip -> (name, method); an ip counts once
        not_found: dict[str, str] = {}
        if not base:
            # Oradio4: also a fixed address goes through the check below, so that it blinks
            # and the tester confirms it (ID-02) before anything is tested
            names = [host]
            ip, method = resolve_address(host)
            if ip is None:
                self.report["adres"] = {"host": host, "ip": None, "gevonden": method}
                self.record_step("01 Verbinding", REJECTED, reden="Oradio niet bereikbaar",
                                 opmerking=f"{method}\n{TIP_NOT_FOUND}")
                return None
            if ip != host:
                print(f"{host} = {ip} ({method})")
            addresses[ip] = (host, method)
        else:
            from concurrent.futures import ThreadPoolExecutor
            names = [host] + [f"{base.group(1)}-{i}.local" for i in range(2, SEARCH_MAX + 1)]
            print(f"Zoeken naar Oradio's op het netwerk ({names[0]}, {names[1]} ... {names[-1]})...")
            with ThreadPoolExecutor(max_workers=len(names)) as pool:
                lookups = list(pool.map(lambda n: (n, resolve_address(n, every=True)), names))
            for name, (found, _) in lookups:
                for ip, method in found:
                    addresses.setdefault(ip, (name, method))
            not_found = {name: why for name, (found, why) in lookups if not found}

        def probe(ip):
            o = Oradio(ip, user, password)
            code, out = o.run(PROBE_SH, 15)
            return ip, o, code, out
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=max(1, len(addresses))) as pool:
            probes = list(pool.map(probe, addresses))

        oradio4s, others, failed = sort_probes([(addresses[ip][0], ip, addresses[ip][1], code, out)
                                                for ip, _, code, out in probes])
        by_ip = {ip: o for ip, o, _, _ in probes}
        oradio4s = [(entry, by_ip[entry["ip"]]) for entry in oradio4s]
        for ip, o, _, _ in probes:
            if all(o is not c for _, c in oradio4s):
                o.close()
        self.report["zoeken"] = {"namen": f"{names[0]} t/m {names[-1]}",
                                 "gevonden": [e for e, _ in oradio4s] + others + failed}
        for e in others + failed:
            print(f"  overgeslagen: {e['naam']} ({e['ip']}): {e['resultaat']}")

        if not oradio4s:
            # Short reason on the step line; per address what happened, and what to do, below it
            if failed:
                why = "inloggen mislukt"
                lines = [f"{e['naam']} ({e['ip']}): {e['resultaat']}" for e in failed]
                tip = "Klopt het SSH-wachtwoord? Probeer: ssh pi@<adres>"
            elif others:
                why = "geen Oradio4 gevonden"
                lines = [f"{e['naam']} ({e['ip']}): {e['resultaat']}" for e in others]
                tip = "Zet de Oradio4 aan en op het testnetwerk, of geef zijn IP-adres mee met --host"
            else:
                why = "geen Oradio gevonden op het netwerk"
                lines = [f"{host}: {not_found.get(host, 'niet gevonden')}"]
                tip = TIP_NOT_FOUND
            self.report["adres"] = {"host": host, "ip": None, "gevonden": why}
            self.record_step("01 Verbinding", REJECTED, reden=why, opmerking="\n".join(lines + [tip]))
            return None

        # Also a single Oradio4 blinks: the tester confirms it is the device on the bench
        print(f"" + ("1 Oradio4 gevonden. Hij knippert met alle leds." if len(oradio4s) == 1 else
                                    f"{len(oradio4s)} Oradio4's gevonden. Ze knipperen een voor een met alle leds."))
        chosen = o = None
        try:
            while chosen is None:
                for i, (entry, candidate) in enumerate(oradio4s, 1):
                    print(f"Oradio {i} van {len(oradio4s)}: {entry['naam']} ({entry['ip']}), "
                          f"serienummer {entry['serienummer']}"
                          + (" (knipperen niet mogelijk: pinctrl werkt niet)" if not entry["knipperen"] else ""))
                    if self.blink_until_answer(candidate, "Wil je DEZE (knipperende) Oradio testen?", entry["led_pins"]):
                        chosen, o = entry, candidate
                        break
                again = "Nog een keer knipperen?" if len(oradio4s) == 1 else "Nog een keer langs alle Oradio's?"
                if chosen is None and not self.yes_no(f"Geen Oradio gekozen. {again}"):
                    raise NotChosen
        finally:
            for _, candidate in oradio4s:
                if candidate is not o:
                    candidate.close()
        self.report["zoeken"]["gekozen"] = f"{chosen['naam']} ({chosen['ip']}), serienummer {chosen['serienummer']}"
        self.report["adres"] = {"host": chosen["naam"], "ip": chosen["ip"], "gevonden": chosen["gevonden"]}
        # ID-02: the tester saw this Oradio blink and chose it. Without pinctrl there was nothing to
        # see, so the check is incomplete (and the handover does not happen).
        if chosen["knipperen"]:
            self.record_step("01 Leds knipperen", PASSED, gekozen=self.report["zoeken"]["gekozen"],
                             led_pins=chosen["led_pins"], led_pins_bron=chosen["led_pins_bron"])
        else:
            self.record_step("01 Leds knipperen", INCOMPLETE, reden="knipperen niet mogelijk (pinctrl werkt niet)",
                             gekozen=self.report["zoeken"]["gekozen"])
        return o

    def blink_until_answer(self, o: Oradio, question: str, pins: list[int]) -> bool:
        """Blink all LEDs of this Oradio while the tester answers j/n."""
        stop_file = f"{BLINK_STOP}_{uuid.uuid4().hex[:8]}"
        process = subprocess.Popen(o._base() + ["bash -c " + shlex.quote(blink_script(stop_file, pins))],
                                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, env=o.env)
        try:
            return self.yes_no(question)
        finally:
            o.run(f"touch {shlex.quote(stop_file)}", 5)
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()

    # ---------- execution ----------
    def run(self, password):
        try:
            self.o = self.choose_oradio(password)
        except NotChosen:
            print(f"Geen Oradio gekozen; er is niets getest en geen rapport gemaakt.")
            return
        except (KeyboardInterrupt, EOFError):
            print("\nGestopt voor de test begon; er is niets verzameld.")
            return
        if self.o is None:
            self.finish()
            return
        self.start = time.monotonic()  # the test itself starts now
        self.stamp = datetime.now()
        items = plan(self.suite, self.args.alleen)
        waarden = None
        try:
            # A failed test does not stop the others; only an Oradio that cannot be reached does
            for i, (_, soort, wat) in enumerate(items):
                naam = wat if soort == "code" else wat["id"]
                if soort == "code" and naam in NA_GESLAAGDE_TEST:
                    if not all(s["status"] == PASSED for s in self.steps.values()) or any(
                            r["status"] != PASSED for r in self.yaml_resultaten):
                        continue  # finish() says that the handover was skipped
                    self.report["alle_stappen_uitgevoerd"] = True
                    print("\nAlle testen geslaagd. Oplevering:")
                # Before code (not before steps: a check with steps may switch to OradioAP on purpose)
                if soort == "code" and i > 0 and self.o.run("true", timeout=8)[0] != 0:
                    skipped = ", ".join(w if s == "code" else w["id"] for _, s, w in items[i:])
                    self.record_step("Verbinding", REJECTED, reden="Oradio niet meer bereikbaar via SSH",
                                     niet_uitgevoerd=skipped)
                    raise Aborted(f"Oradio niet meer bereikbaar; niet uitgevoerd: {skipped}")
                if soort == "stappen":
                    waarden = waarden or {"serienummer": self.report.get("serienummer", ""),
                                          "softwareversie": self.report.get("softwareversie", ""),
                                          "testwifi": self.cfg["test_wifi_ssid"]}
                    [resultaat] = tc.voer_uit([wat], self.ui, oradio=TestcaseOradio(self), waarden=waarden)
                    self.yaml_resultaten.append(resultaat)
                    if "run gestopt" in resultaat["opmerking"]:
                        raise Stoppen()  # q in a check with steps stops the run, as everywhere else
                    continue
                try:
                    getattr(self, naam)()
                except Aborted:
                    raise
                except (KeyboardInterrupt, EOFError):
                    raise
                except Exception as e:  # an unexpected error in one test must not stop the rest
                    # every check of this code that has no result yet becomes incomplete
                    for c in checks_van(naam, self.suite):
                        if c.get("stap") and c["stap"] not in self.steps:
                            self.record_step(c["stap"], INCOMPLETE,
                                             reden=f"fout in het script: {type(e).__name__}: {e}")
            self.report["alle_stappen_uitgevoerd"] = True
        except Aborted as e:
            self.report["afgebroken"] = str(e)
            print(f"\nAFGEBROKEN: {e}")
        except (KeyboardInterrupt, EOFError):
            self.interrupted = True
            self.report["afgebroken"] = "door testpersoon (Ctrl-C of q)"
            print(f"\nGESTOPT door testpersoon.")
        finally:
            self.o.close()
            self.finish()

    def cleanup_after_interrupt(self) -> bool:
        """After Ctrl-C or q: ask whether the data collected so far should go. Yes: remove the log archive
        and write no report; returns True. A copy of the music overview stays, like the PDF on the
        stick. A second Ctrl-C (or q) counts as no. What already happened on the Oradio itself (fresh
        start, settings) is not undone."""
        try:
            remove = self.yes_no("Verzamelde testgegevens opruimen (logarchief, geen rapport)?")
        except (KeyboardInterrupt, EOFError):
            print()
            remove = False
        if not remove:
            return False
        for f in self.created_files:
            try:
                f.unlink()
                print(f"Verwijderd: {f}")
            except FileNotFoundError:
                pass
            except OSError as e:
                print(f"Niet verwijderd: {f} ({e})")
        print(f"Opgeruimd; er is geen rapport gemaakt.")
        return True

    def finish(self):
        duration = round(time.monotonic() - self.start, 1)
        if self.interrupted and self.cleanup_after_interrupt():
            return
        if self.suite == "eindcontrole" and not self.handover_done:
            # Customer wifi, Oradio Identifier, environment and retention belong to the handover of a passed device
            why = "de test is gestopt" if self.interrupted or "afgebroken" in self.report else "niet alle testen zijn geslaagd"
            print(f"\nOplevering overgeslagen (klantwifi, RMS-instellingen, muziekoverzicht, testwifi):"
                  f" {why}.")
            for key in ("klantwifi", "rms_id", "rms_omgeving", "rms_bewaartermijn", "muziekoverzicht"):
                self.report[key] = "overgeslagen: test niet volledig geslaagd"
            tw = self.report.setdefault("testwifi", {"test_wifi_ssid": self.cfg["test_wifi_ssid"],
                                                     "verwijderen_ingesteld": self.cfg["remove_test_wifi"]})
            if not self.cfg["remove_test_wifi"]:
                tw["resultaat"] = "niet verwijderd: remove_test_wifi staat uit"
            elif tw.get("resultaat", "niet verwijderd") == "niet verwijderd":
                tw["resultaat"] = "niet verwijderd: test niet volledig geslaagd"
        tester = ""
        if not self.interrupted:
            try:
                rol = "productiemedewerker" if self.suite == "eindcontrole" else "tester"
                tester = self.ask(f"Naam van de {rol} (leeg = overslaan):")
            except (KeyboardInterrupt, EOFError):
                print()
        self.report["duur_s"] = duration

        rapport = self.maak_rapport(tester or "niet ingesteld")
        # The logs from before the test are only kept to investigate a test that did not pass
        archive = self.report.get("logs_voor_test")
        if rapport.eindstatus == PASSED and archive:
            try:
                Path(archive).unlink()
                rapport.extra["logs_voor_test"] = f"verwijderd: test geslaagd ({Path(archive).name})"
            except OSError as e:
                rapport.extra["logs_voor_test"] = f"{archive} (verwijderen mislukt: {e})"
        pad = rapport.schrijf(Path(self.cfg["report_folder"]))
        print("\n" + pad.with_suffix(".txt").read_text(encoding="utf-8"))
        print(f"Rapport: {pad.with_suffix('')}.json / .txt / .xlsx")
        self.eindstatus = rapport.eindstatus

    def maak_rapport(self, tester: str) -> Rapport:
        """Het gemeenschappelijke oradiotest-rapport: elke stap als check met een vaste ID; wat
        verder in self.report staat (adres, RMS-instellingen, klantwifi, ...) gaat naar 'extra'."""
        r = self.report
        rapport = Rapport(
            suite=self.suite,
            software={"versie": r.get("softwareversie", "onbekend"), "commit": self.software_commit,
                      "tests": git_info(REPO)},
            apparaat={"serienummer": r.get("serienummer", "onbekend"), "hardware": "Oradio4",
                      "host": self.cfg["host"], "ip": (r.get("adres") or {}).get("ip"),
                      "python": self.python_on_device, "ssh_hostkey": r.get("ssh_hostkey"),
                      "boot_id": r.get("boot_id")},
            bediening="mens via terminal", getest_door=tester,
            start=self.stamp.astimezone())  # same name as file_name(): one prefix per run
        for naam, stap in self.steps.items():
            cid, titel = check_id(naam)
            bewijs = {k: v for k, v in stap.items() if k not in ("status", "reden", "opmerking", "issue", "t_s")}
            opmerking = "\n".join(x for x in (stap.get("reden"), stap.get("opmerking")) if x)
            rapport.check(cid, titel, stap["status"], duur_s=stap.get("t_s"), bewijs=bewijs, opmerking=opmerking,
                          issue=stap.get("issue", ""))
        for res in self.yaml_resultaten:
            rapport.check(res["id"], res["titel"], res["status"], stappen=res["stappen"],
                          opmerking=res["opmerking"], issue=res["issue"])
        if not r.get("alle_stappen_uitgevoerd"):
            rapport.check("RUN-01", TITELS["RUN-01"], INCOMPLETE,
                          opmerking=r.get("afgebroken", "niet alle stappen uitgevoerd"))
        overslaan = {"serienummer", "softwareversie", "ssh_hostkey", "boot_id", "datum_tijd", "stappen"}
        rapport.extra = {k: v for k, v in r.items() if k not in overslaan}
        adres = r.get("adres") or {}
        if not adres:
            adres_tekst = None
        elif adres.get("ip"):
            adres_tekst = f"{adres.get('host')} = {adres['ip']} ({adres.get('gevonden')})"
        else:
            adres_tekst = f"{adres.get('host')}: {adres.get('gevonden')}"
        kop = {"Adres": adres_tekst,
               "Duur": f"{r.get('duur_s')} s"}
        if self.suite == "eindcontrole":
            kop.update({"Oradio-ID": r.get("rms_id"), "RMS-Omgeving": r.get("rms_omgeving"),
                        "Bewaren": r.get("rms_bewaartermijn"), "Klantwifi": r.get("klantwifi"),
                        "Muziekoverz.": r.get("muziekoverzicht"),
                        "Testwifi": (r.get("testwifi") or {}).get("resultaat")})
        if r.get("afgebroken"):
            kop["Afgebroken"] = r["afgebroken"]
        rapport.kop = {k: v for k, v in kop.items() if v}
        return rapport


def start(args, suite: str) -> int:
    """Start de eindcontrole of de functionele test op een echte Oradio4."""
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    pad = Path(args.config) if getattr(args, "config", None) else Path(__file__).with_name("eindcontrole_config.json")
    if pad.exists():
        user = json.loads(pad.read_text(encoding="utf-8"))
        unknown = []
        for k, v in user.items():
            if k.startswith("_"):
                continue  # commentaar
            if k not in cfg:
                unknown.append(k)
            elif isinstance(v, dict) and isinstance(cfg[k], dict) and k != "channel_to_speaker":
                unknown += [f"{k}.{sub}" for sub in v if sub not in cfg[k]]
                cfg[k].update(v)
            else:
                cfg[k] = v
        # A misspelled setting would otherwise be ignored silently and the default used instead.
        if unknown:
            print(f"Let op: onbekende instelling(en) in {pad}, deze worden genegeerd: {', '.join(unknown)}")
    if not shutil.which("ssh"):
        print("ssh ontbreekt op deze computer; installeer eerst een SSH-client (bijvoorbeeld:"
              " sudo apt install openssh-client).")
        return 1
    if args.host:
        cfg["host"] = args.host
    cfg["ssh_user"] = args.gebruiker or cfg["ssh_user"]
    cfg["report_folder"] = args.rapporten
    # Muziekoverzicht: een relatief pad hoort bij deze repo, waar het script ook vandaan gestart wordt
    script = cfg["music_overview"]["script"]
    if not re.match(r"https?://", script) and not Path(script).is_absolute():
        cfg["music_overview"]["script"] = str(REPO / script)
    if not in_suite("HND-05", suite):
        cfg["music_overview"]["enabled"] = False   # het muziekoverzicht hoort bij de oplevering

    naam = "Eindcontrole" if suite == "eindcontrole" else "Functionele test"
    print(f"Oradio4 {naam.lower()}. Je kunt de test altijd stoppen met Ctrl-C, of met q als antwoord op"
          " een vraag; daarna kies je of de verzamelde testgegevens worden opgeruimd.")
    try:
        prepare_music_overview(cfg)
        pw = os.environ.get("ORADIO_SSH_PW") or password_input(">> SSH-wachtwoord Oradio (leeg = SSH-sleutel): ")
        ConsoleBediening(invoer=read_line).vraag("Oradio('s) opgestart, op testwifi, USB-stick erin? Druk op Enter om te starten")
    except (KeyboardInterrupt, EOFError):
        print("\nGestopt voor de test begon; er is niets verzameld.")
        return 1
    check = FinalCheck(args, cfg, suite)
    check.eindstatus = INCOMPLETE
    check.run(pw or None)
    return 0 if check.eindstatus == PASSED else 1
