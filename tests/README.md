# tests/

All tests of the Oradio4. The folders are arranged by what they hold; a suite is a selection
from them. The tooling that runs the tests is in `oradiotest/` (see `oradiotest/README.md`).

| Folder | Scope | Form | Runs in |
|---|---|---|---|
| `catalogue/` | **What the Oradio must do.** One YAML file per check of the Oradio: ID, title, suites, what must happen, and how it is tested (`uitvoering` or `stappen`). This is the agreement, in Dutch. Templates and fields: `catalogue/README.md`. | YAML | Regression test, functional test, acceptance test (field `suites`) |
| `simulated_oradio/` | **Checks from the catalogue, tested against the simulated Oradio:** the real code from `Main/` with fake hardware (GPIO, I2C, system commands) and Playwright for the web interface. Every test has `@pytest.mark.check("<ID>")` and is listed under `uitvoering` in `catalogue/<ID>.yaml`. | pytest | Regression test |
| `real_oradio/` | **Checks from the catalogue as code on a real Oradio:** what needs calculation, repetition or waiting (read test, volume knob, logs). One file per subject with a class; the method is listed under `uitvoering` in `catalogue/<ID>.yaml`. The framework (connection, questions, report) is in `oradiotest/real_oradio/`. | Python, over SSH | Functional test, acceptance test (field `suites`) |
| `self_test/` | **Checks of `oradiotest` itself:** the catalogue and its link with the code (TST-03), the decision logic of the acceptance test, carrying out steps, the report, and a full run against a fake Oradio (TST-23: a fake ssh and stick in `self_test/fake_oradio/`, with the fake commands of the simulation). IDs start with `TST-`, without a YAML file. | pytest | Regression test |
| `unit/` | **Unit tests per module from `Main/`.** Every file runs in a process of its own (they put stubs in `sys.modules`) and goes into the report as `UNIT-<module>`. | pytest | Regression test |

## The suites

The suites and what makes each one different are in `oradiotest/suites.py`; a new suite is one
line there (see "A new suite" in `oradiotest/README.md`).

| Suite | What runs | When | Start |
|---|---|---|---|
| Regression test (`regressie`) | `simulated_oradio/`, `self_test/` and `unit/` | On every PR, on every push to main and by hand (GitHub Actions) | `python -m oradiotest run --suite regressie` |
| Functional test (`functioneel`) | The checks from `catalogue/` with `functioneel` in `suites`, on a real Oradio | After a merge on main (verification), or by the author before the PR | `python -m oradiotest run --suite functioneel --host <ip>` |
| Acceptance test (`eindcontrole`) | The checks from `catalogue/` with `eindcontrole` in `suites`, on a real Oradio | Per device produced, from a checkout of the release tag | `python -m oradiotest run --suite eindcontrole --host <ip>` |

## Where does a new test go?

- **Behaviour of the Oradio** → always a check in `catalogue/` first. Test it in the simulation
  with a test in `simulated_oradio/` (put `regressie` in `suites`), on a real Oradio with `stappen` or
  code in `real_oradio/` (put `functioneel` and/or `eindcontrole` in `suites`), or both.
- **A bug or new feature in `oradiotest`** → a `TST-` test in `self_test/`.
- **One module from `Main/` tested on its own, with stubs** → `unit/`.

The rules that link a test to its check are in [`catalogue/README.md`](catalogue/README.md#rules);
regression test TST-03 guards them.

The manual module tests on a real Pi are still in `module_test/` in the root folder. They run in
no suite.
