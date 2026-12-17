#!/usr/bin/env python3
"""

  ####   #####     ##    #####      #     ####
 #    #  #    #   #  #   #    #     #    #    #
 #    #  #    #  #    #  #    #     #    #    #
 #    #  #####   ######  #    #     #    #    #
 #    #  #   #   #    #  #    #     #    #    #
  ####   #    #  #    #  #####      #     ####

Created on August 27, 2026
@author:        Henk Stevens & Olaf Mastenbroek & Onno Janssen
@copyright:     Copyright 2024, Oradio Stichting
@license:       GNU General Public License (GPL)
@organization:  Oradio Stichting
@version:       1
@email:         oradioinfo@stichtingoradio.nl
@status:        Development
@summary:       Unit tests for wifi_service.
    Runs anywhere: no NetworkManager, no D-Bus, no radio and no message bus. Everything wifi_service talks to
    on the far side of its imports is replaced by a stub installed in sys.modules before the module is imported
    (see _install_stubs), so what is under test is wifi_service's own logic -- who may start the listener, when
    the scan burst runs, what gets published -- and nothing else.

    FakeListener stands in for WifiEventListener. It records the calls wifi_service makes rather than doing
    anything, and its list_ready / list_building Events are real, since the code under test coordinates on them.

    The singleton decorator is deliberately bypassed for most tests: _new_service() builds a fresh WifiService
    per test so one test's listener state cannot leak into the next. TestSingleton covers the decorated
    behaviour on its own.

    Both checkers read the real wifi_listener, not the stub installed here, so anything reached through
    WifiService.nm_listener is typed as WifiEventListener and every fake-only attribute reads as an error. The
    tests therefore hold their own FakeListener and inject it (see WifiServiceTestCase.setUp), which is honest
    about what the object is and keeps pylint and mypy quiet without a single suppression.

    Runs in the regression test (python -m oradiotest run --suite regression), in a process
    of its own. Alone, from the root of the repo:
        python -m pytest -p oradiotest.pytest_plugin tests/unit/test_wifi_service.py
"""
import importlib
import logging
import sys
import types
import unittest
from collections.abc import Callable
from pathlib import Path
from threading import Event, Lock, Thread
from time import monotonic, sleep
from typing import Any
from unittest.mock import patch

# The modules under test sit next to this file
sys.path.insert(0, str(Path(__file__).resolve().parent))

##### Stubs for everything outside wifi_service ###########

# Access point identity used throughout the tests. Matches constants.ACCESS_POINT_SSID in shape only; the tests
# always refer to wifi_service.ACCESS_POINT_SSID rather than to this literal.
STUB_AP_SSID = "OradioAP"
STUB_AP_HOST = "192.168.4.1"


class StubMessage:
    """Stand-in for CommandMessage / IncidentMessage: keeps what it was told, nothing else."""

    def __init__(self, source, value) -> None:
        self.source = source
        self.value = value

    def __repr__(self) -> str:
        return f"StubMessage({self.source!r}, {self.value!r})"


class StubBus:
    """Stand-in for Commands / Incidents: records published messages for assertions."""

    def __init__(self) -> None:
        self.messages: list[StubMessage] = []
        self._lock = Lock()

    def publish(self, message) -> None:
        """Record a published message."""
        with self._lock:
            self.messages.append(message)

    def clear(self) -> None:
        """Forget everything published so far."""
        with self._lock:
            self.messages.clear()

    def values(self) -> list[Any]:
        """The value of every message published, in order."""
        with self._lock:
            return [message.value for message in self.messages]


COMMANDS = StubBus()
INCIDENTS = StubBus()


class StubNmcliConnection:
    """Callable stand-in for nmcli.connection, with the sub-calls wifi_service uses."""

    def __init__(self) -> None:
        self.profiles: list[Any] = []               # objects with .name and .conn_type, returned by the call
        self.calls: list[tuple[str, Any]] = []      # (operation, arguments) in order

    def __call__(self):
        self.calls.append(("list", ()))
        return self.profiles

    def up(self, name) -> None:
        """Record an activation."""
        self.calls.append(("up", (name,)))

    def down(self, name) -> None:
        """Record a deactivation."""
        self.calls.append(("down", (name,)))

    def add(self, *args) -> None:
        """Record a profile creation."""
        self.calls.append(("add", args))

    def modify(self, *args) -> None:
        """Record a profile update."""
        self.calls.append(("modify", args))

    def delete(self, name) -> None:
        """Record a profile removal."""
        self.calls.append(("delete", name))


# NetworkManager's connectivity code for confirmed internet access, matching what wifi_listener defines.
# Named here because the fake listener answers get_connectivity() with it and the stub module exports it.
STUB_NM_CONNECTIVITY_FULL = 4

