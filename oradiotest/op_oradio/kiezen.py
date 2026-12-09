"""
De Oradio kiezen vóór de test (CON-01, ID-02).
"""

from __future__ import annotations

import re
import shlex
import subprocess
import uuid

from oradiotest.op_oradio.config import INCOMPLETE, PASSED, REJECTED
from oradiotest.op_oradio.verbinding import (
    BLINK_STOP,
    PROBE_SH,
    SEARCH_MAX,
    TIP_NOT_FOUND,
    NotChosen,
    Oradio,
    blink_script,
    resolve_address,
    sort_probes,
)


class Kiezen:
    # ---------- choosing the Oradio ----------
    def choose_oradio(self, password) -> Oradio | None:
        """The Oradio to test. A host that is an IP address or a specific name is the only candidate.
        For a plain .local name (oradio.local) all Oradios on the network are searched; only the
        Oradio4s count. They blink one by one, also when there is only one, and the tester says
        j for the one to test. Returns None when nothing usable was found (the reason is
        recorded); raises NotChosen when the tester chose none."""
        host, user = self.cfg["host"], self.cfg["ssh_user"]
        base = re.fullmatch(r"([A-Za-z0-9]+)\.local", host)
        addresses: dict[str, tuple[str, str]] = {}  # ip -> (name, method); an ip counts once
        not_found: dict[str, str] = {}
        if not base:
            # Oradio4: also a fixed address goes through the check below, so that it blinks
            # and the tester confirms it (ID-02) before anything is tested
            names = [host]
            ip, method = resolve_address(host)
            if ip is None:
                self.report["adres"] = {"host": host, "ip": None, "gevonden": method}
                self.record_step("01 Verbinding", REJECTED, reden="Oradio niet bereikbaar",
                                 opmerking=f"{method}\n{TIP_NOT_FOUND}")
                return None
            if ip != host:
                print(f"{host} = {ip} ({method})")
            addresses[ip] = (host, method)
        else:
            from concurrent.futures import ThreadPoolExecutor
            names = [host] + [f"{base.group(1)}-{i}.local" for i in range(2, SEARCH_MAX + 1)]
            print(f"Zoeken naar Oradio's op het netwerk ({names[0]}, {names[1]} ... {names[-1]})...")
            with ThreadPoolExecutor(max_workers=len(names)) as pool:
                lookups = list(pool.map(lambda n: (n, resolve_address(n, every=True)), names))
            for name, (found, _) in lookups:
                for ip, method in found:
                    addresses.setdefault(ip, (name, method))
            not_found = {name: why for name, (found, why) in lookups if not found}

        def probe(ip):
            o = Oradio(ip, user, password)
            code, out = o.run(PROBE_SH, 15)
            return ip, o, code, out
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=max(1, len(addresses))) as pool:
            probes = list(pool.map(probe, addresses))

        oradio4s, others, failed = sort_probes([(addresses[ip][0], ip, addresses[ip][1], code, out)
                                                for ip, _, code, out in probes])
        by_ip = {ip: o for ip, o, _, _ in probes}
        oradio4s = [(entry, by_ip[entry["ip"]]) for entry in oradio4s]
        for ip, o, _, _ in probes:
            if all(o is not c for _, c in oradio4s):
                o.close()
        self.report["zoeken"] = {"namen": f"{names[0]} t/m {names[-1]}",
                                 "gevonden": [e for e, _ in oradio4s] + others + failed}
        for e in others + failed:
            print(f"  overgeslagen: {e['naam']} ({e['ip']}): {e['resultaat']}")

        if not oradio4s:
            # Short reason on the step line; per address what happened, and what to do, below it
            if failed:
                why = "inloggen mislukt"
                lines = [f"{e['naam']} ({e['ip']}): {e['resultaat']}" for e in failed]
                tip = "Klopt het SSH-wachtwoord? Probeer: ssh pi@<adres>"
            elif others:
                why = "geen Oradio4 gevonden"
                lines = [f"{e['naam']} ({e['ip']}): {e['resultaat']}" for e in others]
                tip = "Zet de Oradio4 aan en op het testnetwerk, of geef zijn IP-adres mee met --host"
            else:
                why = "geen Oradio gevonden op het netwerk"
                lines = [f"{host}: {not_found.get(host, 'niet gevonden')}"]
                tip = TIP_NOT_FOUND
            self.report["adres"] = {"host": host, "ip": None, "gevonden": why}
            self.record_step("01 Verbinding", REJECTED, reden=why, opmerking="\n".join(lines + [tip]))
            return None

        # Also a single Oradio4 blinks: the tester confirms it is the device on the bench
        print(f"" + ("1 Oradio4 gevonden. Hij knippert met alle leds." if len(oradio4s) == 1 else
                                    f"{len(oradio4s)} Oradio4's gevonden. Ze knipperen een voor een met alle leds."))
        chosen = o = None
        try:
            while chosen is None:
                for i, (entry, candidate) in enumerate(oradio4s, 1):
                    print(f"Oradio {i} van {len(oradio4s)}: {entry['naam']} ({entry['ip']}), "
                          f"serienummer {entry['serienummer']}"
                          + (" (knipperen niet mogelijk: pinctrl werkt niet)" if not entry["knipperen"] else ""))
                    if self.blink_until_answer(candidate, "Wil je DEZE (knipperende) Oradio testen?", entry["led_pins"]):
                        chosen, o = entry, candidate
                        break
                again = "Nog een keer knipperen?" if len(oradio4s) == 1 else "Nog een keer langs alle Oradio's?"
                if chosen is None and not self.yes_no(f"Geen Oradio gekozen. {again}"):
                    raise NotChosen
        finally:
            for _, candidate in oradio4s:
                if candidate is not o:
                    candidate.close()
        self.report["zoeken"]["gekozen"] = f"{chosen['naam']} ({chosen['ip']}), serienummer {chosen['serienummer']}"
        self.report["adres"] = {"host": chosen["naam"], "ip": chosen["ip"], "gevonden": chosen["gevonden"]}
        # ID-02: the tester saw this Oradio blink and chose it. Without pinctrl there was nothing to
        # see, so the check is incomplete (and the handover does not happen).
        if chosen["knipperen"]:
            self.record_step("01 Leds knipperen", PASSED, gekozen=self.report["zoeken"]["gekozen"],
                             led_pins=chosen["led_pins"], led_pins_bron=chosen["led_pins_bron"])
        else:
            self.record_step("01 Leds knipperen", INCOMPLETE, reden="knipperen niet mogelijk (pinctrl werkt niet)",
                             gekozen=self.report["zoeken"]["gekozen"])
        return o

    def blink_until_answer(self, o: Oradio, question: str, pins: list[int]) -> bool:
        """Blink all LEDs of this Oradio while the tester answers j/n."""
        stop_file = f"{BLINK_STOP}_{uuid.uuid4().hex[:8]}"
        process = subprocess.Popen(o._base() + ["bash -c " + shlex.quote(blink_script(stop_file, pins))],
                                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, env=o.env)
        try:
            return self.yes_no(question)
        finally:
            o.run(f"touch {shlex.quote(stop_file)}", 5)
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
