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
@summary:       Regression test: buttons and leds through the fake RPi.GPIO.

    The real GPIOService and TouchButtons run; only RPi.GPIO is replaced.
"""

import time

import pytest

# Import only after the oradiotest plugin has loaded (simulation active)
from constants import BUTTON_LONG_PRESS, BUTTON_PLAY, BUTTON_SHORT_PRESS
from gpio_service import BUTTONS, LEDS, GPIOService
from touch_buttons import DEBOUNCE_SECONDS, LONG_PRESS_DURATION, TouchButtons


@pytest.fixture(scope="module")
def buttons(gpio):  # pylint: disable=unused-argument
    """One TouchButtons for all tests in this file (it is a singleton)."""
    return TouchButtons()


# Technical: tests GPIOService itself; which led belongs to which state is functional (PS-, SMOKE-)
@pytest.mark.check("LED-01")
@pytest.mark.parametrize("led", list(LEDS))
def test_led_on_off(gpio, led):
    service = GPIOService()
    pin = LEDS[led]

    service.set_led_on(led)
    assert gpio.level(pin) == gpio.LOW, f"{led} (pin {pin}) hoort LOW te zijn als hij aan is"
    assert service.get_led_state(led) is True

    service.set_led_off(led)
    assert gpio.level(pin) == gpio.HIGH, f"{led} (pin {pin}) hoort HIGH te zijn als hij uit is"
    assert service.get_led_state(led) is False


@pytest.mark.check("BTN-01")
@pytest.mark.parametrize("button", list(BUTTONS))
def test_button_short(gpio, buttons, probe, commands, button):  # pylint: disable=unused-argument
    pin = BUTTONS[button]
    time.sleep(DEBOUNCE_SECONDS + 0.05)

    gpio.press(pin)
    gpio.release(pin)

    assert probe.command(BUTTON_SHORT_PRESS + button), f"Geen '{BUTTON_SHORT_PRESS}{button}' op de bus"
    deadline = time.monotonic() + 2   # aplay is started in the background
    while not any("click.wav" in " ".join(c["args"]).lower() for c in commands("aplay")):
        assert time.monotonic() < deadline, "Geen klikgeluid via aplay"
        time.sleep(0.05)


# Only the message of a long press on Play is tested here; that it starts the captive portal is
# WEB-01, on a real Oradio
@pytest.mark.check("BTN-02")
def test_play_long(gpio, buttons, probe):  # pylint: disable=unused-argument
    # Takes LONG_PRESS_DURATION seconds of real time
    pin = BUTTONS[BUTTON_PLAY]
    time.sleep(DEBOUNCE_SECONDS + 0.05)

    gpio.press(pin)
    message = probe.command(BUTTON_LONG_PRESS + BUTTON_PLAY, timeout=LONG_PRESS_DURATION + 2)
    gpio.release(pin)

    assert message, f"Geen '{BUTTON_LONG_PRESS}{BUTTON_PLAY}' binnen {LONG_PRESS_DURATION + 2} s"
