# tests/

All tests of the Oradio4. The folders are arranged by what they hold; a suite is a selection
from them. The tooling that runs the tests is in `oradiotest/` (see `oradiotest/README.md`).

| Folder | Scope | Form | Runs in |
|---|---|---|---|
| `catalogue/` | **What the Oradio must do.** One YAML file per check of the Oradio: ID, title, suites, what must happen, and how it is tested (`uitvoering` or `stappen`). This is the agreement, in Dutch. Templates and fields: `catalogue/README.md`. | YAML | Regression test, functional test, acceptance test (field `suites`) |
| `simulated_oradio/` | **Checks from the catalogue, tested against the simulated Oradio:** the real code from `Main/` with fake hardware (GPIO, I2C, system commands) and Playwright for the web interface. Every test has `@pytest.mark.check("<ID>")` and is listed under `uitvoering` in `catalogue/<ID>.yaml`. | pytest | Regression test |
| `real_oradio/` | **Checks from the catalogue as code on a real Oradio:** what needs calculation, repetition or waiting (read test, volume knob, logs). One file per subject with a class; the method is listed under `uitvoering` in `catalogue/<ID>.yaml`. The framework (connection, questions, report) is in `oradiotest/real_oradio/`. | Python, over SSH | Functional test, acceptance test (field `suites`) |
| `self_test/` | **Checks of `oradiotest` itself:** the catalogue and its link with the code (TST-03), the READMEs against the code (TST-36), how the checks on a real Oradio judge (one file per subject), the settings, carrying out steps, the report, and a full run against a fake Oradio (TST-23: a fake ssh and stick in `self_test/fake_oradio/`, with the fake commands of the simulation). IDs start with `TST-`, without a YAML file. | pytest | Regression test |
| `test_settings.yaml` (file) | **The test settings:** what the Oradio must achieve and how the checks on a real Oradio behave (limits, waiting times, what is switched on), the same for every tester. | YAML | Functional test, acceptance test |
| `log_messages.yaml` (file) | **How the log checks judge a line:** the patterns that reject and the known messages they ignore, each with its reason. | YAML | Functional test, acceptance test |
| `unit/` | **Unit tests per module from `Main/`.** Every file runs in a process of its own (they put stubs in `sys.modules`) and goes into the report as `UNIT-<module>`. | pytest | Regression test |

## The suites

The suites and what makes each one different are in `oradiotest/suites.py`. A new suite is one
line there and a row here (see "A new suite" in
[`oradiotest/README.md`](../oradiotest/README.md#a-new-suite)).

| Suite | What runs | When | Start |
|---|---|---|---|
| Regression test (`regression`) | `simulated_oradio/`, `self_test/` and `unit/` | On every PR, on every push to main and by hand (GitHub Actions) | `python -m oradiotest run --suite regression` |
| Functional test (`functional`) | The checks from `catalogue/` with `functional` in `suites`, on a real Oradio | After a merge on main (verification), or by the author before the PR | `python -m oradiotest run --suite functional --host <ip>` |
| Acceptance test (`acceptance`) | The checks from `catalogue/` with `acceptance` in `suites`, on a real Oradio | Per device produced, from a checkout of the release tag | `python -m oradiotest run --suite acceptance --host <ip>` |

## Adding a test

First choose what the test is about; that decides the folder.

| The test is about | Folder | ID |
|---|---|---|
| Behaviour of the Oradio | A check in `catalogue/`, tested in `simulated_oradio/`, with `stappen`, and/or in `real_oradio/` | The prefix of the subject with the next free number |
| A bug or a new feature in `oradiotest` | `self_test/` | `TST-`, the next free number |
| One module from `Main/` on its own, with stubs | `unit/` | None: the report names it `UNIT-<module>` |

### A check of the Oradio

1. Add `catalogue/<ID>.yaml`, following "A new check in five steps" in
   [`catalogue/README.md`](catalogue/README.md#a-new-check-in-five-steps). The template you copy
   decides how the check is tested; a check can be tested in more ways.
2. Then, per way of testing:
   - **Steps on a real Oradio:** the YAML is all; `stappen` holds what the tester does and what
     the log must show.
   - **Against the simulation:** a test function in `simulated_oradio/test_<subject>.py` with
     `@pytest.mark.check("<ID>")`, named under `uitvoering`, and `regression` in `suites`. The
     fixtures `gpio`, `i2c`, `commands` and `probe` give the fake hardware (see "A regression
     test" in [`oradiotest/README.md`](../oradiotest/README.md#a-regression-test)).
   - **Code on a real Oradio:** a method `check_<subject>` in the class of
     `real_oradio/<subject>.py` (a new subject is a new file with one class that inherits from
     `Check`), named under `uitvoering`. It records its result with an `OUTCOME_` constant equal
     to `uitslag` in the YAML, and uses only the helpers of `Check` and `self.findings` (see
     [`oradiotest/README.md`](../oradiotest/README.md#code-on-a-real-oradio-testsreal_oradio)).
     A command on the Oradio that the fake Oradio of TST-23 does not know yet gets a fake in
     `oradiotest/simulated_oradio/bin/`.

### A test of `oradiotest` itself

A test function in `self_test/test_<subject>.py` with `@pytest.mark.check("TST-<nn>")`, and its
title in `self_test/titles.yaml`. Several tests may share one `TST-` ID; the report counts them
under that ID.

### A unit test

A file `unit/test_<module>.py`. It runs in a process of its own, so it may put stubs in
`sys.modules`, and needs no marker or ID.

### Then

Run the regression test: `python -m oradiotest run --suite regression`. TST-01 and TST-03 report a
wrong field, a missing test, a wrong link between catalogue and code, and a path, link or ID in
this README that no longer exists. The rules are in [`catalogue/README.md`](catalogue/README.md#rules).

The manual module tests on a real Pi are still in `module_test/` in the root folder. They run in
no suite.
