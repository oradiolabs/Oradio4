"""
Bouwblok Apparaat, uitvoering 'echte Oradio': hulpmiddelen voor de Oradio4 via SSH.

De SSH-verbinding zelf, het opzoeken van het adres en de stappen staan in eindcontrole.py
(overgezet uit de Oradio3-eindcontrole). Hier staat wat uit de Oradio4-code van deze
checkout wordt afgeleid.
"""

import ast
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def led_pins() -> list[int]:
    """
    De led-pinnen uit Main/gpio_service.py van deze checkout, zonder de module
    te importeren (die heeft RPi.GPIO nodig). LED_STOP_PIN komt uit
    constants.env, net als in de Oradio-code.
    """
    env = {}
    for regel in (REPO / "constants.env").read_text(encoding="utf-8").splitlines():
        if "=" in regel and not regel.lstrip().startswith("#"):
            sleutel, waarde = regel.split("=", 1)
            env[sleutel.strip()] = waarde.strip()

    boom = ast.parse((REPO / "Main" / "gpio_service.py").read_text(encoding="utf-8"))
    for knoop in ast.walk(boom):
        if isinstance(knoop, ast.AnnAssign) and getattr(knoop.target, "id", "") == "LEDS":
            pins = []
            for waarde in knoop.value.values:
                if isinstance(waarde, ast.Constant):
                    pins.append(int(waarde.value))
                elif isinstance(waarde, ast.Name) and waarde.id in env:
                    pins.append(int(env[waarde.id]))
            return pins
    raise RuntimeError("LEDS niet gevonden in Main/gpio_service.py")


def knipper_script(pins: list[int], keer: int = 5) -> str:
    """
    Shell-script voor op de Oradio: alle leds een paar keer laten knipperen met pinctrl
    (leds zijn actief laag: dl = aan, dh = uit) en daarna terugzetten zoals ze stonden.
    """
    lijst = " ".join(str(p) for p in pins)
    return f"""
PINS="{lijst}"
STAND=""
for p in $PINS; do
  if pinctrl get $p | grep -q '| hi'; then STAND="$STAND dh"; else STAND="$STAND dl"; fi
done
i=0
while [ $i -lt {keer} ]; do
  for p in $PINS; do pinctrl set $p op dl; done; sleep 0.3
  for p in $PINS; do pinctrl set $p op dh; done; sleep 0.3
  i=$((i+1))
done
set -- $STAND
for p in $PINS; do pinctrl set $p op $1; shift; done
"""
