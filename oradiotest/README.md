# oradiotest

One test library for the three tests of the Oradio4:

| Suite | Where | Command |
|---|---|---|
| Regression test (`regression`) | GitHub Actions or your own Linux machine, without an Oradio | `python -m oradiotest run --suite regression` |
| Functional test (`functional`) | The tester's laptop, with an Oradio on the network | `python -m oradiotest run --suite functional --host oradio.local` |
| Acceptance test (`acceptance`) | Production workstation, with an Oradio on the network, from a checkout of the release tag | `git checkout vX.Y.Z`, then `python -m oradiotest run --suite acceptance --host oradio.local` |

The suite names, the content of the catalogue (`tests/catalogue/`) and of the known log messages,
the questions to the tester and the reports are in Dutch, for the people who test and produce the
Oradio. The code, every comment (also in YAML files) and the command line are in English.

Comparing reports:

```
python -m oradiotest compare reports/*.json
python -m oradiotest compare reports/*.json --format xlsx --out comparison.xlsx
```

## What is where

| Path | Building block |
|---|---|
| `oradiotest/simulated_oradio/` | Device, simulated: fake `RPi.GPIO`, fake `smbus2`, fake `dbus`/`gi`, fake commands (`amixer`, `aplay`, `nmcli`, ...) |
| `tests/catalogue/` | **The catalogue: every check of the Oradio**, one YAML file per check with ID, title, suites, order, and how the check is tested (see below) |
| `oradiotest/suites.py` | The suites and what makes each one different: title, where it runs (simulation or real Oradio), who answers the questions, whether a release is required |
| `oradiotest/catalogue.py` | Reads and validates the catalogue |
| `oradiotest/real_oradio/` | The framework for the acceptance test and the functional test on a real Oradio4 over SSH: connection and choosing the Oradio (`connection.py`, `choose.py`), the context of a run: outcomes, the tester and what checks share (`context.py`), commands and logs on the Oradio (`shell.py`), the scripts that run on the Oradio, one file each (`oradiotest/real_oradio/on_oradio/`; values go in as arguments or variables, never into the text), the base class of the checks (`check.py`) and loading them (`check_files.py`), the plan from the catalogue (`plan.py`), the run and the report (`run.py`), default settings (`config.py`). The checks themselves are in `tests/real_oradio/` |
| `oradiotest/testcases.py` | Carries out the `stappen` (steps) of a check on a real Oradio |
| `oradiotest/real_oradio/config.py` | The settings on a real Oradio: the technical defaults of the framework (`FRAMEWORK_DEFAULTS`: I2C bus, RMS, music overview), merging them with the test settings into the shared ones (`DEFAULT_CONFIG`; `python -m oradiotest defaults` shows them), and which are the tester's own (`PERSONAL`, in `~/.config/oradiotest/tester.json`) |
| `tests/test_settings.yaml` | The test settings: limits, waiting times and what is switched on, the same for every tester |
| `tests/log_messages.yaml` | How the log checks judge a line: the patterns that reject and the known messages they ignore, each with its reason; the report counts which known ones occurred |
| `oradiotest/device.py` | What is derived from the Oradio4 code, read on the Oradio itself: the led pins, the volume range (VOL-01) and the limits of the light sensor and the backlight (LGT-01) |
| `oradiotest/log_contract.py` | The log contract: what the tests rely on in the log of the Oradio, and every message they wait for or reject on, with its level and file in `Main/` |
| `oradiotest/patterns.py` | How a text is found in a log line: anywhere, capitals and lower case alike; one rule for the steps, the code on the Oradio and the config |
| `oradiotest/interaction.py` | Interaction: questions in the terminal, the same for all checks |
| `oradiotest/report.py` | Report: JSON, txt and Excel; secrets masked |
| `oradiotest/pytest_plugin.py` | Fixtures for regression tests (`gpio`, `i2c`, `commands`, `probe`) and collecting outcomes |
| `oradiotest/compare.py` | Comparison table |
| `tests/simulated_oradio/` | Checks from the catalogue tested against the simulated Oradio (pytest), with `@pytest.mark.check("ID")` |
| `tests/real_oradio/` | Checks from the catalogue as code on a real Oradio, one file per subject (`volume.py`, `stick.py`, ...) |
| `tests/self_test/` | `TST-` checks of oradiotest itself (pytest) |
| `tests/README.md` | The scope of every folder under `tests/` and which suite runs what |
| `tests/unit/` | Unit tests per module; the regression test runs every file in a process of its own and reports them as UNIT-<module> |
| `.python-version` | The Python version of the Oradio; the workflows use it, and check SYS-02 compares its major.minor with the Python on the Oradio |

