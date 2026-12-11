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
@summary:       Handover, in the acceptance test only, after a test that passed completely.
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import stat
import subprocess
import tempfile
import urllib.error
from pathlib import Path
from typing import Any

from oradiotest.real_oradio import music_overview
from oradiotest.real_oradio.context import RmsRunDataKey
from oradiotest.real_oradio.music_overview import (
    DEJAVU,
    OUTCOME_MUSIC_OVERVIEW,
    fetch_tool,
)
from oradiotest.real_oradio.rms_api import RmsAccess, RmsSetting, http_error_text
from oradiotest.real_oradio.terminal import read_line
from oradiotest.report import INCOMPLETE, PASSED, REJECTED, SKIPPED

# The outcomes this file records: the field uitslag of its checks in tests/catalogue/
OUTCOME_CUSTOMER_WIFI = "Klantwifi"
OUTCOME_RMS_IDENTIFIER = "Oradio Identifier"
OUTCOME_RMS_ENVIRONMENT = "Omgeving"
OUTCOME_RMS_RETENTION = "Bewaartermijn"


def copy_music_layout(music: Path, names: bytes) -> None:
    """A local copy of the stick's Muziek folder: the real folder and mp3 names as empty files,
    which is all USB_Muziek2pdf.sh reads. Never anything outside the copy."""
    music.mkdir(parents=True)
    for entry in names.decode("utf-8", errors="surrogateescape").split("\0"):
        if len(entry) < 3 or entry[1] != "/":
            continue
        kind, rel = entry[0], entry[2:]
        target = (music / rel).resolve()
        if music.resolve() not in target.parents:
            continue
        if kind == "d":
            target.mkdir(parents=True, exist_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.touch()


def run_music_tool(work: Path, script: bytes, timeout: float) -> tuple[subprocess.CompletedProcess | None, str]:
    """Run USB_Muziek2pdf.sh unchanged in the layout it expects: tools/USB_Muziek2pdf.sh,
    ../constants.env with USB_MOUNT_POINT pointing to the local copy of the stick, and a
    pkg-helper.sh that only checks that reportlab is there instead of installing it.
    Returns (the finished process or None on a time-out, its output without colour codes)."""
    tools = work / "tools"
    tools.mkdir()
    (tools / "USB_Muziek2pdf.sh").write_bytes(script)
    (work / "constants.env").write_text(f"USB_MOUNT_POINT={work / 'stick'}\n", encoding="utf-8")
    (tools / "pkg-helper.sh").write_text(
        "#!/usr/bin/env bash\n"
        "# Stand-in for tools/pkg-helper.sh: nothing is installed here; that is done at the start.\n"
        "/usr/bin/python3 -c 'import reportlab' 2>/dev/null && exit 0\n"
        "echo 'reportlab ontbreekt op de testcomputer"
        " (zie de melding bij de start van de eindcontrole)'\n"
        "exit 1\n", encoding="utf-8")
    # 'sync -f' at the end of the script is Linux-only; the local PDF needs no sync
    bindir = work / "bin"
    bindir.mkdir()
    (bindir / "sync").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    (bindir / "sync").chmod(stat.S_IRWXU)
    env = dict(os.environ, PATH=f"{bindir}{os.pathsep}{os.environ.get('PATH', '')}")
    if music_overview.music_pythonpath():  # reportlab from our own pip folder (macOS, Linux without apt)
        env["PYTHONPATH"] = music_overview.music_pythonpath() or ""
    try:
        run = subprocess.run(["bash", str(tools / "USB_Muziek2pdf.sh")], capture_output=True, text=True,
                             timeout=timeout, env=env, cwd=work, check=False)
    except subprocess.TimeoutExpired:
        return None, f"niet klaar binnen {timeout} s"
    return run, re.sub(r"\x1b\[[0-9;]*m", "", run.stdout + run.stderr).strip()


class Handover(RmsAccess):
    """Checks: Handover, in the acceptance test only, after a test that passed completely."""

    def handover_customer_wifi(self):
        """Optional, part of the handover after a passed test: save the customer's wifi profile, as
        wifi_service.networkmanager_add does (connection name = SSID), without activating it.
        Password via stdin, never in the report or log. Empty SSID = skip: the customer then sets up
        the wifi themselves via the portal (long Play, OradioAP), which was already tested with the web interface (WEB-01)."""
        ssid = self.ask("Wifi-netwerk (SSID) van de klant (leeg = overslaan):")
        if not ssid:
            self.run_data["klantwifi"] = "niet ingesteld (geen SSID opgegeven)"
            self.record_outcome(OUTCOME_CUSTOMER_WIFI, SKIPPED,
                             reason="geen SSID opgegeven; de klant stelt de wifi zelf in via OradioAP")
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
        _, out = self.r(script, 15, stdin=password + "\n")
        d = dict(line.split("=", 1) for line in out.splitlines() if "=" in line)
        ssid_nm = d.get("SSID_OPGESLAGEN", "")
        evidence: dict[str, Any] = {"ssid": ssid, "ssid_opgeslagen": ssid_nm, "autoconnect": d.get("AUTOCONNECT"),
                                    "nmcli_rc": d.get("RC"), "wachtwoord_gelijk": d.get("PSK_OK"), "actief_netwerk": d.get("ACTIEF"),
                                    "opmerking": "configuratie opgeslagen; verbinding niet getest"}
        if d.get("RC") == "0" and d.get("PSK_OK") == "ja" and ssid_nm == ssid and d.get("AUTOCONNECT") == "yes":
            # The name of the customer network does not go into the report (see report.mask)
            self.run_data["klantwifi"] = "ingesteld"
            self.record_outcome(OUTCOME_CUSTOMER_WIFI, PASSED, **evidence)
        else:
            self.run_data["klantwifi"] = "opslaan mislukt"
            self.record_outcome(OUTCOME_CUSTOMER_WIFI, REJECTED, reason="profiel niet (correct) opgeslagen", **evidence)

    # Environments and retentions as RMS offers them (site/forms/serial.xml), with the Dutch names
    # from its language file
    ENVIRONMENTS = {"p": ("production", "productie"), "e": ("staging", "evaluatie"),
                    "t": ("test", "test"), "o": ("development", "ontwikkeling")}

    RETENTIONS = {"a": ("all", "alles"), "j": ("year", "afgelopen jaar"),
                  "k": ("quarter", "afgelopen kwartaal"), "m": ("month", "afgelopen maand")}

    def handover_identifier(self):
        """HND-02: the Oradio Identifier in RMS."""
        self.rms_setting("identification", OUTCOME_RMS_IDENTIFIER, "rms_id", lambda v: v,
                         lambda hint: self.ask(f"Oradio Identifier ({hint}):"))

    def handover_environment(self):
        """HND-03: the environment in RMS."""
        self.rms_option("environment", OUTCOME_RMS_ENVIRONMENT, "rms_omgeving", self.ENVIRONMENTS)

    def handover_retention(self):
        """HND-04: the retention in RMS."""
        self.rms_option("retention", OUTCOME_RMS_RETENTION, "rms_bewaartermijn", self.RETENTIONS)

    def rms_option(self, field: str, label: str, run_data_key: RmsRunDataKey, options: dict):
        """A setting with fixed choices: asked by letter, stored as the RMS value."""
        names = dict(options.values())
        letters = " / ".join(f"{k}={name}" for k, (_, name) in options.items())

        def ask(hint):
            while True:
                choice = self.ask(f"{label} [{letters} / q=stoppen] ({hint}):").lower()
                if choice == "" or choice in options:
                    return options[choice][0] if choice else ""

        self.rms_setting(field, label, run_data_key, lambda v: names.get(v, v), ask)

    def rms_setting(self, field: str, label: str, run_data_key: RmsRunDataKey, show, ask):
        """A setting of this Oradio in RMS (Oradio Identifier, environment, retention).

        With RMS access the question shows the current value in RMS; a new value replaces it,
        empty keeps it as it is. The report holds the value that is in RMS afterwards.
        Without RMS access the entered value only goes into the report.
        show() turns a stored value into the text for screen and report; ask(hint) asks the
        question and returns the entered value ("" = empty)."""
        setting = RmsSetting(field, label, run_data_key, show)
        in_rms, problem = None, None
        if self.rms_auto():
            try:
                status = self.rms_request(f"serials/{self.run_data.get('serienummer')}/status")
                in_rms = (status.get(field) or "").strip()
            except (urllib.error.URLError, OSError, ValueError) as e:
                problem = f"RMS niet bereikbaar: {getattr(e, 'reason', e)}"
        if in_rms is None:
            self.setting_without_rms(setting, ask("leeg = overslaan"), problem)
            return
        now = show(in_rms) if in_rms else "niet ingesteld"
        entered = ask(f"nu in RMS: {now}; leeg = zo laten")
        if not entered or entered == in_rms:
            self.run_data[run_data_key] = show(in_rms) if in_rms else setting.not_set
            if in_rms:
                self.record_outcome(setting.outcome, PASSED, remark="stond al in RMS", in_rms=in_rms)
            else:
                self.record_outcome(setting.outcome, SKIPPED, reason=f"geen {setting.noun} opgegeven; niet ingesteld in RMS")
            return
        self.store_setting(setting, in_rms, entered)

    def setting_without_rms(self, setting: RmsSetting, entered: str, problem: str | None):
        """Without RMS access (none set up, or RMS not reachable): the value only in the report."""
        self.run_data[setting.run_data_key] = setting.show(entered) if entered else setting.not_set
        if problem and entered:
            self.run_data[setting.run_data_key] += " (niet opgeslagen in RMS)"
            self.record_outcome(setting.outcome, INCOMPLETE, reason=problem, ingevuld=entered)
        elif entered:
            self.record_outcome(setting.outcome, SKIPPED, reason="geen RMS-toegang: alleen in het rapport, niet in RMS",
                             ingevuld=entered)
        else:
            self.record_outcome(setting.outcome, SKIPPED, reason=f"geen {setting.noun} opgegeven"
                             + (f"; {problem}" if problem else ""))

    def store_setting(self, setting: RmsSetting, in_rms: str, entered: str):
        """Store a new value in RMS and check what RMS gives back. No answer from RMS: not
        determined (incomplete). A different value back: a mismatch (rejected)."""
        reason = ""
        try:
            stored = (self.rms_request(f"serials/{self.run_data.get('serienummer')}/{setting.field}",
                                       {setting.field: entered}).get(setting.field) or "")
        except urllib.error.HTTPError as e:
            stored, reason = None, {401: "RMS-sleutel geweigerd", 404: "serienummer onbekend in RMS"}.get(
                e.code, f"RMS antwoordt HTTP {e.code}")
            detail = http_error_text(e)
            if detail:
                reason += f" ({detail})"
        except (urllib.error.URLError, OSError, ValueError) as e:
            stored, reason = None, f"RMS niet bereikbaar: {getattr(e, 'reason', e)}"
        evidence: dict[str, Any] = {"ingevuld": entered, "in_rms_voor": in_rms or None}
        if stored == entered:
            self.run_data[setting.run_data_key] = setting.show(entered)
            self.record_outcome(setting.outcome, PASSED, remark="opgeslagen in RMS", **evidence)
            return
        self.run_data[setting.run_data_key] = f"{setting.show(entered)} (niet opgeslagen in RMS)"
        if stored is None:
            self.record_outcome(setting.outcome, INCOMPLETE, reason=reason, **evidence)
        else:
            self.record_outcome(setting.outcome, REJECTED, reason="RMS bevestigt de waarde niet", in_rms_na=stored or None,
                             **evidence)

    def handover_music_overview(self):
        """Muziek_overzicht.pdf on the stick, made with tools/USB_Muziek2pdf.sh without installing
        anything on the Oradio.

        The script is run unchanged on the test computer, in a temporary copy of the layout it
        expects: tools/USB_Muziek2pdf.sh, ../constants.env with USB_MOUNT_POINT pointing to a local
        copy of the stick's Muziek folder, and a pkg-helper.sh that only checks that reportlab is
        there instead of installing it. The local copy holds the real folder and mp3 names as empty
        files, which is all the script reads. The PDF then goes to the root of the stick, where
        the script would have put it, and a copy goes next to the report."""
        mo = self.cfg["music_overview"]
        name = OUTCOME_MUSIC_OVERVIEW
        if not mo["enabled"]:
            self.run_data["muziekoverzicht"] = "niet gemaakt: music_overview staat uit"
            self.record_outcome(name, SKIPPED, reason="music_overview staat uit in de config")
            return
        print("Muziekoverzicht maken...")
        source = mo["script"]
        try:
            script = fetch_tool(source, os.path.basename(source.rstrip("/")))
        except (urllib.error.URLError, OSError) as e:
            self.run_data["muziekoverzicht"] = "niet gemaakt: script niet op te halen"
            self.record_outcome(name, INCOMPLETE, reason=f"USB_Muziek2pdf.sh niet op te halen: {getattr(e, 'reason', e)}",
                             bron=source)
            return
        names = self.music_names()
        if names is None:
            return
        work = Path(tempfile.mkdtemp(prefix="oradiotest_pdf_"))
        try:
            copy_music_layout(work / "stick" / "Muziek", names)
            run, output = run_music_tool(work, script, mo["timeout_s"])
            pdf = work / "stick" / "Muziek_overzicht.pdf"
            if run is None or run.returncode != 0 or not pdf.exists():
                self.run_data["muziekoverzicht"] = "niet gemaakt: script mislukt"
                self.record_outcome(name, INCOMPLETE, reason="USB_Muziek2pdf.sh mislukt", uitvoer=output[-400:])
                return
            self.deliver_music_overview(pdf.read_bytes(), source, output)
        finally:
            shutil.rmtree(work, ignore_errors=True)

    def music_names(self) -> bytes | None:
        """Folder and mp3 names from the stick, NUL-separated (names may hold any character);
        None when the folder Muziek is not readable (then recorded)."""
        p = subprocess.run(self.o.ssh_command() + [
            "bash -c " + shlex.quote("cd /media/oradio/Muziek && find . -mindepth 1 "
                                     "\\( -type d -printf 'd/%P\\0' \\) -o "
                                     "\\( -type f -iname '*.mp3' -printf 'f/%P\\0' \\)")],
                           capture_output=True, timeout=60, env=self.o.env, check=False)
        if p.returncode != 0:
            self.run_data["muziekoverzicht"] = "niet gemaakt: map Muziek niet leesbaar"
            self.record_outcome(OUTCOME_MUSIC_OVERVIEW, INCOMPLETE, reason="map Muziek op de stick niet leesbaar",
                             uitvoer=p.stderr.decode(errors="replace")[-300:])
            return None
        return p.stdout

    def deliver_music_overview(self, data: bytes, source: str, output: str):
        """The PDF onto the stick, where the script itself would have put it, and a copy next to
        the report; sync because the stick is mounted without it and may be pulled right after
        the test. The copy is not in created_files: it stays when the tester stops and cleans up,
        because the PDF is already on the stick of a device that passed the test."""
        put = subprocess.run(self.o.ssh_command() + [
            "bash -c " + shlex.quote("cat > /media/oradio/Muziek_overzicht.pdf && "
                                     "sync -f /media/oradio/Muziek_overzicht.pdf && "
                                     "stat -c %s /media/oradio/Muziek_overzicht.pdf")],
                             input=data, capture_output=True, timeout=60, env=self.o.env, check=False)
        on_stick = put.stdout.decode(errors="replace").strip()
        copy = self.file_name("Muziek_overzicht.pdf")
        copy.write_bytes(data)
        counts = next((line for line in output.splitlines() if re.search(r"\d+ folders, \d+ mp3 files", line)), "")
        evidence: dict[str, Any] = {"bron": source, "aantallen": counts, "bytes": len(data), "kopie": str(copy),
                                    "lettertype": "DejaVu" if Path(DEJAVU).exists() else "Helvetica (geen DejaVu op de testcomputer)"}
        if put.returncode == 0 and on_stick == str(len(data)):
            self.run_data["muziekoverzicht"] = f"op de stick gezet ({counts})"
            self.record_outcome(OUTCOME_MUSIC_OVERVIEW, PASSED, **evidence)
        else:
            self.run_data["muziekoverzicht"] = "gemaakt, maar niet op de stick gezet"
            self.record_outcome(OUTCOME_MUSIC_OVERVIEW, INCOMPLETE, reason="PDF niet op de stick gezet",
                             uitvoer=put.stderr.decode(errors="replace")[-300:], **evidence)

    def check_handover(self):
        """Only after a passed test: customer wifi (optional), Oradio Identifier, environment and
        retention (stored in RMS when there is RMS access), the music overview on the stick, then
        remove the test wifi (optional)."""
        self.findings.handover_started = True
        self.handover_customer_wifi()
        self.handover_identifier()
        self.handover_environment()
        self.handover_retention()
        self.handover_music_overview()
        _, out = self.r("nmcli -t -f NAME,TYPE,AUTOCONNECT connection show", 5)
        self.run_data["nm_profielen_voor_oplevering"] = [line for line in out.splitlines() if "wireless" in line]
        test = self.cfg["test_wifi_ssid"]
        tw = self.run_data.setdefault("testwifi", {})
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
