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
@summary:       The context of a run on a real Oradio, as every check gets it (oradiotest.real_oradio.check.Check):
    the settings, the outcomes and what the run collects for the report, with three parts: the
    shell on the Oradio (OradioShell, shell.py), the tester (Tester) and what the checks share
    (Findings). The run (run.py) holds one.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Literal, TypedDict

from oradiotest import catalogue, device
from oradiotest.interaction import ConsoleInteraction
from oradiotest.real_oradio.connection import Oradio
from oradiotest.real_oradio.plan import check_id
from oradiotest.real_oradio.shell import OradioShell
from oradiotest.real_oradio.terminal import read_line

# The outcomes the framework records (the uitslag of these checks in the catalogue): found and
# logged in before the test (CON-01), still reachable before every piece of code during it
# (CON-02), an Oradio4 (ID-01), its leds blinked while choosing (ID-02), every step done (RUN-01)
OUTCOME_CONNECTION = "Verbinding"
OUTCOME_STILL_REACHABLE = "Verbinding tijdens test"
OUTCOME_ORADIO4 = "Oradio4"
OUTCOME_LEDS_BLINKING = "Leds knipperen"
OUTCOME_RUN_COMPLETE = "Alle stappen uitgevoerd"


# The keys of run_data that the handover fills from a setting in RMS
RmsRunDataKey = Literal["rms_id", "rms_omgeving", "rms_bewaartermijn"]
# The keys of run_data for the parts of the handover; finish() fills them when it was skipped
HandoverRunDataKey = Literal["klantwifi", "rms_id", "rms_omgeving", "rms_bewaartermijn", "muziekoverzicht"]


class RunData(TypedDict, total=False):
    """What the run collects for the report besides the outcomes; the report shows it under
    'extra' (oradiotest.real_oradio.run.Run.make_report). The keys are Dutch, like the report."""
    test_id: str  # set when the run starts
    datum_tijd: str
    host: str
    zoeken: dict[str, Any]  # choosing: the names searched and what was found
    adres: dict[str, Any]  # choosing: host, ip and how it was found
    serienummer: str  # identity
    softwareversie: str
    boot_id: str | None
    uptime_s: str | None
    ssh_hostkey: str | None
    testwifi: dict[str, Any]  # identity, handover: the test wifi and what happened to it
    waarden_uit_main: dict[str, Any]  # read_main_values(): the limits from Main/, or {"fout": ...}
    rms_api: dict[str, str]  # identity (RmsAccess): the RMS address and the check of the key
    i2c_start: dict[str, Any]  # system: the I2C readout at the start (power)
    logs_voor_test: str  # fresh start: the log archive
    diensten_voor_verse_start: dict[str, Any]
    usb_controle_duur_s: float  # stick
    usb_hardware: dict[str, Any]
    usb_leestest: dict[str, Any]
    klantwifi: str  # handover
    rms_id: str
    rms_omgeving: str
    rms_bewaartermijn: str
    muziekoverzicht: str
    nm_profielen_voor_oplevering: list[str]
    alle_stappen_uitgevoerd: bool  # the run: RUN-01
    afgebroken: str
    duur_s: float
    afwijkende_instellingen: list[str]  # start: shared settings a --config changed -> SW-01, report


# Findings lists in one place what one check writes and another reads; the usual limit on
# attributes does not apply.
@dataclass
class Findings:  # pylint: disable=too-many-instance-attributes
    """What the checks share: written by one, read by another (or by the report). A check reads
    them as self.findings.<name>; the default means "not (yet) found"."""
    python_on_device: str | None = None  # identity -> SYS-02, report
    software_commit: str = ""  # identity: commit of the software on the Oradio -> report
    main: dict | None = None  # identity, read_main_values(): limits from Main/ -> volume, light
    main_error: str = "niet gelezen"
    start_epoch: int = 0  # fresh start: remote epoch (0 = start of the current boot) -> logs, system, stick, rms
    buttons_start_epoch: int = 0  # buttons: remote epoch at the start of BTN-01 (0 = not recorded) -> logs during the test
    rms_url: str = ""  # identity (RmsAccess.rms_setup): OradioRMS API base URL; empty = by hand -> rms, handover
    rms_key: str = ""  # idem: X-Api-Key for RMS
    handover_started: bool = False  # handover: set when it starts, before its parts -> report
    created_files: list[Path] = field(default_factory=list)  # fresh start: the log archive -> removed when the tester cleans up