# Thirteen attributes against a max-attributes of 10: the fake needs one per thing a test can set and one per
# thing a test can read. Kept local rather than raising the project limit, as WifiEventListener does.
class FakeListener:    # pylint: disable=too-many-instance-attributes
    """
    Stand-in for WifiEventListener.

    Records what wifi_service asks of it and reports whatever the test has set up. The two Events are real,
    because the burst and the access-point path coordinate on them.
    """

    def __init__(self) -> None:
        self.list_ready = Event()
        self.list_building = Event()

        # What the tests set
        self.safe_start_result: bool | None = None  # None: succeed and go alive. Else: return this as it is
        self.safe_start_delay = 0.0                 # Seconds safe_start() blocks, to widen races on purpose
        self.crashed = False
        self.exception: Exception | None = None
        self.scan_gate: Event | None = None         # When set by a test, scan_and_wait() blocks until it is set

        # Injected by WifiService, called by the fake wherever the real listener's setup() would succeed
        self.on_ready: Callable[[], None] | None = None

        # What the tests read
        self.safe_start_timeouts: list[float] = []  # One entry per safe_start() call, holding its timeout
        self.safe_stop_calls = 0
        self.scan_calls = 0
        self.published_states: list[str] = []    # One entry per publish_state() call

        # What get_connectivity() reports. None mirrors a listener that is not running, which is what the
        # real one returns when it has no D-Bus properties object to ask.
        self.connectivity: int | None = None

        self._alive = False
        self._lock = Lock()

    def is_alive(self) -> bool:
        """Whether the fake thread is running."""
        return self._alive

    def publish_state(self, state: str) -> None:
        """
        Record a state and publish it, as the real listener does.

        Publishing here and not only recording, because this is the one path by which a WiFi state reaches
        the bus: a fake that only recorded would make every assertion about what subscribers were told pass
        by omission. The repeat-suppression of the real one is deliberately NOT copied -- a test that wants
        to see two identical publishes should see two.
        """
        self.published_states.append(state)
        COMMANDS.publish(StubMessage("wifi", state))

    def request_state_publish(self, get_state: Callable[[], str]) -> None:
        """
        Publish the state get_state reports, at once.

        The real listener queues this on its GLib loop; there is no loop here, so it runs inline. What matters to
        wifi_service is that it hands over a way to read the state rather than a state already read.
        """
        self.publish_state(get_state())

    def forget_published_state(self) -> None:
        """Match the real listener's stop-time reset."""
        self.published_states.clear()

    def get_connectivity(self) -> int | None:
        """Report whatever the test set, as the real listener reports NM's assessment."""
        return self.connectivity

    def safe_start(self, timeout: float = 5.0) -> bool:
        """Record the call and report the result the test asked for."""
        with self._lock:
            self.safe_start_timeouts.append(timeout)
        if self.safe_start_delay:
            sleep(self.safe_start_delay)
        if self.safe_start_result is None:
            self._alive = True
            if not self.crashed:
                self.setup_succeeded()
            return True
        return self.safe_start_result

    def safe_stop(self, timeout: float = 5.0) -> bool:      # pylint: disable=unused-argument
        """Record the call and go not-alive."""
        with self._lock:
            self.safe_stop_calls += 1
        self._alive = False
        return True

    def scan_and_wait(self, timeout: float | None = None) -> bool:   # pylint: disable=unused-argument
        """Count a sweep, first waiting on scan_gate if a test set one."""
        with self._lock:
            self.scan_calls += 1
        if self.scan_gate is not None:
            self.scan_gate.wait(WAIT_TIMEOUT)
        return True

    # --- test helpers ---

    def set_alive(self, alive: bool) -> None:
        """Force the alive state without going through safe_start()/safe_stop()."""
        self._alive = alive

    def setup_succeeded(self) -> None:
        """Do what the real listener does at the end of a successful setup(): call on_ready."""
        if self.on_ready is not None:
            self.on_ready()


def _stub_module(name: str, **attributes: Any) -> types.ModuleType:
    """
    Register a stand-in module under `name`, carrying the given attributes.

    Attributes are set in a loop rather than one assignment per line, because a module object declares none of
    them: written out, every line reads to a type checker as an attribute that does not exist.

    Args:
        name: Module name to register in sys.modules.
        attributes: Names and values the stub should carry.

    Returns:
        The registered module.
    """
    module = types.ModuleType(name)
    for attribute, value in attributes.items():
        setattr(module, attribute, value)
    sys.modules[name] = module
    return module


def _stub_nmcli_try(func: Callable[..., Any], *args: Any, ignore: tuple = (), **kwargs: Any) -> tuple:
    """
    Stand-in for wifi_listener.nmcli_try: call it, and report success unless it raises.

    Args:
        func: The nmcli callable to invoke.
        args: Positional arguments for func.
        ignore: Exception types to treat as success.
        kwargs: Keyword arguments for func.

    Returns:
        (True, result) when the call went through, (False, None) when it raised.
    """
    try:
        return True, func(*args, **kwargs)
    except ignore:
        return True, None
    except Exception:                               # pylint: disable=broad-exception-caught
        return False, None


