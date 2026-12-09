"""
RMS (RMS-01): SYS_INFO komt aan; ook de RMS-voorbereiding die de oplevering gebruikt.
"""

from __future__ import annotations

import re
import time
import urllib.error
import urllib.request
from datetime import datetime

from oradiotest.op_oradio.config import INCOMPLETE, PASSED, REJECTED
from oradiotest.op_oradio.rms_api import http_error_text, rms_call, rms_check_key


class Rms:
    """Checks: RMS (RMS-01): SYS_INFO komt aan; ook de RMS-voorbereiding die de oplevering gebruikt."""

    def rms_setup(self, info: dict):
        """RMS address and key: from the config, else as the Oradio itself uses them. Checked once
        here, so a problem shows at the start instead of at step 11; on failure RMS is checked by hand."""
        rms = self.cfg["rms"]
        if not rms["automatic"]:
            return
        url = rms["url"] or re.sub(r"/records/?$", "", info.get("RMS_SERVER_URL", "").strip())
        key = rms["key"] or info.get("RMS_SERVER_KEY", "").strip()
        if not (url and key):
            print(f"RMS: adres of sleutel niet gevonden; RMS wordt handmatig gecontroleerd")
            return
        ok, text = rms_check_key(url, key)
        self.report["rms_api"] = {"url": url, "controle": text}   # the key itself is not reported
        print(f"RMS: {text}" + ("" if ok else "; RMS wordt handmatig gecontroleerd"))
        if ok:
            self.rms_url, self.rms_key = url, key

    def rms_auto(self) -> bool:
        return bool(self.rms_url and self.rms_key)

    def rms_request(self, path: str, body: dict | None = None) -> dict:
        return rms_call(self.rms_url, self.rms_key, path, body)

    def s11_rms(self):
        # Device-side evidence: SYS_INFO sent and no failed POST this boot
        lines = self.log_lines_since(self.start_epoch)
        sent = any("system info sent" in r for r in lines)
        failed = [r for r in lines if "Failed to POST" in r]
        serial = self.report.get("serienummer")
        if not self.rms_auto():
            print(f"Open RMS en zoek serienummer {serial}.")
            confirmed = self.judge(f"Toont RMS {serial} met een SYS_INFO van vandaag?")
            evidence = dict(methode="handmatig", sys_info_verstuurd=sent, mislukte_posts=failed[-3:],
                            rms_bevestigd=confirmed)
            if sent and not failed and confirmed:
                self.record_step("11 RMS", PASSED, **evidence)
            elif not confirmed:
                self.record_step("11 RMS", REJECTED, reden="SYS_INFO niet zichtbaar in RMS", **evidence)
            else:
                self.record_step("11 RMS", INCOMPLETE, reden="RMS-bewijs onvolledig", **evidence)
            return
        # Automatic: RMS must have received a SYS_INFO from this serial after the fresh start
        # (server clock), with the software version read in step 01. Allowance for clock skew
        # between Oradio and server, both on NTP.
        if self.start_epoch:
            since = self.start_epoch
        else:
            _, out = self.r("echo $(( $(date +%s) - $(cut -d. -f1 /proc/uptime) ))", 5)
            since = int(out.strip() or 0)
        skew = 60
        version = self.report.get("softwareversie")
        evidence = dict(methode="automatisch", sys_info_verstuurd=sent, mislukte_posts=failed[-3:])
        print(f"RMS: wachten op SYS_INFO van {serial}...")
        limit = self.cfg["rms"]["timeout_s"]
        wait_start = time.monotonic()
        status, problem = None, None
        while True:
            try:
                status = self.rms_request(f"serials/{serial}/status")
                problem = None
            except urllib.error.HTTPError as e:
                problem = {401: "RMS-sleutel geweigerd"}.get(
                    e.code, f"RMS antwoordt HTTP {e.code}")
                detail = http_error_text(e)
                if detail:
                    problem += f" ({detail})"
                if e.code in (401, 403, 404):
                    break  # waiting does not help
            except (urllib.error.URLError, OSError, ValueError) as e:
                problem = f"RMS niet bereikbaar: {getattr(e, 'reason', e)}"
            if status:
                info = status.get("sysinfo") or {}
                try:
                    received = datetime.fromisoformat(info["received"]).timestamp()
                except (KeyError, TypeError, ValueError):
                    received = None
                if received is not None and received >= since - skew:
                    break
            remaining = limit - (time.monotonic() - wait_start)
            if remaining <= 0:
                break
            time.sleep(min(5, remaining))
        evidence["wachttijd_s"] = round(time.monotonic() - wait_start, 1)
        if problem and not status:
            self.record_step("11 RMS", INCOMPLETE, reden=problem, **evidence)
            return
        info = (status or {}).get("sysinfo") or {}
        evidence.update(rms_bekend=(status or {}).get("known"), rms_ontvangen=info.get("received"),
                        rms_generated=info.get("generated"), rms_sw_version=info.get("sw_version"),
                        rms_identification=(status or {}).get("identification") or "",
                        rms_environment=(status or {}).get("environment") or "",
                        rms_retention=(status or {}).get("retention") or "")
        try:
            received = datetime.fromisoformat(info["received"]).timestamp()
        except (KeyError, TypeError, ValueError):
            received = None
        if received is None or received < since - skew:
            self.record_step("11 RMS", REJECTED, reden=f"geen SYS_INFO in RMS sinds de start (gewacht {limit} s)",
                             **evidence)
        elif info.get("sw_version") != version:
            self.record_step("11 RMS", REJECTED, reden="softwareversie in RMS wijkt af", **evidence)
        elif failed:
            self.record_step("11 RMS", INCOMPLETE, reden="SYS_INFO in RMS, maar mislukte POST in de log", **evidence)
        else:
            self.record_step("11 RMS", PASSED, **evidence)
