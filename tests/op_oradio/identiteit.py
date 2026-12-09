"""
Identiteit en software (ID-01, ID-03, SW-01, NET-01, SYS-02).
"""

from __future__ import annotations

import json
import re
import subprocess

from oradiotest.op_oradio.config import INCOMPLETE, PASSED, REJECTED, REPO
from oradiotest.op_oradio.verbinding import Aborted
from oradiotest.rapport import git_info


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


class Identiteit:
    """Checks: Identiteit en software (ID-01, ID-03, SW-01, NET-01, SYS-02)."""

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
