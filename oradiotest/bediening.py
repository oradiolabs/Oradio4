"""
Bouwblok Bediening: alles wat een test aan een mens vraagt of laat zien, gaat via deze laag.

Alle checks op een echte Oradio (code op de Oradio en stappen uit de catalogus) gebruiken
dezelfde vragen en dezelfde statusregels:

    >> Druk KORT na elkaar op Play, 1, 2, 3 en Stop ... en druk op Enter
    >> Brandde bij elke knop de juiste led? [j/n/q] n
       Wat zag je? Led 3 bleef uit
       GitHub-issue (bijv. #123, Enter = geen): #57
    AFGEKEURD  BTN-01  06 Knoppen — led of muziek niet in orde
               Led 3 bleef uit

Antwoorden: j = ja, n = nee, q = stoppen (net als Ctrl-C). Bij een beoordeling vraagt 'n'
door naar wat je zag en naar een GitHub-issue; beide komen in het rapport.
In de regressie stellen de tests geen vragen: daar doen de mocks het werk.
"""

from dataclasses import dataclass

from oradiotest.rapport import AFGEKEURD, GESLAAGD

STOP_ANTWOORDEN = ("q", "quit")
INSPRING = " " * 19   # onder de statusregel: status (11) + check-ID (8)


class Stoppen(KeyboardInterrupt):
    """De tester antwoordde q: hetzelfde als Ctrl-C. De rest van de run wordt onvolledig."""


@dataclass
class Antwoord:
    status: str
    opmerking: str = ""
    issue: str = ""

    @property
    def ja(self) -> bool:
        return self.status == GESLAAGD


class ConsoleBediening:
    """Vragen in de terminal, één antwoord plus Enter per vraag."""

    def __init__(self, invoer=input, uitvoer=print):
        self._in = invoer
        self._uit = uitvoer

    def zeg(self, tekst: str = "") -> None:
        self._uit(tekst)

    def vraag(self, tekst: str) -> str:
        """Een vraag of opdracht aan de tester. q stopt de run."""
        antwoord = self._in(f">> {tekst} ").strip()
        if antwoord.lower() in STOP_ANTWOORDEN:
            raise Stoppen()
        return antwoord

    def ja_nee(self, tekst: str) -> bool:
        """Een keuze (geen oordeel over de Oradio): j of n; q stopt."""
        while True:
            antwoord = self.vraag(f"{tekst} [j/n/q]").lower()
            if antwoord in ("j", "ja", "y"):
                return True
            if antwoord in ("n", "nee"):
                return False
            self._uit("   Antwoord met j, n of q.")

    def beoordeel(self, tekst: str = "Klopt dit?") -> Antwoord:
        """Een oordeel over de Oradio: j = geslaagd, n = afgekeurd, met wat je zag en een issue."""
        if self.ja_nee(tekst):
            return Antwoord(GESLAAGD)
        opmerking = self._in("   Wat zag je? ").strip()
        issue = self._in("   GitHub-issue (bijv. #123, Enter = geen): ").strip()
        return Antwoord(AFGEKEURD, opmerking, issue)

    def status(self, status: str, check_id: str, titel: str, reden: str = "", opmerking: str = "") -> None:
        """Eén regel per check, met daaronder (als hij niet geslaagd is) de opmerkingen."""
        kleur = {"geslaagd": "\033[32m", "afgekeurd": "\033[31m"}.get(status, "\033[33m")
        self._uit(f"{kleur}{status.upper():10}\033[0m {check_id:<7} {titel}" + (f" — {reden}" if reden else ""))
        if status != GESLAAGD:
            for regel in str(opmerking or "").splitlines():
                self._uit(INSPRING + regel)
