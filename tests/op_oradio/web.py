"""
Webinterface via OradioAP (WEB-01).
"""

from __future__ import annotations

import time

from oradiotest.op_oradio.config import INCOMPLETE, PASSED, REJECTED


class Web:
    """Checks: Webinterface via OradioAP (WEB-01)."""

    def s10_web_interface(self):
        """Long Play -> OradioAP + portal. SSH drops out; the tester uses a phone."""
        t0 = self.remote_now()
        print(f"Webinterface: de SSH-verbinding valt nu tijdelijk weg (Oradio schakelt naar OradioAP).")
        self.ask("Houd Play LANG ingedrukt tot de Play-LED knippert, en druk op Enter")
        self.ask("Verbind de testtelefoon met wifi 'OradioAP', wacht tot de 'Knoppen'-pagina opent, kies een speellijst,"
                 " klik op een nummer om af te spelen. Enter als je het hoort")
        heard = self.judge("Opende de pagina en speelt het gekozen nummer?")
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
            self.record_step("10 Webinterface", REJECTED, reden=f"Oradio niet binnen {limit} s terug op testwifi",
                             gehoord=heard)
            return
        patterns = ["WebService active is acknowledged", "Serving Oradio4 page",
                    "Executing 'play'", "WebService idle is acknowledged"]
        ok, evidence = self.wait_for_log(patterns, t0, 5)
        if ok and heard:
            self.record_step("10 Webinterface", PASSED, log=evidence, terug_op_testwifi_s=back_s)
        else:
            self.record_step("10 Webinterface", REJECTED if not heard else INCOMPLETE,
                             reden="portal/afspelen niet volledig aangetoond", log=evidence, gehoord=heard,
                             terug_op_testwifi_s=back_s)
