"""
Bouwblok Bediening: wat een check aan een mens vraagt, gaat via deze laag.

Bij de functionele test en de eindcontrole is dat een vraag in de terminal.
In de regressie stellen de tests geen vragen: daar doen de mocks het werk.
"""

from dataclasses import dataclass

from oradiotest.rapport import GESLAAGD, AFGEKEURD, OVERGESLAGEN


class Stoppen(Exception):
    """De tester wil de run afbreken; de rest wordt onvolledig."""


@dataclass
class Antwoord:
    status: str
    opmerking: str = ""
    issue: str = ""


class ConsoleBediening:
    """Vragen in de terminal, één toets plus Enter per antwoord."""

    def __init__(self, invoer=input, uitvoer=print):
        self._in = invoer
        self._uit = uitvoer

    def zeg(self, tekst: str = "") -> None:
        self._uit(tekst)

    def vraag_tekst(self, vraag: str) -> str:
        return self._in(f"{vraag} ").strip()

    def vraag_ja(self, vraag: str, opnieuw: bool = False) -> bool | None:
        """
        j = ja, n = nee, o = opnieuw (alleen als opnieuw=True), q = stoppen.
        Geeft None terug bij 'opnieuw'.
        """
        keuzes = "j/n/o/q" if opnieuw else "j/n/q"
        while True:
            antwoord = self._in(f"{vraag} [{keuzes}] ").strip().lower()
            if antwoord == "j":
                return True
            if antwoord == "n":
                return False
            if antwoord == "o" and opnieuw:
                return None
            if antwoord == "q":
                raise Stoppen()
            self._uit(f"  Antwoord met {keuzes}.")

    def beoordeel(self, vraag: str = "Klopt dit?") -> Antwoord:
        """j = geslaagd, n = afgekeurd (met opmerking en issue), s = n.v.t., q = stoppen."""
        while True:
            antwoord = self._in(f"{vraag} [j=ja, n=nee, s=n.v.t., q=stoppen] ").strip().lower()
            if antwoord == "j":
                return Antwoord(GESLAAGD)
            if antwoord == "s":
                return Antwoord(OVERGESLAGEN, self.vraag_tekst("  Waarom n.v.t.?"))
            if antwoord == "n":
                opmerking = self.vraag_tekst("  Wat zag je?")
                issue = self.vraag_tekst("  GitHub-issue (bijv. #123, Enter = geen):")
                return Antwoord(AFGEKEURD, opmerking, issue)
            if antwoord == "q":
                raise Stoppen()
            self._uit("  Antwoord met j, n, s of q.")
