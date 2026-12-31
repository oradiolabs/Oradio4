# tests/catalogue/

What the Oradio must do: one YAML file per check. Every file is an agreement about the Oradio,
with the suites in which it is tested and how. The acceptance test and the functional test read this
folder to decide what they run and in which order; the regression test uses it for the titles and
to guard the link with the code (TST-03).

The catalogue is in Dutch, field names included, like the reports and the questions to the tester.
Comments in a YAML file are in English, like every comment in the repo.

Checks of the test library itself (`TST-…`) are not here; they exist only as a test in
`tests/self_test/`.

## A new check in five steps

1. Look whether a check already does (almost) the same. If so: extend it.
2. Choose an ID: an existing prefix (see below) with the next free number. When the check comes
   from the Excel files, use the ID from Excel.
3. Copy one of the templates below to `<ID>.yaml` in this folder.
4. Fill it in, and choose how the check is tested: steps on a real Oradio, code in the acceptance
   test, a test against the simulation, or a combination.
5. Run the regression test (`python -m oradiotest run --suite regression`). TST-01 and TST-03
   report a wrong field, a missing test or a wrong link.

## Template: steps on a real Oradio

For behaviour a tester goes through with the Oradio (and possibly a phone). The test itself
checks what shows in the log; the tester judges what they hear and see.

```yaml
id: USB-09
titel: Korte titel, zoals hij in het rapport komt
herkomst: "VS Oradio.xlsm (TC USB Disk)"   # optional: test plan, script or issue it comes from
verwacht: >-
  Wat er moet gebeuren, in één of twee zinnen: de afspraak die de stappen samen controleren.

suites: [functional]                # functional and/or acceptance
volgorde: 200                        # 200 = after the code of the acceptance test,
                                     # 900+ = at the end (restarts the Oradio or swaps the stick)

voorwaarde: Wat er klaar moet staan voordat de eerste stap begint
testdata: usb/naam-van-testdata      # optional
stappen:
  - doe: Wat de tester doet.
    verwacht: Wat er dan moet gebeuren (wat de tester ziet en hoort).
    log: "→ StateUSBAbsent"          # optional: message(s) that must appear in oradio.log
    binnen: 20                       # optional: seconds for 'log' (default 20)
    vraag: Klopt wat je ziet en hoort?   # optional: own question instead of "Klopt dit?"
  - doe: Een stap die de test zelf op de Oradio uitvoert.
    verwacht: Wat het commando moet laten zien.
    actie: cat /var/log/oradio_sw_version.log   # optional: shell command on the Oradio
    uitvoer: "{softwareversie}"                 # optional: text that must be in the output
```

## Template: code on a real Oradio

For what needs calculation, repetition or waiting for a state. The code is a method in
`tests/real_oradio/<subject>.py` (in the class of that file) and records the outcome with
`self.record_outcome(OUTCOME_..., …)`, with the name as a constant at the top of the file
(regression test TST-03 refuses a name written in the call itself). A new subject is a new file
with a class.

```python
# tests/real_oradio/system.py
from oradiotest.report import PASSED, REJECTED
from oradiotest.real_oradio.check import Check

# The outcomes this file records: the field uitslag of its checks in tests/catalogue/
OUTCOME_UNDERVOLTAGE = "Naam van de uitslag"


class System(Check):
    def check_name(self):
        _, out = self.r("vcgencmd get_throttled", 5)    # command on the Oradio: (code, output)
        if out.strip().endswith("0x0"):
            self.record_outcome(OUTCOME_UNDERVOLTAGE, PASSED, throttled=out.strip())
        else:
            self.record_outcome(OUTCOME_UNDERVOLTAGE, REJECTED, reason=f"onderspanning: {out.strip()}")
```