def _install_stubs() -> None:
    """
    Put stand-ins for wifi_service's hardware-facing imports into sys.modules.

    Called before wifi_service is imported, so its `from x import y` lines pick these up. singleton is imported
    for real: its behaviour is part of what TestSingleton checks. constants is used for real when it imports
    cleanly, and stubbed when it does not, so this file still runs off a Raspberry Pi.
    """
    logger = logging.getLogger("test_wifi_service")
    logger.addHandler(logging.NullHandler())
    logger.propagate = False
    _stub_module("log_service", oradio_log=logger)

    # DeferredStarter is the real one, not a stand-in. WifiService.start() IS a DeferredStarter now, so a
    # fake would leave the behaviour these tests are about untested. Loaded from the real module before the
    # stub takes its place in sys.modules; the class object survives the replacement.
    from utilities import DeferredStarter  # pylint: disable=import-outside-toplevel

    _stub_module(
        "utilities",
        run_shell_script=lambda cmd: (True, ""),
        DeferredStarter=DeferredStarter,
    )

    _stub_module(
        "messaging",
        Commands=COMMANDS,
        Incidents=INCIDENTS,
        CommandMessage=StubMessage,
        IncidentMessage=StubMessage,
        WIFI_SOURCE="wifi",
        WIFI_CONNECTED="wifi connected",
        WIFI_DISCONNECTED="wifi disconnected",
        WIFI_ACCESS_POINT="wifi access point",
        WIFI_DBUS_FAILED="wifi dbus failed",
        WIFI_DISCONNECT_FAILED="wifi disconnect failed",
        WIFI_AP_FAILED="wifi access point failed",
    )

    _stub_module("nmcli", connection=StubNmcliConnection())

    _stub_module(
        "wifi_listener",
        AP_SCAN_SWEEPS=3,
        NM_CONNECTIVITY_FULL=STUB_NM_CONNECTIVITY_FULL,
        WifiEventListener=FakeListener,
        nm_available=lambda: True,
        nmcli_try=_stub_nmcli_try,
        get_wifi_connection=lambda: None,
        get_wifi_networks=lambda: [],
    )

    try:
        # By name, so this is not a static import of a module that may not be on the path here.
        importlib.import_module("constants")
    except Exception:                               # pylint: disable=broad-exception-caught
        _stub_module("constants", ACCESS_POINT_HOST=STUB_AP_HOST, ACCESS_POINT_SSID=STUB_AP_SSID)


_install_stubs()

import wifi_service     # noqa: E402  pylint: disable=wrong-import-position

##### Helpers #############################################

# Every test waits on a background thread at some point; 2s is far longer than any of them needs.
WAIT_TIMEOUT = 2.0


def wait_until(predicate, timeout=WAIT_TIMEOUT) -> bool:
    """
    Poll until predicate() is true.

    Args:
        predicate: Callable returning something truthy when the wait is over.
        timeout: Maximum seconds to wait.

    Returns:
        True if the predicate became true within timeout, False otherwise.
    """
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        if predicate():
            return True
        sleep(0.005)
    return bool(predicate())


def new_service() -> "wifi_service.WifiService":
    """
    Build a WifiService that is not the singleton instance.

    The decorator patches __new__ and __init__ in place, and __init__ returns early once _initialized is in the
    instance dict. Allocating with object.__new__ bypasses the patched __new__, and the fresh dict means the
    patched __init__ runs the real one. Each test therefore gets its own service and its own FakeListener.

    Returns:
        A freshly initialised WifiService.
    """
    service = object.__new__(wifi_service.WifiService)
    wifi_service.WifiService.__init__(service)
    return service


class WifiServiceTestCase(unittest.TestCase):
    """Common setup: a fresh service, empty buses, and timings short enough to test with."""

    def setUp(self) -> None:
        COMMANDS.clear()
        INCIDENTS.clear()

        self.nm_up = True                               # Read by the patched nm_available
        self.connection: str | None = None              # Read by the patched get_wifi_connection
        self.networks: list[dict[str, str]] = []        # Read by the patched get_wifi_networks

        self._patch(wifi_service, "nm_available", lambda: self.nm_up)
        self._patch(wifi_service, "get_wifi_connection", lambda: self.connection)
        self._patch(wifi_service, "get_wifi_networks", lambda: self.networks)

        # Real values are seconds to minutes; the logic under test does not care how long they are.
        self._patch(wifi_service, "NM_POLL_INTERVAL", 0.01)
        self._patch(wifi_service, "AP_STATE_POLL_INTERVAL", 0.01)
        self._patch(wifi_service, "AP_SCAN_SWEEPS", 3)

        # Built here and handed to WifiService, rather than read back out of service.nm_listener afterwards.
        # Same object either way at runtime, but this way the tests hold something that is a FakeListener as
        # far as pylint and mypy are concerned, instead of a WifiEventListener missing every fake-only member.
        self.listener = FakeListener()
        self._patch(wifi_service, "WifiEventListener", lambda: self.listener)

        self.service = new_service()
        self.addCleanup(self._quiesce)

    def _patch(self, target: object, name: str, value: Any) -> None:
        """Patch an attribute of target for the duration of the test."""
        patcher = patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _quiesce(self) -> None:
        """Let any daemon thread this test started notice it is done before the patches come off."""
        self.service._stopping.set()            # pylint: disable=protected-access
        self.listener.set_alive(False)
        sleep(0.05)

    # --- assertions ---

    def assert_no_incidents(self) -> None:
        """Fail if anything was published on the incident bus."""
        self.assertEqual(INCIDENTS.values(), [], "unexpected incident published")

    def wait_for_burst(self) -> None:
        """Block until the scan burst has reported the list ready."""
        self.assertTrue(
            self.listener.list_ready.wait(WAIT_TIMEOUT), "scan burst did not finish"
        )


##### Tests ###############################################

