"""
Bouwblok Apparaat, uitvoering 'echte Oradio': wat de test uit de Oradio4-code afleidt.

De eindcontrole toetst tegen de waarden die de Oradio zelf gebruikt: de led-pinnen, het
bereik van de volumeknop en de grenzen van lichtsensor en achtergrondlicht. Die worden gelezen
uit de broncode, zonder de modules te importeren (die hebben RPi.GPIO en smbus2 nodig):
  - op de Oradio zelf, uit ~/Oradio4 (lees_bronnen_sh + waarden_uit_main), zodat de test de
    versie gebruikt die er echt op staat;
  - of uit deze checkout (uit_checkout), voor de regressie en als terugval.
Regressietest TST-21 controleert dat de namen hieronder in Main/ bestaan.

De SSH-verbinding zelf en het opzoeken en knipperen van de Oradio's staan in
oradiotest/op_oradio/; de checks in tests/op_oradio/.
"""

import ast
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

# Bestanden (relatief aan de Oradio4-map) en de constanten die de test eruit gebruikt
BRONNEN = ("Main/gpio_service.py", "Main/volume_control.py", "Main/backlight_service.py", "constants.env")
VOLUME = ("ADC_MIN", "ADC_MAX", "VOL_MIN", "VOL_MAX")                 # Main/volume_control.py
LICHT = ("ALS_MIN", "BACKLIGHT_MIN", "BACKLIGHT_MAX", "BACKLIGHT_OFF")  # Main/backlight_service.py
SCHEIDING = "=====BESTAND "


def lees_bronnen_sh(bestanden=BRONNEN) -> str:
    """Shell voor op de Oradio: elk bestand uit ~/Oradio4 achter een scheidingsregel."""
    return "".join(f'echo "{SCHEIDING}{b}"; cat ~/Oradio4/{b} 2>/dev/null; echo; ' for b in bestanden) + "true"


def splits_bronnen(uitvoer: str) -> dict[str, str]:
    """De uitvoer van lees_bronnen_sh terug naar {bestand: inhoud}; ontbrekende bestanden zijn leeg."""
    bronnen: dict[str, str] = {}
    for deel in uitvoer.split(SCHEIDING)[1:]:
        naam, _, inhoud = deel.partition("\n")
        bronnen[naam.strip()] = inhoud
    return bronnen


def constanten(bron: str, namen) -> dict:
    """Waarden van constanten op moduleniveau (NAAM = 12, NAAM: int = 12, NAAM = "50%")."""
    gevonden = {}
    for knoop in ast.parse(bron).body:
        doel = knoop.targets[0] if isinstance(knoop, ast.Assign) and len(knoop.targets) == 1 else \
            knoop.target if isinstance(knoop, ast.AnnAssign) else None
        if getattr(doel, "id", None) in namen and isinstance(knoop.value, ast.Constant):
            gevonden[doel.id] = knoop.value.value
    return gevonden


def _env(tekst: str) -> dict[str, str]:
    env = {}
    for regel in tekst.splitlines():
        if "=" in regel and not regel.lstrip().startswith("#"):
            sleutel, waarde = regel.split("=", 1)
            env[sleutel.strip()] = waarde.strip().strip('"')
    return env


def leds_uit(gpio_bron: str, env_tekst: str) -> list[int]:
    """De pinnen van LEDS in gpio_service.py; LED_STOP_PIN komt uit constants.env, net als in de Oradio-code."""
    env = _env(env_tekst)
    for knoop in ast.walk(ast.parse(gpio_bron)):
        if isinstance(knoop, ast.AnnAssign) and getattr(knoop.target, "id", "") == "LEDS":
            pins = []
            for waarde in knoop.value.values:
                if isinstance(waarde, ast.Constant):
                    pins.append(int(waarde.value))
                elif isinstance(waarde, ast.Name) and waarde.id in env:
                    pins.append(int(env[waarde.id]))
            return pins
    raise ValueError("LEDS niet gevonden in Main/gpio_service.py")


def waarden_uit_main(bronnen: dict[str, str]) -> dict:
    """
    {"led_pins": [...], "volume": {ADC_MIN, ADC_MAX, VOL_MIN %, VOL_MAX %}, "licht": {...}}
    uit de bronbestanden. ValueError als een bestand of constante ontbreekt.
    """
    ontbreekt = [b for b in BRONNEN if not bronnen.get(b, "").strip()]
    if ontbreekt:
        raise ValueError(f"niet gevonden: {', '.join(ontbreekt)}")
    volume = constanten(bronnen["Main/volume_control.py"], VOLUME)
    licht = constanten(bronnen["Main/backlight_service.py"], LICHT)
    mist = [n for n in VOLUME if n not in volume] + [n for n in LICHT if n not in licht]
    if mist:
        raise ValueError(f"constante(n) niet gevonden in Main/: {', '.join(mist)}")
    for naam in ("VOL_MIN", "VOL_MAX"):  # "50%" -> 50
        volume[naam] = float(str(volume[naam]).rstrip("%"))
    return {"led_pins": leds_uit(bronnen["Main/gpio_service.py"], bronnen["constants.env"]),
            "volume": volume, "licht": licht}


def uit_checkout() -> dict:
    """Dezelfde waarden uit deze checkout."""
    return waarden_uit_main({b: (REPO / b).read_text(encoding="utf-8") for b in BRONNEN})


def led_pins() -> list[int]:
    """De led-pinnen uit deze checkout (terugval als ze op de Oradio niet te lezen zijn)."""
    return uit_checkout()["led_pins"]


def mixer_bereik(volume: dict, mixer_max: int) -> tuple[int, int]:
    """VOL_MIN en VOL_MAX (procent) als ruwe mixerwaarden, met het maximum dat amixer meldt."""
    return round(volume["VOL_MIN"] / 100 * mixer_max), round(volume["VOL_MAX"] / 100 * mixer_max)
