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
@summary:       Fresh start.
"""

from __future__ import annotations

import base64
import re
import time

from oradiotest.log_contract import STARTUP_WEB_SERVICE
from oradiotest.real_oradio.check import Check
from oradiotest.report import PASSED, REJECTED, SKIPPED

# The outcomes this file records: the field uitslag of its checks in tests/catalogue/
OUTCOME_FRESH_START = "Verse start"


class FreshStart(Check):
    """Checks: Fresh start."""

    def check_fresh_start(self):
        """Restart the Oradio service with empty logs, so the test begins from a clean start-up.

        Only the logs that the Oradio service writes itself are emptied; crash.log is removed. usb.log, mpd.log,
        boot.log, install.log and usb_sync.log are kept: the service does not rewrite those on a
        restart, and install/usb_sync are the history of the device.
        Everything first goes as an archive to the test computer; if that fails, nothing is erased."""
        if not self.cfg["fresh_start"]:
            self.record_outcome(OUTCOME_FRESH_START, SKIPPED,
                                reason="fresh_start staat uit in de config; de checks lezen de logs sinds de boot")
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
            self.findings.created_files.append(archive)
            self.run_data["logs_voor_test"] = str(archive)
        except (ValueError, IndexError) as e:
            # Nothing is erased without a copy: no fresh start, the other tests use the logs since boot
            self.record_outcome(OUTCOME_FRESH_START, REJECTED, reason=f"logs niet veiliggesteld ({e}); geen verse start, niets gewist")
            return
        # 2. Stop, empty, start
        print("Verse start: Oradio en MPD worden herstart, wacht op het startgeluid...")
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
            # crash.log is removed, not emptied: at every start oradio-prestart.sh adds a banner to
            # every log that exists, and LOG-03 rejects a crash.log that is not empty. After a
            # real crash oradio-crash.service makes the file again.
            "rm -f oradio.log.1 traceback1.log traceback2.log crash.log",
            'for f in oradio.log traceback.log rms.log; do [ -e "$f" ] && : > "$f"; done',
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
            self.record_outcome(OUTCOME_FRESH_START, REJECTED, reason="herstart mislukt", uitvoer=out[-300:])
            return
        self.findings.start_epoch = int(m.group(1))
        not_active = re.findall(r"NIET_ACTIEF=(\S+)", out)
        self.run_data["diensten_voor_verse_start"] = {
            "gestopt": re.findall(r"GESTOPT=(\S+)", out), "draaiden_niet": not_active}
        if not_active:
            print(f"Let op: draaiden niet voor de verse start: {', '.join(not_active)}")
        # 3. Wait until start-up is complete (last STARTUP step in oradio_control.py)
        t0 = time.monotonic()
        limit = self.cfg["fresh_start_timeout_s"]
        ok, _ = self.wait_for_log([STARTUP_WEB_SERVICE.text], self.findings.start_epoch, limit)
        duration = round(time.monotonic() - t0, 1)
        if ok:
            time.sleep(2)  # let the start sound and the transition to Idle finish
            self.record_outcome(OUTCOME_FRESH_START, PASSED, opstartduur_s=duration, archief=str(archive))
        else:
            self.record_outcome(OUTCOME_FRESH_START, REJECTED, reason=f"opstart niet binnen {limit} s afgerond", archief=str(archive))
