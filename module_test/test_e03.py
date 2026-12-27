#  ####   #####     ##    #####      #     ####
# #    #  #    #   #  #   #    #     #    #    #
# #    #  #    #  #    #  #    #     #    #    #
# #    #  #####   ######  #    #     #    #    #
# #    #  #   #   #    #  #    #     #    #    #
#  ####   #    #  #    #  #####      #     ####
#
# @author:        Oradio4 contributors
# @copyright:     Oradio Stichting
# @license:       GNU General Public License (GPL)
# @organization:  Oradio Stichting
# @version:       See Git history
# @email:         oradioinfo@stichtingoradio.nl
# @status:        Automated NFC experiment test
# @summary:       One AP request and repeated reads in the E03 launcher
#
# Importing the real Oradio application would start services, so this
# suite uses a fake command queue, clock and state signals. It protects
# the scenario where a Galaxy declines the first join offer and reads
# the same tag again while the first portal is still active.

"""Simulate the Android NFC-to-portal handoff without importing Oradio control."""
from pathlib import Path
import tempfile
from threading import Event
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import e03


class TouchConnectTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.home = Path(folder)
        self.enterContext(patch.object(e03.Path, 'home', return_value=self.home))
        self.now = 10
        self.enterContext(patch.object(e03, 'time', SimpleNamespace(monotonic=lambda: self.now)))
        self.events = self.enterContext(patch.object(e03, 'log'))
        self.runner = self.enterContext(patch.object(e03, 'run', return_value=0))
        self.stop = Event()
        self.control = SimpleNamespace(usb_present=Event(), web_service_active=Event(),
                                       Commands=Mock(), CommandMessage=Mock(),
                                       BUTTON_SOURCE='button', BUTTON_LONG_PRESS_PLAY='play long')
        self.control.usb_present.set()
        self.content = e03.open_wifi_file('OradioAP')

    def test_repeat_read_during_portal_does_not_request_ap_again(self):
        def read(mode, content, stopping, *, on_read):
            self.assertEqual(mode, 'touch-connect')
            self.assertEqual(content, self.content)
            self.assertFalse(stopping())
            on_read()
            self.now += 3
            self.assertFalse(stopping())
            self.control.web_service_active.set()
            self.assertFalse(stopping())
            self.now += e03.ARM_SECONDS
            self.assertFalse(stopping())
            on_read()
            self.assertFalse(stopping())
            self.control.web_service_active.clear()
            self.assertTrue(stopping())
            return 0

        self.runner.side_effect = read
        e03.experiment(self.control, self.content, self.stop)
        self.control.CommandMessage.assert_called_once_with('button', 'play long')
        self.control.Commands.publish.assert_called_once_with(self.control.CommandMessage.return_value)
        self.events.assert_any_call('e03_ap_requested')
        self.events.assert_any_call('e03_ap_active', delay_seconds=3)
        self.events.assert_any_call('e03_repeat_read', portal_active=True)
        self.events.assert_any_call('e03_portal_closed')

    def test_without_completed_read_does_not_request_ap(self):
        e03.experiment(self.control, self.content, self.stop)
        self.control.Commands.publish.assert_not_called()

    def test_already_active_portal_prevents_arming(self):
        self.control.web_service_active.set()
        e03.experiment(self.control, self.content, self.stop)
        self.runner.assert_not_called()
        self.control.Commands.publish.assert_not_called()

    def test_usb_removal_suppresses_request(self):
        def read(mode, content, stopping, *, on_read):
            self.control.usb_present.clear()
            self.assertTrue(stopping())
            on_read()
            return 0

        self.runner.side_effect = read
        e03.experiment(self.control, self.content, self.stop)
        self.control.Commands.publish.assert_not_called()

    def test_busy_controller_prevents_arming(self):
        with open(self.home / e03.LOCK_NAME, 'a') as lock:
            e03.fcntl.flock(lock, e03.fcntl.LOCK_EX | e03.fcntl.LOCK_NB)
            e03.experiment(self.control, self.content, self.stop)
        self.runner.assert_not_called()
        self.control.Commands.publish.assert_not_called()

    def test_unconfirmed_ap_does_not_retry(self):
        def read(mode, content, stopping, *, on_read):
            on_read()
            self.now += e03.AP_REPORT_SECONDS
            self.assertTrue(stopping())
            return 0

        self.runner.side_effect = read
        e03.experiment(self.control, self.content, self.stop)
        self.control.Commands.publish.assert_called_once()
        self.events.assert_any_call('e03_ap_not_confirmed')
