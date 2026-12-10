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
@summary:       Fake dbus for the simulated Oradio.

    Only so the Oradio modules that follow NetworkManager over D-Bus can be imported. Making a
    real connection fails: SystemBus() raises a DBusException, as on a system without D-Bus.
"""

from dbus.exceptions import DBusException


class SystemBus:  # pylint: disable=too-few-public-methods
    """There is no system bus in the simulation."""

    def __init__(self, *_args, **_kwargs):
        raise DBusException("No D-Bus in the simulation")


class Interface:  # pylint: disable=too-few-public-methods
    """Never reached, because SystemBus already fails."""

    def __init__(self, *_args, **_kwargs):
        pass
