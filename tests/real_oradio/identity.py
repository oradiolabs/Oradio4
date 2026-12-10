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
@summary:       Identity and software.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from oradiotest.real_oradio.config import REPO
from oradiotest.real_oradio.connection import Aborted
from oradiotest.real_oradio.context import OUTCOME_CONNECTION, RunContext
from oradiotest.real_oradio.rms_api import RmsAccess
from oradiotest.report import INCOMPLETE, PASSED, REJECTED, SKIPPED, git_info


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


def minor_version(version: str) -> str:
    """Major.minor of a Python version: "3.13.5" -> "3.13". Empty when it is not readable."""
    m = re.match(r"(\d+)\.(\d+)", version.strip())
    return f"{m.group(1)}.{m.group(2)}" if m else ""


def release_tag(gitinfo: str) -> str:
    """The release the Oradio runs, from its gitinfo: "Release 'v4.0.0'" -> v4.0.0. Empty for a branch,
    for commits after a tag ("Release 'v4.0.0-3-gabc1234'") and when git describe failed."""
    m = re.fullmatch(r"Release '(\S+)'", gitinfo.strip())
    if not m or re.search(r"-\d+-g[0-9a-f]{7,40}$", m.group(1)):
        return ""
    return m.group(1)


def checkout_tag(repo: Path) -> tuple[str, bool]:
    """(tag, clean) of the checkout the tests run from: the tag exactly on HEAD (empty when there is
    none), and whether the tracked files have no local changes."""
    def git(*args):
        try:
            out = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True,
                                 timeout=10, check=False)
            return out.returncode, out.stdout.strip()
        except (OSError, subprocess.TimeoutExpired):
            return 1, ""
    code, tag = git("describe", "--tags", "--exact-match", "HEAD")
    _, changes = git("status", "--porcelain", "--untracked-files=no")
    return (tag if code == 0 else ""), not changes


