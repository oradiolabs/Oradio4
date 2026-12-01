"""
oradiotest: één testbibliotheek voor regressie, functionele test en eindcontrole.

    python -m oradiotest run --suite regressie
    python -m oradiotest run --suite functioneel  --host oradio.local
    python -m oradiotest run --suite eindcontrole --host oradio.local
    python -m oradiotest compare rapporten/*.json [--format xlsx --uit vergelijking.xlsx]
"""

import argparse
import glob
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

# De bestaande niet-interactieve module-tests draaien mee in de regressie
MODULE_TESTS = [
    "module_test/state_machine_race_test.py",
    "module_test/test_rms_service.py",
    "module_test/test_wifi_service.py",
    "module_test/test_thread_template.py",
]


def run_regressie(args) -> int:
    """
    Draai tests/regressie in één pytest-proces en elk module_test-bestand in
    een eigen proces (die bestanden zetten stubs in sys.modules). Elk proces
    schrijft een deel; daarvan wordt één rapport gemaakt.
    """
    # pylint: disable=import-outside-toplevel
    import json
    import platform
    import os
    from oradiotest.rapport import Rapport, git_info, GESLAAGD, AFGEKEURD, OVERGESLAGEN

    rapporten = Path(args.rapporten)
    delen_map = rapporten / ".delen"
    delen_map.mkdir(parents=True, exist_ok=True)
    for oud in delen_map.glob("*.json"):
        oud.unlink()

    try:
        import pytest_cov  # noqa: F401  pylint: disable=unused-import
        coverage = True
    except ImportError:
        coverage = False
        print("pytest-cov niet geïnstalleerd: geen coverage-rapport")

    groepen = [["tests/regressie"]] + [[m] for m in MODULE_TESTS]
    exitcodes = []
    for nr, groep in enumerate(groepen):
        opdracht = [sys.executable, "-m", "pytest", "-p", "oradiotest.pytest_plugin", *groep,
                    "--oradiotest-deel", str(delen_map / f"{nr}.json"),
                    "-q", "-rA" if args.uitgebreid else "-rfE", "-p", "no:cacheprovider"]
        if coverage:
            opdracht += ["--cov=Main", "--cov-report="] + (["--cov-append"] if nr else [])
        print(f"\n=== {' '.join(groep)} ===", flush=True)
        exitcodes.append(subprocess.run(opdracht, cwd=REPO, check=False).returncode)

    if coverage:
        subprocess.run([sys.executable, "-m", "coverage", "report", "--skip-covered", "--sort=cover"],
                       cwd=REPO, check=False)
        subprocess.run([sys.executable, "-m", "coverage", "xml", "-o", str(rapporten / "coverage.xml")],
                       cwd=REPO, check=False, capture_output=True)
        markdown = subprocess.run([sys.executable, "-m", "coverage", "report", "--format=markdown",
                                   "--sort=cover"], cwd=REPO, check=False, capture_output=True, text=True)
        (rapporten / "coverage.md").write_text(markdown.stdout, encoding="utf-8")

    rapport = Rapport(
        suite="regressie", software=git_info(REPO),
        apparaat={"serienummer": "simulatie", "hardware": "Oradio4 (mocks)",
                  "python": platform.python_version()},
        bediening="mocks",
        getest_door="GitHub Actions" if os.environ.get("GITHUB_ACTIONS") == "true" else platform.node())
    for deel in sorted(delen_map.glob("*.json")):
        for check_id, u in sorted(json.loads(deel.read_text(encoding="utf-8")).items()):
            status = AFGEKEURD if u["afgekeurd"] else GESLAAGD if u["geslaagd"] else OVERGESLAGEN
            bewijs = {k: u[k] for k in ("tests", "geslaagd", "afgekeurd", "overgeslagen")}
            if u["fouten"]:
                bewijs["details"] = u["fouten"]          # volledige pytest-uitvoer, alleen in de JSON
            rapport.check(check_id, u["titel"], status, duur_s=round(u["duur_s"], 2),
                          bewijs=bewijs, opmerking="\n".join(u.get("kort", [])))
    pad = rapport.schrijf(rapporten)
    print(f"\nRapport: {pad}\nEindstatus: {rapport.eindstatus.upper()}")

    # pytest-exitcode 5 = geen tests gevonden; elke andere fout telt
    return 0 if all(c in (0, 5) for c in exitcodes) and rapport.eindstatus == GESLAAGD else 1


