"""Nep-dbus.mainloop.glib."""


def DBusGMainLoop(*_args, **_kwargs):  # pylint: disable=invalid-name
    """Geen echte mainloop nodig."""
    return None


def threads_init() -> None:
    """Niets te doen."""