## The catalogue: one YAML file per check

Every check of the Oradio has a file `tests/catalogue/<ID>.yaml`. It holds what the Oradio must
do (the agreement), in which suites that is tested, and how. The catalogue is in Dutch:

```yaml
id: VOL-01
titel: Volumeknop regelt het volume
verwacht: >-
  Draaien aan de knop verandert het mastervolume binnen het bereik, beide kanten op.

suites: [regression, acceptance, functional]
volgorde: 70

uitvoering:
  - tests/simulated_oradio/test_volume.py::test_knob_sets_volume   # regression test: this test against the simulation
  - tests/real_oradio/volume.py::check_volume                    # on the Oradio: this code
uitslag: Volume
```

```yaml
id: USB-03
titel: USB-stick zonder ORADIO-label
verwacht: >-
  Met een stick zonder ORADIO-label meldt de Oradio na het opstarten dat de USB-stick ontbreekt, en
  knippert de Stop-led.

suites: [functional]
volgorde: 900

voorwaarde: "Testschijf USB #2, schoongemaakt volgens PREP-03"
stappen:                       # on the Oradio: these steps (oradiotest/testcases.py)
  - doe: Haal de voeding los, vervang de stick en sluit de voeding weer aan.
    verwacht: Aankondiging dat de stick ontbreekt; de Stop-led knippert.
    log: "→ StateUSBAbsent"
    vraag: Hoorde je dat de stick ontbreekt, en knippert de Stop-led?
```

Every file has the same three blocks in the same order: what (the agreement), where (suites and
order), how (code or steps). All fields of a check and of a step, with templates and the ranges
of `volgorde`, are in
[`tests/catalogue/README.md`](../tests/catalogue/README.md): that file is the reference for the
catalogue, and `oradiotest/catalogue.py` enforces it.

Two words have one meaning each, in the catalogue and in the code:

- **stap** (step): one step in `stappen` of a check, that a tester goes through
  (`oradiotest/testcases.py`). The results of the checks with steps are `step_results`.
- **uitslag** (outcome): what code on a real Oradio records with `record_outcome(OUTCOME_..., status, ...)`;
  the field `uitslag` of a check is that name. The outcomes of a run are `outcomes`.

`Report` (`oradiotest/report.py`) is the report; what the run collects for it on the way (serial
number, address, handover) is `run_data`. Its keys are declared in `RunData`
(`oradiotest/real_oradio/context.py`); a new one is added there, and mypy refuses a key that is not.

