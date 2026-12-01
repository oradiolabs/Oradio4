"""
Eén nep-programma voor alle systeemcommando's van de gesimuleerde Oradio.

Elk script in deze map (amixer, aplay, nmcli, ...) roept dit aan met zijn
eigen naam als eerste argument. Elke aanroep komt als één JSON-regel in het
bestand uit ORADIOTEST_LOG, zodat een test kan nagaan welk commando met welke
argumenten is aangeroepen (bijvoorbeeld welk geluid aplay speelde).
"""

import json
import os
import sys
import time

ANTWOORDEN = {
    # vcgencmd: serienummer (OTP-rij 28), temperatuur en onderspanning
    ("vcgencmd", "otp_dump"): "28:5a3c9e01\n",
    ("vcgencmd", "measure_temp"): "temp=45.0'C\n",
    ("vcgencmd", "get_throttled"): "throttled=0x0\n",
}


def main() -> int:
    naam = sys.argv[1]
    args = sys.argv[2:]

    # sudo: voer de rest uit als gewoon commando (ook als nep-commando)
    if naam == "sudo":
        while args and args[0].startswith("-"):
            args = args[1:]
        if not args:
            return 0
        os.execvp(args[0], args)

    log = os.environ.get("ORADIOTEST_LOG")
    if log:
        with open(log, "a", encoding="utf-8") as bestand:
            bestand.write(json.dumps({"tijd": time.time(), "commando": naam, "args": args}) + "\n")

    antwoord = ANTWOORDEN.get((naam, args[0] if args else ""))
    if antwoord:
        sys.stdout.write(antwoord)
    return 0


if __name__ == "__main__":
    sys.exit(main())
