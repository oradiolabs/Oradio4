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
@summary:       The run: which checks run in which order (from tests/catalogue/), the loop, the report, and
    start() for `python -m oradiotest run --suite eindcontrole|functioneel`.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import time
import traceback
from datetime import datetime
from pathlib import Path

from oradiotest import testcases as tc
from oradiotest.interaction import ConsoleInteraction, StopRequested
from oradiotest.real_oradio.check_files import check_objects, entry_points
from oradiotest.real_oradio.choose import Choosing
from oradiotest.real_oradio.config import (
    DEFAULT_CONFIG,
    PERSONAL,
    REPO,
    deviations,
    load_tester_config,
    merge_config,
    save_tester_config,
    tester_config_path,
)
from oradiotest.real_oradio.connection import Aborted, NotChosen
from oradiotest.real_oradio.context import (
    OUTCOME_RUN_COMPLETE,
    OUTCOME_STILL_REACHABLE,
    HandoverRunDataKey,
    RunContext,
)
from oradiotest.real_oradio.music_overview import (
    OUTCOME_MUSIC_OVERVIEW,
    prepare_music_overview,
)
from oradiotest.real_oradio.plan import (
    after_passed_test,
    check_id,
    checks_of,
    expected_checks,
    has_handover,
    in_suite,
    plan,
)
from oradiotest.real_oradio.terminal import Ticker, password_input, read_line
from oradiotest.report import INCOMPLETE, PASSED, REJECTED, SKIPPED, Report, git_info
from oradiotest.suites import SUITES

BOOT_ID = "/proc/sys/kernel/random/boot_id"


class TestcaseOradio:
    """What a step of a check may do on the Oradio (oradiotest.testcases): run a command,
    and wait for messages in oradio.log."""

    def __init__(self, ctx: RunContext):
        self.ctx = ctx
        self.clock_fallback = False  # the last now() used the clock of this computer

    def now(self) -> int:
        """The clock of the Oradio, or of this computer when the Oradio does not answer; then
        clock_fallback is True, and the step records it (oradiotest.testcases)."""
        self.clock_fallback = False
        try:
            return self.ctx.shell.remote_now()
        except (ValueError, IndexError):  # no answer from the Oradio: then from this computer
            self.clock_fallback = True
            return int(time.time()) - 5

    def action(self, script: str) -> tuple[int, str]:
        """Run the command (actie) of a step on the Oradio."""
        return self.ctx.shell.r(script, 60)

    def boot_id(self) -> str:
        """The boot ID of the Oradio; empty when not readable."""
        code, out = self.ctx.shell.r(f"cat {BOOT_ID}", 5)
        return out.strip() if code == 0 else ""

    def wait_for_restart(self, before: str, within: float) -> bool:
        """Wait until the Oradio is back with a new boot ID: first gone, then started again.
        While the Oradio is off or starting, SSH fails; that is intended here."""
        end = time.monotonic() + within
        with Ticker("Wacht tot de Oradio opnieuw is opgestart", within):
            while time.monotonic() < end:
                code, out = self.ctx.shell.r(f"cat {BOOT_ID}", 4)
                if code == 0 and out.strip() and out.strip() != before:
                    return True
                time.sleep(2)
        return False

    def wait_for_log(self, messages: list[str], since, within: float) -> tuple[bool, list[str]]:
        """Wait for these log messages, with a visible countdown."""
        # Wait visibly: after a restart that can take minutes
        with Ticker("Wacht op de Oradio-log: " + ", ".join(f"'{m}'" for m in messages), within):
            return self.ctx.shell.wait_for_log(messages, since, within)


def ask_tester_config(path: Path) -> dict:
    """No tester.json yet: ask for the test wifi, and offer to keep the answer for the next time."""
    print(f"\nNog geen eigen instellingen ({path}).")
    ssid = read_line(">> Naam van je testwifi-netwerk (leeg = niet controleren): ").strip()
    settings = {"test_wifi_ssid": ssid}
    if read_line(f">> Bewaren in {path}, zodat dit niet meer gevraagd wordt? (j/n): ").strip().lower().startswith("j"):
        save_tester_config(path, settings)
        print(f"Bewaard. Later aanpassen kan in {path} ({', '.join(PERSONAL)}).")
    return settings