```yaml
id: PWR-02
titel: Korte titel, zoals hij in het rapport komt
verwacht: >-
  Wat er moet gebeuren, in één of twee zinnen. Noem waar de grens vandaan komt als die uit
  Main/ op de Oradio komt.

suites: [acceptance, functional]
volgorde: 33

uitvoering: tests/real_oradio/system.py::check_name   # checks with the same method share it
uitslag: Naam van de uitslag         # exactly the text of the OUTCOME_ constant
```

## Template: test against the simulation

For behaviour that can be tested without hardware. The test is in `tests/simulated_oradio/` and has
`@pytest.mark.check("<ID>")`, without a title.

```yaml
id: BTN-03
titel: Korte titel, zoals hij in het rapport komt
verwacht: >-
  Wat er moet gebeuren, in één of twee zinnen.

suites: [regression]

uitvoering: tests/simulated_oradio/test_buttons_and_leds.py::test_name
```

## Combinations

One check, one agreement, tested in more ways: list all suites and every `uitvoering`.

```yaml
uitvoering:
  - tests/simulated_oradio/test_volume.py::test_knob_sets_volume   # regression test
  - tests/real_oradio/volume.py::check_volume                    # on the Oradio
```

Or `uitvoering` for the regression test with `stappen` for a real Oradio (like WEB-10 and WEB-12).

## Layout

Every file has the same layout: three blocks, separated by one blank line, with the fields in
this order. A field that does not apply is left out; the order of the others stays the same.
TST-01 checks the layout.

| Block | Fields | Content |
|---|---|---|
| What | `id`, `titel`, `herkomst`, `verwacht` | The agreement: what the Oradio must do, and where it comes from |
| Where | `suites`, `volgorde` | In which suites it is tested, and when on the Oradio |
| How | `uitvoering`, `uitslag`, `na_geslaagde_test`, `voorwaarde`, `testdata`, `stappen` | The code, or the steps a tester goes through |

A comment above `id` is for the file as a whole; a comment above or after a field belongs to it.

## Fields

| Field | Required | Meaning |
|---|---|---|
| `id` | yes | Equal to the file name without `.yaml` |
| `titel` | yes | Short; this is how the check appears in the report and the Excel export |
| `herkomst` | no | Where the check comes from: the test script or test plan it was taken from, or "nieuw voor de Oradio4". Not in comments: the history of a check belongs here |
| `verwacht` | yes | What must happen, in one or two sentences; with `stappen`, what the steps check together |
| `suites` | yes | One or more suites from `oradiotest/suites.py`: `regression`, `functional`, `acceptance` |
| `volgorde` | with a suite on a real Oradio | Order on the Oradio (see Order); a check only in regression has none |
| `uitvoering` | with regression, or with code on the Oradio | A test `tests/simulated_oradio/…py::function`, a method `tests/real_oradio/…py::method`, or a list. The framework itself records CON-01, ID-01, ID-02, CON-02 and RUN-01; those point to `oradiotest/real_oradio/` |
| `uitslag` | with code on the Oradio | The name under which the code records the outcome: `record_outcome(...)`. For example `Volume`. Not to be confused with `stappen`, the steps a tester goes through |
| `na_geslaagde_test` | no | `true`: the code runs only after a test that passed completely (the handover, HND-01 to 05); every check of that code has it |
| `voorwaarde`, `testdata` | no | With steps: what must be ready |
| `stappen` | or `uitvoering` with code on the Oradio, with functional/acceptance | See below |