class Identity(RmsAccess):
    """Checks: Identity and software."""

    def __init__(self, ctx: RunContext):
        super().__init__(ctx)
        # Read by check_connection_identity for the checks after it in this file; None = not read
        self.active_wifi: str | None = None  # -> check_test_wifi
        self.software_gitinfo = ""  # gitinfo from the version file, e.g. "Release 'v4.0.0'" -> check_software_version

    def check_connection_identity(self):
        """ID-01 and ID-03: an Oradio4, and its serial number. Reads what the checks after it use
        (Python and software version, the active wifi) and prepares the values from Main/ and RMS."""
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
            self.record_outcome(OUTCOME_CONNECTION, REJECTED, reason=f"SSH niet bereikbaar ({last})", uitvoer=out[-300:])
            raise Aborted("geen SSH-verbinding")
        info = dict(line.split("=", 1) for line in out.splitlines() if "=" in line)
        if info.get("ORADIO4", "").strip() != "ja":
            found = info.get("ORADIO_DIRS", "").split()
            self.record_outcome("Oradio4", REJECTED,
                             reason="dit apparaat is geen Oradio4 (geen map ~/Oradio4"
                             + (f"; gevonden: {', '.join(found)}" if found else "") + ")",
                             hostnaam=info.get("HOSTNAME"), adres=self.run_data.get("adres"))
            raise Aborted(f"'{info.get('HOSTNAME', '?')}' op {self.o.host} is geen Oradio4; controleer --host")
        self.record_outcome("Oradio4", PASSED, hostnaam=info.get("HOSTNAME"))
        self.ctx.python_on_device = info.get("PYTHON", "").strip()
        self.active_wifi = info.get("WIFI_ACTIVE", "").strip()
        serial = info.get("SERIAL", "").strip()
        self.run_data.update({"serienummer": serial, "boot_id": info.get("BOOT_ID"),
                            "uptime_s": info.get("UPTIME"), "ssh_hostkey": info.get("HOSTKEY")})
        try:
            v = json.loads(info.get("VERSIE") or "{}")
            version = f'{v.get("dtstamp", "?")} ({v.get("gitinfo", "?")})'
            gitinfo = v.get("gitinfo", "")
        except ValueError:
            version, gitinfo = "ongeldig", ""
        self.run_data["softwareversie"] = version
        self.software_gitinfo = gitinfo
        self.ctx.software_commit = software_commit(gitinfo)
        print(f"Serienummer: {serial}   Versie: {version}   Netwerk: {info.get('WIFI')}")
        # The serial number comes from the Oradio itself (OTP memory, same source as RMS)
        if re.fullmatch(r"[0-9a-fA-F]{8}", serial):
            self.record_outcome("Identiteit", PASSED, serienummer=serial)
        else:
            self.record_outcome("Identiteit", REJECTED, reason=f"serienummer niet leesbaar ({serial!r})")
        self.read_main_values()
        self.rms_setup(info)

    def check_python(self):
        """SYS-02: the Oradio runs the same Python as the regression (.python-version in the repo).
        Only major.minor counts: a minor version changes behaviour and removes what was deprecated,
        so the regression must test that one; a patch version only fixes bugs, and an update of the
        OS must not reject the acceptance test."""
        if self.ctx.python_on_device is None:
            self.record_outcome("Python", INCOMPLETE, reason="niet gelezen: 01 Oradio4 is niet afgerond")
            return
        expected = (REPO / ".python-version").read_text(encoding="utf-8").strip()
        evidence = {"oradio": self.ctx.python_on_device, "verwacht": f"{minor_version(expected)}.x"}
        if minor_version(self.ctx.python_on_device) == minor_version(expected):
            self.record_outcome("Python", PASSED, **evidence)
        else:
            self.record_outcome("Python", REJECTED, reason=f"Python {self.ctx.python_on_device or '?'} op de Oradio,"
                             f" {minor_version(expected)}.x verwacht", **evidence)

    def check_software_version(self):
        """SW-01, with the version check_connection_identity read.
        Acceptance test (eindcontrole): a release tag is the approval of a version. The Oradio must
        run exactly a release tag, and the tests must come from a checkout of that same tag without
        local changes: the acceptance test runs from the tag of the release.
        Functional test: it runs on whatever is being verified, often a fresh build of main, so the
        version and commit only have to be readable; they go into the report, with a remark when
        the tests come from another commit than the software on the Oradio."""
        version = self.run_data.get("softwareversie")
        if version is None:
            self.record_outcome("Softwareversie", INCOMPLETE, reason="niet gelezen: 01 Oradio4 is niet afgerond")
            return
        tests = git_info(REPO).get("commit", "")
        evidence = {"versie": version, "commit": self.ctx.software_commit or "onbekend", "tests_commit": tests}
        if self.ctx.software_commit and tests and not self.ctx.software_commit.startswith(tests[:7]) \
                and not tests.startswith(self.ctx.software_commit[:7]):
            evidence["opmerking"] = f"tests van commit {tests}, software van commit {self.ctx.software_commit}"
        if self.suite != "eindcontrole":
            if version == "ongeldig" or "?" in version:
                self.record_outcome("Softwareversie", INCOMPLETE, reason="softwareversie niet leesbaar", **evidence)
            else:
                self.record_outcome("Softwareversie", PASSED, **evidence)
            return
        evidence.pop("opmerking", None)   # the acceptance test judges the commits itself
        release = release_tag(self.software_gitinfo)
        tag, clean = checkout_tag(REPO)
        evidence.update(release=release or None, tests_tag=tag or None, tests_zonder_wijzigingen=clean)
        if not release:
            self.record_outcome("Softwareversie", REJECTED,
                             reason="de Oradio draait geen release (alleen een release-tag is goedgekeurd)", **evidence)
        elif tag != release or not clean:
            self.record_outcome("Softwareversie", INCOMPLETE,
                             reason=f"de tests komen niet van release {release}: draai de eindcontrole vanuit "
                             f"een checkout van die tag zonder lokale wijzigingen (git checkout {release})",
                             **evidence)
        else:
            self.record_outcome("Softwareversie", PASSED, **evidence)

    def check_test_wifi(self):
        """NET-01, with the active wifi check_connection_identity read."""
        if self.active_wifi is None:
            self.record_outcome("Testwifi", INCOMPLETE, reason="niet gelezen: 01 Oradio4 is niet afgerond")
            return
        self.test_wifi_check(self.active_wifi)

    def test_wifi_check(self, active: str):
        """NET-01: the Oradio is connected to the test wifi from the config (test_wifi_ssid).
        Without test_wifi_ssid there is nothing to compare with: skipped, unless remove_test_wifi
        is on, because then the profile to remove must be known and in use; otherwise the step is
        incomplete (and a test that is not complete never removes anything)."""
        ssid = self.cfg["test_wifi_ssid"]
        remove = self.cfg["remove_test_wifi"]
        self.run_data["testwifi"] = {"test_wifi_ssid": ssid, "verwijderen_ingesteld": remove,
                                   "actief_netwerk": active or None, "resultaat": "niet verwijderd"}
        if not remove:
            self.run_data["testwifi"]["resultaat"] = "niet verwijderd: remove_test_wifi staat uit"
        if not ssid and not remove:
            self.record_outcome("Testwifi", SKIPPED, reason="test_wifi_ssid is leeg in de config",
                             actief_netwerk=active or None)
            return
        if not ssid:
            reason = "remove_test_wifi staat aan, maar test_wifi_ssid is leeg"
            self.run_data["testwifi"]["resultaat"] = f"niet verwijderd: {reason}"
            self.record_outcome("Testwifi", INCOMPLETE, reason=reason)
        elif active != ssid:
            reason = f"Oradio niet verbonden met '{ssid}' (actief: {active or 'geen'})"
            if remove:
                self.run_data["testwifi"]["resultaat"] = f"niet verwijderd: {reason}"
            self.record_outcome("Testwifi", REJECTED, reason=reason, actief_netwerk=active or None)
        else:
            self.record_outcome("Testwifi", PASSED, actief_netwerk=active)
