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
@summary:       The connection with the Oradio: SSH, looking up the address, sorting the Oradios found and
    making them blink.
"""

from __future__ import annotations

import ipaddress
import os
import queue
import re
import shlex
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from oradiotest import device
from oradiotest.real_oradio import on_oradio


def ssh_port_open(ip: str) -> bool:
    """Whether this address accepts a connection on the SSH port."""
    try:
        with socket.create_connection((ip, 22), timeout=3):
            return True
    except OSError:
        return False


# A plain host name: labels of letters, digits and hyphens, separated by dots. Only such a name
# goes to the lookup via Windows, where it is part of a PowerShell command and an argument of ping.exe.
_PLAIN_HOST = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*")


def _on_wsl() -> bool:
    """Whether this runs in WSL (Linux under Windows)."""
    version_file = Path("/proc/version")
    return version_file.exists() and "microsoft" in version_file.read_text(encoding="utf-8", errors="ignore").lower()


class _Lookup:
    """Looking up the IPv4 addresses of a name, by one or more methods, remembering per method
    what went wrong (for the message when nothing is found).

    Under WSL a plain .local name is looked up via Windows first: WSL2 does not pass mDNS through,
    and the lookup in Linux then waits seconds for a DNS timeout. Elsewhere (Linux, macOS), and for
    any other name, the system's own resolver is used: it runs no command."""

    def __init__(self, host: str):
        self.host = host
        self.attempts: list[str] = []  # what went wrong per method

    def methods(self) -> tuple[tuple[Callable[[], list[str]], str], ...]:
        """The lookup methods for this name on this computer, in the order to try them."""
        if self.host.endswith(".local") and _PLAIN_HOST.fullmatch(self.host) and _on_wsl():
            return ((self.via_windows, "via Windows (mDNS)"), (self.via_windows_ping, "via Windows-ping"),
                    (self.via_system, "eigen naamopzoeking"))
        return ((self.via_system, "eigen naamopzoeking"),)

    def failure(self) -> str:
        """Why nothing was found."""
        return f"niet gevonden ({'; '.join(self.attempts)})"

    def via_windows(self) -> list[str]:
        """The .NET lookup of Windows (mDNS), from WSL. Only for a plain host name (methods()):
        it goes into the PowerShell command as text."""
        exe = shutil.which("powershell.exe")
        if not exe:
            self.attempts.append("powershell.exe niet gevonden in PATH")
            return []
        try:
            # stdin closed: otherwise powershell.exe from WSL may keep waiting on the terminal
            p = subprocess.run(
                [exe, "-NoProfile", "-NonInteractive", "-Command",
                 f"[System.Net.Dns]::GetHostAddresses('{self.host}') | "
                 "Where-Object { $_.AddressFamily -eq 'InterNetwork' } | "
                 "ForEach-Object { $_.IPAddressToString }"],
                stdin=subprocess.DEVNULL, capture_output=True, timeout=30, check=False)
        except subprocess.TimeoutExpired:
            self.attempts.append("Windows-opzoeking duurde langer dan 30 s")
            return []
        except OSError as e:
            self.attempts.append(f"powershell.exe niet te starten: {e}")
            return []
        output = p.stdout.decode("utf-8", errors="replace").replace("\x00", "").replace("\ufeff", "")
        found = [r for r in (r.strip() for r in output.splitlines()) if _is_ip(r, v4_only=True)]
        if not found:
            error = p.stderr.decode("utf-8", errors="replace")
            if re.search(r"onbekend|No such host|not known|niet bekend", error, re.I):
                self.attempts.append("Windows kent de naam niet")
            else:
                first = (error.strip().splitlines() or [output.strip()] or [""])[0]
                self.attempts.append(f"Windows gaf geen adres (code {p.returncode}{': ' + first[:80] if first else ''})")
        return found

    def via_windows_ping(self) -> list[str]:
        """Windows ping can resolve a .local name differently from the .NET lookup (that one may
        return a cached old address); the address is between [ ] in any Windows language."""
        exe = shutil.which("ping.exe")
        if not exe:
            return []
        try:
            p = subprocess.run([exe, "-4", "-n", "1", self.host], stdin=subprocess.DEVNULL, capture_output=True,
                               timeout=15, check=False)
        except (subprocess.TimeoutExpired, OSError):
            return []
        m = re.search(r"\[(\d+\.\d+\.\d+\.\d+)\]", p.stdout.decode("utf-8", errors="replace"))
        return [m.group(1)] if m else []

    def via_system(self) -> list[str]:
        """The resolver of this computer."""
        try:
            return [str(a[4][0]) for a in socket.getaddrinfo(self.host, 22, socket.AF_INET)]
        except OSError as e:
            if isinstance(e, socket.gaierror) and e.errno in (socket.EAI_NONAME, getattr(socket, "EAI_NODATA", -5)):
                self.attempts.append(f"{'Linux' if sys.platform.startswith('linux') else 'deze computer'} kent de naam niet")
            else:
                self.attempts.append(f"eigen naamopzoeking: {e.strerror or e}")
            return []


