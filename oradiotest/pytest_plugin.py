"""
pytest-plugin voor de regressie: zet de gesimuleerde Oradio klaar, geeft
tests de bouwblokken als fixtures en schrijft na afloop het rapport.

Wordt geladen door 'python -m oradiotest run --suite regressie' (met -p). De
runner draait elk testbestand van tests/unit/ in een eigen pytest-proces,
omdat die bestanden modules in sys.modules vervangen door stubs; elk proces
schrijft een deel, en de runner maakt daar één rapport van.

Een test koppelt zich aan een vaste check-ID:
    @pytest.mark.check("VOL-01")
Een check over de Oradio heeft een YAML-bestand in tests/oradio/ (de catalogus): daar staan de
titel, de suites en deze test bij 'uitvoering'. Een check over het testgereedschap zelf heeft een
ID die met TST- begint, geen YAML, en een titel in de marker:
    @pytest.mark.check("TST-04", "Eindcontrole: de USB-leestest oordeelt juist")
TST-03 controleert die koppeling.
Tests zonder marker (de unittests in tests/unit/) komen per bestand in het
rapport, als UNIT-<bestandsnaam>.
"""

import json
import queue
import time
from collections import defaultdict
from pathlib import Path

import pytest

from oradiotest import catalogus, simulatie

# Moet vóór elke Oradio-import: pytest laadt dit plugin vóór de testbestanden
simulatie.activeer()

_uitkomsten: dict[str, dict] = defaultdict(lambda: {"titel": "", "tests": 0, "geslaagd": 0,
                                                     "afgekeurd": 0, "overgeslagen": 0,
                                                     "duur_s": 0.0, "fouten": [], "kort": []})


def pytest_addoption(parser):
    groep = parser.getgroup("oradiotest")
    groep.addoption("--oradiotest-deel", default=None,
                    help="Schrijf de uitkomsten per check naar dit JSON-bestand")


def pytest_configure(config):
    config.addinivalue_line("markers", "check(id, titel=None): koppel deze test aan een vaste check-ID;"
                            " de titel komt uit tests/oradio/<id>.yaml, behalve bij TST-checks")


##### Fixtures: de bouwblokken ############################

@pytest.fixture(scope="session")
def gpio():
    """De nep-RPi.GPIO: druk(pin), los(pin), niveau(pin)."""
    from RPi import GPIO  # pylint: disable=import-outside-toplevel
    return GPIO


@pytest.fixture(scope="session")
def i2c():
    """De nep-smbus2: zet_registers(), geschreven(), laat_falen()."""
    import smbus2  # pylint: disable=import-outside-toplevel
    return smbus2


@pytest.fixture()
def commandos():
    """Opname van nep-commando's tijdens deze test: commandos('aplay')."""
    simulatie.wis_commandos()
    return simulatie.commandos


class Sonde:
    """Testsonde op de berichtenbus: wacht tot een bericht langskomt."""

    def __init__(self):
        from messaging import Commands, Incidents  # pylint: disable=import-outside-toplevel
        self._commands, self._incidents = Commands, Incidents
        self._cq = Commands.subscribe()
        self._iq = Incidents.subscribe()
        self.gezien: list = []

    def _wacht(self, q, voorwaarde, timeout):
        einde = time.monotonic() + timeout
        while time.monotonic() < einde:
            try:
                bericht = q.get(timeout=max(0.01, einde - time.monotonic()))
            except queue.Empty:
                break
            self.gezien.append(bericht)
            if voorwaarde(bericht):
                return bericht
        return None

    def command(self, tekst: str, timeout: float = 2.0):
        """Wacht op een CommandMessage met deze tekst; None na de time-out."""
        return self._wacht(self._cq, lambda b: getattr(b, "message", None) == tekst, timeout)

    def incident(self, tekst: str, timeout: float = 2.0):
        """Wacht op een IncidentMessage met deze tekst; None na de time-out."""
        return self._wacht(self._iq, lambda b: tekst in str(b), timeout)

    def sluit(self):
        self._commands.unsubscribe(self._cq)
        self._incidents.unsubscribe(self._iq)


