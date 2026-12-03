"""
Regressie: knoppen en leds via de nep-RPi.GPIO.

De echte GPIOService en TouchButtons draaien; alleen RPi.GPIO is vervangen.
"""

import time

import pytest

# Pas na het laden van het oradiotest-plugin te importeren (simulatie actief)
from gpio_service import GPIOService, LEDS, BUTTONS
from touch_buttons import TouchButtons, DEBOUNCE_SECONDS, LONG_PRESS_DURATION
from constants import BUTTON_SHORT_PRESS, BUTTON_LONG_PRESS, BUTTON_PLAY


@pytest.fixture(scope="module")
def knoppen(gpio):  # pylint: disable=unused-argument
    """Eén TouchButtons voor alle tests in dit bestand (het is een singleton)."""
    return TouchButtons()


# Technisch: test GPIOService zelf; welke led bij welke toestand hoort, is functioneel (PS-, SMOKE-)
@pytest.mark.check("LED-01", "GPIOService zet elke led aan en uit", technisch=True)
@pytest.mark.parametrize("led", list(LEDS))
def test_led_aan_uit(gpio, led):
    service = GPIOService()
    pin = LEDS[led]

    service.set_led_on(led)
    assert gpio.niveau(pin) == gpio.LOW, f"{led} (pin {pin}) hoort LOW te zijn als hij aan is"
    assert service.get_led_state(led) is True

    service.set_led_off(led)
    assert gpio.niveau(pin) == gpio.HIGH, f"{led} (pin {pin}) hoort HIGH te zijn als hij uit is"
    assert service.get_led_state(led) is False


@pytest.mark.check("BTN-01", "Elke knop geeft bij kort drukken een bericht en een klik")
@pytest.mark.parametrize("knop", list(BUTTONS))
def test_knop_kort(gpio, knoppen, sonde, commandos, knop):  # pylint: disable=unused-argument
    pin = BUTTONS[knop]
    time.sleep(DEBOUNCE_SECONDS + 0.05)

    gpio.druk(pin)
    gpio.los(pin)

    assert sonde.command(BUTTON_SHORT_PRESS + knop), f"Geen '{BUTTON_SHORT_PRESS}{knop}' op de bus"
    time.sleep(0.2)   # aplay wordt in de achtergrond gestart
    assert any("click.wav" in " ".join(c["args"]).lower() for c in commandos("aplay")), "Geen klikgeluid via aplay"


# Technisch zolang alleen het bericht getest wordt; met een Oradio die je kunt starten
# (bouwblok 1) wordt dit WEB-01: lang Play start het captive portal
@pytest.mark.check("BTN-02", "Play lang ingedrukt geeft een long-press-bericht", technisch=True)
def test_play_lang(gpio, knoppen, sonde):  # pylint: disable=unused-argument
    # Duurt LONG_PRESS_DURATION seconden echte tijd. Met bestuurbare tijd
    # (bouwblok 6) is dit direct klaar.
    pin = BUTTONS[BUTTON_PLAY]
    time.sleep(DEBOUNCE_SECONDS + 0.05)

    gpio.druk(pin)
    bericht = sonde.command(BUTTON_LONG_PRESS + BUTTON_PLAY, timeout=LONG_PRESS_DURATION + 2)
    gpio.los(pin)

    assert bericht, f"Geen '{BUTTON_LONG_PRESS}{BUTTON_PLAY}' binnen {LONG_PRESS_DURATION + 2} s"
