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
@summary:       Power, services and storage.
"""

from __future__ import annotations

import re
from typing import Any

from oradiotest.log_contract import POWER_PROFILE_ERROR, POWER_SUPPLY, STATE_ERROR
from oradiotest.patterns import matches
from oradiotest.real_oradio.check import Check
from oradiotest.report import INCOMPLETE, PASSED, REJECTED

# The outcomes this file records: the field uitslag of its checks in tests/catalogue/
OUTCOME_POWER = "Voeding"
OUTCOME_STORAGE = "Opslag"
OUTCOME_SERVICES = "Diensten"
# HUSB238 PD_STATUS0 decoding (see Main/power_service.py)

PD_VOLT = {0b0001: 5, 0b0010: 9, 0b0011: 12}

PD_AMP = [0.5, 0.7, 1.0, 1.25, 1.5, 1.75, 2.0, 2.25, 2.5, 2.75, 3.0, 3.25, 3.5, 4.0, 4.5, 5.0]


class System(Check):
    """Checks: Power, services and storage."""

    # Each check here has its own method, so that an error in one does not make the
    # others incomplete, and the catalogue decides per check in which suite and order it runs (the
    # read test only in the acceptance test).
    def check_power(self):
        """PWR-01: log line from the current boot + independent register readout + undervoltage."""
        lines = self.log_lines_since(self.findings.start_epoch)  # since fresh start (or boot)
        pwr = [r for r in lines if matches(r, [POWER_SUPPLY.text.split("{", maxsplit=1)[0], POWER_PROFILE_ERROR.text])]
        i2c = self.i2c()
        _, thr = self.r("vcgencmd get_throttled", 5)
        m = re.search(r"0x([0-9a-fA-F]+)", thr)
        throttled = int(m.group(1), 16) if m else None
        pd = i2c.get("pd_status0")
        volt = PD_VOLT.get(pd >> 4) if isinstance(pd, int) else None
        amp = PD_AMP[pd & 0x0F] if isinstance(pd, int) else None
        want = self.cfg["supply_voltage"]
        log_ok = any(matches(r, [POWER_SUPPLY.filled(volt=want)]) for r in pwr)
        log_error = any(matches(r, [POWER_PROFILE_ERROR.text]) for r in pwr)
        evidence: dict[str, Any] = {"logregels": pwr[-2:], "pd_contract": f"{volt}V @ {amp}A", "get_throttled": thr.strip(),
                    "pd_fout": i2c.get("pd_status0_fout"), "uptime_s": self.run_data.get("uptime_s")}
        # The PD register is the primary source: it gives the current contract. The start-up line
        # is extra evidence, but log rotation may have removed it when the Oradio has been on for
        # longer. A missing log line is then not an error.
        if throttled is not None and throttled & 0x50005:
            self.record_outcome(OUTCOME_POWER, REJECTED, reason="onderspanning/throttling sinds boot", **evidence)
        elif log_error or (volt is not None and volt != want):
            self.record_outcome(OUTCOME_POWER, REJECTED, reason=f"contract {volt}V, verwacht {want}V", **evidence)
        elif volt == want or (volt is None and log_ok):
            remark = "" if log_ok else "opstartregel niet meer in log (geroteerd); register is leidend"
            self.record_outcome(OUTCOME_POWER, PASSED, remark=remark, **evidence)
        else:
            self.record_outcome(OUTCOME_POWER, INCOMPLETE, reason=f"PD-register niet leesbaar en geen {want}V-logregel", **evidence)
        self.run_data["i2c_start"] = i2c

    def check_services(self):
        """SVC-01: Oradio, MPD and NetworkManager active, no restarts, no StateError, no failed units."""
        lines = self.log_lines_since(self.findings.start_epoch)
        _, out = self.r("for s in oradio mpd NetworkManager; do echo \"$s=$(systemctl is-active $s)\"; done;"
                           " echo NRESTART=$(systemctl show oradio -p NRestarts --value)", 8)
        d = dict(line.split("=", 1) for line in out.splitlines() if "=" in line)
        not_ok = [k for k in ("oradio", "mpd", "NetworkManager") if d.get(k) != "active"]
        state_err = [r for r in lines if matches(r, [STATE_ERROR.text])]
        failed = self.failed_units()
        if not_ok or state_err or failed or d.get("NRESTART", "0") not in ("0", ""):
            self.record_outcome(OUTCOME_SERVICES, REJECTED, reason=f"niet actief: {not_ok}, mislukt: {failed}, "
                             f"StateError: {len(state_err)}, herstarts: {d.get('NRESTART')}", diensten=d,
                             mislukte_diensten=failed)
        else:
            self.record_outcome(OUTCOME_SERVICES, PASSED, diensten=d)

    def check_storage(self):
        """STO-01: root file system writable and enough free space."""
        _, out = self.r("echo \"OPTIONS=$(findmnt -no OPTIONS /)\"; echo \"FREE_KB=$(df -Pk / | awk 'NR==2{print $4}')\"", 5)
        d = dict(line.split("=", 1) for line in out.splitlines() if "=" in line)
        options = d.get("OPTIONS", "").split(",")
        free_mb = int(d["FREE_KB"]) // 1024 if d.get("FREE_KB", "").isdigit() else None
        evidence: dict[str, Any] = {"opties": d.get("OPTIONS"), "vrij_mb": free_mb}
        if "rw" not in options:
            self.record_outcome(OUTCOME_STORAGE, REJECTED, reason="root-bestandssysteem niet schrijfbaar", **evidence)
        elif free_mb is None:
            self.record_outcome(OUTCOME_STORAGE, INCOMPLETE, reason="vrije ruimte niet leesbaar", **evidence)
        elif free_mb < self.cfg["min_free_disk_mb"]:
            self.record_outcome(OUTCOME_STORAGE, REJECTED, reason=f"te weinig vrije ruimte ({free_mb} MB)", **evidence)
        else:
            self.record_outcome(OUTCOME_STORAGE, PASSED, **evidence)
