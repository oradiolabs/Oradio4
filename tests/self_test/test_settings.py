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
@summary:       Self tests of the settings: shared for every tester, the tester's own, and --config as a
    deviation.
"""

import json
import subprocess
import sys
from types import SimpleNamespace

import pytest
from fake_check import REPO

from oradiotest.real_oradio import run as run_module
from oradiotest.real_oradio.config import (
    DEFAULT_CONFIG,
    load_tester_config,
    merge_config,
)

# ---------- Config and step IDs ----------


@pytest.mark.check("TST-12")
def test_tester_config_only_personal(tmp_path):
    """tester.json holds only the tester's own settings: another one would make this tester test
    something else than the others."""
    path = tmp_path / "tester.json"
    assert load_tester_config(path) is None
    path.write_text(json.dumps({"_uitleg": "", "test_wifi_ssid": "Thuis", "host": "oradio-2.local"}), encoding="utf-8")
    assert load_tester_config(path) == {"_uitleg": "", "test_wifi_ssid": "Thuis", "host": "oradio-2.local"}
    path.write_text(json.dumps({"test_wifi_ssid": "Thuis", "usb": {"read_test": False}}), encoding="utf-8")
    with pytest.raises(ValueError, match="niet usb"):
        load_tester_config(path)


@pytest.mark.check("TST-12")
def test_test_settings(tmp_path):
    """The test settings are in tests/test_settings.yaml and repeat no setting of the framework."""
    from oradiotest.real_oradio.config import FRAMEWORK_DEFAULTS, load_test_settings  # pylint: disable=import-outside-toplevel
    settings = load_test_settings()
    assert settings and not set(settings) & set(FRAMEWORK_DEFAULTS)
    assert DEFAULT_CONFIG == {**FRAMEWORK_DEFAULTS, **settings}
    path = tmp_path / "settings.yaml"
    path.write_text("i2c_bus: 2\nsupply_voltage: 12\n", encoding="utf-8")
    with pytest.raises(ValueError, match="i2c_bus is een instelling van het framework"):
        load_test_settings(path)
    path.write_text("- een lijst\n", encoding="utf-8")
    with pytest.raises(ValueError, match="naam: waarde"):
        load_test_settings(path)


@pytest.mark.check("TST-12")
def test_load_config(tmp_path, monkeypatch):
    """Shared settings, the tester's own over them, --config over those, and --host and --user over
    everything; only the shared settings --config changes count as a deviation."""
    personal = tmp_path / "tester.json"
    personal.write_text(json.dumps({"test_wifi_ssid": "Thuis", "host": "oradio-2.local", "report_folder": "mijn"}),
                        encoding="utf-8")
    deviating = tmp_path / "anders.json"
    deviating.write_text(json.dumps({"test_wifi_ssid": "Lab", "usb": {"read_test": False, "read_blocks": 5},
                                     "volume": {"timeout_s": 20}}), encoding="utf-8")
    monkeypatch.setenv("ORADIOTEST_TESTER_CONFIG", str(personal))
    args = SimpleNamespace(config=None, host=None, user=None, reports=None)
    cfg, changed = run_module.load_config(args)
    assert (cfg["test_wifi_ssid"], cfg["host"], cfg["report_folder"], changed) == ("Thuis", "oradio-2.local", "mijn", [])
    args = SimpleNamespace(config=str(deviating), host="192.0.2.7", user="test", reports="elders")
    cfg, changed = run_module.load_config(args)
    assert (cfg["test_wifi_ssid"], cfg["host"], cfg["ssh_user"], cfg["report_folder"]) == ("Lab", "192.0.2.7", "test", "elders")
    assert cfg["usb"]["read_test"] is False and changed == ["usb.read_test"]   # read_blocks and timeout_s: the default


@pytest.mark.check("TST-12")
def test_first_run_asks_test_wifi(tmp_path, monkeypatch):
    """No tester.json: the test wifi is asked, and kept only when the tester says so."""
    path = tmp_path / "sub" / "tester.json"
    monkeypatch.setenv("ORADIOTEST_TESTER_CONFIG", str(path))
    args = SimpleNamespace(config=None, host=None, user=None, reports=None)
    answers = iter(["Werkplaats", "n"])
    monkeypatch.setattr(run_module, "read_line", lambda prompt: next(answers))
    assert run_module.load_config(args)[0]["test_wifi_ssid"] == "Werkplaats" and not path.exists()
    answers = iter(["Werkplaats", "j"])
    assert run_module.load_config(args)[0]["test_wifi_ssid"] == "Werkplaats"
    assert json.loads(path.read_text(encoding="utf-8")) == {"test_wifi_ssid": "Werkplaats"}
    monkeypatch.setattr(run_module, "read_line", lambda prompt: pytest.fail(f"onverwachte vraag: {prompt}"))
    assert run_module.load_config(args)[0]["test_wifi_ssid"] == "Werkplaats"   # kept: not asked again


@pytest.mark.check("TST-12")
def test_defaults_command():
    """'python -m oradiotest defaults' shows exactly the default values, to copy a setting from."""
    out = subprocess.run([sys.executable, "-m", "oradiotest", "defaults"], cwd=REPO, capture_output=True,
                         text=True, timeout=60, check=True).stdout
    assert json.loads(out) == DEFAULT_CONFIG


@pytest.mark.check("TST-12")
def test_config_merge():
    """A block is merged setting by setting; an unknown setting is named and not taken over."""
    cfg, unknown = merge_config(DEFAULT_CONFIG, {"_uitleg": "", "usb": {"read_test": False, "typo": 1},
                                                 "channel_to_speaker": {"1": "r"}, "onbekend": 2})
    assert unknown == ["usb.typo", "onbekend"]
    assert cfg["usb"]["read_test"] is False and cfg["usb"]["read_blocks"] == DEFAULT_CONFIG["usb"]["read_blocks"]
    assert "typo" not in cfg["usb"] and "onbekend" not in cfg
    assert cfg["channel_to_speaker"] == {"1": "r", "2": "r"}
    assert DEFAULT_CONFIG["usb"]["read_test"] is True, "de standaardwaarden blijven ongewijzigd"
