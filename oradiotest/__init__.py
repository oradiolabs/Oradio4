#!/usr/bin/env python3
"""
  ####   #####     ##    #####      #     ####
 #    #  #    #   #  #   #    #     #    #    #
 #    #  #    #  #    #  #    #     #    #    #
 #    #  #####   ######  #    #     #    #    #
 #    #  #   #   #    #  #    #     #    #    #
  ####   #    #  #    #  #####      #     ####

Created on December 1, 2026
@author:        Henk Stevens & Olaf Mastenbroek & Onno Janssen
@copyright:     Copyright 2026, Oradio Stichting
@license:       GNU General Public License (GPL)
@organization:  Oradio Stichting
@version:       1
@email:         oradioinfo@stichtingoradio.nl
@status:        Development
@summary:       oradiotest: one test library for the regression test (regressie), the functional test
    (functioneel) and the acceptance test (eindcontrole) of the Oradio4. See 'python -m oradiotest --help'.
"""

import sys

# The Python version first: with a Python that is too old, the import would otherwise stop with an
# incomprehensible TypeError ('float | None' exists only from 3.10, for example). These lines
# themselves also work in 3.9. The message shows how to install a newer Python on this system:
# macOS (Homebrew) or Linux/WSL (Ubuntu); other systems are in oradiotest/README.md.
MINIMUM = (3, 11)
if sys.version_info < MINIMUM:
    _INSTALL = {
        "darwin": ["brew install python@3.13"],
        "linux": ["sudo add-apt-repository ppa:deadsnakes/ppa   # Ubuntu, ook in WSL",
                  "sudo apt install python3.13 python3.13-venv"],
    }
    _lines = [f"oradiotest heeft Python {MINIMUM[0]}.{MINIMUM[1]} of nieuwer nodig; dit is Python "
              f"{sys.version_info[0]}.{sys.version_info[1]} ({sys.executable})."]
    if sys.platform in _INSTALL:
        _lines += ["Installeer een nieuwere Python en maak de venv opnieuw, vanuit de map van de repo:",
                   *(f"    {line}" for line in _INSTALL[sys.platform]),
                   "    rm -rf ~/.venv && python3.13 -m venv ~/.venv && source ~/.venv/bin/activate",
                   "    pip install -r requirements-host.txt   # alleen functioneel en eindcontrole",
                   "    pip install -r requirements-test.txt   # alle suites"]
    _lines.append("Andere systemen: zie 'Installing Python' in oradiotest/README.md.")
    sys.exit("\n".join(_lines))
