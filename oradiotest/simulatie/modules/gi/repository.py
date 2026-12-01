"""Nep-gi.repository met een GLib die niets doet."""


class _MainLoop:
    def run(self) -> None:
        """Keert meteen terug."""

    def quit(self) -> None:
        """Niets te stoppen."""

    def is_running(self) -> bool:
        """Draait nooit."""
        return False


class GLib:  # pylint: disable=too-few-public-methods
    """Alleen wat de Oradio-code bij het importeren en starten raakt."""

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
