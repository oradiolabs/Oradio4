#!/usr/bin/env python3
"""
  ####   #####     ##    #####      #     ####
 #    #  #    #   #  #   #    #     #    #    #
 #    #  #    #  #    #  #    #     #    #    #
 #    #  #####   ######  #    #     #    #    #
 #    #  #   #   #    #  #    #     #    #    #
  ####   #    #  #    #  #####      #     ####


Created on December 11, 2026
@author:        Henk Stevens & Olaf Mastenbroek & Onno Janssen
@copyright:     Copyright 2026, Oradio Stichting
@license:       GNU General Public License (GPL)
@organization:  Oradio Stichting
@version:       1
@email:         oradioinfo@stichtingoradio.nl
@status:        Development
@summary:       Self tests of choosing the Oradio (ID-01, ID-02): which devices qualify, blinking their
    LEDs, and which host names go to the lookup via Windows.
"""


import pytest
from fake_check import REPO, make_check

from oradiotest import device
from oradiotest.real_oradio.connection import (
    PROBE_SH,
    blink_script,
    sort_probes,
)
from oradiotest.report import PASSED

# ---------- Choosing the Oradio (ID-01, ID-02) ----------


def probe(oradio="Oradio4", series="47b1a5c3", pinctrl="ja", sources: dict | None = None) -> str:
    """Output of PROBE_SH: key=value, then the source files of the Oradio."""
    header = (f"ORADIO4={'ja' if oradio == 'Oradio4' else 'nee'}\nORADIO_DIRS={oradio}\nSERIAL={series}\n"
              f"HOSTNAME=oradio\nPINCTRL={pinctrl}\n")
    return header + "".join(f"{device.SEPARATOR}{name}\n{text}\n" for name, text in (sources or {}).items())


def checkout_sources(**replace) -> dict:
    sources = {b: (REPO / b).read_text(encoding="utf-8") for b in ("Main/gpio_service.py", "constants.env")}
    return {**sources, **replace}


@pytest.mark.check("TST-10")
def test_choose_oradio():
    oradio4s, others, failed = sort_probes([
        ("oradio.local", "192.168.1.20", "via Windows", 0, probe(sources=checkout_sources(
            **{"constants.env": "LED_STOP_PIN=8\n"}))),  # another Stop pin on this Oradio
        ("oradio-2.local", "192.168.1.21", "via Windows", 0, probe("Oradio3", "1234abcd")),
        ("oradio-3.local", "192.168.1.22", "via Windows", 0, probe(series="47b1a5c3")),  # same device
        ("oradio-4.local", "192.168.1.23", "via Windows", 255, "Permission denied (publickey,password)."),
        ("oradio-5.local", "192.168.1.24", "via Windows", 0, probe(series="99887766", pinctrl="nee")),
    ])
    assert [(o["ip"], o["knipperen"]) for o in oradio4s] == [("192.168.1.20", True), ("192.168.1.24", False)]
    # Every Oradio blinks with the pins of its own software; unreadable = those of the checkout
    assert 8 in oradio4s[0]["led_pins"] and oradio4s[0]["led_pins_bron"] == "Oradio"
    assert oradio4s[1]["led_pins"] == device.led_pins() and oradio4s[1]["led_pins_bron"].startswith("checkout")
    assert [a["resultaat"] for a in others] == ["geen Oradio4 (Oradio3)", "zelfde Oradio4 als oradio.local (192.168.1.20)"]
    assert failed[0]["resultaat"].startswith("SSH mislukt: Permission denied")


@pytest.mark.check("TST-10")
def test_record_choice():
    # ID-01 is recorded when choosing: only an Oradio4 can be chosen, so identity does not check it again
    [chosen], _, _ = sort_probes([("oradio.local", "192.168.1.20", "via Windows", 0, probe())])
    check = make_check()
    check.ctx.run_data["zoeken"] = {}
    check.choosing.record_choice(chosen)
    assert check.ctx.outcomes["Verbinding"]["status"] == PASSED
    assert check.ctx.outcomes["Oradio4"]["status"] == PASSED and check.ctx.outcomes["Oradio4"]["hostnaam"] == "oradio"


@pytest.mark.check("TST-11")
def test_blink_right_pins():
    pins = device.led_pins()
    assert len(pins) == 5
    blink = blink_script("/tmp/oradiotest_blink_stop_1234abcd", pins)
    assert f"\nP={','.join(map(str, pins))}\n" in blink
    assert "cat ~/Oradio4/Main/gpio_service.py" in PROBE_SH
    # A stop file of its own per blink, and the script does not remove it before blinking
    assert blink.startswith("F=/tmp/oradiotest_blink_stop_1234abcd\n")
    assert blink.index('rm -f "$F"') > blink.index("done")


@pytest.mark.check("TST-33")
@pytest.mark.parametrize("host, via_windows", [
    ("oradio.local", True),
    ("oradio-2.local", True),
    ("oradio.example.com", False),         # not .local: the own resolver suffices
    ("x'); Start-Process calc; ('.local", False),
    ("-n.local", False),                   # would be an option of ping.exe
    ("oradio .local", False),
    ("oradio..local", False),
])
def test_only_plain_names_via_windows(monkeypatch, host, via_windows):
    """A name goes into the PowerShell command and to ping.exe only when it is a plain host name;
    any other name is looked up by the own resolver, which runs no command."""
    from oradiotest.real_oradio import connection  # pylint: disable=import-outside-toplevel
    monkeypatch.setattr(connection, "_on_wsl", lambda: True)
    lookup = connection._Lookup(host)  # pylint: disable=protected-access
    methods = [func.__name__ for func, _ in lookup.methods()]
    assert ("via_windows" in methods) == via_windows
    assert ("via_windows_ping" in methods) == via_windows
    assert methods[-1] == "via_system"
