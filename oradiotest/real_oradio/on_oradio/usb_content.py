"""Check the USB content on the Oradio (system python3, read only). argv[1]: the mount point
(default /media/oradio). Prints JSON with:
- presets: per button whether the name in presets.json belongs to a folder in Muziek or a
  playlist in Speellijsten (same rule as mpd_control.validate_presets), and whether that
  folder/playlist also contains something playable;
- ongeldig: files and folders in Muziek that Muziek/.mpdignore excludes."""

import fnmatch
import json
import os
import subprocess
import sys
from typing import Any

root = sys.argv[1] if len(sys.argv) > 1 else "/media/oradio"
music, playlists = root + "/Muziek", root + "/Speellijsten"
o: dict[str, Any] = {}

# ---- ignore rules ----
patterns: list[str] = []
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


def ignored(entry):
    """Whether .mpdignore excludes this file or folder name."""
    return any(fnmatch.fnmatchcase(entry, p) for p in patterns)


invalid: list[str] = []
extra_ignore: list[str] = []
music_files: dict[str, int] = {}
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
except Exception as e:  # pylint: disable=broad-exception-caught  # any failure: reported in the JSON
    presets = {}
    o["presets_fout"] = str(e)
dir_names = set(n for n in os.listdir(music) if os.path.isdir(os.path.join(music, n))) if os.path.isdir(music) else set()
list_names = set(n[:-4] for n in os.listdir(playlists) if n.lower().endswith(".m3u")) if os.path.isdir(playlists) else set()
try:
    mpd = set(subprocess.run(["mpc", "lsplaylists"], capture_output=True, text=True, timeout=5,
                             check=False).stdout.split("\n")) - {""}
except Exception:  # pylint: disable=broad-exception-caught  # without mpc: MPD knows no playlist
    mpd = set()
result: dict[str, dict[str, Any]] = {}
for key in ("preset1", "preset2", "preset3"):
    value = presets.get(key, "")
    name = value.strip() if isinstance(value, str) else ""
    r: dict[str, Any] = {"naam": name}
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
                    # Oradio4: an empty playlist holds a dummy line (mpd_control.py), which does not count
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
            r["fout"] = f"{len(missing)} nummer(s) uit de speellijst ontbreken in Muziek"
        elif not r["mpd_kent"]:
            r["fout"] = "MPD kent de speellijst niet"
    else:
        r["fout"] = "geen map in Muziek en geen speellijst in Speellijsten met deze naam"
    result[key] = r
o["presets"] = result
print(json.dumps(o, ensure_ascii=False))
