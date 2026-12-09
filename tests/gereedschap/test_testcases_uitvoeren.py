"""
Regressie op het uitvoeren van stappen (vragen, controles op de Oradio, uitslag) en op de catalogus.

Een nep-tester geeft vooraf ingestelde antwoorden; een nep-Oradio geeft logregels en uitvoer.
"""

import pytest

from oradiotest import catalogus, testcases
from oradiotest.bediening import ConsoleBediening
from oradiotest.rapport import AFGEKEURD, GESLAAGD, ONVOLLEDIG


class NepTester(ConsoleBediening):
    """Dezelfde bediening als in de terminal, met antwoorden uit een lijst; alle tekst wordt bewaard."""

    def __init__(self, *antwoorden: str):
        self.antwoorden = list(antwoorden)
        self.scherm: list[str] = []
        super().__init__(invoer=self._antwoord, uitvoer=self.scherm.append)

    def _antwoord(self, prompt: str) -> str:
        self.scherm.append(prompt)
        return self.antwoorden.pop(0)


class NepOradio:
    def __init__(self, log: list[str] | None = None, code: int = 0, uitvoer: str = ""):
        self.log, self.code, self.uitvoer = log or [], code, uitvoer
        self.acties: list[str] = []

    def nu(self) -> int:
        return 1000

    def actie(self, script: str) -> tuple[int, str]:
        self.acties.append(script)
        return self.code, self.uitvoer

    def wacht_op_log(self, meldingen, sinds, binnen):  # pylint: disable=unused-argument
        self.sinds = sinds
        regels = [r for r in self.log if any(m in r for m in meldingen)]
        return all(any(m in r for r in regels) for m in meldingen), regels

    herstart = True   # komt de Oradio terug met een nieuw boot-ID?

    def boot_id(self) -> str:
        return "boot-1"

    def wacht_op_herstart(self, voor, binnen):  # pylint: disable=unused-argument
        self.herstart_gewacht = (voor, binnen)
        return self.herstart


def case(*stappen: dict, **velden) -> dict:
    return {"id": "TC-01", "titel": "Testcase", "suites": ["functioneel"], "stappen": list(stappen), **velden}


WAARDEN = {"serienummer": "47b1a5c3", "softwareversie": "v4.0.0", "testwifi": "Oradio"}


@pytest.mark.check("TST-17", "Stappen: zelfde vragen als de eindcontrole, j/n/q, met opmerking en issue")
def test_vragen_en_antwoorden():
    stap = {"doe": "Open het scherm.", "verwacht": "Serienummer {serienummer}."}
    # j = geslaagd
    tester = NepTester("j")
    [r] = testcases.voer_uit([case(stap)], tester, waarden=WAARDEN)
    assert r["status"] == GESLAAGD
    assert "   Verwacht: Serienummer 47b1a5c3." in tester.scherm  # ingevuld met wat de test las
    assert ">> Klopt dit? [j/n/q] " in tester.scherm
    assert any(regel.startswith("\033[32mGESLAAGD") and "TC-01" in regel for regel in tester.scherm)
    # n = afgekeurd, met wat de tester zag en een issue
    [r] = testcases.voer_uit([case(stap)], NepTester("n", "ander nummer", "#57"), waarden=WAARDEN)
    assert (r["status"], r["opmerking"], r["issue"]) == (AFGEKEURD, "stap 1: ander nummer", "#57")
    # s bestaat niet meer: de vraag komt terug
    [r] = testcases.voer_uit([case(stap)], NepTester("s", "j"))
    assert r["status"] == GESLAAGD
    # q = stoppen: deze en de volgende testcase onvolledig
    resultaten = testcases.voer_uit([case(stap), case(stap, id="TC-02")], NepTester("q"))
    assert [r["status"] for r in resultaten] == [ONVOLLEDIG, ONVOLLEDIG]