def load_config(args) -> tuple[dict, list[str]]:
    """The settings of this run: the shared ones, the tester's own over them, a --config over
    those, and --host, --user and --reports over everything. Also the shared settings that
    --config changes (ValueError when tester.json holds more than the tester's own settings)."""
    path = tester_config_path()
    personal = load_tester_config(path)
    if personal is None:
        personal = ask_tester_config(path)
    cfg, _ = merge_config(DEFAULT_CONFIG, personal)
    deviating: list[str] = []
    if getattr(args, "config", None):
        user = json.loads(Path(args.config).read_text(encoding="utf-8"))
        cfg, unknown = merge_config(cfg, user)
        if unknown:
            # A misspelled setting would otherwise be ignored silently and the default used instead.
            print(f"Let op: onbekende instelling(en) in {args.config}, deze worden genegeerd: {', '.join(unknown)}")
        deviating = deviations(user)
        if deviating:
            print(f"Let op: {args.config} wijkt af van de gedeelde instellingen: {', '.join(deviating)}."
                  " Het rapport vermeldt dat.")
    cfg["host"] = args.host or cfg["host"]
    cfg["ssh_user"] = args.user or cfg["ssh_user"]
    cfg["report_folder"] = getattr(args, "reports", None) or cfg["report_folder"]
    return cfg, deviating


def start(args, suite: str) -> int:
    """Start a suite on a real Oradio4."""
    if not shutil.which("ssh"):
        print("ssh ontbreekt op deze computer; installeer eerst een SSH-client (bijvoorbeeld:"
              " sudo apt install openssh-client).")
        return 1
    try:
        cfg, deviating = load_config(args)
    except ValueError as e:
        print(e)
        return 1
    except (KeyboardInterrupt, EOFError):
        print("\nGestopt voor de test begon; er is niets verzameld.")
        return 1
    # Music overview: a relative path belongs to this repo, where the script is also started from
    script = cfg["music_overview"]["script"]
    if not re.match(r"https?://", script) and not Path(script).is_absolute():
        cfg["music_overview"]["script"] = str(REPO / script)
    if not in_suite(check_id(OUTCOME_MUSIC_OVERVIEW)[0], suite):
        cfg["music_overview"]["enabled"] = False   # the music overview belongs to the handover

    print(f"Oradio4 {SUITES[suite].title.lower()}. Je kunt de test altijd stoppen met Ctrl-C, of met q als antwoord op"
          " een vraag; daarna kies je of de verzamelde testgegevens worden opgeruimd.")
    try:
        prepare_music_overview(cfg)
        pw = os.environ.get("ORADIO_SSH_PW") or password_input(">> SSH-wachtwoord Oradio (leeg = SSH-sleutel): ")
        ConsoleInteraction(user_input=read_line).ask("Oradio('s) opgestart, op testwifi, USB-stick erin? Druk op Enter om te starten")
    except (KeyboardInterrupt, EOFError):
        print("\nGestopt voor de test begon; er is niets verzameld.")
        return 1
    run = Run(args, cfg, suite)
    if deviating:
        run.ctx.run_data["afwijkende_instellingen"] = deviating
    run.run(pw or None)
    return 0 if run.final_status == PASSED else 1