def _is_ip(text: str, v4_only: bool = False) -> bool:
    """Whether text is an IP address (with v4_only: an IPv4 address)."""
    try:
        address = ipaddress.ip_address(text)
    except ValueError:
        return False
    return address.version == 4 or not v4_only


def _candidates(lookup: _Lookup, skip_fallback: Callable[[], bool] = lambda: False):
    """Every IPv4 address of the name, once, in the order of the lookup methods: (ip, method, all
    addresses that method gave). The system's own lookup is not started when skip_fallback() is
    true: under WSL it is only a fallback, and it waits seconds for a DNS timeout on .local."""
    tried: set[str] = set()
    for func, method in lookup.methods():
        if func == lookup.via_system and skip_fallback():
            return
        found = list(dict.fromkeys(func()))
        for ip in found:
            if ip not in tried:
                tried.add(ip)
                yield ip, method, found


def resolve_address(host: str) -> tuple[str | None, str]:
    """Convert the host from the config to an IP address that answers on the SSH port.

    A .local name can give an old address (a cached DNS entry, a previous DHCP lease) next to the
    current one, so every IPv4 address found is collected and the first one that accepts a
    connection on port 22 is used. Returns (ip, method), or (None, explanation) if it fails."""
    if _is_ip(host):
        return host, "IP-adres uit de config"
    lookup = _Lookup(host)
    tried: list[str] = []
    for ip, method, found in _candidates(lookup):
        tried.append(ip)
        if ssh_port_open(ip):
            skipped = tried[:-1]
            note = f"; geen SSH op {', '.join(skipped)}" if skipped else ""
            others = [c for c in found if c not in tried]
            note += f"; ook gevonden: {', '.join(others)}" if others else ""
            return ip, method + note
    if tried:
        return None, f"{host} gevonden als {', '.join(tried)}, maar SSH (poort 22) antwoordt niet"
    return None, f"{host} {lookup.failure()}"


def resolve_all(host: str) -> tuple[list[tuple[str, str]], str]:
    """As resolve_address(), for searching several Oradios, where one name can point to more than
    one device: every address found that answers on port 22, as ([(ip, method), ...], explanation)."""
    if _is_ip(host):
        return [(host, "IP-adres uit de config")], ""
    lookup = _Lookup(host)
    tried: list[str] = []
    found: list[tuple[str, str]] = []
    for ip, method, _ in _candidates(lookup, skip_fallback=lambda: bool(found)):
        tried.append(ip)
        if ssh_port_open(ip):
            found.append((ip, method))
    if found or not tried:
        return found, "" if found else lookup.failure()
    return found, f"gevonden als {', '.join(tried)}, maar SSH (poort 22) antwoordt niet"


# Searching for several Oradios: when the host in the config is a plain .local name (oradio.local),
# the names the Oradios give themselves on a network with more of them are tried as well:
# avahi on the Oradio renames oradio.local to oradio-2.local, oradio-3.local, ... on a name conflict.
SEARCH_MAX = 10