@pytest.mark.check("TST-18", "Stappen: log, actie en herstart worden op de Oradio gecontroleerd")
def test_controles_op_de_oradio():
    log_stap = {"doe": "Sluit de voeding aan.", "verwacht": "Stick ontbreekt.", "log": "→ StateUSBAbsent"}
    # Alleen log: de tester drukt Enter, de log beslist
    [r] = testcases.voer_uit([case(log_stap)], NepTester(""), NepOradio(["State changed: StateIdle → StateUSBAbsent"]))
    assert r["status"] == GESLAAGD
    assert r["stappen"][0]["bewijs"]["log"] == ["State changed: StateIdle → StateUSBAbsent"]
    [r] = testcases.voer_uit([case(log_stap)], NepTester(""), NepOradio([]))
    assert r["status"] == AFGEKEURD and "→ StateUSBAbsent" in r["opmerking"]
    # Log én vraag: allebei moeten kloppen
    [r] = testcases.voer_uit([case({**log_stap, "vraag": "Knippert Stop?"})],
                             NepTester("", "n", "led uit", ""), NepOradio(["→ StateUSBAbsent"]))
    assert r["status"] == AFGEKEURD and "led uit" in r["opmerking"]
    # Actie: code 0 en de verwachte uitvoer, met ingevulde waarden
    actie = {"doe": "-", "verwacht": "-", "actie": "cat /tmp/x", "uitvoer": "{serienummer}"}
    oradio = NepOradio(uitvoer="serie 47b1a5c3")
    [r] = testcases.voer_uit([case(actie)], NepTester(), oradio, WAARDEN)
    assert r["status"] == GESLAAGD and oradio.acties == ["cat /tmp/x"]
    [r] = testcases.voer_uit([case(actie)], NepTester(), NepOradio(code=1), WAARDEN)
    assert r["status"] == AFGEKEURD
    # Herstart: geen Enter; de test wacht op een nieuw boot-ID en leest de log van die opstart
    herstart = {"doe": "Haal de voeding los en sluit hem weer aan.", "verwacht": "Stick ontbreekt.",
                "herstart": True, "log": "blocked (USB absent)", "binnen": 60}
    tester, oradio = NepTester(), NepOradio(["Transition to StateIdle blocked (USB absent)"])
    [r] = testcases.voer_uit([case(herstart)], tester, oradio)
    assert r["status"] == GESLAAGD
    assert not any(regel.startswith(">>") for regel in tester.scherm)   # er wordt niets gevraagd
    assert oradio.herstart_gewacht == ("boot-1", testcases.HERSTART_BINNEN_S) and oradio.sinds == "opstart"
    oradio = NepOradio(["Transition to StateIdle blocked (USB absent)"])
    oradio.herstart = False   # de Oradio komt niet terug: afgekeurd, en de log wordt niet gelezen
    [r] = testcases.voer_uit([case(herstart)], NepTester(), oradio)
    assert r["status"] == AFGEKEURD and "niet binnen" in r["opmerking"] and not hasattr(oradio, "sinds")
    # Zonder Oradio (simulatie) kan zo'n stap niet: onvolledig, niet geslaagd
    [r] = testcases.voer_uit([case(log_stap)], NepTester())
    assert r["status"] == ONVOLLEDIG


@pytest.mark.check("TST-19", "Catalogus: onbekende velden, losse regressie-ID's en uitvoering buiten de testmappen geweigerd, volgorde telt")
def test_laden(tmp_path):
    def schrijf(cid, tekst):
        (tmp_path / f"{cid}.yaml").write_text(f"id: {cid}\ntitel: t\n" + tekst, encoding="utf-8")
    stappen = "stappen:\n  - {doe: x, verwacht: y}\n"
    schrijf("A-01", "suites: [functioneel]\nvolgorde: 900\n" + stappen)
    schrijf("B-01", "suites: [functioneel]\n" + stappen)
    schrijf("C-01", "suites: [eindcontrole]\nvolgorde: 10\nstap: 01 C\nuitvoering: tests/op_oradio/x.py::s01\nverwacht: z\n")
    assert [c["id"] for c in catalogus.laad(tmp_path)] == ["C-01", "B-01", "A-01"]
    for cid, tekst, fout in [
        ("D-01", "suites: [functioneel]\nstappen:\n  - {doe: x, verwacht: y, lgo: z}\n", "onbekend veld lgo"),
        ("D-01", "suites: [regressie]\nverwacht: z\n", "regressie in suites"),
        ("D-01", "suites: [eindcontrole]\nuitvoering: tests/op_oradio/x.py::s01\nverwacht: z\n", "vraagt een volgorde"),
        ("D-01", "suites: [eindcontrole]\nvolgorde: 10\nuitvoering: eindcontrole.s01\nverwacht: z\n", "niet van de vorm"),
        ("D-01", "suites: [eindcontrole]\nvolgorde: 10\nuitvoering: elders/x.py::s01\nverwacht: z\n", "hoort in"),
        ("D-01", "suites: [functioneel]\nstappen:\n  - {doe: x, verwacht: y, herstart: true, actie: z}\n", "'herstart' en 'actie'"),
        ("TST-99", "suites: [regressie]\nuitvoering: tests/simulatie/x.py::y\nverwacht: z\n", "geen YAML"),
    ]:
        schrijf(cid, tekst)
        with pytest.raises(catalogus.FouteCheck, match=fout):
            catalogus.laad(tmp_path)
        (tmp_path / f"{cid}.yaml").unlink()
    (tmp_path / "E-01.yaml").write_text("id: E-02\ntitel: t\nsuites: [functioneel]\n" + stappen, encoding="utf-8")
    with pytest.raises(catalogus.FouteCheck, match="hoort te heten als het bestand"):
        catalogus.laad(tmp_path)
