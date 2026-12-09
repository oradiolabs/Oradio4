"""
Aanroepen van de RMS-API (gedeeld door identiteit, RMS en oplevering).
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request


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