# Per address found: can we log in, and is it an Oradio4 (on_oradio/probe.sh)? The LED pins come
# from Main/gpio_service.py and constants.env ON THAT ORADIO (oradiotest.device), so each Oradio
# blinks with the pins of its own software version.
PROBE_SH = on_oradio.script("probe.sh") + device.read_sources_sh(("Main/gpio_service.py", "constants.env"))

# Blink all LEDs until the stop file appears (on_oradio/blink.sh). Every blink has a stop file of
# its own (blink_script), so an answer given before the script has started still stops that blink,
# and no stop file of an earlier blink can stop it.
BLINK_STOP = "/tmp/oradiotest_blink_stop"


def blink_script(stop_file: str, pins: list[int]) -> str:
    """on_oradio/blink.sh for one blink of these pins: it ends when stop_file appears (at most 60 s)."""
    return on_oradio.with_values("blink.sh", F=stop_file, P=",".join(str(int(p)) for p in pins))


def sort_probes(probes: list[tuple[str, str, str, int, str]]) -> tuple[list[dict], list[dict], list[dict]]:
    """Sort the answers of PROBE_SH per address: (name, ip, method, exit code, output) ->
    (Oradio4s to blink, other devices, failed logins). Another Oradio version is skipped; an
    Oradio4 found under two addresses (same serial number) counts once."""
    oradio4s: list[dict] = []
    others: list[dict] = []
    failed: list[dict] = []
    seen: dict[str, str] = {}
    for name, ip, method, code, out in probes:
        head = out.split(device.SEPARATOR, 1)[0]  # the source files after it are not key=value lines
        info = on_oradio.values(head)
        entry: dict[str, Any] = {"naam": name, "ip": ip, "gevonden": method, "hostnaam": info.get("HOSTNAME"),
                                 "serienummer": info.get("SERIAL", "").strip() or None}
        if code == 255 or "ORADIO4=" not in out:
            entry["resultaat"] = "SSH mislukt: " + (out.strip().splitlines() or ["geen melding"])[-1][:150]
            failed.append(entry)
        elif info["ORADIO4"].strip() != "ja":
            entry["resultaat"] = "geen Oradio4" + (f" ({info.get('ORADIO_DIRS', '').strip()})"
                                                   if info.get("ORADIO_DIRS", "").strip() else "")
            others.append(entry)
        elif entry["serienummer"] and entry["serienummer"] in seen:
            entry["resultaat"] = f"zelfde Oradio4 als {seen[entry['serienummer']]}"
            others.append(entry)
        else:
            entry["resultaat"] = "Oradio4"
            entry["knipperen"] = info.get("PINCTRL", "").strip() == "ja"
            try:
                sources = device.split_sources(out)
                entry["led_pins"] = device.led_pins_from_source(sources["Main/gpio_service.py"], sources["constants.env"])
                entry["led_pins_bron"] = "Oradio"
            except (KeyError, ValueError, SyntaxError):
                entry["led_pins"] = device.led_pins()
                entry["led_pins_bron"] = "checkout (niet te lezen op de Oradio)"
            seen[entry["serienummer"]] = f"{name} ({ip})"
            oradio4s.append(entry)
    return oradio4s, others, failed


TIP_NOT_FOUND = ("Staat de Oradio aan en op het testnetwerk? Geef anders het IP-adres mee: --host <ip>"
                 " (op de Oradio: hostname -I)")


class NotChosen(Exception):
    """The tester chose none of the Oradios found (also when there was one): nothing is tested, no report."""


class Aborted(Exception):
    """Only for what makes every further test impossible: the Oradio no longer reachable over SSH.
    The test stops and the report is written."""


