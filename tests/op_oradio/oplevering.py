"""
Oplevering, alleen in de eindcontrole na een volledig geslaagde test (HND-01 t/m HND-05).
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
import urllib.request
from pathlib import Path

from oradiotest.op_oradio import muziekoverzicht
from oradiotest.op_oradio.config import INCOMPLETE, PASSED, REJECTED
from oradiotest.op_oradio.muziekoverzicht import DEJAVU, fetch_tool
from oradiotest.op_oradio.rms_api import http_error_text
from oradiotest.op_oradio.terminal import read_line


class Oplevering:
    """Checks: Oplevering, alleen in de eindcontrole na een volledig geslaagde test (HND-01 t/m HND-05)."""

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
            if muziekoverzicht._music_pythonpath:  # reportlab from our own pip folder (macOS, Linux without apt)
                env["PYTHONPATH"] = muziekoverzicht._music_pythonpath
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
