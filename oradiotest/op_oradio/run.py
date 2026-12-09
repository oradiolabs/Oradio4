"""
De run: welke checks in welke volgorde draaien (uit tests/catalogus/), de lus, het
rapport, en start() voor `python -m oradiotest run --suite eindcontrole|functioneel`.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import time
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from oradiotest import testcases as tc
from oradiotest.bediening import ConsoleBediening, Stoppen
from oradiotest.rapport import Rapport, git_info

if TYPE_CHECKING:
    from oradiotest.op_oradio import FinalCheck
from oradiotest.op_oradio.config import DEFAULT_CONFIG, INCOMPLETE, PASSED, REJECTED, REPO
from oradiotest.op_oradio.muziekoverzicht import prepare_music_overview
from oradiotest.op_oradio.plan import NA_GESLAAGDE_TEST, TITELS, check_id, checks_van, in_suite, plan
from oradiotest.op_oradio.terminal import Ticker, password_input, read_line
from oradiotest.op_oradio.verbinding import Aborted, NotChosen


BOOT_ID = "/proc/sys/kernel/random/boot_id"


class TestcaseOradio:
    """What a step of a check may do on the Oradio (oradiotest.testcases): run a command,
    and wait for messages in oradio.log."""

    def __init__(self, check: "FinalCheck"):
        self.check = check

    def nu(self) -> int:
        try:
            return self.check.remote_now()
        except (ValueError, IndexError):  # no answer from the Oradio: then from this computer
            return int(time.time()) - 5

    def actie(self, script: str) -> tuple[int, str]:
        return self.check.r(script, 60)

    def boot_id(self) -> str:
        code, out = self.check.r(f"cat {BOOT_ID}", 5)
        return out.strip() if code == 0 else ""

    def wacht_op_herstart(self, voor: str, binnen: float) -> bool:
        """Wacht tot de Oradio met een nieuw boot-ID terug is: eerst weg, dan opnieuw opgestart.
        Zolang de Oradio uit staat of opstart, mislukt SSH; dat is hier de bedoeling."""
        eind = time.monotonic() + binnen
        with Ticker("Wacht tot de Oradio opnieuw is opgestart", binnen):
            while time.monotonic() < eind:
                code, out = self.check.r(f"cat {BOOT_ID}", 4)
                if code == 0 and out.strip() and out.strip() != voor:
                    return True
                time.sleep(2)
        return False

    def wacht_op_log(self, meldingen: list[str], sinds, binnen: float) -> tuple[bool, list[str]]:
        # Zichtbaar wachten: na een herstart kan dat minuten duren
        with Ticker("Wacht op de Oradio-log: " + ", ".join(f"'{m}'" for m in meldingen), binnen):
            return self.check.wait_for_log(meldingen, sinds, binnen)

def start(args, suite: str) -> int:
    """Start de eindcontrole of de functionele test op een echte Oradio4."""
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    pad = Path(args.config) if getattr(args, "config", None) else REPO / "oradiotest" / "eindcontrole_config.json"
    if pad.exists():
        user = json.loads(pad.read_text(encoding="utf-8"))
        unknown = []
        for k, v in user.items():
            if k.startswith("_"):
                continue  # commentaar
            if k not in cfg:
                unknown.append(k)
            elif isinstance(v, dict) and isinstance(cfg[k], dict) and k != "channel_to_speaker":
                unknown += [f"{k}.{sub}" for sub in v if sub not in cfg[k]]
                cfg[k].update(v)
            else:
                cfg[k] = v
        # A misspelled setting would otherwise be ignored silently and the default used instead.
        if unknown:
            print(f"Let op: onbekende instelling(en) in {pad}, deze worden genegeerd: {', '.join(unknown)}")
    if not shutil.which("ssh"):
        print("ssh ontbreekt op deze computer; installeer eerst een SSH-client (bijvoorbeeld:"
              " sudo apt install openssh-client).")
        return 1
    if args.host:
        cfg["host"] = args.host
    cfg["ssh_user"] = args.gebruiker or cfg["ssh_user"]
    cfg["report_folder"] = args.rapporten
    # Muziekoverzicht: een relatief pad hoort bij deze repo, waar het script ook vandaan gestart wordt
    script = cfg["music_overview"]["script"]
    if not re.match(r"https?://", script) and not Path(script).is_absolute():
        cfg["music_overview"]["script"] = str(REPO / script)
    if not in_suite("HND-05", suite):
        cfg["music_overview"]["enabled"] = False   # het muziekoverzicht hoort bij de oplevering

    naam = "Eindcontrole" if suite == "eindcontrole" else "Functionele test"
    print(f"Oradio4 {naam.lower()}. Je kunt de test altijd stoppen met Ctrl-C, of met q als antwoord op"
          " een vraag; daarna kies je of de verzamelde testgegevens worden opgeruimd.")
    try:
        prepare_music_overview(cfg)
        pw = os.environ.get("ORADIO_SSH_PW") or password_input(">> SSH-wachtwoord Oradio (leeg = SSH-sleutel): ")
        ConsoleBediening(invoer=read_line).vraag("Oradio('s) opgestart, op testwifi, USB-stick erin? Druk op Enter om te starten")
    except (KeyboardInterrupt, EOFError):
        print("\nGestopt voor de test begon; er is niets verzameld.")
        return 1
    from oradiotest.op_oradio import FinalCheck  # pylint: disable=import-outside-toplevel
    check = FinalCheck(args, cfg, suite)
    check.eindstatus = INCOMPLETE
    check.run(pw or None)
    return 0 if check.eindstatus == PASSED else 1


class Run:
    # ---------- execution ----------
    def run(self, password):
        try:
            self.o = self.choose_oradio(password)
        except NotChosen:
            print(f"Geen Oradio gekozen; er is niets getest en geen rapport gemaakt.")
            return
        except (KeyboardInterrupt, EOFError):
            print("\nGestopt voor de test begon; er is niets verzameld.")
            return
        if self.o is None:
            self.finish()
            return
        self.start = time.monotonic()  # the test itself starts now
        self.stamp = datetime.now()
        items = plan(self.suite, self.args.alleen)
        waarden = None
        try:
            # A failed test does not stop the others; only an Oradio that cannot be reached does
            for i, (_, soort, wat) in enumerate(items):
                naam = wat if soort == "code" else wat["id"]
                if soort == "code" and naam in NA_GESLAAGDE_TEST:
                    if not all(s["status"] == PASSED for s in self.steps.values()) or any(
                            r["status"] != PASSED for r in self.yaml_resultaten):
                        continue  # finish() says that the handover was skipped
                    self.report["alle_stappen_uitgevoerd"] = True
                    print("\nAlle testen geslaagd. Oplevering:")
                # Before code (not before steps: a check with steps may switch to OradioAP on purpose)
                if soort == "code" and i > 0 and self.o.run("true", timeout=8)[0] != 0:
                    skipped = ", ".join(w if s == "code" else w["id"] for _, s, w in items[i:])
                    self.record_step("Verbinding", REJECTED, reden="Oradio niet meer bereikbaar via SSH",
                                     niet_uitgevoerd=skipped)
                    raise Aborted(f"Oradio niet meer bereikbaar; niet uitgevoerd: {skipped}")
                if soort == "stappen":
                    waarden = waarden or {"serienummer": self.report.get("serienummer", ""),
                                          "softwareversie": self.report.get("softwareversie", ""),
                                          "testwifi": self.cfg["test_wifi_ssid"]}
                    [resultaat] = tc.voer_uit([wat], self.ui, oradio=TestcaseOradio(self), waarden=waarden)
                    self.yaml_resultaten.append(resultaat)
                    if "run gestopt" in resultaat["opmerking"]:
                        raise Stoppen()  # q in a check with steps stops the run, as everywhere else
                    continue
                try:
                    getattr(self, naam)()
                except Aborted:
                    raise
                except (KeyboardInterrupt, EOFError):
                    raise
                except Exception as e:  # an unexpected error in one test must not stop the rest
                    # every check of this code that has no result yet becomes incomplete
                    for c in checks_van(naam, self.suite):
                        if c.get("stap") and c["stap"] not in self.steps:
                            self.record_step(c["stap"], INCOMPLETE,
                                             reden=f"fout in het script: {type(e).__name__}: {e}")
            self.report["alle_stappen_uitgevoerd"] = True
        except Aborted as e:
            self.report["afgebroken"] = str(e)
            print(f"\nAFGEBROKEN: {e}")
        except (KeyboardInterrupt, EOFError):
            self.interrupted = True
            self.report["afgebroken"] = "door testpersoon (Ctrl-C of q)"
            print(f"\nGESTOPT door testpersoon.")
        finally:
            self.o.close()
            self.finish()

    def cleanup_after_interrupt(self) -> bool:
        """After Ctrl-C or q: ask whether the data collected so far should go. Yes: remove the log archive
        and write no report; returns True. A copy of the music overview stays, like the PDF on the
        stick. A second Ctrl-C (or q) counts as no. What already happened on the Oradio itself (fresh
        start, settings) is not undone."""
        try:
            remove = self.yes_no("Verzamelde testgegevens opruimen (logarchief, geen rapport)?")
        except (KeyboardInterrupt, EOFError):
            print()
            remove = False
        if not remove:
            return False
        for f in self.created_files:
            try:
                f.unlink()
                print(f"Verwijderd: {f}")
            except FileNotFoundError:
                pass
            except OSError as e:
                print(f"Niet verwijderd: {f} ({e})")
        print(f"Opgeruimd; er is geen rapport gemaakt.")
        return True

    def finish(self):
        duration = round(time.monotonic() - self.start, 1)
        if self.interrupted and self.cleanup_after_interrupt():
            return
        if self.suite == "eindcontrole" and not self.handover_done:
            # Customer wifi, Oradio Identifier, environment and retention belong to the handover of a passed device
            why = "de test is gestopt" if self.interrupted or "afgebroken" in self.report else "niet alle testen zijn geslaagd"
            print(f"\nOplevering overgeslagen (klantwifi, RMS-instellingen, muziekoverzicht, testwifi):"
                  f" {why}.")
            for key in ("klantwifi", "rms_id", "rms_omgeving", "rms_bewaartermijn", "muziekoverzicht"):
                self.report[key] = "overgeslagen: test niet volledig geslaagd"
            tw = self.report.setdefault("testwifi", {"test_wifi_ssid": self.cfg["test_wifi_ssid"],
                                                     "verwijderen_ingesteld": self.cfg["remove_test_wifi"]})
            if not self.cfg["remove_test_wifi"]:
                tw["resultaat"] = "niet verwijderd: remove_test_wifi staat uit"
            elif tw.get("resultaat", "niet verwijderd") == "niet verwijderd":
                tw["resultaat"] = "niet verwijderd: test niet volledig geslaagd"
        tester = ""
        if not self.interrupted:
            try:
                rol = "productiemedewerker" if self.suite == "eindcontrole" else "tester"
                tester = self.ask(f"Naam van de {rol} (leeg = overslaan):")
            except (KeyboardInterrupt, EOFError):
                print()
        self.report["duur_s"] = duration

        rapport = self.maak_rapport(tester or "niet ingesteld")
        # The logs from before the test are only kept to investigate a test that did not pass
        archive = self.report.get("logs_voor_test")
        if rapport.eindstatus == PASSED and archive:
            try:
                Path(archive).unlink()
                rapport.extra["logs_voor_test"] = f"verwijderd: test geslaagd ({Path(archive).name})"
            except OSError as e:
                rapport.extra["logs_voor_test"] = f"{archive} (verwijderen mislukt: {e})"
        pad = rapport.schrijf(Path(self.cfg["report_folder"]))
        print("\n" + pad.with_suffix(".txt").read_text(encoding="utf-8"))
        print(f"Rapport: {pad.with_suffix('')}.json / .txt / .xlsx")
        self.eindstatus = rapport.eindstatus

    def maak_rapport(self, tester: str) -> Rapport:
        """Het gemeenschappelijke oradiotest-rapport: elke stap als check met een vaste ID; wat
        verder in self.report staat (adres, RMS-instellingen, klantwifi, ...) gaat naar 'extra'."""
        r = self.report
        rapport = Rapport(
            suite=self.suite,
            software={"versie": r.get("softwareversie", "onbekend"), "commit": self.software_commit,
                      "tests": git_info(REPO)},
            apparaat={"serienummer": r.get("serienummer", "onbekend"), "hardware": "Oradio4",
                      "host": self.cfg["host"], "ip": (r.get("adres") or {}).get("ip"),
                      "python": self.python_on_device, "ssh_hostkey": r.get("ssh_hostkey"),
                      "boot_id": r.get("boot_id")},
            bediening="mens via terminal", getest_door=tester,
            start=self.stamp.astimezone())  # same name as file_name(): one prefix per run
        for naam, stap in self.steps.items():
            cid, titel = check_id(naam)
            bewijs = {k: v for k, v in stap.items() if k not in ("status", "reden", "opmerking", "issue", "t_s")}
            opmerking = "\n".join(x for x in (stap.get("reden"), stap.get("opmerking")) if x)
            rapport.check(cid, titel, stap["status"], duur_s=stap.get("t_s"), bewijs=bewijs, opmerking=opmerking,
                          issue=stap.get("issue", ""))
        for res in self.yaml_resultaten:
            rapport.check(res["id"], res["titel"], res["status"], stappen=res["stappen"],
                          opmerking=res["opmerking"], issue=res["issue"])
        if not r.get("alle_stappen_uitgevoerd"):
            rapport.check("RUN-01", TITELS["RUN-01"], INCOMPLETE,
                          opmerking=r.get("afgebroken", "niet alle stappen uitgevoerd"))
        overslaan = {"serienummer", "softwareversie", "ssh_hostkey", "boot_id", "datum_tijd", "stappen"}
        rapport.extra = {k: v for k, v in r.items() if k not in overslaan}
        adres = r.get("adres") or {}
        if not adres:
            adres_tekst = None
        elif adres.get("ip"):
            adres_tekst = f"{adres.get('host')} = {adres['ip']} ({adres.get('gevonden')})"
        else:
            adres_tekst = f"{adres.get('host')}: {adres.get('gevonden')}"
        kop = {"Adres": adres_tekst,
               "Duur": f"{r.get('duur_s')} s"}
        if self.suite == "eindcontrole":
            kop.update({"Oradio-ID": r.get("rms_id"), "RMS-Omgeving": r.get("rms_omgeving"),
                        "Bewaren": r.get("rms_bewaartermijn"), "Klantwifi": r.get("klantwifi"),
                        "Muziekoverz.": r.get("muziekoverzicht"),
                        "Testwifi": (r.get("testwifi") or {}).get("resultaat")})
        if r.get("afgebroken"):
            kop["Afgebroken"] = r["afgebroken"]
        rapport.kop = {k: v for k, v in kop.items() if v}
        return rapport