class Oradio:
    """SSH connection with multiplexing: one password entry, fast successive commands."""

    def __init__(self, host: str, user: str, password: str | None):
        self.host, self.user = host, user
        self.tmp = Path(tempfile.mkdtemp(prefix="oradiotest_"))
        self.ctl = self.tmp / "ctl"
        self.known_hosts = self.tmp / "known_hosts"
        self.env = os.environ.copy()
        if password:
            # Password via SSH_ASKPASS, so that after a dropped connection
            # (web interface test) it reconnects without new input.
            helper = self.tmp / "askpass.sh"
            helper.write_text('#!/bin/sh\nprintf "%s\\n" "$ORADIO_TEST_PW"\n')
            helper.chmod(stat.S_IRWXU)
            self.env.update({"SSH_ASKPASS": str(helper), "SSH_ASKPASS_REQUIRE": "force",
                             "DISPLAY": self.env.get("DISPLAY", ":0"), "ORADIO_TEST_PW": password})

    def ssh_command(self) -> list[str]:
        """The ssh command up to the remote command: one shared connection per Oradio."""
        return ["ssh", "-o", f"ControlPath={self.ctl}", "-o", "ControlMaster=auto",
                "-o", "ControlPersist=600", "-o", "ConnectTimeout=5",
                # Each device has its own host key on the same test network IP:
                # an empty known_hosts per test; the fingerprint goes into the report.
                "-o", f"UserKnownHostsFile={self.known_hosts}",
                "-o", "StrictHostKeyChecking=no", "-o", "LogLevel=ERROR",
                "-o", "ServerAliveInterval=2", "-o", "ServerAliveCountMax=2",
                f"{self.user}@{self.host}"]

    def run(self, script: str, timeout: float = 10, stdin: str | None = None) -> tuple[int, str]:
        """Run a shell script on the Oradio: (exit code, output); 124 on a time-out."""
        cmd = self.ssh_command() + ["bash -c " + shlex.quote(script)]
        try:
            p = subprocess.run(cmd, input=stdin, capture_output=True, text=True,
                               timeout=timeout, env=self.env, check=False)
            return p.returncode, (p.stdout + p.stderr).strip()
        except subprocess.TimeoutExpired:
            return 124, f"time-out na {timeout}s"

    def popen(self, script: str, *, output: bool = False, text: bool = False) -> subprocess.Popen:
        """Start a shell script on the Oradio without waiting for it: for output read line by line
        (output=True: stdout and stderr in one pipe), or for something that runs while the tester
        answers (output=False). The caller stops it and waits for it."""
        target = subprocess.PIPE if output else subprocess.DEVNULL
        # pylint: disable-next=consider-using-with  # the caller stops it and waits for it
        return subprocess.Popen(self.ssh_command() + ["bash -c " + shlex.quote(script)],
                                stdin=subprocess.DEVNULL, stdout=target,
                                stderr=subprocess.STDOUT if output else subprocess.DEVNULL,
                                text=text, env=self.env)

    def run_stream(self, script: str, timeout: float, on_line) -> tuple[int, str]:
        """As run(), but hands every output line to on_line(line) as soon as it arrives, so a long
        command can show its progress. Lines end at a newline or a carriage return (dd progress)."""
        p = self.popen(script, output=True)
        lines: queue.Queue = queue.Queue()
        stdout = p.stdout
        assert stdout is not None  # stdout=PIPE

        def reader():
            buf = b""
            while True:
                chunk = os.read(stdout.fileno(), 4096)
                if not chunk:
                    break
                *parts, buf = re.split(rb"[\r\n]", buf + chunk)
                for part in parts:
                    if part.strip():
                        lines.put(part.decode(errors="replace"))
            if buf.strip():
                lines.put(buf.decode(errors="replace"))
            lines.put(None)

        threading.Thread(target=reader, daemon=True).start()
        end = time.monotonic() + timeout
        out: list[str] = []
        try:
            while True:
                try:
                    line = lines.get(timeout=0.2)
                except queue.Empty:
                    if time.monotonic() >= end:
                        return 124, "\n".join(out + [f"time-out na {timeout}s"])
                    continue
                if line is None:
                    break
                out.append(line)
                on_line(line)
            return p.wait(), "\n".join(out).strip()
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()

    def close(self):
        """Close the shared SSH connection and remove the temporary files."""
        subprocess.run(["ssh", "-o", f"ControlPath={self.ctl}", "-O", "exit", self.host],
                       capture_output=True, env=self.env, check=False)
        shutil.rmtree(self.tmp, ignore_errors=True)
