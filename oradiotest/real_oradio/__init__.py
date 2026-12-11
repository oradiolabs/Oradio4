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
@summary:       On a real Oradio: the framework for the acceptance test and the functional test of the Oradio4.

    Started with:
        python -m oradiotest run --suite eindcontrole [--host oradio.local]
        python -m oradiotest run --suite functioneel  [--host oradio.local]

    It checks an Oradio4 over SSH with only what is already on the Oradio; nothing is installed and
    no Oradio code is changed. What runs, in which order and why is in the catalogue
    (tests/catalogue/); how the framework is built (the context of a run, the checks, the scripts on
    the Oradio, the report) is in oradiotest/README.md. Import from the module itself
    (oradiotest.real_oradio.run, .plan, ...); this package exports nothing.
"""
