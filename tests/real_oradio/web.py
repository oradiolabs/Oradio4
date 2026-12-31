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
@summary:       Web interface through OradioAP.
"""

from __future__ import annotations

import time

from oradiotest.log_contract import WEB_ACTIVE, WEB_COMMAND, WEB_IDLE, WEB_PAGE_SERVED
from oradiotest.real_oradio.check import Check
from oradiotest.report import PASSED, REJECTED

# The outcomes this file records: the field uitslag of its checks in tests/catalogue/
OUTCOME_WEB_INTERFACE = "Webinterface"
# The log messages this check waits for, from the log contract
WAITED_FOR = (WEB_ACTIVE.text, WEB_PAGE_SERVED.text, WEB_COMMAND.filled(command="play"), WEB_IDLE.text)


class Web(Check):
    """Checks: Web interface through OradioAP."""

    def check_web_interface(self):
        """Long Play -> OradioAP + portal. SSH drops out; the tester uses a phone. With h only the part
        on the phone is done again: the Oradio stays on OradioAP until the tester presses Stop."""
        t0 = self.remote_now()
        print("Webinterface: de SSH-verbinding valt nu tijdelijk weg (Oradio schakelt naar OradioAP).")
        self.ask("Houd Play LANG ingedrukt tot de Play-LED knippert, en druk op Enter")
        heard = None
        while heard is None:
            self.ask("Verbind de testtelefoon met wifi 'OradioAP', wacht tot de 'Knoppen'-pagina opent, kies een speellijst,"
                     " klik op een nummer om af te spelen. Enter als je het hoort")
            heard = self.judge_or_repeat("Opende de pagina en speelt het gekozen nummer?")
        self.ask("Druk KORT op Stop (portal sluit, Oradio gaat terug naar testwifi) en druk op Enter")
        # Wait until the Oradio is reachable again via the test wifi
        limit = self.cfg["test_wifi_return_timeout_s"]
        wait_start = time.monotonic()
        end = wait_start + limit
        back = False
        while time.monotonic() < end:
            if self.o.run("true", timeout=4)[0] == 0:
                back = True
                break
            time.sleep(2)
        back_s = round(time.monotonic() - wait_start, 1)
        if not back:
            self.record_outcome(OUTCOME_WEB_INTERFACE, REJECTED, reason=f"Oradio niet binnen {limit} s terug op testwifi",
                                gehoord=heard)
            return
        ok, evidence = self.wait_for_log(list(WAITED_FOR), t0, 5)
        if ok and heard:
            self.record_outcome(OUTCOME_WEB_INTERFACE, PASSED, log=evidence, terug_op_testwifi_s=back_s)
        else:
            self.record_outcome(OUTCOME_WEB_INTERFACE, REJECTED,
                                reason="niet gehoord" if not heard else "verwachte logmelding niet gezien",
                                log=evidence, gehoord=heard, terug_op_testwifi_s=back_s)