def run_op_oradio(args) -> int:
    # pylint: disable=import-outside-toplevel,too-many-locals,too-many-branches,too-many-statements
    from oradiotest.apparaat import EchteOradio, GeenVerbinding
    from oradiotest.bediening import ConsoleBediening, Stoppen
    from oradiotest.rapport import (Rapport, git_info, GESLAAGD, AFGEKEURD,
                                    ONVOLLEDIG, OVERGESLAGEN)
    from oradiotest import testcases as tc

    bediening = ConsoleBediening()
    cases = tc.laad(Path(args.testcases), args.suite, args.alleen)
    rol = "Productiemedewerker" if args.suite == "eindcontrole" else "Tester"
    bediening.zeg(f"\n== {args.suite}: {len(cases)} testcases ==\n")
    naam = bediening.vraag_tekst(f"{rol}, je naam:")

    from oradiotest.apparaat import zoek_adres
    ip, methode = zoek_adres(args.host)
    if ip is None:
        bediening.zeg(f"STOP: {methode}")
        return 2
    if ip != args.host:
        bediening.zeg(f"{args.host} = {ip} ({methode})")
    oradio = EchteOradio(ip, args.gebruiker)
    try:
        oradio.verbind()
    except GeenVerbinding as fout:
        bediening.zeg(f"STOP: {fout}")
        return 2

    python = oradio.python_versie()
    rapport = Rapport(
        suite=args.suite,
        software={**oradio.software(), "tests": git_info(REPO)},
        apparaat={"serienummer": oradio.serienummer(), "hardware": "Oradio4",
                  "host": args.host, "ip": ip, "python": python},
        bediening="mens via terminal", getest_door=naam)

    def klaar(code: int) -> int:
        for case in cases:
            if case["id"] not in rapport.checks:
                rapport.check(case["id"], case["titel"], ONVOLLEDIG, opmerking="Niet uitgevoerd")
        pad = rapport.schrijf(Path(args.rapporten))
        bediening.zeg(f"\nRapport: {pad}\nEindstatus: {rapport.eindstatus.upper()}")
        return code

    # 1. Is dit een Oradio4?
    is_oradio4, uit = oradio.is_oradio4()
    rapport.check("ID-01", "Apparaat is een Oradio4", GESLAAGD if is_oradio4 else AFGEKEURD,
                  bewijs={"map": "~/Oradio4/Main", "gevonden": is_oradio4})
    if not is_oradio4:
        bediening.zeg(f"STOP: {args.host} is geen Oradio4 (geen ~/Oradio4/Main). {uit}")
        return klaar(1)

    # 2. Is het de Oradio voor je? Leds knipperen, de mens antwoordt j.
    try:
        while True:
            bediening.zeg("De leds van de verbonden Oradio gaan nu knipperen...")
            oradio.knipper_leds()
            antwoord = bediening.vraag_ja("Knipperden de leds op de Oradio voor je?", opnieuw=True)
            if antwoord is not None:
                break
    except Stoppen:
        antwoord = False
    except RuntimeError as fout:
        bediening.zeg(f"STOP: {fout}")
        rapport.check("ID-02", "Leds knipperen op de Oradio voor de tester", ONVOLLEDIG, opmerking=str(fout))
        return klaar(1)
    rapport.check("ID-02", "Leds knipperen op de Oradio voor de tester", GESLAAGD if antwoord else AFGEKEURD)
    if not antwoord:
        bediening.zeg("STOP: verbonden met een andere Oradio. Controleer het adres (--host).")
        return klaar(1)

    # 3. SYS-02: dezelfde Python als de regressie
    verwacht = (REPO / ".python-version").read_text(encoding="utf-8").strip()
    rapport.check("SYS-02", "Python-versie gelijk aan .python-version",
                  GESLAAGD if python == verwacht else AFGEKEURD,
                  bewijs={"oradio": python, "verwacht": verwacht})
    if python != verwacht:
        bediening.zeg(f"LET OP: Python {python} op de Oradio, {verwacht} verwacht (SYS-02 afgekeurd)")

    # 4. De testcases, stap voor stap
    gestopt = False
    for case in cases:
        if gestopt:
            rapport.check(case["id"], case["titel"], ONVOLLEDIG, opmerking="Run afgebroken")
            continue
        bediening.zeg(f"\n--- {case['id']}: {case['titel']} ---")
        if case.get("voorwaarde"):
            bediening.zeg(f"Voorwaarde: {case['voorwaarde']}")
        stappen = []
        try:
            for nr, stap in enumerate(case["stappen"], start=1):
                bediening.zeg(f"\nStap {nr}: {stap['doe']}")
                if stap.get("actie"):
                    oradio.actie(stap["actie"])
                bediening.zeg(f"Verwacht: {str(stap['verwacht']).strip()}")
                a = bediening.beoordeel(stap.get("vraag", "Klopt dit?"))
                stappen.append({"doe": stap["doe"], "verwacht": str(stap["verwacht"]).strip(),
                                "status": a.status, "opmerking": a.opmerking, "issue": a.issue})
        except Stoppen:
            gestopt = True
        statussen = [s["status"] for s in stappen]
        if AFGEKEURD in statussen:
            status = AFGEKEURD
        elif gestopt:
            status = ONVOLLEDIG
        elif statussen and all(s == OVERGESLAGEN for s in statussen):
            status = OVERGESLAGEN
        else:
            status = GESLAAGD
        issues = ", ".join(s["issue"] for s in stappen if s["issue"])
        opmerkingen = "; ".join(s["opmerking"] for s in stappen if s["opmerking"])
        rapport.check(case["id"], case["titel"], status, stappen=stappen,
                      opmerking=opmerkingen, issue=issues)

    return klaar(0 if rapport.eindstatus == GESLAAGD else 1)