class Run:
    """The run: choose the Oradio, the checks in the order of the plan, and the report. Every
    check gets the context of the run (self.ctx, a RunContext), not the run itself; the run makes
    one object per file in tests/real_oradio/."""

    def __init__(self, args, cfg, suite="eindcontrole"):
        self.ctx = RunContext(args, cfg, suite)
        self.choosing = Choosing(self.ctx)
        self.check_objects = check_objects(self.ctx)  # subject (file name) -> its Check object
        self.entry_points = entry_points(self.check_objects)  # check_<subject> -> the method to run
        self.step_results: list[dict] = []  # checks with steps (oradiotest.testcases)
        self.final_status = INCOMPLETE  # of the whole run, set when the report is written
        self.interrupted = False  # stopped with Ctrl-C or q

    # ---------- execution ----------
    def run(self, password):
        """The whole test: choose the Oradio, run the plan, write the report."""
        try:
            chosen = self.choosing.choose_oradio(password)
        except NotChosen:
            print("Geen Oradio gekozen; er is niets getest en geen rapport gemaakt.")
            return
        except (KeyboardInterrupt, EOFError):
            print("\nGestopt voor de test begon; er is niets verzameld.")
            return
        if chosen is None:
            self.finish()
            return
        self.ctx.o = chosen
        self.ctx.start = time.monotonic()  # the test itself starts now
        self.ctx.stamp = datetime.now()
        try:
            self.run_plan(plan(self.ctx.suite, self.ctx.args.only))
        except Aborted as e:
            self.ctx.run_data["afgebroken"] = str(e)
            print(f"\nAFGEBROKEN: {e}")
        except (KeyboardInterrupt, EOFError):
            self.interrupted = True
            self.ctx.run_data["afgebroken"] = "door testpersoon (Ctrl-C of q)"
            print("\nGESTOPT door testpersoon.")
        finally:
            self.ctx.o.close()
            self.finish()

    def run_plan(self, items: list) -> None:
        """Every item of the plan in order. A failed test does not stop the others; only an Oradio
        that cannot be reached does (Aborted)."""
        for i, (_, kind, what) in enumerate(items):
            if kind == "stappen":
                self.run_steps(what)
                continue
            if what in after_passed_test():
                if not self.all_passed():
                    continue  # finish() says that the handover was skipped
                print("\nAlle testen geslaagd. Oplevering:")
            # Before code (not before steps: a check with steps may switch to OradioAP on purpose)
            if i > 0:
                self.ensure_reachable(items[i:])
            self.run_code(what)
        if OUTCOME_STILL_REACHABLE not in self.ctx.outcomes:
            # CON-02: reachable before every piece of code (a loss is recorded and aborts)
            self.ctx.record_outcome(OUTCOME_STILL_REACHABLE, PASSED)
        # Only here, after the handover as well: a run that is aborted or stopped during or just
        # before the handover is not complete (RUN-01), and its handover checks are incomplete
        self.ctx.run_data["alle_stappen_uitgevoerd"] = True

    def all_passed(self) -> bool:
        """Whether everything so far passed; a check switched off in the config (SKIPPED) does not
        block the handover."""
        return (all(s["status"] in (PASSED, SKIPPED) for s in self.ctx.outcomes.values())
                and all(r["status"] == PASSED for r in self.step_results))

    def ensure_reachable(self, remaining: list) -> None:
        """Raise Aborted (and record CON-02) when the Oradio no longer answers over SSH."""
        if self.ctx.o.run("true", timeout=8)[0] == 0:
            return
        skipped = ", ".join(w if s == "code" else w["id"] for _, s, w in remaining)
        self.ctx.record_outcome(OUTCOME_STILL_REACHABLE, REJECTED, reason="Oradio niet meer bereikbaar via SSH",
                                niet_uitgevoerd=skipped)
        raise Aborted(f"Oradio niet meer bereikbaar; niet uitgevoerd: {skipped}")

    def run_steps(self, case: dict) -> None:
        """A check with steps (oradiotest.testcases). q stops the run, as everywhere else."""
        values = {"serienummer": self.ctx.run_data.get("serienummer", ""),
                  "softwareversie": self.ctx.run_data.get("softwareversie", ""),
                  "testwifi": self.ctx.cfg["test_wifi_ssid"]}
        try:
            result = tc.execute([case], self.ctx.tester.ui, oradio=TestcaseOradio(self.ctx), values=values,
                                raise_on_stop=True)[0]
        except StopRequested as stop:
            self.step_results.extend(stop.results)
            raise
        self.step_results.append(result)

    def run_code(self, name: str) -> None:
        """One method of the code on a real Oradio. An unexpected error does not stop the rest: every
        check of this method without a result yet becomes incomplete."""
        try:
            self.entry_points[name]()
        except (Aborted, KeyboardInterrupt, EOFError):
            raise
        except Exception as e:  # pylint: disable=broad-exception-caught  # an error in one test must not stop the rest
            trace = traceback.format_exc()[-2000:]
            for c in checks_of(name, self.ctx.suite):
                if c.get("uitslag") and c["uitslag"] not in self.ctx.outcomes:
                    self.ctx.record_outcome(c["uitslag"], INCOMPLETE, reason=f"fout in het script: {type(e).__name__}: {e}",
                                            traceback=trace)

    def cleanup_after_interrupt(self) -> bool:
        """After Ctrl-C or q: ask whether the data collected so far should go. Yes: remove the log archive
        and write no report; returns True. A copy of the music overview stays, like the PDF on the
        stick. A second Ctrl-C (or q) counts as no. What already happened on the Oradio itself (fresh
        start, settings) is not undone."""
        try:
            remove = self.ctx.tester.yes_no("Verzamelde testgegevens opruimen (logarchief, geen rapport)?")
        except (KeyboardInterrupt, EOFError):
            print()
            remove = False
        if not remove:
            return False
        for f in self.ctx.findings.created_files:
            try:
                f.unlink()
                print(f"Verwijderd: {f}")
            except FileNotFoundError:
                pass
            except OSError as e:
                print(f"Niet verwijderd: {f} ({e})")
        print("Opgeruimd; er is geen rapport gemaakt.")
        return True

    def finish(self):
        """End of the run: the report, the log archive and the music overview."""
        duration = round(time.monotonic() - self.ctx.start, 1)
        if self.interrupted and self.cleanup_after_interrupt():
            return
        if has_handover(self.ctx.suite) and not self.ctx.findings.handover_started:
            self.record_skipped_handover()
        tester = "" if self.interrupted else self.ask_tester_name()
        self.ctx.run_data["duur_s"] = duration
        report = self.make_report(tester or "niet ingesteld")
        self.drop_logs_archive_if_passed(report)
        path = report.write(Path(self.ctx.cfg["report_folder"]))
        print("\n" + path.with_suffix(".txt").read_text(encoding="utf-8"))
        print(f"Rapport: {path.with_suffix('')}.json / .txt / .xlsx")
        self.final_status = report.final_status

    def record_skipped_handover(self) -> None:
        """A suite with a handover that did not get to it: say why, and record in the report that customer wifi,
        Oradio Identifier, environment, retention and music overview were not set, and what
        happened to the test wifi. They belong to the handover of a device that passed."""
        why = "de test is gestopt" if self.interrupted or "afgebroken" in self.ctx.run_data else "niet alle testen zijn geslaagd"
        print(f"\nOplevering overgeslagen (klantwifi, RMS-instellingen, muziekoverzicht, testwifi): {why}.")
        keys: tuple[HandoverRunDataKey, ...] = ("klantwifi", "rms_id", "rms_omgeving", "rms_bewaartermijn", "muziekoverzicht")
        for key in keys:
            self.ctx.run_data[key] = "overgeslagen: test niet volledig geslaagd"
        tw = self.ctx.run_data.setdefault("testwifi", {"test_wifi_ssid": self.ctx.cfg["test_wifi_ssid"],
                                                       "verwijderen_ingesteld": self.ctx.cfg["remove_test_wifi"]})
        if not self.ctx.cfg["remove_test_wifi"]:
            tw["resultaat"] = "niet verwijderd: remove_test_wifi staat uit"
        elif tw.get("resultaat", "niet verwijderd") == "niet verwijderd":
            tw["resultaat"] = "niet verwijderd: test niet volledig geslaagd"

    def ask_tester_name(self) -> str:
        """The name of the tester for the report; empty when skipped or stopped with Ctrl-C."""
        role = SUITES[self.ctx.suite].role
        try:
            return self.ctx.tester.ask(f"Naam van de {role} (leeg = overslaan):")
        except (KeyboardInterrupt, EOFError):
            print()
            return ""

    def drop_logs_archive_if_passed(self, report: Report) -> None:
        """The logs from before the test are kept only to investigate a test that did not pass:
        after a passed test the archive is removed, and the report says so."""
        archive = self.ctx.run_data.get("logs_voor_test")
        if report.final_status != PASSED or not archive:
            return
        try:
            Path(archive).unlink()
            report.extra["logs_voor_test"] = f"verwijderd: test geslaagd ({Path(archive).name})"
        except OSError as e:
            report.extra["logs_voor_test"] = f"{archive} (verwijderen mislukt: {e})"

    def without_result(self, report: Report) -> None:
        """Every check of this run without a result gets one, with the reason: a check never
        disappears from the report without a word. Checks that are switched off record SKIPPED
        themselves; what is still missing here was not run, or the code recorded nothing."""
        handover = {c["id"] for m in after_passed_test() for c in checks_of(m, self.ctx.suite)}
        for c in expected_checks(self.ctx.suite, getattr(self.ctx.args, "only", None)):
            if c["id"] in report.checks:
                continue
            if not self.ctx.run_data.get("alle_stappen_uitgevoerd"):
                status, reason = INCOMPLETE, "niet uitgevoerd: " + self.ctx.run_data.get("afgebroken", "de run is niet afgemaakt")
            elif c["id"] in handover and not self.ctx.findings.handover_started:
                status, reason = SKIPPED, "oplevering alleen na een volledig geslaagde test"
            else:
                status, reason = INCOMPLETE, "geen uitslag vastgelegd: fout in de testcode"
            report.check(c["id"], c["titel"], status, remark=reason)

    def make_report(self, tester: str) -> Report:
        """The common oradiotest report: every outcome as a check with a fixed ID; whatever else is
        in self.ctx.run_data (address, RMS settings, customer wifi, ...) goes into 'extra'."""
        r = self.ctx.run_data
        report = Report(
            suite=self.ctx.suite,
            software={"versie": r.get("softwareversie", "onbekend"), "commit": self.ctx.findings.software_commit,
                      "tests": git_info(REPO)},
            device={"serienummer": r.get("serienummer", "onbekend"), "hardware": "Oradio4",
                    "host": self.ctx.cfg["host"], "ip": (r.get("adres") or {}).get("ip"),
                    "python": self.ctx.findings.python_on_device, "ssh_hostkey": r.get("ssh_hostkey"),
                    "boot_id": r.get("boot_id")},
            interaction="mens via terminal", tested_by=tester,
            start=self.ctx.stamp.astimezone())  # same name as file_name(): one prefix per run
        for name, outcome in self.ctx.outcomes.items():
            cid, title = check_id(name)
            evidence = {k: v for k, v in outcome.items() if k not in ("status", "reden", "opmerking", "issue", "t_s")}
            remark = "\n".join(x for x in (outcome.get("reden"), outcome.get("opmerking")) if x)
            report.check(cid, title, outcome["status"], duration_s=outcome.get("t_s"), evidence=evidence, remark=remark,
                         issue=outcome.get("issue", ""))
        for res in self.step_results:
            report.check(res["id"], res["titel"], res["status"], steps=res["stappen"],
                         remark=res["opmerking"], issue=res["issue"])
        if r.get("alle_stappen_uitgevoerd"):
            report.check(*check_id(OUTCOME_RUN_COMPLETE), PASSED)
        else:
            report.check(*check_id(OUTCOME_RUN_COMPLETE), INCOMPLETE,
                         remark=r.get("afgebroken", "niet alle stappen uitgevoerd"))
        self.without_result(report)
        skip = {"serienummer", "softwareversie", "ssh_hostkey", "boot_id", "datum_tijd", "stappen"}
        report.extra = {k: v for k, v in r.items() if k not in skip}
        address = r.get("adres") or {}
        if not address:
            address_text = None
        elif address.get("ip"):
            address_text = f"{address.get('host')} = {address['ip']} ({address.get('gevonden')})"
        else:
            address_text = f"{address.get('host')}: {address.get('gevonden')}"
        header = {"Adres": address_text,
                  "Duur": f"{r.get('duur_s')} s"}
        if has_handover(self.ctx.suite):
            header.update({"Oradio-ID": r.get("rms_id"), "RMS-Omgeving": r.get("rms_omgeving"),
                           "Bewaren": r.get("rms_bewaartermijn"), "Klantwifi": r.get("klantwifi"),
                           "Muziekoverz.": r.get("muziekoverzicht"),
                           "Testwifi": (r.get("testwifi") or {}).get("resultaat")})
        if r.get("afgebroken"):
            header["Afgebroken"] = r["afgebroken"]
        report.header = {k: v for k, v in header.items() if v}
        return report
