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
@summary:       Fake gi.repository with a GLib that does nothing.
"""


class _MainLoop:
    def run(self) -> None:
        """Returns at once."""

    def quit(self) -> None:
        """Nothing to stop."""

    def is_running(self) -> bool:
        """Never runs."""
        return False


class GLib:  # pylint: disable=too-few-public-methods
    """Only what the Oradio code touches when importing and starting."""

    MainLoop = _MainLoop

    @staticmethod
    def timeout_add_seconds(*_args, **_kwargs) -> int:
        return 0

    @staticmethod
    def timeout_add(*_args, **_kwargs) -> int:
        return 0

    @staticmethod
    def idle_add(*_args, **_kwargs) -> int:
        return 0

    @staticmethod
    def source_remove(*_args, **_kwargs) -> bool:
        return True
