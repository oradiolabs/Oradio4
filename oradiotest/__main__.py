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

# De unittests (voorheen in module_test/) draaien mee in de regressie, elk in een eigen proces
UNIT_TESTS = sorted(f"tests/unit/{p.name}" for p in (REPO / "tests" / "unit").glob("test_*.py"))


def run_regressie(args) -> int:
    """
    Draai tests/simulatie en tests/gereedschap in één pytest-proces en elk bestand in tests/unit/ in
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

    groepen = [["tests/simulatie", "tests/gereedschap"]] + [[u] for u in UNIT_TESTS]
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
    """Eindcontrole of functionele test op een echte Oradio4 (zie oradiotest/op_oradio/ en tests/op_oradio/)."""
    try:
        from oradiotest.op_oradio import start  # pylint: disable=import-outside-toplevel
    except ModuleNotFoundError as e:
        pakket = {"yaml": "pyyaml"}.get(e.name or "", e.name)
        print(f"Python-pakket {pakket} ontbreekt. Installeer eerst: pip install openpyxl pyyaml")
        return 1
    return start(args, args.suite)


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
    run.add_argument("--host", help="Adres van de Oradio (standaard uit de config: oradio.local)")
    run.add_argument("--gebruiker", help="SSH-gebruiker (standaard uit de config: pi)")
    run.add_argument("--config", help="Config voor eindcontrole en functionele test"
                                      " (standaard oradiotest/eindcontrole_config.json)")
    run.add_argument("--rapporten", default="rapporten", help="Map voor de rapporten")
    run.add_argument("--alleen", nargs="*", help="Functionele test: van de checks met stappen alleen deze ID's")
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
