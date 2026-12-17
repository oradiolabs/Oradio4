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
@summary:       Calls of the RMS API, and RmsAccess: the RMS access that identity, RMS and handover share.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass

from oradiotest.real_oradio.check import Check
from oradiotest.real_oradio.context import RmsRunDataKey


def rms_call(base_url: str, key: str, path: str, body: dict | None = None) -> dict:
    """GET <base_url>/<path>, or PATCH with a JSON body; returns the 'data' part of RMS's
    JSON envelope. Raises urllib.error.URLError / HTTPError or ValueError on failure."""
    url = f"{base_url.rstrip('/')}/{path}"
    headers = {
        "X-Api-Key": key,
        "Accept": "application/vnd.api+json",
        "User-Agent": "oradio-eindcontrole",
    }
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method="PATCH" if body is not None else "GET")
    with urllib.request.urlopen(req, timeout=10) as resp:
        answer = json.loads(resp.read().decode("utf-8"))
    result = answer.get("data") if isinstance(answer, dict) else None
    if not isinstance(result, dict):
        raise ValueError("onverwacht antwoord van RMS")
    return result


def http_error_text(e: urllib.error.HTTPError) -> str:
    """RMS's own explanation from an error response (Joomla API format), if there is one."""
    try:
        body = json.loads(e.read().decode("utf-8", "replace"))
        err = (body.get("errors") or [{}])[0]
        return str(err.get("title") or err.get("detail") or body.get("message") or "")
    except (ValueError, AttributeError, OSError, TypeError, IndexError):
        return ""


def rms_check_key(base_url: str, key: str) -> tuple[bool, str]:
    """Checks address and key once, with the status of a serial that does not exist:
    a valid key gets an answer (known = false), an invalid one HTTP 401."""
    try:
        rms_call(base_url, key, "serials/00000000/status")
        return True, "bereikbaar, sleutel geaccepteerd"
    except urllib.error.HTTPError as e:
        detail = http_error_text(e)
        meaning = {401: "sleutel geweigerd (niet bekend of ingetrokken bij API-sleutels in RMS)",
                   404: "route niet gevonden (OradioRMS 3.2.0 niet geïnstalleerd?)"}.get(
                       e.code, f"HTTP {e.code}")
        return False, meaning + (f" — RMS: {detail}" if detail else "")
    except (urllib.error.URLError, OSError, ValueError) as e:
        return False, f"RMS niet bereikbaar: {getattr(e, 'reason', e)}"


@dataclass
class RmsSetting:
    """A setting of the handover in RMS: the RMS field, the outcome name ("Omgeving"), the key in
    run_data and show(), which turns a stored value into the text for screen and report."""

    field: str
    outcome: str
    run_data_key: RmsRunDataKey
    show: Callable[[str], str]

    @property
    def noun(self) -> str:
        """The outcome name as a word in a sentence: "omgeving", "Oradio Identifier"."""
        return self.outcome if self.outcome.startswith("Oradio") else self.outcome.lower()

    @property
    def not_set(self) -> str:
        """The text in the report when nothing was entered."""
        return f"niet ingesteld (geen {self.noun} opgegeven)"


class RmsAccess(Check):
    """The RMS access of the checks on a real Oradio: set up by the identity check, used by the RMS
    check (RMS-01) and the handover."""

    def rms_setup(self, info: dict):
        """RMS address and key: from the config, else as the Oradio itself uses them. Checked once
        here, so a problem shows at the start instead of at the RMS check; on failure RMS is checked by hand."""
        rms = self.cfg["rms"]
        if not rms["automatic"]:
            return
        url = rms["url"] or re.sub(r"/records/?$", "", info.get("RMS_SERVER_URL", "").strip())
        key = rms["key"] or info.get("RMS_SERVER_KEY", "").strip()
        if not (url and key):
            print("RMS: adres of sleutel niet gevonden; RMS wordt handmatig gecontroleerd")
            return
        ok, text = rms_check_key(url, key)
        self.run_data["rms_api"] = {"url": url, "controle": text}   # the key itself is not reported
        print(f"RMS: {text}" + ("" if ok else "; RMS wordt handmatig gecontroleerd"))
        if ok:
            self.findings.rms_url, self.findings.rms_key = url, key

    def rms_auto(self) -> bool:
        """Whether RMS is checked automatically (address and key known and accepted)."""
        return bool(self.findings.rms_url and self.findings.rms_key)

    def rms_request(self, path: str, body: dict | None = None) -> dict:
        """A call of the RMS API (see rms_call)."""
        return rms_call(self.findings.rms_url, self.findings.rms_key, path, body)
