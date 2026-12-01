"""
Bouwblok Apparaat, uitvoering 'echte Oradio': de Oradio4 via SSH.

Gebruikt het ssh-programma van het besturingssysteem (ook op Windows
aanwezig). Met een SSH-sleutel hoef je geen wachtwoord te typen; zonder
sleutel vraagt ssh het wachtwoord. Op Linux en macOS hergebruikt ssh één
verbinding (ControlMaster), zodat het wachtwoord maar één keer nodig is.
"""

import ast
import ipaddress
import json
import os
import shlex
import shutil
import socket
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
ORADIO_MAP = "~/Oradio4"
VERSIEBESTAND = "/var/log/oradio_sw_version.log"


class GeenVerbinding(RuntimeError):
    """De Oradio is niet bereikbaar via SSH."""


def zoek_adres(host: str) -> tuple[str | None, str]:
    """
    Zet de host om in een IPv4-adres. Overgenomen uit de Oradio3-eindcontrole.

    Onder WSL wordt een .local-naam via Windows opgezocht: WSL2 geeft mDNS niet
    door, en de gewone opzoeking in Linux wacht dan eerst seconden op een
    DNS-time-out. Elders (Linux, macOS) via de eigen naamopzoeking.
    Geeft (ip, methode) terug, of (None, uitleg) als het niet lukt.
    """
    try:
        ipaddress.ip_address(host)
        return host, "IP-adres opgegeven"
    except ValueError:
        pass

    pogingen = []

    def via_windows():
        exe = shutil.which("powershell.exe")
        if not exe:
            pogingen.append("powershell.exe niet gevonden in PATH")
            return None
        try:
            # stdin dicht: anders blijft powershell.exe vanuit WSL soms op de terminal wachten
            p = subprocess.run(
                [exe, "-NoProfile", "-NonInteractive", "-Command",
                 f"[System.Net.Dns]::GetHostAddresses('{host}') | "
                 "Where-Object { $_.AddressFamily -eq 'InterNetwork' } | "
                 "Select-Object -First 1 -ExpandProperty IPAddressToString"],
                stdin=subprocess.DEVNULL, capture_output=True, timeout=30, check=False)
            uit = p.stdout.decode("utf-8", errors="replace").replace("\x00", "").replace("\ufeff", "")
            for regel in (r.strip() for r in uit.splitlines() if r.strip()):
                try:
                    ipaddress.IPv4Address(regel)
                    return regel
                except ValueError:
                    continue
            pogingen.append(f"Windows gaf geen IPv4-adres (code {p.returncode})")
        except subprocess.TimeoutExpired:
            pogingen.append("Windows-opzoeking duurde langer dan 30 s")
        except OSError as fout:
            pogingen.append(f"powershell.exe niet te starten: {fout}")
        return None

    def via_systeem():
        try:
            return socket.getaddrinfo(host, 22, socket.AF_INET)[0][4][0]
        except OSError as fout:
            pogingen.append(f"eigen naamopzoeking: {fout}")
            return None

    versie = Path("/proc/version")
    is_wsl = versie.exists() and "microsoft" in versie.read_text(errors="ignore").lower()
    if is_wsl and host.endswith(".local"):
        volgorde = ((via_windows, "via Windows (mDNS)"), (via_systeem, "eigen naamopzoeking"))
    else:
        volgorde = ((via_systeem, "eigen naamopzoeking"),)
    for functie, methode in volgorde:
        ip = functie()
        if ip:
            return ip, methode
    return None, (f"'{host}' niet gevonden ({'; '.join(pogingen)}). Staat de Oradio aan en op "
                  "hetzelfde netwerk? Gebruik anders het IP-adres: --host 192.168.x.y "
                  "(hostname -I op de Oradio).")