def compare(args) -> int:
    from oradiotest.vergelijk import tabel, als_markdown, als_excel  # pylint: disable=import-outside-toplevel
    paden = [Path(p) for patroon in args.rapporten for p in glob.glob(patroon)]
    if not paden:
        print("Geen rapporten gevonden")
        return 1
    koppen, rijen = tabel(paden)
    if args.format == "xlsx":
        uit = Path(args.uit or "vergelijking.xlsx")
        als_excel(koppen, rijen, uit)
        print(f"Vergelijking: {uit}")
    else:
        tekst = als_markdown(koppen, rijen)
        if args.uit:
            Path(args.uit).write_text(tekst, encoding="utf-8")
        print(tekst)
    return 0


def main() -> int:
    # Windows-console: geen crash op tekens die de codepagina niet kent
    for stroom in (sys.stdout, sys.stderr):
        if hasattr(stroom, "reconfigure"):
            stroom.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(prog="python -m oradiotest")
    sub = parser.add_subparsers(dest="opdracht", required=True)

    run = sub.add_parser("run", help="Draai een suite")
    run.add_argument("--suite", required=True, choices=["regressie", "functioneel", "eindcontrole"])
    run.add_argument("--device", choices=["simulatie", "oradio"],
                     help="Standaard: simulatie voor regressie, oradio voor de andere suites")
    run.add_argument("--host", default="oradio.local", help="Adres van de Oradio (standaard oradio.local)")
    run.add_argument("--gebruiker", default="pi", help="SSH-gebruiker (standaard pi)")
    run.add_argument("--rapporten", default="rapporten", help="Map voor de rapporten")
    run.add_argument("--testcases", default=str(REPO / "testcases"), help="Map met YAML-testcases")
    run.add_argument("--alleen", nargs="*", help="Alleen deze testcase-ID's")
    run.add_argument("--uitgebreid", action="store_true", help="Regressie: toon elke test")

    cmp_ = sub.add_parser("compare", help="Vergelijk rapporten")
    cmp_.add_argument("rapporten", nargs="+", help="JSON-rapporten (wildcards mogen)")
    cmp_.add_argument("--format", choices=["md", "xlsx"], default="md")
    cmp_.add_argument("--uit", help="Schrijf naar dit bestand")

    args = parser.parse_args()
    if args.opdracht == "compare":
        return compare(args)

    device = args.device or ("simulatie" if args.suite == "regressie" else "oradio")
    if args.suite == "regressie" and device != "simulatie":
        parser.error("De regressie draait alleen op de simulatie")
    if args.suite != "regressie" and device != "oradio":
        parser.error(f"De {args.suite} draait alleen op een echte Oradio")
    return run_regressie(args) if args.suite == "regressie" else run_op_oradio(args)


if __name__ == "__main__":
    sys.exit(main())
