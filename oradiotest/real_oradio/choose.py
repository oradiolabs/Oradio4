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
@summary:       Choosing the Oradio before the test (CON-01, ID-01, ID-02).
"""

from __future__ import annotations

import re
import shlex
import subprocess
import uuid
from concurrent.futures import ThreadPoolExecutor

from oradiotest.real_oradio.connection import (
    BLINK_STOP,
    PROBE_SH,
    SEARCH_MAX,
    TIP_NOT_FOUND,
    NotChosen,
    Oradio,
    blink_script,
    resolve_address,
    resolve_all,
    sort_probes,
)
from oradiotest.real_oradio.context import (
    OUTCOME_CONNECTION,
    OUTCOME_LEDS_BLINKING,
    OUTCOME_ORADIO4,
    RunContext,
)
from oradiotest.report import INCOMPLETE, PASSED, REJECTED


class Choosing:
    """Choosing the Oradio to test: searching, blinking its leds and asking the tester. Records
    on the context of the run what it found (CON-01, ID-01, ID-02, the search)."""

    def __init__(self, ctx: RunContext):
        self.ctx = ctx

    # ---------- choosing the Oradio ----------
    def choose_oradio(self, password) -> Oradio | None:
        """The Oradio to test. A host that is an IP address or a specific name is the only candidate.
        For a plain .local name (oradio.local) all Oradios on the network are searched; only the
        Oradio4s count. They blink one by one, also when there is only one, and the tester says
        j for the one to test. Returns None when nothing usable was found (the reason is
        recorded); raises NotChosen when the tester chose none."""
        found = self.find_addresses(self.ctx.cfg["host"])
        if found is None:
            return None
        names, addresses, not_found = found
        candidates, others, failed = self.probe_addresses(addresses, password)
        self.ctx.run_data["zoeken"] = {"namen": f"{names[0]} t/m {names[-1]}",
                                       "gevonden": [e for e, _ in candidates] + others + failed}
        for e in others + failed:
            print(f"  overgeslagen: {e['naam']} ({e['ip']}): {e['resultaat']}")
        if not candidates:
            self.record_nothing_usable(others, failed, not_found)
            return None
        chosen, o = self.pick_candidate(candidates)
        self.record_choice(chosen)
        return o

    def find_addresses(self, host: str):
        """The addresses to probe: (names searched, {ip: (name, method)}, {name: why not found}).
        For a fixed address or name only that one; for a plain .local name also oradio-2.local and
        further. None when a fixed host is not reachable (then recorded)."""
        base = re.fullmatch(r"([A-Za-z0-9]+)\.local", host)
        addresses: dict[str, tuple[str, str]] = {}  # ip -> (name, method); an ip counts once
        if not base:
            # Oradio4: also a fixed address goes through the check below, so that it blinks
            # and the tester confirms it (ID-02) before anything is tested
            ip, method = resolve_address(host)
            if ip is None:
                self.ctx.run_data["adres"] = {"host": host, "ip": None, "gevonden": method}
                self.ctx.record_outcome(OUTCOME_CONNECTION, REJECTED, reason="Oradio niet bereikbaar",
                                        remark=f"{method}\n{TIP_NOT_FOUND}")
                return None
            if ip != host:
                print(f"{host} = {ip} ({method})")
            addresses[ip] = (host, method)
            return [host], addresses, {}
        names = [host] + [f"{base.group(1)}-{i}.local" for i in range(2, SEARCH_MAX + 1)]
        print(f"Zoeken naar Oradio's op het netwerk ({names[0]}, {names[1]} ... {names[-1]})...")
        with ThreadPoolExecutor(max_workers=len(names)) as pool:
            lookups = list(pool.map(lambda n: (n, resolve_all(n)), names))
        for name, (found, _) in lookups:
            for ip, method in found:
                addresses.setdefault(ip, (name, method))
        return names, addresses, {name: why for name, (found, why) in lookups if not found}

    def probe_addresses(self, addresses: dict[str, tuple[str, str]], password):
        """Log in on every address at the same time and sort the answers: ([(entry, Oradio), ...]
        of the Oradio4s, other devices, failed logins). Connections not needed are closed."""
        def probe(ip):
            o = Oradio(ip, self.ctx.cfg["ssh_user"], password)
            code, out = o.run(PROBE_SH, 15)
            return ip, o, code, out
        with ThreadPoolExecutor(max_workers=max(1, len(addresses))) as pool:
            probes = list(pool.map(probe, addresses))
        oradio4s, others, failed = sort_probes([(addresses[ip][0], ip, addresses[ip][1], code, out)
                                                for ip, _, code, out in probes])
        by_ip = {ip: o for ip, o, _, _ in probes}
        candidates = [(entry, by_ip[entry["ip"]]) for entry in oradio4s]
        for _, o, _, _ in probes:
            if all(o is not c for _, c in candidates):
                o.close()
        return candidates, others, failed

    def record_nothing_usable(self, others: list[dict], failed: list[dict], not_found: dict[str, str]):
        """CON-01 rejected: a short reason on the status line; per address what happened, and what
        to do, below it."""
        host = self.ctx.cfg["host"]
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
        self.ctx.run_data["adres"] = {"host": host, "ip": None, "gevonden": why}
        self.ctx.record_outcome(OUTCOME_CONNECTION, REJECTED, reason=why, remark="\n".join(lines + [tip]))

    def pick_candidate(self, candidates: list[tuple[dict, Oradio]]) -> tuple[dict, Oradio]:
        """Let the Oradio4s blink one by one until the tester says j; also a single Oradio4 blinks,
        so the tester confirms it is the device on the bench. Raises NotChosen when the tester
        chooses none. The connections of the others are closed."""
        print("" + ("1 Oradio4 gevonden. Hij knippert met alle leds." if len(candidates) == 1 else
                    f"{len(candidates)} Oradio4's gevonden. Ze knipperen een voor een met alle leds."))
        again = "Nog een keer knipperen?" if len(candidates) == 1 else "Nog een keer langs alle Oradio's?"
        chosen: tuple[dict, Oradio] | None = None
        try:
            while chosen is None:
                for i, (entry, candidate) in enumerate(candidates, 1):
                    print(f"Oradio {i} van {len(candidates)}: {entry['naam']} ({entry['ip']}), "
                          f"serienummer {entry['serienummer']}"
                          + (" (knipperen niet mogelijk: pinctrl werkt niet)" if not entry["knipperen"] else ""))
                    if self.blink_until_answer(candidate, "Wil je DEZE (knipperende) Oradio testen?", entry["led_pins"]):
                        chosen = entry, candidate
                        break
                if chosen is None and not self.ctx.tester.yes_no(f"Geen Oradio gekozen. {again}"):
                    raise NotChosen
        finally:
            for _, candidate in candidates:
                if chosen is None or candidate is not chosen[1]:
                    candidate.close()
        return chosen

    def record_choice(self, chosen: dict):
        """CON-01, ID-01 and ID-02 for the chosen Oradio."""
        self.ctx.run_data["zoeken"]["gekozen"] = f"{chosen['naam']} ({chosen['ip']}), serienummer {chosen['serienummer']}"
        self.ctx.run_data["adres"] = {"host": chosen["naam"], "ip": chosen["ip"], "gevonden": chosen["gevonden"]}
        # CON-01: found on the network and logged in via SSH (the probe ran over SSH)
        self.ctx.record_outcome(OUTCOME_CONNECTION, PASSED, adres=self.ctx.run_data["adres"])
        # ID-01: the probe found ~/Oradio4 on it; another Oradio version is never a candidate
        self.ctx.record_outcome(OUTCOME_ORADIO4, PASSED, hostnaam=chosen.get("hostnaam"))
        # ID-02: the tester saw this Oradio blink and chose it. Without pinctrl there was nothing to
        # see, so the check is incomplete (and the handover does not happen).
        if chosen["knipperen"]:
            self.ctx.record_outcome(OUTCOME_LEDS_BLINKING, PASSED, gekozen=self.ctx.run_data["zoeken"]["gekozen"],
                                    led_pins=chosen["led_pins"], led_pins_bron=chosen["led_pins_bron"])
        else:
            self.ctx.record_outcome(OUTCOME_LEDS_BLINKING, INCOMPLETE, reason="knipperen niet mogelijk (pinctrl werkt niet)",
                                    gekozen=self.ctx.run_data["zoeken"]["gekozen"])

    def blink_until_answer(self, o: Oradio, question: str, pins: list[int]) -> bool:
        """Blink all LEDs of this Oradio while the tester answers j/n."""
        stop_file = f"{BLINK_STOP}_{uuid.uuid4().hex[:8]}"
        process = o.popen(blink_script(stop_file, pins))   # runs while the tester answers; stopped below
        try:
            return self.ctx.tester.yes_no(question)
        finally:
            o.run(f"touch {shlex.quote(stop_file)}", 5)
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