class EchteOradio:
    """Een Oradio4 op het netwerk."""

    def __init__(self, host: str, gebruiker: str):
        self.host = host
        self.gebruiker = gebruiker
        self._opties = ["-o", "ConnectTimeout=10"]
        if os.name != "nt":
            socket_map = Path.home() / ".ssh"
            socket_map.mkdir(mode=0o700, exist_ok=True)
            self._opties += ["-o", "ControlMaster=auto",
                             "-o", f"ControlPath={socket_map}/oradiotest-%C",
                             "-o", "ControlPersist=10m"]

    def uitvoer(self, commando: str, timeout: int = 60) -> tuple[int, str]:
        """Voer een shell-commando uit op de Oradio; geef (exitcode, uitvoer) terug."""
        try:
            resultaat = subprocess.run(
                ["ssh", *self._opties, f"{self.gebruiker}@{self.host}", commando],
                capture_output=True, text=True, timeout=timeout, check=False)
        except subprocess.TimeoutExpired as fout:
            raise GeenVerbinding(f"Geen antwoord van {self.host} binnen {timeout} s") from fout
        except FileNotFoundError as fout:
            raise GeenVerbinding("Het programma 'ssh' is niet gevonden") from fout
        if resultaat.returncode == 255:
            raise GeenVerbinding(resultaat.stderr.strip() or f"SSH naar {self.host} mislukt")
        return resultaat.returncode, (resultaat.stdout + resultaat.stderr).strip()

    def verbind(self) -> None:
        """Eerste verbinding; hier vraagt ssh zo nodig het wachtwoord."""
        try:
            code = subprocess.run(["ssh", *self._opties, f"{self.gebruiker}@{self.host}", "true"],
                                  timeout=120, check=False).returncode
        except subprocess.TimeoutExpired as fout:
            raise GeenVerbinding(f"Geen verbinding met {self.host}") from fout
        if code != 0:
            raise GeenVerbinding(f"Geen verbinding met {self.gebruiker}@{self.host}")

    ##### Gegevens voor het rapport ###########################

    def is_oradio4(self) -> tuple[bool, str]:
        code, uit = self.uitvoer(f"test -d {ORADIO_MAP}/Main && echo ja")
        return (code == 0 and uit.endswith("ja")), uit

    def python_versie(self) -> str:
        _, uit = self.uitvoer("python3 --version")
        return uit.replace("Python", "").strip()

    def serienummer(self) -> str:
        _, uit = self.uitvoer("vcgencmd otp_dump | grep '^28:' | cut -d: -f2")
        return uit.strip() or "onbekend"

    def software(self) -> dict:
        code, uit = self.uitvoer(f"cat {VERSIEBESTAND}")
        if code != 0:
            return {"versie": "onbekend", "commit": "onbekend"}
        try:
            data = json.loads(uit)
        except json.JSONDecodeError:
            return {"versie": "onleesbaar", "commit": "onbekend"}
        return {"versie": data.get("gitinfo", "onbekend"), "commit": data.get("gitinfo", "onbekend"),
                "datum": data.get("dtstamp", "")}

    ##### Acties die een check op de Oradio uitvoert ##########

    def knipper_leds(self, keer: int = 5) -> None:
        """Laat alle leds een paar keer knipperen en zet ze terug zoals ze stonden."""
        pins = " ".join(str(p) for p in led_pins())
        script = f"""
PINS="{pins}"
STAND=""
for p in $PINS; do
  if pinctrl get $p | grep -q '| hi'; then STAND="$STAND dh"; else STAND="$STAND dl"; fi
done
i=0
while [ $i -lt {keer} ]; do
  for p in $PINS; do pinctrl set $p op dl; done; sleep 0.3
  for p in $PINS; do pinctrl set $p op dh; done; sleep 0.3
  i=$((i+1))
done
set -- $STAND
for p in $PINS; do pinctrl set $p op $1; shift; done
"""
        code, uit = self.uitvoer(f"sh -c {shlex.quote(script)}")
        if code != 0:
            raise RuntimeError(f"Leds knipperen mislukt: {uit}")

    def actie(self, naam: str) -> None:
        """Voer een benoemde actie uit een testcase uit."""
        acties = {
            "knipper_leds": self.knipper_leds,
            "speel_kanaal_toon": self._speel_kanaal_toon,
        }
        if naam not in acties:
            raise ValueError(f"Onbekende actie '{naam}' (bekend: {', '.join(acties)})")
        acties[naam]()

    def _speel_kanaal_toon(self) -> None:
        """Een toon van 440 Hz, eerst links, dan rechts."""
        for kanaal in (1, 2):
            self.uitvoer(f"speaker-test -t sine -f 440 -c 2 -s {kanaal} -l 1 >/dev/null 2>&1", timeout=30)


def led_pins() -> list[int]:
    """
    De led-pinnen uit Main/gpio_service.py van deze checkout, zonder de module
    te importeren (die heeft RPi.GPIO nodig). LED_STOP_PIN komt uit
    constants.env, net als in de Oradio-code.
    """
    env = {}
    for regel in (REPO / "constants.env").read_text(encoding="utf-8").splitlines():
        if "=" in regel and not regel.lstrip().startswith("#"):
            sleutel, waarde = regel.split("=", 1)
            env[sleutel.strip()] = waarde.strip()

    boom = ast.parse((REPO / "Main" / "gpio_service.py").read_text(encoding="utf-8"))
    for knoop in ast.walk(boom):
        if isinstance(knoop, ast.AnnAssign) and getattr(knoop.target, "id", "") == "LEDS":
            pins = []
            for waarde in knoop.value.values:
                if isinstance(waarde, ast.Constant):
                    pins.append(int(waarde.value))
                elif isinstance(waarde, ast.Name) and waarde.id in env:
                    pins.append(int(env[waarde.id]))
            return pins
    raise RuntimeError("LEDS niet gevonden in Main/gpio_service.py")
