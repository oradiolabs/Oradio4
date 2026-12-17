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
@summary:       RMS: SYS_INFO arrives; also the RMS preparation the handover uses.
"""

from __future__ import annotations

import time
import urllib.error
from datetime import datetime
from typing import Any

from oradiotest.log_contract import RMS_POST_FAILED, RMS_SYSTEM_INFO_SENT
from oradiotest.patterns import matches
from oradiotest.real_oradio.rms_api import RmsAccess, http_error_text
from oradiotest.report import INCOMPLETE, PASSED, REJECTED

# The outcomes this file records: the field uitslag of its checks in tests/catalogue/
OUTCOME_RMS = "RMS"
# Allowance for clock skew between the Oradio and the RMS server, both on NTP
CLOCK_SKEW_S = 60


def received_at(status: dict | None) -> float | None:
    """When RMS received the last SYS_INFO (epoch), from its status of a serial; None if none."""
    info = (status or {}).get("sysinfo") or {}
    try:
        return datetime.fromisoformat(info["received"]).timestamp()
    except (KeyError, TypeError, ValueError):
        return None


class Rms(RmsAccess):
    """Checks: RMS: SYS_INFO arrives."""

    def check_rms(self):
        """RMS-01: the Oradio sent SYS_INFO and RMS received it, with the right software version."""
        # Device-side evidence: SYS_INFO sent and no failed POST this boot
        lines = self.log_lines_since(self.findings.start_epoch)
        sent = any(matches(r, [RMS_SYSTEM_INFO_SENT.text]) for r in lines)
        failed = [r for r in lines if matches(r, [RMS_POST_FAILED.text])]
        if self.rms_auto():
            self.rms_automatic(sent, failed)
        else:
            self.rms_by_hand(sent, failed)

    def rms_by_hand(self, sent: bool, failed: list[str]):
        """Without RMS access: the tester looks in RMS."""
        serial = self.run_data.get("serienummer")
        print(f"Open RMS en zoek serienummer {serial}.")
        confirmed = self.judge(f"Toont RMS {serial} met een SYS_INFO van vandaag?")
        evidence: dict[str, Any] = {"methode": "handmatig", "sys_info_verstuurd": sent, "mislukte_posts": failed[-3:],
                                    "rms_bevestigd": confirmed}
        if sent and not failed and confirmed:
            self.record_outcome(OUTCOME_RMS, PASSED, **evidence)
        elif not confirmed:
            self.record_outcome(OUTCOME_RMS, REJECTED, reason="SYS_INFO niet zichtbaar in RMS", **evidence)
        elif failed:
            self.record_outcome(OUTCOME_RMS, REJECTED, reason="mislukte POST in de log", **evidence)
        else:
            self.record_outcome(OUTCOME_RMS, REJECTED, reason="geen SYS_INFO verstuurd volgens de log", **evidence)

    def rms_since(self) -> int:
        """From when a SYS_INFO counts: the fresh start, else the start of this boot (epoch)."""
        if self.findings.start_epoch:
            return self.findings.start_epoch
        _, out = self.r("echo $(( $(date +%s) - $(cut -d. -f1 /proc/uptime) ))", 5)
        return int(out.strip() or 0)

    def wait_for_sys_info(self, since: int) -> tuple[dict | None, str | None]:
        """Ask RMS for the status of this serial until it has a SYS_INFO received after since (with
        an allowance for clock skew between Oradio and server, both on NTP), within the time of the
        config: (status or None, problem or None)."""
        serial = self.run_data.get("serienummer")
        limit = self.cfg["rms"]["timeout_s"]
        wait_start = time.monotonic()
        status, problem = None, None
        while True:
            try:
                status = self.rms_request(f"serials/{serial}/status")
                problem = None
            except urllib.error.HTTPError as e:
                problem = {401: "RMS-sleutel geweigerd"}.get(e.code, f"RMS antwoordt HTTP {e.code}")
                detail = http_error_text(e)
                if detail:
                    problem += f" ({detail})"
                if e.code in (401, 403, 404):
                    break  # waiting does not help
            except (urllib.error.URLError, OSError, ValueError) as e:
                problem = f"RMS niet bereikbaar: {getattr(e, 'reason', e)}"
            received = received_at(status)
            if received is not None and received >= since - CLOCK_SKEW_S:
                break
            remaining = limit - (time.monotonic() - wait_start)
            if remaining <= 0:
                break
            time.sleep(min(5, remaining))
        return status, problem

    def rms_automatic(self, sent: bool, failed: list[str]):
        """With RMS access: RMS must have received a SYS_INFO from this serial after the fresh
        start (server clock), with the software version the identity check read."""
        since = self.rms_since()
        evidence: dict[str, Any] = {"methode": "automatisch", "sys_info_verstuurd": sent, "mislukte_posts": failed[-3:]}
        print(f"RMS: wachten op SYS_INFO van {self.run_data.get('serienummer')}...")
        wait_start = time.monotonic()
        status, problem = self.wait_for_sys_info(since)
        evidence["wachttijd_s"] = round(time.monotonic() - wait_start, 1)
        if problem and not status:
            self.record_outcome(OUTCOME_RMS, INCOMPLETE, reason=problem, **evidence)
            return
        status = status or {}
        info = status.get("sysinfo") or {}
        evidence.update(rms_bekend=status.get("known"), rms_ontvangen=info.get("received"),
                        rms_generated=info.get("generated"), rms_sw_version=info.get("sw_version"),
                        rms_identification=status.get("identification") or "",
                        rms_environment=status.get("environment") or "",
                        rms_retention=status.get("retention") or "")
        received = received_at(status)
        if received is None or received < since - CLOCK_SKEW_S:
            self.record_outcome(OUTCOME_RMS, REJECTED,
                                reason=f"geen SYS_INFO in RMS sinds de start (gewacht {self.cfg['rms']['timeout_s']} s)",
                                **evidence)
        elif info.get("sw_version") != self.run_data.get("softwareversie"):
            self.record_outcome(OUTCOME_RMS, REJECTED, reason="softwareversie in RMS wijkt af", **evidence)
        elif failed:
            self.record_outcome(OUTCOME_RMS, REJECTED, reason="SYS_INFO in RMS, maar mislukte POST in de log", **evidence)
        else:
            self.record_outcome(OUTCOME_RMS, PASSED, **evidence)