class Tester:
    """The tester at the terminal. All questions go through oradiotest.interaction, the same as in
    the checks with steps: ">> question", answers j / n / q (q stops the test, exactly as Ctrl-C does)."""

    def __init__(self):
        self.ui = ConsoleInteraction(user_input=read_line)
        self.notes: list[dict] = []  # from judge() and follow_up(), for the next recorded outcome

    def ask(self, text: str) -> str:
        """A question or instruction to the tester; q stops the run."""
        return self.ui.ask(text)

    def yes_no(self, text: str) -> bool:
        """A choice (another Oradio, clean up, try again): j or n."""
        return self.ui.yes_no(text)

    def judge(self, text: str) -> bool:
        """A verdict about the Oradio. With n the tester says what he saw and gives a GitHub issue;
        both go with the outcome that is recorded next (RunContext.record_outcome)."""
        answer = self.ui.judge(text)
        if not answer.yes:
            self.notes.append({"opmerking": answer.remark, "issue": answer.issue})
        return answer.yes

    def judge_or_repeat(self, text: str) -> bool | None:
        """As judge(), and with h None: the tester wants to do this part of the check again."""
        answer = self.ui.judge(text, repeat=True)
        if answer.repeat:
            return None
        if not answer.yes:
            self.notes.append({"opmerking": answer.remark, "issue": answer.issue})
        return answer.yes

    def follow_up(self) -> None:
        """After an answer that rejects in a question with other choices than j/n: ask what the
        tester saw and for an issue, as judge() does with n."""
        answer = self.ui.follow_up()
        self.notes.append({"opmerking": answer.remark, "issue": answer.issue})

    def take_notes(self) -> list[dict]:
        """What the tester said since the last outcome; afterwards there are none."""
        notes, self.notes = self.notes, []
        return notes


# RunContext holds what the run shares with the checks; every attribute is one part of it.
class RunContext:  # pylint: disable=too-many-instance-attributes
    """The run as the checks see it: the settings, the outcomes, what the run collects for the
    report, the shell on the Oradio, the tester and the findings. A check reaches it as self.ctx,
    and mostly through its helpers (oradiotest.real_oradio.check.Check)."""

    def __init__(self, args, cfg, suite="acceptance"):
        self.args, self.cfg, self.suite = args, cfg, suite
        self.shell = OradioShell(cfg)
        self.tester = Tester()
        self.findings = Findings()
        self.start = time.monotonic()  # start of the test: the time of each outcome counts from here
        self.stamp = datetime.now()  # start of the test; the same for every file of this run
        self.outcomes: dict[str, dict] = {}
        self.log_messages = catalogue.log_messages()  # how the log checks judge a line, and why
        self.run_data: RunData = {
            "test_id": str(uuid.uuid4()),
            "datum_tijd": datetime.now().astimezone().isoformat(timespec="seconds"),
            "host": cfg["host"],
        }

    @property
    def o(self) -> Oradio:
        """The Oradio under test: set by choosing it, before any check runs."""
        return self.shell.o

    @o.setter
    def o(self, oradio: Oradio) -> None:
        self.shell.o = oradio

    def file_name(self, suffix: str) -> Path:
        """A file in the report folder. Every file of one run starts with the same name as the
        report (oradiotest: <suite>_<serial>_<start time>, see Report.write), so the report, log
        archive and music overview of a run sort together."""
        folder = Path(self.cfg["report_folder"])
        folder.mkdir(parents=True, exist_ok=True)
        serial = str(self.run_data.get("serienummer") or "onbekend").replace("/", "-")
        return folder / f"{self.suite}_{serial}_{self.stamp:%Y%m%d-%H%M%S}_{suffix}"

    def record_outcome(self, name: str, status: str, *, reason: str | None = None, remark: str | None = None,
                       **evidence: Any) -> None:
        """Record an outcome under its name (uitslag in the catalogue). reason and remark go into the report as 'reden' and
        'opmerking'; every other keyword is evidence and goes into the report under its own name."""
        evidence = {**({"reden": reason} if reason is not None else {}),
                    **({"opmerking": remark} if remark is not None else {}), **evidence}
        # What the tester saw (judge() with n) goes with the outcome recorded next
        tester_notes = self.tester.take_notes()
        if tester_notes:
            notes = "\n".join(n["opmerking"] for n in tester_notes if n["opmerking"])
            issues = ", ".join(n["issue"] for n in tester_notes if n["issue"])
            if notes:
                evidence["opmerking"] = "\n".join(x for x in (evidence.get("opmerking"), notes) if x)
            if issues:
                evidence["issue"] = issues
        self.outcomes[name] = {"status": status, "t_s": round(time.monotonic() - self.start, 1), **evidence}
        cid, _ = check_id(name)
        self.tester.ui.status(status, cid, name, evidence.get("reden", ""), evidence.get("opmerking", ""))

    def read_main_values(self):
        """Read the limits the Oradio itself uses from ~/Oradio4 on the Oradio into findings.main (VOL-01, LGT-01)."""
        _, out = self.shell.r(device.read_sources_sh(), 15)
        try:
            self.findings.main = device.values_from_main(device.split_sources(out))
            self.findings.main_error = ""
        except (ValueError, SyntaxError) as e:
            self.findings.main, self.findings.main_error = None, str(e)
        self.run_data["waarden_uit_main"] = self.findings.main or {"fout": self.findings.main_error}