class TestHasConnectivity(WifiServiceTestCase):
    """has_connectivity() maps NetworkManager's assessment onto a yes / no / cannot tell."""

    def test_full_is_the_only_yes(self):
        """Only FULL counts as internet; PORTAL and LIMITED are connections that cannot stream."""
        self.listener.connectivity = STUB_NM_CONNECTIVITY_FULL
        self.assertTrue(self.service.has_connectivity())

        for code in (1, 2, 3):   # NONE, PORTAL, LIMITED
            self.listener.connectivity = code
            self.assertFalse(self.service.has_connectivity(), f"connectivity {code} is not internet")

    def test_unreadable_is_not_a_no(self):
        """
        A listener that cannot be asked returns None, not False.

        The distinction is the point of the method: a caller that treats 'cannot tell' as 'no internet'
        would refuse to play a webradio on a device whose only fault is a listener that is not running.
        """
        self.listener.connectivity = None
        self.assertIsNone(self.service.has_connectivity())


class TestStart(WifiServiceTestCase):
    """start(): who gets to start the listener, and how often."""

    def test_start_runs_listener_burst_and_publishes_state(self) -> None:
        """A first start with NetworkManager up starts the listener, sweeps, and publishes the state."""
        self.service.start()

        self.assertEqual(len(self.listener.safe_start_timeouts), 1)
        self.assertTrue(self.listener.list_building.is_set())
        self.wait_for_burst()
        self.assertEqual(self.listener.scan_calls, wifi_service.AP_SCAN_SWEEPS)
        self.assertEqual(COMMANDS.values(), [wifi_service.WIFI_DISCONNECTED])
        self.assert_no_incidents()

    def test_start_passes_the_listener_start_timeout(self) -> None:
        """safe_start gets LISTENER_START_TIMEOUT, not ThreadTemplate's shorter default."""
        self.service.start()

        self.assertEqual(
            self.listener.safe_start_timeouts, [wifi_service.LISTENER_START_TIMEOUT]
        )

    def test_second_start_while_running_is_a_no_op(self) -> None:
        """Starting again when the listener is alive starts nothing and sweeps nothing extra."""
        self.service.start()
        self.wait_for_burst()
        sweeps_after_first = self.listener.scan_calls

        self.service.start()

        self.assertEqual(len(self.listener.safe_start_timeouts), 1)
        self.assertEqual(self.listener.scan_calls, sweeps_after_first)
        self.assert_no_incidents()

    def test_concurrent_starts_start_the_listener_once(self) -> None:
        """Eight callers arriving together produce one listener and one burst."""
        self.listener.safe_start_delay = 0.05   # Widen the window between the claim and the thread going alive

        threads = [Thread(target=self.service.start) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(WAIT_TIMEOUT)

        self.assertEqual(len(self.listener.safe_start_timeouts), 1)
        self.wait_for_burst()
        self.assertEqual(self.listener.scan_calls, wifi_service.AP_SCAN_SWEEPS)
        self.assert_no_incidents()

    def test_start_without_networkmanager_and_no_wait_starts_nothing(self) -> None:
        """wait=0 with NM absent gives up at once, and leaves start() usable afterwards."""
        self.nm_up = False

        self.service.start(wait=0)

        self.assertEqual(self.listener.safe_start_timeouts, [])
        self.assertFalse(self.service._starter.is_starting())        # pylint: disable=protected-access
        self.assert_no_incidents()

        # The claim was released, so a later start still works
        self.nm_up = True
        self.service.start()
        self.assertEqual(len(self.listener.safe_start_timeouts), 1)


class TestDeferredStart(WifiServiceTestCase):
    """start() when NetworkManager has not claimed its bus name yet."""

    def test_listener_starts_once_networkmanager_appears(self) -> None:
        """The deferred thread waits for NM, then starts the listener and releases the claim."""
        self.nm_up = False
        self.service.start(wait=WAIT_TIMEOUT)

        self.assertEqual(self.listener.safe_start_timeouts, [])
        self.assertTrue(self.service._starter.is_starting())         # pylint: disable=protected-access

        self.nm_up = True

        self.assertTrue(wait_until(self.listener.is_alive))
        self.wait_for_burst()
        self.assertTrue(wait_until(lambda: not self.service._starter.is_starting()))  # pylint: disable=protected-access
        self.assert_no_incidents()

    def test_second_start_while_deferred_does_not_add_a_waiter(self) -> None:
        """Callers arriving during the wait are turned away, so NM's arrival starts one listener."""
        self.nm_up = False
        for _ in range(5):
            self.service.start(wait=WAIT_TIMEOUT)

        self.nm_up = True

        self.assertTrue(wait_until(self.listener.is_alive))
        self.wait_for_burst()
        sleep(0.1)      # Long enough for a second waiter to have acted, had there been one
        self.assertEqual(len(self.listener.safe_start_timeouts), 1)
        self.assert_no_incidents()

    def test_stop_cancels_the_deferred_start(self) -> None:
        """A stop during the wait means the listener never comes up, even once NM appears."""
        self.nm_up = False
        self.service.start(wait=WAIT_TIMEOUT)

        self.service.stop()
        self.nm_up = True

        sleep(0.1)
        self.assertEqual(self.listener.safe_start_timeouts, [])
        self.assertTrue(wait_until(lambda: not self.service._starter.is_starting()))  # pylint: disable=protected-access
        self.assert_no_incidents()

    def test_giving_up_on_networkmanager_publishes_an_incident(self) -> None:
        """NM never appearing is worth reporting, and must not leave the claim held."""
        self.nm_up = False

        self.service.start(wait=0.05)

        self.assertTrue(wait_until(lambda: INCIDENTS.values() == [wifi_service.WIFI_DBUS_FAILED]))
        self.assertTrue(wait_until(lambda: not self.service._starter.is_starting()))  # pylint: disable=protected-access
        self.assertEqual(self.listener.safe_start_timeouts, [])


class TestStartListener(WifiServiceTestCase):
    """_start_listener(): telling a failed start from a start that has already happened."""

    def test_failure_to_start_a_thread_is_an_incident(self) -> None:
        """safe_start False with no thread alive is the real failure: report it and build nothing."""
        self.listener.safe_start_result = False
        self.listener.set_alive(False)

        self.service._start_listener()                  # pylint: disable=protected-access

        self.assertEqual(INCIDENTS.values(), [wifi_service.WIFI_DBUS_FAILED])
        self.assertFalse(self.listener.list_building.is_set())
        self.assertEqual(COMMANDS.values(), [])

    def test_already_running_is_not_an_incident(self) -> None:
        """safe_start False on a live thread means someone else won the race; carry on quietly."""
        self.listener.safe_start_result = False
        self.listener.set_alive(True)

        self.service._start_listener()                  # pylint: disable=protected-access

        self.assert_no_incidents()
        self.assertTrue(self.listener.list_building.is_set())
        self.wait_for_burst()

    def test_crash_during_startup_is_an_incident(self) -> None:
        """A listener that crashed in setup() is reported, and no burst is started behind it."""
        self.listener.crashed = True
        self.listener.exception = RuntimeError("no such device")

        self.service._start_listener()                  # pylint: disable=protected-access

        self.assertEqual(INCIDENTS.values(), [wifi_service.WIFI_DBUS_FAILED])
        self.assertFalse(self.listener.list_building.is_set())

    def test_restart_after_a_startup_crash_builds_the_list_and_publishes(self) -> None:
        """
        A listener that crashed in its first setup() and came back on an automatic restart still gets its burst.

        The boot case: NM owns its bus name before wlan0 is registered, so the first setup() fails with
        UnknownDevice and ThreadTemplate's restart is what succeeds -- with nobody waiting in _start_listener().
        """
        self.listener.safe_start_result = True
        self.listener.crashed = True
        self.listener.exception = RuntimeError("UnknownDevice")

        self.service._start_listener()                  # pylint: disable=protected-access

        self.assertFalse(self.listener.list_building.is_set())
        self.assertEqual(COMMANDS.values(), [])

        # ThreadTemplate restarts it, and this time setup() succeeds
        self.listener.crashed = False
        self.listener.exception = None
        self.listener.set_alive(True)
        self.listener.setup_succeeded()

        self.wait_for_burst()
        self.assertEqual(self.listener.scan_calls, wifi_service.AP_SCAN_SWEEPS)
        self.assertEqual(COMMANDS.values(), [wifi_service.WIFI_DISCONNECTED])

    def test_ready_hook_is_idempotent_within_a_cycle(self) -> None:
        """A second successful setup in the same cycle publishes again but does not sweep again."""
        self.service.start()
        self.wait_for_burst()

        self.listener.setup_succeeded()
        sleep(0.05)

        self.assertEqual(self.listener.scan_calls, wifi_service.AP_SCAN_SWEEPS)

    def test_stop_during_startup_takes_the_listener_back_down(self) -> None:
        """A stop that lands while safe_start is blocked is not overtaken by the listener it cancelled."""
        self.service._stopping.set()                    # pylint: disable=protected-access

        self.service._start_listener()                  # pylint: disable=protected-access

        self.assertEqual(self.listener.safe_stop_calls, 1)
        self.assertFalse(self.listener.list_building.is_set())
        self.assertEqual(COMMANDS.values(), [])
        self.assert_no_incidents()


class TestNetworkListBurst(WifiServiceTestCase):
    """_build_network_list(): the startup scan burst and the flags around it."""

    def test_burst_sweeps_and_reports_ready(self) -> None:
        """A full burst runs AP_SCAN_SWEEPS sweeps and then reports the list ready."""
        self.listener.set_alive(True)
        self.listener.list_building.set()

        self.service._build_network_list(self.service._list_generation)     # pylint: disable=protected-access

        self.assertEqual(self.listener.scan_calls, wifi_service.AP_SCAN_SWEEPS)
        self.assertTrue(self.listener.list_ready.is_set())

    def test_burst_stops_sweeping_when_the_listener_goes_down(self) -> None:
        """Without a listener there is nothing to collect results, so the burst gives up and reports anyway."""
        self.listener.set_alive(False)
        self.listener.list_building.set()

        self.service._build_network_list(self.service._list_generation)     # pylint: disable=protected-access

        self.assertEqual(self.listener.scan_calls, 0)
        self.assertTrue(self.listener.list_ready.is_set())

    def test_superseded_burst_does_not_report_ready(self) -> None:
        """A burst from a cycle stop() has ended belongs to a torn-down listener; it reports nothing."""
        self.listener.set_alive(True)
        self.listener.list_building.set()
        stale = self.service._list_generation           # pylint: disable=protected-access
        self.service.stop()
        self.listener.set_alive(True)

        self.service._build_network_list(stale)         # pylint: disable=protected-access

        self.assertFalse(self.listener.list_ready.is_set())
        self.assertEqual(self.listener.scan_calls, 0)

    def test_burst_from_a_stopped_cycle_does_not_report_the_next_ready(self) -> None:
        """
        stop() and start() while the old burst is still inside a scan: the old one must not set list_ready.

        Before the generation token, start() set list_building again, the old thread saw it set and reported the
        new cycle's list ready with the old cycle's sweeps -- and two bursts swept the radio at once.
        """
        gate = Event()
        self.listener.scan_gate = gate
        self.service.start()
        self.assertTrue(wait_until(lambda: self.listener.scan_calls == 1))   # Old burst parked in its first scan

        self.service.stop()
        self.service.start()                            # New burst parks in its own first scan
        self.assertTrue(wait_until(lambda: self.listener.scan_calls == 2))

        # Both first scans wait on the old gate. Swap in a fresh one, then release: the new burst goes on to its
        # second scan and parks there (3 calls); the old one must notice it was superseded and do nothing more.
        self.listener.scan_gate = Event()
        gate.set()
        self.assertTrue(wait_until(lambda: self.listener.scan_calls >= 3))
        sleep(0.1)

        self.assertFalse(self.listener.list_ready.is_set(), "old cycle's burst reported the new list ready")
        self.assertEqual(self.listener.scan_calls, 3, "old cycle's burst kept sweeping")

        self.listener.scan_gate.set()

    def test_restart_after_stop_builds_the_list_again(self) -> None:
        """stop() clears both flags, so the next start sweeps again rather than trusting a stale list."""
        self.service.start()
        self.wait_for_burst()
        sweeps_before = self.listener.scan_calls

        self.service.stop()

        self.assertFalse(self.listener.list_building.is_set())
        self.assertFalse(self.listener.list_ready.is_set())

        self.service.start()
        self.wait_for_burst()
        self.assertEqual(self.listener.scan_calls, sweeps_before + wifi_service.AP_SCAN_SWEEPS)


class TestAccessPointTiming(WifiServiceTestCase):
    """_wait_for_network_list() and await_access_point()."""

    def test_wait_returns_at_once_when_the_list_is_ready(self) -> None:
        """The normal case costs nothing: the list was built at startup."""
        self.listener.list_ready.set()
        started = monotonic()

        self.service._wait_for_network_list()           # pylint: disable=protected-access

        self.assertLess(monotonic() - started, 0.1)

    def test_wait_gives_up_rather_than_blocking_forever(self) -> None:
        """An unfinished burst delays the access point, but only to a bound."""
        self._patch(wifi_service, "AP_LIST_READY_TIMEOUT", 0.05)
        started = monotonic()

        self.service._wait_for_network_list()           # pylint: disable=protected-access

        self.assertGreaterEqual(monotonic() - started, 0.05)

    def test_await_reports_the_access_point_up(self) -> None:
        """The state says access point, so the answer is yes."""
        self.connection = wifi_service.ACCESS_POINT_SSID

        self.assertTrue(self.service.await_access_point(timeout=WAIT_TIMEOUT))

    def test_await_answers_at_once_on_a_reported_failure(self) -> None:
        """A told failure beats waiting out the budget for a state that is not coming."""
        self.service._ap_failed.set()                   # pylint: disable=protected-access
        started = monotonic()

        self.assertFalse(self.service.await_access_point(timeout=WAIT_TIMEOUT))
        self.assertLess(monotonic() - started, 0.5)

    def test_await_times_out_when_nothing_happens(self) -> None:
        """No access point and no reported failure ends as a timeout."""
        self.assertFalse(self.service.await_access_point(timeout=0.05))

    def test_await_sees_an_access_point_that_arrives_late(self) -> None:
        """The poll picks up a state change that happens while it is waiting."""
        def bring_up() -> None:
            sleep(0.05)
            self.connection = wifi_service.ACCESS_POINT_SSID

        Thread(target=bring_up, daemon=True).start()

        self.assertTrue(self.service.await_access_point(timeout=WAIT_TIMEOUT))


class TestState(WifiServiceTestCase):
    """get_state(): what the active connection means."""

    def test_no_connection_is_disconnected(self) -> None:
        """Nothing active means disconnected."""
        self.connection = None
        self.assertEqual(self.service.get_state(), wifi_service.WIFI_DISCONNECTED)

    def test_own_access_point_is_reported_as_such(self) -> None:
        """The Oradio's own access point is not an internet connection."""
        self.connection = wifi_service.ACCESS_POINT_SSID
        self.assertEqual(self.service.get_state(), wifi_service.WIFI_ACCESS_POINT)

    def test_any_other_network_is_connected(self) -> None:
        """Any other active connection counts as connected."""
        self.connection = "Home"
        self.assertEqual(self.service.get_state(), wifi_service.WIFI_CONNECTED)


class TestConnect(WifiServiceTestCase):
    """wifi_connect() and the thread it hands activation to."""

    def setUp(self) -> None:
        super().setUp()
        self.added: list[tuple[str, str | None]] = []
        self.deleted: list[str] = []
        self.activated: list[str] = []
        self.add_result = True
        self.up_result = True

        def networkmanager_add(ssid: str, pswd: str | None = None) -> bool:
            self.added.append((ssid, pswd))
            return self.add_result

        def networkmanager_del(ssid: str) -> bool:
            self.deleted.append(ssid)
            return True

        def wifi_up(ssid: str) -> bool:
            self.activated.append(ssid)
            return self.up_result

        self.profiles: list[str] = []                   # What networkmanager_list() reports
        self._patch(wifi_service, "networkmanager_list", lambda: list(self.profiles))
        self._patch(wifi_service, "networkmanager_add", networkmanager_add)
        self._patch(wifi_service, "networkmanager_del", networkmanager_del)
        self._patch(wifi_service, "_wifi_up", wifi_up)
        wifi_service._set_saved_network(None)           # pylint: disable=protected-access

    def test_connect_activates_the_profile(self) -> None:
        """The profile is added and then activated on a background thread."""
        self.service.wifi_connect("Home", "secret")

        self.assertTrue(wait_until(lambda: self.activated == ["Home"]))
        self.assertEqual(self.added, [("Home", "secret")])
        self.assertEqual(self.deleted, [])

    def test_previous_connection_is_remembered(self) -> None:
        """Displacing a live network saves it, so it can be restored later."""
        self.connection = "Home"

        self.service.wifi_connect("Cafe", "")

        self.assertEqual(wifi_service.get_saved_network(), "Home")

    def test_access_point_is_not_remembered(self) -> None:
        """The Oradio's own access point is not something to restore."""
        self.connection = wifi_service.ACCESS_POINT_SSID

        self.service.wifi_connect("Home", "secret")

        self.assertEqual(wifi_service.get_saved_network(), "")

    def test_failed_activation_removes_the_broken_profile(self) -> None:
        """A profile that will not come up is not left behind."""
        self.up_result = False

        self.service.wifi_connect("Home", "wrong")

        self.assertTrue(wait_until(lambda: self.deleted == ["Home"]))

    def test_access_point_failure_is_told_not_inferred(self) -> None:
        """A failed access point makes await_access_point answer at once instead of waiting out the budget."""
        self.up_result = False
        self.listener.list_ready.set()      # So the connect thread does not wait for the burst

        self.service.wifi_connect(wifi_service.ACCESS_POINT_SSID, None)

        self.assertTrue(wait_until(self.service._ap_failed.is_set))     # pylint: disable=protected-access
        self.assertFalse(self.service.await_access_point(timeout=WAIT_TIMEOUT))

    def test_profile_that_cannot_be_added_fails_the_access_point(self) -> None:
        """Nothing will be activated, so nobody should be left waiting for it."""
        self.add_result = False

        self.service.wifi_connect(wifi_service.ACCESS_POINT_SSID, None)

        self.assertTrue(self.service._ap_failed.is_set())   # pylint: disable=protected-access
        self.assertEqual(self.activated, [])

    def test_new_access_point_request_clears_the_previous_verdict(self) -> None:
        """A late waiter must see this request's outcome, not the last one's."""
        self.service._ap_failed.set()                       # pylint: disable=protected-access
        self.listener.list_ready.set()

        self.service.wifi_connect(wifi_service.ACCESS_POINT_SSID, None)

        self.assertTrue(wait_until(lambda: self.activated == [wifi_service.ACCESS_POINT_SSID]))
        self.assertFalse(self.service._ap_failed.is_set())  # pylint: disable=protected-access

    def test_stale_access_point_failure_does_not_fail_a_newer_request(self) -> None:
        """A connect thread from an earlier request failing late must not report the newer one as failed."""
        self.up_result = False
        self.listener.list_ready.set()
        release = Event()

        def slow_wifi_up(ssid: str) -> bool:
            release.wait(WAIT_TIMEOUT)
            self.activated.append(ssid)
            return False

        self._patch(wifi_service, "_wifi_up", slow_wifi_up)

        self.service.wifi_connect(wifi_service.ACCESS_POINT_SSID, None)     # First request, parked in _wifi_up
        sleep(0.05)
        def fast_wifi_up(ssid):
            self.activated.append(ssid)
            return True

        self._patch(wifi_service, "_wifi_up", fast_wifi_up)
        self.service.wifi_connect(wifi_service.ACCESS_POINT_SSID, None)     # Newer request, succeeds

        release.set()
        self.assertTrue(wait_until(lambda: len(self.activated) == 2))
        sleep(0.05)

        self.assertFalse(self.service._ap_failed.is_set())  # pylint: disable=protected-access

    def test_failed_profile_add_does_not_leave_a_user_connect_pending(self) -> None:
        """No outcome is coming, so the next unrelated reconnect must not be announced as the user's."""
        self.add_result = False

        self.service.wifi_connect("Home", "secret")

        self.assertTrue(wait_until(lambda: self.added == [("Home", "secret")]))
        sleep(0.05)
        self.assertFalse(self.service.take_user_connect())
        self.assertEqual(self.activated, [])

    def test_successful_connect_leaves_the_user_connect_for_the_reporter(self) -> None:
        """The outcome of a user's pick is still announced: the flag is taken once."""
        self.service.wifi_connect("Home", "secret")

        self.assertTrue(wait_until(lambda: self.activated == ["Home"]))
        self.assertTrue(self.service.take_user_connect())
        self.assertFalse(self.service.take_user_connect())

    def test_failed_activation_keeps_a_profile_that_existed_before(self) -> None:
        """Re-entering credentials for a known network must not lose it on an activation hiccup."""
        self.profiles = ["Home"]
        self.up_result = False

        self.service.wifi_connect("Home", "secret")

        self.assertTrue(wait_until(lambda: self.activated == ["Home"]))
        sleep(0.05)
        self.assertEqual(self.deleted, [])

    def test_user_connects_do_not_overlap(self) -> None:
        """Two quick submits activate one after the other, so a failing one cannot delete under the other."""
        release = Event()
        in_flight: list[str] = []
        overlapped: list[bool] = []

        def slow_wifi_up(ssid: str) -> bool:
            overlapped.append(bool(in_flight))
            in_flight.append(ssid)
            release.wait(WAIT_TIMEOUT)
            in_flight.remove(ssid)
            self.activated.append(ssid)
            return ssid == "Cafe"

        self._patch(wifi_service, "_wifi_up", slow_wifi_up)

        self.service.wifi_connect("Home", "wrong")
        self.service.wifi_connect("Cafe", "secret")
        sleep(0.05)
        self.assertEqual(len(in_flight), 1, "second activation started while the first was running")

        release.set()
        self.assertTrue(wait_until(lambda: len(self.activated) == 2))
        self.assertEqual(overlapped, [False, False])
        # Only the one that failed, and that this test never listed as pre-existing, is removed
        self.assertNotIn("Cafe", self.deleted)

    def test_access_point_waits_for_the_network_list(self) -> None:
        """Scanning after the access point takes the radio risks the client, so the list comes first."""
        self._patch(wifi_service, "AP_LIST_READY_TIMEOUT", WAIT_TIMEOUT)

        self.service.wifi_connect(wifi_service.ACCESS_POINT_SSID, None)

        sleep(0.05)
        self.assertEqual(self.activated, [], "activated before the list was ready")

        self.listener.list_ready.set()
        self.assertTrue(wait_until(lambda: self.activated == [wifi_service.ACCESS_POINT_SSID]))


class TestDisconnect(WifiServiceTestCase):
    """wifi_disconnect()."""

    def test_disconnect_brings_the_active_connection_down(self) -> None:
        """The active connection is deactivated."""
        self.connection = "Home"
        brought_down: list[str] = []

        def wifi_down(ssid: str) -> bool:
            brought_down.append(ssid)
            return True

        self._patch(wifi_service, "_wifi_down", wifi_down)

        self.service.wifi_disconnect()

        self.assertEqual(brought_down, ["Home"])
        self.assert_no_incidents()

    def test_failure_to_disconnect_is_an_incident(self) -> None:
        """A disconnect that does not take is worth reporting."""
        self.connection = "Home"
        self._patch(wifi_service, "_wifi_down", lambda ssid: False)

        self.service.wifi_disconnect()

        self.assertEqual(INCIDENTS.values(), [wifi_service.WIFI_DISCONNECT_FAILED])

    def test_disconnect_with_nothing_active_does_nothing(self) -> None:
        """Already disconnected is not a failure."""
        self.connection = None

        def wifi_down(ssid: str) -> bool:
            self.fail(f"disconnected '{ssid}' with nothing active")

        self._patch(wifi_service, "_wifi_down", wifi_down)

        self.service.wifi_disconnect()

        self.assert_no_incidents()


class TestStop(WifiServiceTestCase):
    """stop()."""

    def test_stop_stops_the_listener_and_clears_the_burst_flags(self) -> None:
        """Everything the next start() needs to see reset, is reset."""
        self.service.start()
        self.wait_for_burst()

        self.service.stop()

        self.assertEqual(self.listener.safe_stop_calls, 1)
        self.assertFalse(self.listener.is_alive())
        self.assertFalse(self.listener.list_building.is_set())
        self.assertFalse(self.listener.list_ready.is_set())
        self.assertTrue(self.service._stopping.is_set())    # pylint: disable=protected-access

    def test_stop_before_start_is_harmless(self) -> None:
        """Stopping something that was never started is not a failure."""
        self.service.stop()

        self.assertEqual(self.listener.safe_stop_calls, 1)
        self.assert_no_incidents()


class TestSingleton(unittest.TestCase):
    """The decorated class, rather than the per-test instances the other cases use."""

    def setUp(self) -> None:
        # One instance serves every test in this class, and it is never stopped, so start from a known state
        # rather than from whatever the previous test left on it.
        listener = wifi_service.WifiService().nm_listener
        listener.list_building.clear()
        listener.list_ready.clear()

    def test_every_construction_returns_the_same_service(self) -> None:
        """oradio_control and WebService must not end up with two of these."""
        self.assertIs(wifi_service.WifiService(), wifi_service.WifiService())

    def test_construction_does_not_re_initialise(self) -> None:
        """A second construction leaves the listener and its state alone."""
        first = wifi_service.WifiService()
        listener = first.nm_listener
        listener.list_ready.set()

        second = wifi_service.WifiService()

        self.assertIs(second.nm_listener, listener)
        self.assertTrue(second.nm_listener.list_ready.is_set())

    def test_construction_starts_nothing(self) -> None:
        """Constructing is not starting: no listener thread, and no scan burst behind it."""
        service = wifi_service.WifiService()

        self.assertFalse(service.nm_listener.is_alive())
        self.assertFalse(service.nm_listener.list_building.is_set())
        self.assertFalse(service.nm_listener.list_ready.is_set())


if __name__ == "__main__":
    unittest.main(verbosity=2)
