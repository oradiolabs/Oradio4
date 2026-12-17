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
@summary:       What the test derives from the Oradio4 code.

    The tests on a real Oradio test against the values the Oradio itself uses: the led pins, the range of
    the volume knob and the limits of the light sensor and the backlight. They are read from the
    source code, without importing the modules (those need RPi.GPIO and smbus2):
      - on the Oradio itself, from ~/Oradio4 (read_sources_sh + values_from_main), so the test
        uses the version that is really on it;
      - or from this checkout (from_checkout), for the regression test and as a fallback.
    Regression test TST-21 checks that the names below exist in Main/.

    The SSH connection itself, and finding and blinking the Oradios, are in oradiotest/real_oradio/;
    the checks are in tests/real_oradio/.
"""

import ast
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

# Files (relative to the Oradio4 folder) and the constants the test uses from them
SOURCES = ("Main/gpio_service.py", "Main/volume_control.py", "Main/backlight_service.py", "constants.env")
VOLUME = ("ADC_MIN", "ADC_MAX", "VOL_MIN", "VOL_MAX")                 # Main/volume_control.py
LIGHT = ("ALS_MIN", "BACKLIGHT_MIN", "BACKLIGHT_MAX", "BACKLIGHT_OFF")  # Main/backlight_service.py
SEPARATOR = "=====FILE "


def read_sources_sh(files=SOURCES) -> str:
    """Shell for on the Oradio: every file from ~/Oradio4 after a separator line."""
    return "".join(f'echo "{SEPARATOR}{b}"; cat ~/Oradio4/{b} 2>/dev/null; echo; ' for b in files) + "true"


def split_sources(output: str) -> dict[str, str]:
    """The output of read_sources_sh back to {file: content}; missing files are empty."""
    sources: dict[str, str] = {}
    for part in output.split(SEPARATOR)[1:]:
        name, _, content = part.partition("\n")
        sources[name.strip()] = content
    return sources


def constants(source: str, names) -> dict:
    """Values of module-level constants (NAME = 12, NAME: int = 12, NAME = "50%")."""
    found = {}
    for node in ast.parse(source).body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
        elif isinstance(node, ast.AnnAssign):
            target = node.target
        else:
            continue
        if isinstance(target, ast.Name) and target.id in names and isinstance(node.value, ast.Constant):
            found[target.id] = node.value.value
    return found


def env_values(text: str) -> dict[str, str]:
    """The NAME=value lines of a file such as constants.env, without comments, spaces and quotes."""
    env = {}
    for line in text.splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, value = line.split("=", 1)
            env[key.strip()] = value.strip().strip('"')
    return env


def led_pins_from_source(gpio_source: str, env_text: str) -> list[int]:
    """The pins of LEDS in gpio_service.py; LED_STOP_PIN comes from constants.env, as in the Oradio code."""
    env = env_values(env_text)
    for node in ast.walk(ast.parse(gpio_source)):
        if (isinstance(node, ast.AnnAssign) and getattr(node.target, "id", "") == "LEDS"
                and isinstance(node.value, ast.Dict)):
            pins = []
            for value in node.value.values:
                if isinstance(value, ast.Constant) and isinstance(value.value, (int, str)):
                    pins.append(int(value.value))
                elif isinstance(value, ast.Name) and value.id in env:
                    pins.append(int(env[value.id]))
            return pins
    raise ValueError("LEDS niet gevonden in Main/gpio_service.py")


def values_from_main(sources: dict[str, str]) -> dict:
    """
    {"led_pins": [...], "volume": {ADC_MIN, ADC_MAX, VOL_MIN %, VOL_MAX %}, "licht": {...}}
    from the source files ("licht" is a report key). ValueError if a file or constant is missing.
    """
    missing = [b for b in SOURCES if not sources.get(b, "").strip()]
    if missing:
        raise ValueError(f"niet gevonden: {', '.join(missing)}")
    volume = constants(sources["Main/volume_control.py"], VOLUME)
    light = constants(sources["Main/backlight_service.py"], LIGHT)
    not_found = [n for n in VOLUME if n not in volume] + [n for n in LIGHT if n not in light]
    if not_found:
        raise ValueError(f"constante(n) niet gevonden in Main/: {', '.join(not_found)}")
    for name in ("VOL_MIN", "VOL_MAX"):  # "50%" -> 50
        volume[name] = float(str(volume[name]).rstrip("%"))
    return {"led_pins": led_pins_from_source(sources["Main/gpio_service.py"], sources["constants.env"]),
            "volume": volume, "licht": light}


def from_checkout() -> dict:
    """The same values from this checkout."""
    return values_from_main({b: (REPO / b).read_text(encoding="utf-8") for b in SOURCES})


def led_pins() -> list[int]:
    """The led pins from this checkout (fallback when they cannot be read on the Oradio)."""
    return from_checkout()["led_pins"]


def mixer_range(volume: dict, mixer_max: int) -> tuple[int, int]:
    """VOL_MIN and VOL_MAX (percent) as raw mixer values, with the maximum amixer reports."""
    return round(volume["VOL_MIN"] / 100 * mixer_max), round(volume["VOL_MAX"] / 100 * mixer_max)