@pytest.fixture()
def sonde():
    """Een verse testsonde per test."""
    s = Sonde()
    yield s
    s.sluit()


##### Uitkomsten verzamelen en rapport schrijven ##########

_titels: dict[str, str] = {}


def _titel(check_id: str, uit_marker: str) -> str:
    if not _titels:
        try:
            _titels.update({c["id"]: c["titel"] for c in catalogus.laad()})
        except catalogus.FouteCheck:
            pass  # TST-03 meldt de fout; het rapport valt terug op de marker
    return _titels.get(check_id) or uit_marker


def _check_van(item) -> tuple[str, str]:
    marker = item.get_closest_marker("check")
    if marker and marker.args:
        return marker.args[0], _titel(marker.args[0], marker.args[1] if len(marker.args) > 1 else item.name)
    stam = Path(str(item.fspath)).stem
    return f"UNIT-{_kort_stam(stam)}", f"Unittest {stam}"


def _kort_stam(stam: str) -> str:
    """test_rms_service -> rms_service, state_machine_race_test -> state_machine_race."""
    return stam.removeprefix("test_").removesuffix("_test")


def _staart(tekst: str, maximaal: int = 1200) -> str:
    """Het laatste deel van een lange tekst, beginnend aan het begin van een regel."""
    if len(tekst) <= maximaal:
        return tekst
    stuk = tekst[-maximaal:]
    return "…\n" + stuk[stuk.find("\n") + 1:] if "\n" in stuk else stuk


def pytest_collectreport(report):
    """Een testbestand dat niet eens laadt, telt als afgekeurd."""
    if report.failed and str(report.fspath).endswith(".py"):
        stam = Path(str(report.fspath)).stem
        u = _uitkomsten[f"UNIT-{_kort_stam(stam)}" if "unit" in Path(str(report.fspath)).parts else f"LAAD-{stam}"]
        u["titel"] = u["titel"] or f"Testbestand {stam} laden"
        u["tests"] += 1
        u["afgekeurd"] += 1
        u["fouten"].append(_staart(str(report.longrepr)))
        u["kort"].append(f"{stam}: laden mislukt ({str(report.longrepr).strip().splitlines()[-1][:150]})")


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    uitkomst = yield
    verslag = uitkomst.get_result()
    if verslag.when == "call" or (verslag.when == "setup" and not verslag.passed):
        check_id, titel = _check_van(item)
        u = _uitkomsten[check_id]
        u["titel"] = titel
        u["tests"] += 1
        u["duur_s"] += verslag.duration
        if verslag.passed:
            u["geslaagd"] += 1
        elif verslag.skipped:
            u["overgeslagen"] += 1
        else:
            u["afgekeurd"] += 1
            u["fouten"].append(f"{item.name}:\n{_staart(str(verslag.longrepr))}")
            naam, melding = _naam(item), _kort(verslag)
            u["kort"].append(melding if naam in melding else f"{naam}: {melding}")
    del call


def _naam(item) -> str:
    """Parameter van de test (LedPlay) of anders de testnaam."""
    callspec = getattr(item, "callspec", None)
    return callspec.id if callspec else item.name


def _kort(verslag) -> str:
    """Eén regel: de foutmelding uit de assert, zonder 'AssertionError:' en traceback."""
    crash = getattr(verslag.longrepr, "reprcrash", None)
    tekst = crash.message if crash else str(verslag.longrepr)
    regel = tekst.strip().splitlines()[0] if tekst.strip() else "onbekende fout"
    for voorvoegsel in ("AssertionError: ", "Failed: "):
        if regel.startswith(voorvoegsel):
            regel = regel[len(voorvoegsel):]
    return regel[:200]


def pytest_sessionfinish(session, exitstatus):
    """Schrijf de uitkomsten per check; de runner voegt de delen samen tot één rapport."""
    deel = session.config.getoption("--oradiotest-deel")
    if deel:
        Path(deel).parent.mkdir(parents=True, exist_ok=True)
        Path(deel).write_text(json.dumps(dict(_uitkomsten), ensure_ascii=False), encoding="utf-8")
    del exitstatus