The rules that link the catalogue and the code, guarded by regression test TST-03, are in
[`tests/catalogue/README.md`](../tests/catalogue/README.md#rules).

## Code on a real Oradio: `tests/real_oradio/`

A check that needs code is a method in a file per subject (`volume.py`, `stick.py`, ...). Which
checks a file holds is in the catalogue: the field `uitvoering` of a check names the file and the
method (`grep -l "real_oradio/stick.py" tests/catalogue/*.yaml`).

Every file has one class with the methods of that subject, and that class inherits from `Check`
(`oradiotest/real_oradio/check.py`); helper classes in the same file (such as `KnobWatch` in
`volume.py`) do not inherit from `Check` and are not part of the checks. The run loads all files in
this folder (`check_files.py`) and makes one object of every check class, with the context of the
run as `self.ctx` (`RunContext`, `oradiotest/real_oradio/context.py`). A check uses the run only
through the helpers of `Check`: `self.r(...)` for a command on the Oradio, `self.judge(...)` for a
question, `self.record_outcome(...)` for the outcome, `self.cfg` for the settings. A new subject is
therefore a new file with a class; nothing else is needed.

What one check sets and another reads is in `self.findings.<name>`, so it shows in the code where
a check depends on another: for example `self.findings.start_epoch` from the fresh start, read by
the logs and the system checks. `Findings` (`context.py`) lists every one of them with who writes
and who reads it; a new one is declared there. What only one file needs is an
attribute of its own object (`self.usb_device` in `stick.py`). RMS access, used by identity, RMS
and handover, is the shared base class `RmsAccess` in `rms_api.py`. A check does not call a method
of another check file.

```python
from oradiotest.real_oradio.check import Check

OUTCOME_VOLUME = "Volume"   # the uitslag of VOL-01 in the catalogue

class Volume(Check):
    def check_volume(self):
        ...
        self.record_outcome(OUTCOME_VOLUME, PASSED if good else REJECTED, reason=reason)
```

`reason` and `remark` go into the report as `reden` and `opmerking`; every other keyword of
`record_outcome` is evidence and goes into the report under its own (Dutch) name.

The starting points (`check_<subject>`) must be unique across all files, because the catalogue
names them by method name; TST-03 fails when two files have the same one. Helper methods may have
the same name in two files: every file has its own object. Give every check that has its own
`uitslag` a method of its own, so a bug in one check's code does not make another incomplete.
Checks share a method in two cases only:

- they come from one measurement: STK-01 and STK-02 from one script on the stick
  (`check_usb_content`);
- the handover (HND-01 to HND-05): one sequence that runs only after a test that passed
  completely and ends by removing the test wifi. `check_handover` calls its parts in that order,
  and each part records its own check.

## A new check: YAML steps or code?

Every check has one ID and one file; `suites` says where it runs. The only choice left is how it
is tested:

| What does the check need? | How | Example |
|---|---|---|
| Doing, expecting, a log message, a command on the Oradio, a question to the tester | `stappen` in the YAML | USB-03, WEB-12 |
| Calculation, repetition, waiting for a state, an external service | Code in `tests/real_oradio/<subject>.py`, pointed to by `uitvoering` | STK-04 read test, VOL-01 |
| Behaviour that can be tested without hardware | A pytest test in `tests/simulated_oradio/`, pointed to by `uitvoering`; `regression` added to suites | WEB-10, BTN-02 |

First look whether a check already does (almost) the same, and extend it. When a check with
steps outgrows its form, move the steps to code; the ID and the file stay.

One check is one agreement, also when it looks at several things: BTN-01 tests five buttons with
one verdict, and what went wrong is in the reason. Make a separate check when a part can fail on
its own and needs a different follow-up, or must run in another suite or at another moment (like
the USB read test STK-04, acceptance test only). With code on the Oradio, give such a check a method
of its own too: then a bug in that code affects only that check.

### A regression test

```python
import pytest
from volume_control import VolumeControl

@pytest.mark.check("VOL-01")
def test_knob_sets_volume(i2c, probe, commands):
    i2c.set_registers(0x4D, 0x00, [0x0F, 0xFC])    # fake chip: knob all the way right
    ...
    assert probe.command("Volume changed")          # wait for a message on the bus
    assert commands("amixer")                       # which system commands were called
```

### A new suite

A suite is one line in `SUITES` in `oradiotest/suites.py`, its name in `suites` of the checks
that belong to it, and a row in the suite table of `tests/README.md` (when it runs, how to start
it; TST-36 checks that the row is there):

```python
"servicetest": Suite("Servicetest", REAL_ORADIO, role="monteur"),
```

`where` chooses the runner: `REAL_ORADIO` runs the checks from the catalogue on a real Oradio
in the order of `volgorde`, `SIMULATION` runs pytest. Whether a suite ends with a handover
(customer wifi, RMS settings, music overview) is not in the table: it follows from the checks,
a suite with a check that has `na_geslaagde_test` has one. `requires_release` makes SW-01 demand
a release tag. Regression test TST-34 guards that every suite in the table has checks, that
every suite in the catalogue is in the table, and that there is one suite on the simulation
(its runner runs every pytest test). A suite that runs in another way, such as a test of hours,
needs a runner of its own.

### Steps

The fields of a step (`doe`, `verwacht`, `log`, `actie`, `herstart`, ...) and how the test
judges a step are in [`tests/catalogue/README.md`](../tests/catalogue/README.md).

## The log contract

Several checks decide by the log of the Oradio: they wait for a message (a step with `log`, the
button press, the fresh start, the web interface, RMS), or reject on one (an ERROR line, a
transition to `StateError`, a PD contract that does not fit). What they rely on is agreed in one
place, `oradiotest/log_contract.py`, for every suite:

- **the log as a whole:** `~/Oradio4/logging/oradio.log` and one older `oradio.log.1`; a line
  starts with the time (`2026-12-10 14:33:34,815 - …`) and has the level between ` - `; ERROR and
  CRITICAL reject the run; every start begins with `STARTUP imports done`;
- **every message a test looks for:** a stable name, the text (`{x}` is a part that varies), the
  level and the file in `Main/` that writes it, whether a test waits for it or rejects on it, and
  when the Oradio writes it.

Code uses the messages by name (`USB_ABSENT.text`, `STATE_CHANGED.filled(state="StatePlay")`); a
step in the catalogue writes the text, and TST-24 checks that it is a message of the contract. A new
log line to wait for is first added to the contract. Changing a message in `Main/` means changing
the contract as well; TST-24 turns red until both agree. The names are meant to become the marker
of the log line in `Main/` later (`# logcontract: usb_absent`), so the tests can read the text from
`Main/` itself. The remaining steps, and the decisions they need, are in
[issue #12](https://github.com/oradiolabs/Oradio4/issues/12).

## Questions and answers

All checks on the Oradio ask and show in the same way (`oradiotest/interaction.py`), in Dutch:

```
>> Brandde bij elke knop de juiste led? [j/n/h/q] n
   Wat zag je? led 3 bleef uit
   GitHub-issue (bijv. #123, Enter = geen): #57
AFGEKEURD  BTN-01  06 Knoppen — led of muziek niet in orde
                   led 3 bleef uit
```

- **j** = yes, **n** = no, **q** = stop (like Ctrl-C).
- At a question about something you do or notice at one moment, also **h** = herhaal: that part
  is done again, as often as needed. Only the last time counts, also for the log and the
  measurements, and the report shows it once. This goes for every step from the catalogue (with
  its restart, action and log) and for the buttons, the volume knob, the light sensor, the phase
  of the speakers and the web interface (only the part on the phone). The other questions keep
  j/n/q: what they ask about stays there, so look or listen again before you answer.
- In a verdict on the Oradio, **n** goes on to ask what the tester saw and for a GitHub issue;
  both go into the report (Excel columns Actual and GitHub Issue).
- There is no "not applicable" answer: a check that does not fit does not belong in the run.

## Acceptance test and functional test

Both run the checks from `tests/catalogue/` with their suite, in the order of the field
`volgorde`:

1. **Choosing the Oradio.** With a plain .local name (default `oradio.local`) the script searches
   the network for all Oradios (`oradio.local`, `oradio-2.local` to `oradio-10.local`) and keeps
   the Oradio4s (ID-01); other Oradios are named and skipped. With `--host` and an IP address, that is
   the only device. Every Oradio4 found blinks all its leds, also when there is only one; answer
   **j** for the Oradio you want to test (ID-02).
2. **The test:** identity and Python version (SYS-02), fresh start, power, services, storage, the
   stick (content, hardware, read test of about 40 s, kernel messages), logs, buttons, volume,
   speakers and phase, light sensor, web interface and RMS.
3. **Acceptance test only**, and only when everything passed: the handover (customer wifi, RMS
   settings, music overview, test wifi).

The USB read test (STK-04) and the handover (HND-01 to 05) have `acceptance` as their only
suite. The functional test then runs the checks with steps: USB-01 and USB-06 to 08 (stick out
and in), WEB-02, WEB-10 and WEB-12 with a phone through OradioAP, and finally the checks that
restart the Oradio with another stick (USB-03, USB-02, USB-04, USB-05; order 900 to 903; USB-05
ends with the original stick). With `--only USB-07`, of the checks with steps only USB-07 runs.

In both suites the logs and the system after the test come next (LOG-02, LOG-03, SYS-01; order
950), so they also judge what happened during the checks with steps. When a check restarts the
Oradio, throttling and failed services cover only the last boot; the system log (journald)
covers the whole test when the Oradio keeps it, otherwise also only the last boot. The handover
(order 990) comes last of all in the acceptance test.

Every check of the run is in the report, with one of four statuses:

| Status | When | What next |
|---|---|---|
| **passed** (`geslaagd`) | Everything matches what is expected | — |
| **rejected** (`afgekeurd`) | Something does not match: a deviation was found, also when its cause may lie outside the Oradio (a slow read test can be the stick) | Repair, or test again and explain in the remark |
| **incomplete** (`onvolledig`) | No verdict was possible: something it needed is missing (an earlier part did not finish), measuring failed (SSH lost, time-out, unreadable output), the test setup is wrong (no stick, RMS or test wifi not reachable, tests not from the release tag), the run did not get to it (stopped or aborted, or the code recorded nothing), or the tester could not judge | Fix the cause and test again |
| **skipped** (`overgeslagen`) | Off in the config on purpose (for example `phase_test`, `usb.read_test`, or NET-01 without `test_wifi_ssid`), with the reason | — |

A found deviation is always rejected, never incomplete. Incomplete says nothing about the Oradio,
only that it was not tested; like rejected, it makes the final status not passed, so the Oradio
is not delivered. Skipped does not count for the final status.

Stopping is always possible with Ctrl-C, or with **q** as the answer to a question; the script
then asks whether the collected test data should be cleaned up.

All files of a run start with the same name, for example:

```
reports/acceptance_47b1a5c3_20261206-141155.json / .txt / .xlsx
reports/acceptance_47b1a5c3_20261206-141155_logs_voor_test.tar.gz   (only when the test did not pass)
reports/acceptance_47b1a5c3_20261206-141155_Muziek_overzicht.pdf
```

`reports/` is in `.gitignore`: the reports hold serial numbers, addresses and handover data, so
they never go into a commit. With `--reports` they go to another folder.

Requirements:

- Linux, macOS or Windows with WSL (not a plain Windows command prompt), Python 3.11 or newer,
  ssh and `pip install -r requirements-host.txt`. For the music overview the script installs reportlab
  itself the first time (with apt, or else with pip without sudo).
- The Oradio is reachable over SSH. In WSL a .local name is looked up through Windows; when
  looking up does not work, pass the IP address with `--host`.
- The test network is trusted. Every device under test reuses the same few addresses with a new
  host key, so the test does not check host keys (`StrictHostKeyChecking=no`, with an empty
  `known_hosts` per run) and records the fingerprint in the report instead. Do not run the test
  over a network you do not control, because the SSH password would then be exposed.
- On the Oradio: `pinctrl`, `speaker-test`, `mpc` and the Oradio venv with smbus2 (present by default).

### Installing Python

oradiotest needs Python 3.11 or newer; with an older Python it stops with a message that shows
the commands for macOS or Linux/WSL. The venv is in your home folder (`~/.venv`, as on the Oradio),
so it is never part of the repo. Make it again after installing a newer Python, from the folder of
the repo:

```
# macOS (Homebrew)
brew install python@3.13

# Ubuntu, also in WSL (Ubuntu 22.04 has Python 3.10; 24.04 has 3.12 and is fine as it is)
sudo add-apt-repository ppa:deadsnakes/ppa
sudo apt install python3.13 python3.13-venv

# Debian 12 or newer, also Debian in WSL: the Python of the system is new enough
sudo apt install python3 python3-venv

# Then, on every system (with python3 instead of python3.13 on Debian 12)
rm -rf ~/.venv && python3.13 -m venv ~/.venv && source ~/.venv/bin/activate
pip install -r requirements-host.txt     # functional and acceptance, on a real Oradio
pip install -r requirements-test.txt     # every suite, including the regression test
```

Which file to install. `requirements-test.txt` includes `requirements.txt` and
`requirements-host.txt`; `requirements-dev.txt` includes `requirements-test.txt`:

| File | For |
|---|---|
| `requirements.txt` | The Oradio itself: oradio_install.sh installs these on the Oradio |
| `requirements-host.txt` | The suites on a real Oradio, from a host computer |
| `requirements-test.txt` | Every suite, including the regression test (also the regression workflow) |
| `requirements-dev.txt` | Developers and the lint workflow: also the debugger and the linters |

### Settings

Every tester tests the same: the settings are shared and in the repo, so a release tag fixes them
together with the tests.

- **Shared:** what the Oradio must achieve and how the checks behave (limits, waiting times,
  what is switched on) in `tests/test_settings.yaml`, how the log checks judge a line in
  `tests/log_messages.yaml`, and the technical defaults of the framework (I2C bus, RMS, music
  overview) in `oradiotest/real_oradio/config.py`. `python -m oradiotest defaults`
  shows every shared setting. A change is a commit, and from the next release on the acceptance
  test uses it.
- **The tester's own:** only the test wifi, the address of the Oradio, the SSH user and the
  report folder, in `~/.config/oradiotest/tester.json`, outside the repo. The first run asks for
  the test wifi and offers to keep it there. Any other setting in that file is refused.
- **Deviating on purpose:** `--config <file>` changes shared settings for one run, for example to
  try a limit. The report names what differs (`afwijkende_instellingen`), and in a suite that
  requires a release (the acceptance test) SW-01 is then incomplete.

`--host`, `--user` and `--reports` on the command line go over all of these. Regression test
TST-12 guards the split.

### Log messages

How the log checks (LOG-01, LOG-02) judge a line is in `tests/log_messages.yaml`, per pattern
with its reason (TST-35 refuses one without a reason, or a pattern that is there twice):

- `afkeuren`: system messages that reject the run, such as `Undervoltage detected`;
- `systeem`: system messages that are known and harmless, ignored;
- `oradio`: ERROR or CRITICAL lines from `oradio.log` that are not a rejection after all. Any
  other one rejects.

A system message in none of these goes to the tester. The report counts per known pattern how
many lines it ignored (`bekende_meldingen`): a pattern that no longer shows in the reports can go,
and when one turns out not to be harmless, it moves to `afkeuren` and `python -m oradiotest
compare` shows which devices had it.

### Limits from `Main/`

Limits the Oradio itself uses are not in the config but come from `Main/` on the Oradio (over
SSH from `~/Oradio4`), so the test uses the version that is really on it: the led pins (ID-02),
`VOL_MIN`/`VOL_MAX`/`ADC_MIN`/`ADC_MAX` (VOL-01) and `ALS_MIN`/`BACKLIGHT_*` (LGT-01). They are
in the report with the check (`grenzen_uit_main`). When they cannot be read, the check is
incomplete. TST-21 guards that the names keep existing in `Main/`.

### Approved versions

A release tag (`vX.Y.Z`) is the approval of a version; there is no separate
list. The acceptance test runs from the tag of the release: check out that tag without local
changes (`git checkout v4.0.0`) and start it there. SW-01 then passes only when the Oradio runs
exactly that release (`Release 'v4.0.0'` in `/var/log/oradio_sw_version.log`, not a branch and no
commits after the tag) and the tests come from the same tag. The Oradio not on a release is
rejected; tests from another tag or with local changes make SW-01 incomplete. The functional test
requires no approval: it also verifies a fresh build of main. It records the version and the
commit of the software on the Oradio, with a remark when the tests come from another commit.

## Self tests

The tooling has regression tests of its own, so a bug in it cannot wrongly pass or reject every
device unnoticed. They are in `tests/self_test/`, each with a `TST-` ID in its marker
(`grep -rn 'check("TST-12")' tests/self_test` finds the tests of one); the titles are in
`tests/self_test/titles.yaml`, and the report of the regression test lists every one. Three of
them need more explanation:

TST-23 (`tests/self_test/test_full_run.py`) runs the functional test and the acceptance test all the
way through against a fake Oradio (`tests/self_test/fake_oradio/`: a fake ssh that runs the
commands locally, with the fake `amixer`, `lsblk`, `dd`, `systemctl`, ... of the simulation in
`oradiotest/simulated_oradio/bin/_fake.py`, so both give the same answers), with fixed
answers from the tester. The handover runs as well. It fails when a check becomes incomplete
because of a bug in the script, or when code from the plan did not run. Whether the Oradio is
good is not tested.

TST-24 (`tests/self_test/test_log_messages.py`) guards the log contract (see "The log contract"
above): every message of the contract is written by its file in `Main/` at its level, and a message
a test waits for is at INFO or WARNING; every `log` of a step in the catalogue is a message of the
contract, and every message of the contract is used; the place of the log, the old files and the
form of a line are as `constants.env`, the logrotate settings and `Main/log_service.py` have them.
For the USB steps it also runs the state machine of `Main/oradio_control.py` (with the harness of
`tests/unit/test_state_machine_race.py`), because which state is logged cannot be seen in the code
alone. A message that is passed on as the value of another log line (a button press in
`Send TouchButton message: %s`) can be checked for its text only, not for its file.

TST-25 (same file) guards that a step with `herstart` reads only the log of the new boot:
everything after the last `STARTUP imports done`, regardless of the clock of the Oradio.

## Lint

The workflow `check-lint-and-deprecated.yml` lints the test library with the settings in
`pyproject.toml` (ruff, mypy) and `.pylintrc` (pylint), both in the root of the repo, so a local
run from there gives the same result:

```
ruff check oradiotest tests/real_oradio tests/self_test tests/simulated_oradio
mypy oradiotest tests/real_oradio tests/self_test tests/simulated_oradio
PYTHONPATH=Main pylint oradiotest tests/real_oradio
PYTHONPATH=.:Main pylint tests/self_test tests/simulated_oradio --disable=C0116,W0621,R0913,R0917
pycodestyle --select=E127,E128 oradiotest tests/real_oradio tests/self_test tests/simulated_oradio
shellcheck -s bash oradiotest/real_oradio/on_oradio/*.sh
```

For the tests of the tests pylint leaves out what pytest asks for: test functions whose name says
what they test (C0116), fixtures passed in under their own name (W0621) and parametrized tests
with many arguments (R0913, R0917). `ruff check --fix` and
`autopep8 --in-place --select=E127,E128 <file>` fix most findings.
