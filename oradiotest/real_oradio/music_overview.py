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
@summary:       The music overview (PDF of the stick): preparing it on the test computer and fetching the script.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path


def fetch_tool(script_source: str, filename: str) -> bytes:
    """A file from the tools folder, next to music_overview.script: the same URL with
    another file name, or the same local folder. Raises OSError/URLError when not available."""
    if re.match(r"https?://", script_source):
        url = script_source.rsplit("/", 1)[0] + "/" + filename
        req = urllib.request.Request(url, headers={"User-Agent": "oradio-eindcontrole"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.read()
    return (Path(os.path.expanduser(script_source)).parent / filename).read_bytes()


# The outcome of the music overview: the uitslag of its check (HND-05) in the catalogue
OUTCOME_MUSIC_OVERVIEW = "Muziekoverzicht"
MUSIC_OVERVIEW_PACKAGES = ["python3-reportlab", "fonts-dejavu-core"]

SYSTEM_PYTHON = "/usr/bin/python3"   # the interpreter USB_Muziek2pdf.sh calls

DEJAVU = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"  # the font folder USB_Muziek2pdf.sh looks in

# Without apt (macOS, other Linux distributions) reportlab is installed with pip into a folder of
# its own, for /usr/bin/python3 only, without sudo; the music overview then runs with PYTHONPATH
# pointing there. 4.4.10 is the last reportlab that still runs on Python 3.9 (macOS).
REPORTLAB_PIP = "reportlab==4.4.10"

# The PYTHONPATH for reportlab when it comes from that folder; None = reportlab of the system
_STATE: dict[str, str | None] = {"pythonpath": None}


def music_pythonpath() -> str | None:
    """The PYTHONPATH USB_Muziek2pdf.sh needs for reportlab, as reportlab_ready() found it."""
    return _STATE["pythonpath"]


def pip_folder() -> Path | None:
    """The folder for reportlab for this system Python, per Python version."""
    try:
        version = subprocess.run([SYSTEM_PYTHON, "-c", "import sys; print('%d.%d' % sys.version_info[:2])"],
                                 capture_output=True, text=True, timeout=30, check=False).stdout.strip()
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
        return subprocess.run(["xcode-select", "-p"], capture_output=True, check=False).returncode == 0
    return True


def reportlab_ready() -> bool:
    """Whether the system Python USB_Muziek2pdf.sh uses finds reportlab (from the system, or from
    our own pip folder, which is then remembered for the run)."""
    if not system_python_ok():
        return False
    if subprocess.run([SYSTEM_PYTHON, "-c", "import reportlab"], capture_output=True, check=False).returncode == 0:
        _STATE["pythonpath"] = None
        return True
    folder = pip_folder()
    if folder and folder.is_dir() and subprocess.run(
            [SYSTEM_PYTHON, "-c", "import reportlab"], capture_output=True,
            env=dict(os.environ, PYTHONPATH=str(folder)), check=False).returncode == 0:
        _STATE["pythonpath"] = str(folder)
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
    if subprocess.run([SYSTEM_PYTHON, "-m", "pip", "--version"], capture_output=True, check=False).returncode != 0:
        print("  pip ontbreekt bij /usr/bin/python3.")
        return False
    folder.mkdir(parents=True, exist_ok=True)
    code = subprocess.run([SYSTEM_PYTHON, "-m", "pip", "install", "--quiet", "--disable-pip-version-check",
                           "--upgrade", "--target", str(folder), REPORTLAB_PIP], check=False).returncode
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
        with tempfile.TemporaryDirectory(prefix="oradiotest_pkg_") as tmp:
            path = Path(tmp) / "pkg-helper.sh"
            path.write_bytes(helper)
            # Interactive: sudo may ask for the password on this terminal
            code = subprocess.run(["bash", str(path), *MUSIC_OVERVIEW_PACKAGES], check=False).returncode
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