Fields of a step: `doe` and `verwacht` (required), `vraag`, `log`, `binnen`, `herstart`, `actie`,
and `uitvoer`. `log` is one message or a list, each a message of the log contract
(`oradiotest/log_contract.py`, filled in or not: `→ StatePlay` is `→ {state}`); they must appear in oradio.log within `binnen`
seconds (default 20), anywhere in a line and without telling capitals from lower case, the same
rule as for the log patterns in the config (`oradiotest/patterns.py`). `actie` must end with code 0, and its output must contain `uitvoer` when
given. A step with `log` or `actie` and without `vraag` is judged by the test itself; without
either, or with `vraag` as well, the test asks the tester ("Klopt dit?" or the step's own `vraag`). The tester
can answer h (herhaal) to do the whole step again, with its `herstart`, `actie` and `log`; only
the last try counts.

When the power goes off and on again in a step, add `herstart: true`. The test then asks for no
Enter, but sees by itself when the Oradio has started again (a new boot ID, at most 180 s). `log`
then looks only at the log of that new boot, also when the clock of the Oradio still lags after
the power cut. See USB-02 to USB-05.

```yaml
  - doe: |
      Haal de voeding los, vervang de stick en sluit de voeding weer aan.
      De test ziet zelf wanneer de Oradio weer is opgestart; Enter is niet nodig.
    verwacht: Aankondiging dat de USB-stick ontbreekt; de Stop-led knippert.
    herstart: true
    log: "blocked (USB absent)"
    binnen: 60                       # seconds for 'log', after the restart
```

In all texts, `{serienummer}`, `{softwareversie}` and `{testwifi}` are filled in. Unknown fields
are refused. In YAML, a `#` after a space starts a comment: put such a text in quotes.

## Rules

The link between the catalogue and the code, guarded by regression test TST-03:

- **A check of the Oradio has a YAML file.** The regression test uses only the ID:
  `@pytest.mark.check("VOL-01")`; the title comes from the YAML.
- **A check of the test library itself** has an ID starting with `TST-`, no YAML, and lives in
  `tests/self_test/`. Its marker has only the ID, `@pytest.mark.check("TST-04")`; the title is in
  `tests/self_test/titles.yaml`.
- A suite on the simulation (`regression`) in suites goes with a pytest test in `uitvoering`, and
  that test has the marker with the same ID. Forget a YAML or mistype an ID, and the regression
  test turns red.
- A suite on a real Oradio (`functional`, `acceptance`) in suites needs `stappen` or code on
  the Oradio.
- Every `uitvoering` in `tests/real_oradio/` or `oradiotest/real_oradio/` exists: the file, with the
  method in a class.
- Every outcome the code in those two folders records belongs to a check (its `uitslag`), and the
  other way round.
- The order on the Oradio is `volgorde`, nothing else. A starting point from the catalogue in
  `tests/real_oradio/` is named `check_<subject>` (`check_volume`); helper methods are not.
- The READMEs that explain how to add a test (`tests/README.md`, this file and
  `oradiotest/README.md`) stay true: every relative link leads to a file and heading, every path
  between backquotes exists, every check ID outside an example exists, and the tables in
  `tests/README.md` name every folder in `tests/` and every suite of `oradiotest/suites.py`.

Unit tests in `tests/unit/` are outside these rules; they go into the report per file as
UNIT-<module>.

## Prefixes

| Prefix | Subject |
|---|---|
| CON, ID, SW, SYS, NET, RUN | Connection, identity, software, system, network, the run |
| FRS, PWR, SVC, STO, LOG | Fresh start, power, services, storage, logs |
| STK | The stick as hardware (acceptance test) |
| USB | Behaviour with the stick (from Excel) |
| BTN, LED, VOL, SPK, LGT | Buttons, leds, volume, speakers, light sensor |
| WEB, RMS | Web interface, RMS |
| HND | Handover (acceptance test only) |
| PS, POW, AFB, WiFi, REC | Still to be converted from Excel: presets, on/off, sound, wifi, crash |

## Order

| Order (`volgorde`) | What |
|---|---|
| 0 | While choosing the Oradio, and the run itself (CON, ID-01, ID-02, RUN) |
| 10–110 | The code of the acceptance test, in tens |
| 200 | Checks with steps that need no particular moment |
| 900–949 | Checks that restart the Oradio or swap the stick; the last one puts the original stick back |
| 950 | Logs and system after the test (LOG-02, LOG-03, SYS-01): after all other checks, so they also judge what happened during the checks with steps |
| 990 | The handover (HND-01 to 05, acceptance test only): last of all, after a test that passed completely |
