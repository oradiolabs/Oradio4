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
@summary:       Logs at startup and after the test, system after the test.
"""

from __future__ import annotations

import re
from typing import Any

from oradiotest.log_contract import REJECTING_LINE
from oradiotest.patterns import matches
from oradiotest.real_oradio.check import Check
from oradiotest.report import INCOMPLETE, PASSED, REJECTED

# The outcomes this file records: the field uitslag of its checks in tests/catalogue/
OUTCOME_LOGS_AT_START = "Logs bij opstart"
OUTCOME_LOGS_DURING_TEST = "Logs tijdens test"
OUTCOME_NO_CRASH = "Geen crash of traceback"
OUTCOME_SYSTEM_AFTER_TEST = "Systeem na test"


class Logs(Check):
    """Checks: Logs at startup and after the test, system after the test."""

    def check_logs_at_start(self):
        """LOG-01: system/kernel (journald, priority err+) and Oradio ERROR/CRITICAL from oradio.log."""
        lines = self.log_lines_since(self.findings.start_epoch)
        _, sysout = self.r("sudo -n journalctl -b -p err -o cat --no-pager | grep -v '^$' | tail -200", 8)
        ora = [r for r in lines if re.search(REJECTING_LINE, r)]
        self.classify_logs(OUTCOME_LOGS_AT_START, sysout.splitlines(), ora)

    def classify_logs(self, name: str, system: list[str], oradio: list[str], remark: str | None = None):
        """Oradio ERROR/CRITICAL = rejection, unless it is a known message.
        System messages: rejection pattern = rejection, known message = ignore, rest = the tester assesses.
        The patterns are in tests/log_messages.yaml. The known messages that were ignored go into the report, per
        pattern the number of lines, so it shows which ones still occur.
        remark goes into the report with the outcome (for example which part of the log was read)."""
        system = list(dict.fromkeys(system))  # remove duplicate lines, keep the order
        oradio = list(dict.fromkeys(oradio))
        known_oradio = [m["patroon"] for m in self.log_messages["oradio"]]
        known_system = [m["patroon"] for m in self.log_messages["systeem"]]
        rejecting = [m["patroon"] for m in self.log_messages["afkeuren"]]
        rejected = [r for r in oradio if not matches(r, known_oradio)]
        rejected += [r for r in system if matches(r, rejecting)]
        rest = [r for r in system if r not in rejected and not matches(r, known_system)]
        ignored = [(r, known_oradio) for r in oradio if r not in rejected]
        ignored += [(r, known_system) for r in system if r not in rejected and r not in rest]
        evidence: dict[str, Any] = {}
        counts = {p: sum(matches(r, [p]) for r, kind in ignored if p in kind) for p in known_oradio + known_system}
        if any(counts.values()):
            evidence["bekende_meldingen"] = {p: n for p, n in counts.items() if n}
        if rejected:
            self.record_outcome(name, REJECTED, reason=f"{len(rejected)} afkeurmelding(en)", remark=remark,
                                afkeur=rejected[:20], te_beoordelen=rest[:20], **evidence)
        elif rest:
            print("\n".join("     | " + r[:160] for r in rest[:15]))
            verdict = self.judge(f"{len(rest)} onbekende foutmelding(en) hierboven. Zijn deze bekend en onschuldig?")
            self.record_outcome(name, PASSED if verdict else REJECTED,
                                reason="" if verdict else "onbekende logmeldingen niet vrijgegeven", remark=remark,
                                te_beoordelen=rest[:20], oordeel_testpersoon=verdict, **evidence)
        else:
            self.record_outcome(name, PASSED, remark=remark, **evidence)

    # LOG-02, LOG-03 and SYS-01 run after every other check (volgorde 950), also the checks with
    # steps, so they judge what happened during those as well.

    def check_logs_during_test(self):
        """LOG-02, from the start of the buttons test (BTN-01). The checks with steps can restart the
        Oradio; without -b, journalctl then also reads the boots before it, as far as the journal
        keeps them (only with persistent storage). Without that start (BTN-01 did not run or failed
        before it) only the current boot is read, and the report says so."""
        start = self.findings.buttons_start_epoch
        since = f"--since @{start}" if start else "-b"
        remark = None if start else "begin van de knoppentest (BTN-01) niet vastgelegd: alleen de log sinds de laatste opstart beoordeeld"
        _, out = self.r(f"sudo -n journalctl -p err {since} -o cat --no-pager", 8)
        ora = [r for r in self.log_lines_since(start) if re.search(REJECTING_LINE, r)]
        self.classify_logs(OUTCOME_LOGS_DURING_TEST, [line for line in out.splitlines() if line.strip()], ora, remark)

    def check_no_crash(self):
        """LOG-03: no traceback or crash log."""
        # Python tracebacks (stdout/stderr of the service) and crash reports should stay empty.
        # On a crash oradio-poststop.sh renames traceback.log to traceback1.log.
        _, out = self.r('cd ~/Oradio4/logging && for f in traceback.log traceback1.log traceback2.log crash.log; do '
                        '[ -s "$f" ] && { echo "== $f"; tail -n 5 "$f"; }; done; true', 8)
        if out.strip() and self.findings.start_epoch:
            self.record_outcome(OUTCOME_NO_CRASH, REJECTED, reason="traceback- of crashlog niet leeg",
                                inhoud=out.splitlines()[-20:])
        elif out.strip():
            self.record_outcome(OUTCOME_NO_CRASH, INCOMPLETE,
                                reason="traceback- of crashlog niet leeg (geen verse start, kan oud zijn)",
                                inhoud=out.splitlines()[-20:])
        else:
            self.record_outcome(OUTCOME_NO_CRASH, PASSED)

    def check_system_after_test(self):
        """SYS-01, after the load of volume and speaker tests: no undervoltage or throttling, temperature
        below the limit, and still no failed services. Throttling and failed services cover the
        current boot only: after a check that restarted the Oradio, that is the last start."""
        _, thr = self.r("vcgencmd get_throttled", 5)
        _, temp = self.r("vcgencmd measure_temp", 5)
        m = re.search(r"0x([0-9a-fA-F]+)", thr)
        throttled = int(m.group(1), 16) if m else None
        t = re.search(r"temp=([\d.]+)", temp)
        celsius = float(t.group(1)) if t else None
        failed = self.failed_units()
        limit = self.cfg["max_temperature_c"]
        evidence: dict[str, Any] = {"get_throttled": thr.strip(), "temperatuur_c": celsius, "mislukte_diensten": failed}
        if throttled is not None and throttled & 0xF000F:
            self.record_outcome(OUTCOME_SYSTEM_AFTER_TEST, REJECTED, reason="onderspanning of throttling (nu of eerder)",
                                **evidence)
        elif celsius is not None and celsius >= limit:
            self.record_outcome(OUTCOME_SYSTEM_AFTER_TEST, REJECTED, reason=f"temperatuur {celsius} °C (grens {limit})", **evidence)
        elif failed:
            self.record_outcome(OUTCOME_SYSTEM_AFTER_TEST, REJECTED, reason=f"mislukte diensten: {', '.join(failed)}", **evidence)
        elif throttled is None or celsius is None:
            self.record_outcome(OUTCOME_SYSTEM_AFTER_TEST, INCOMPLETE, reason="throttling of temperatuur niet leesbaar", **evidence)
        else:
            self.record_outcome(OUTCOME_SYSTEM_AFTER_TEST, PASSED, **evidence)
