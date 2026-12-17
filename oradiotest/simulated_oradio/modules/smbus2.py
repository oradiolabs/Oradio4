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
@summary:       Fake smbus2 for the simulated Oradio.

    A register map per I2C address. A test sets the values a chip returns (set_registers) and
    reads back what the Oradio wrote to a chip (written). An address without a map behaves like a
    missing chip: OSError, as on the Pi.

    By default the four chips of the Oradio4 are present:
    0x4D MCP3021 (volume knob), 0x29 TSL2591 (light), 0x60 MCP4725 (backlight),
    0x08 HUSB238 (USB-PD).
"""

from threading import Lock

_lock = Lock()
_register_maps: dict[int, dict[int, int]] = {}  # address -> {register: byte}
_write_log: list[tuple[int, int, list[int]]] = []  # (address, register, bytes)
_failing: set[int] = set()  # addresses that fail now

DEFAULT_ADDRESSES = (0x4D, 0x29, 0x60, 0x08)


def reset() -> None:
    """All four chips present, all registers 0, no write log."""
    with _lock:
        _register_maps.clear()
        _write_log.clear()
        _failing.clear()
        for address in DEFAULT_ADDRESSES:
            _register_maps[address] = {}


def set_registers(address: int, register: int, values: list[int]) -> None:
    """Set consecutive registers from 'register' on to the given bytes."""
    with _lock:
        register_map = _register_maps.setdefault(address, {})
        for i, value in enumerate(values):
            register_map[register + i] = value & 0xFF


def remove_chip(address: int) -> None:
    """Remove a chip: every access gives OSError after that."""
    with _lock:
        _register_maps.pop(address, None)


def make_fail(address: int, fail: bool = True) -> None:
    """Fault injection: the chip is there, but every access fails."""
    with _lock:
        if fail:
            _failing.add(address)
        else:
            _failing.discard(address)


def written(address: int | None = None) -> list[tuple[int, int, list[int]]]:
    """Everything written to an address (or to all addresses)."""
    with _lock:
        return [w for w in _write_log if address is None or w[0] == address]


def _register_map(address: int) -> dict[int, int]:
    if address in _failing or address not in _register_maps:
        raise OSError(121, "Remote I/O error")
    return _register_maps[address]


class SMBus:
    """Same methods as smbus2.SMBus, for what the Oradio uses."""

    def __init__(self, bus=None, force=False):  # pylint: disable=unused-argument
        self.bus = bus

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()

    def close(self) -> None:
        """Nothing to close."""

    def write_quick(self, address: int) -> None:
        """Probe: OSError if there is no chip at this address."""
        with _lock:
            _register_map(address)

    def read_byte_data(self, address: int, register: int, force=None) -> int:  # pylint: disable=unused-argument
        with _lock:
            return _register_map(address).get(register, 0)

    def write_byte_data(self, address: int, register: int, value: int, force=None) -> None:  # pylint: disable=unused-argument
        with _lock:
            _register_map(address)[register] = value & 0xFF
            _write_log.append((address, register, [value & 0xFF]))

    def read_i2c_block_data(self, address: int, register: int, length: int, force=None) -> list[int]:  # pylint: disable=unused-argument
        with _lock:
            register_map = _register_map(address)
            return [register_map.get(register + i, 0) for i in range(length)]

    def write_i2c_block_data(self, address: int, register: int, data: list[int], force=None) -> None:  # pylint: disable=unused-argument
        with _lock:
            register_map = _register_map(address)
            for i, value in enumerate(data):
                register_map[register + i] = value & 0xFF
            _write_log.append((address, register, [w & 0xFF for w in data]))


reset()
