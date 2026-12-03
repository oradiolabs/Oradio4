"""
Nep-dbus voor de gesimuleerde Oradio.

Alleen zodat de Oradio-modules die NetworkManager via D-Bus volgen kunnen
worden geïmporteerd. Een echte verbinding maken lukt niet: SystemBus() geeft
een DBusException, zoals op een systeem zonder D-Bus.
"""

from dbus.exceptions import DBusException


class SystemBus:  # pylint: disable=too-few-public-methods
    """Er is geen systeembus in de simulatie."""

    def __init__(self, *_args, **_kwargs):
        raise DBusException("Geen D-Bus in de simulatie")


class Interface:  # pylint: disable=too-few-public-methods
    """Wordt nooit bereikt, omdat SystemBus al faalt."""

    def __init__(self, *_args, **_kwargs):
        pass
