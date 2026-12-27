"""Notify pr_mail at the end of PoPT (live log, KOORDINATION R71): close_popt dropped the BBS provider of pr_mail
(uninstall_notify) before the hub's stop sent "PoPT <station> stopped" - the message found 'BBS not running' and
was lost. Now the hub stops first. 'BBS not running' is a problem pr_mail waits out (the message stays in the
outbox): INFO, no WARNING. Own tests of DEV-BBS, invented calls."""
import cli  # noqa: F401  (import order: avoids circular imports)
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from cfg.logger_config import logger
from core import notify
from core.notify import bbs_mail
from core.notify.hub import NotifyHub
from test_core_notify_local_targets import FakeBBS, SYSOP, _hub_cfg

from log_assert import assert_no_logs


class Stub:
    """ PoPTCore without its parts: close_popt only records its steps """
    def __init__(self):
        self.steps = []
        self._notify = SimpleNamespace(stop=lambda **kw: None)

    def __getattr__(self, name):
        return None

    def _close_step(self, name, fnc, *args, **kwargs):
        self.steps.append(name)

    def data_dir_ok(self):
        return True


class TestCloseOrder(unittest.TestCase):
    def test_the_hub_stops_before_it_is_uninstalled(self):
        from core.popt_core import PoPTCore
        stub = Stub()
        try:
            PoPTCore.close_popt(stub, save=False)
        except Exception:       # noqa: BLE001 - the stub has no parts; the notify steps come first
            pass
        self.assertLess(stub.steps.index('notify'), stub.steps.index('notify uninstall'))


class TestStopMessage(unittest.TestCase):
    def setUp(self):
        self.bbs = FakeBBS()
        bbs_mail.set_bbs_provider(lambda: self.bbs)
        patcher = patch('core.notify.bbs_mail.sysop_call', lambda: SYSOP)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(bbs_mail.set_bbs_provider, None)
        self.addCleanup(notify.uninstall)

    def hub(self):
        cfg = _hub_cfg({'pr_mail': {'enabled': True}})
        hub = NotifyHub(lambda: cfg, lang=lambda: 'EN', station_call=lambda: 'MD1ABC')
        notify.install(hub)
        hub.start()
        return hub

    def test_stop_then_uninstall_mails_the_stop(self):
        hub = self.hub()
        hub.stop(timeout=3.0)                   # the order of close_popt now
        notify.uninstall()
        subjects = [mail[1] for mail in self.bbs.mails]
        self.assertTrue(any('MD1ABC' in s and 'stop' in s.lower() for s in subjects), subjects)

    def test_the_old_order_lost_it(self):
        hub = self.hub()
        notify.uninstall()                      # before R71: the provider went first
        with self.assertLogs(logger, 'INFO'):
            hub.stop(timeout=0.5)
        self.assertFalse(any('stop' in mail[1].lower() for mail in self.bbs.mails))


class TestLevel(unittest.TestCase):
    def test_waiting_is_info_other_problems_warn(self):
        bbs_mail.set_bbs_provider(lambda: None)
        self.addCleanup(bbs_mail.set_bbs_provider, None)
        with patch('core.notify.bbs_mail.sysop_call', lambda: SYSOP):
            hub = NotifyHub(lambda: _hub_cfg({'pr_mail': {'enabled': True}}), lang=lambda: 'EN',
                            station_call=lambda: 'MD1ABC')
            hub._cfg = hub.cfg()
            hub.publish('port_down', 'a')
            with assert_no_logs(self, logger, 'WARNING'):
                hub.process()
            self.assertEqual(hub.status()['problems'], {'pr_mail': 'BBS not running'})
            self.assertEqual(len(hub._outbox['pr_mail']), 1)            # it waits
        hub = NotifyHub(lambda: _hub_cfg({'pr_mail': {'enabled': True, 'call': 'kein call!'}}), lang=lambda: 'EN',
                        station_call=lambda: 'MD1ABC')
        hub._cfg = hub.cfg()
        hub.publish('port_down', 'a')
        with self.assertLogs(logger, 'WARNING'):
            hub.process()


if __name__ == '__main__':
    unittest.main()
