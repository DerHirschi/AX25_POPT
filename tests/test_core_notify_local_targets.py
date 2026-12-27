import cli  # noqa: F401  (import order: avoids circular imports)
"""Notification targets 'pr_mail' (local BBS mail to the sysop) and 'popup' (GUI window), user order R31/R32.
Tk-free: the BBS is a stand-in with queue_system_pn, the GUI side is the queue of core/notify/popup.py."""
import unittest
from unittest.mock import patch

from cfg import log_helpers
from cfg.logger_config import logger
from cfg.notify_cfg import getNew_notify_cfg
from core import notify
from core.notify import bbs_mail, popup
from core.notify.bbs_mail import PrMailTarget, build_mail
from core.notify.hub import NotifyHub
from core.notify.popup import PopupTarget
from core.notify.targets import make_target
from gui.notify_popup_model import PopupList

SYSOP = 'MD1ABC'


def setUpModule():
    log_helpers.set_host_key(b'k' * 32)


def tearDownModule():
    log_helpers.set_host_key(None)


class FakeBBS:
    def __init__(self, ok=True):
        self.mails = []
        self.ok = ok

    def queue_system_pn(self, call, topic, text):
        if not self.ok:
            return False
        self.mails.append((call, topic, text))
        return True


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class _BBSCase(unittest.TestCase):
    def setUp(self):
        self.bbs = FakeBBS()
        bbs_mail.set_bbs_provider(lambda: self.bbs)
        self._p = patch('core.notify.bbs_mail.sysop_call', lambda: SYSOP)
        self._p.start()

    def tearDown(self):
        self._p.stop()
        bbs_mail.set_bbs_provider(None)


class TestBuildMail(unittest.TestCase):
    def test_subject_and_body(self):
        subject, body = build_mail('Port 1 is not running\nmore text')
        self.assertEqual(subject, 'PoPT: Port 1 is not running')
        self.assertIn('more text', body)
        self.assertTrue(body.rstrip().endswith('PoPT (Settings > Notifications)'))

    def test_subject_limit_and_no_ip(self):
        subject, body = build_mail('Security: IP banned 192.0.2.7 ' + 'x' * 200 + '\nfrom 192.0.2.8')
        self.assertLessEqual(len(subject), bbs_mail.SUBJECT_MAX)
        self.assertNotIn('192.0.2', subject + body)
        self.assertIn('host-', subject)

    def test_empty_text(self):
        self.assertEqual(build_mail('')[0], 'PoPT: -')


class TestPrMailTarget(_BBSCase):
    def test_built_in_and_external(self):
        target = make_target('pr_mail', {'enabled': True})
        self.assertIsInstance(target, PrMailTarget)
        self.assertFalse(target.local)
        self.assertGreaterEqual(target.min_gap_s, 30)
        self.assertEqual(target.skip_categories, {'pms_mail', 'pms_fwd'})

    def test_default_receiver_is_the_sysop(self):
        target = PrMailTarget('pr_mail', {'enabled': True})
        self.assertEqual(target.problem(), '')
        self.assertTrue(target.send('PoPT MD1ABC started'))
        self.assertEqual(self.bbs.mails[0][:2], (SYSOP, 'PoPT: PoPT MD1ABC started'))

    def test_own_receiver(self):
        target = PrMailTarget('pr_mail', {'enabled': True, 'call': 'md2xyz-1'})
        self.assertTrue(target.send('x'))
        self.assertEqual(self.bbs.mails[0][0], 'MD2XYZ-1')

    def test_several_receivers(self):
        target = PrMailTarget('pr_mail', {'enabled': True, 'call': 'md2xyz-1, MD3ABC md2xyz-1;MD4DEF'})
        self.assertEqual(target.receivers(), ['MD2XYZ-1', 'MD3ABC', 'MD4DEF'])
        self.assertEqual(target.problem(), '')
        self.assertTrue(target.send('x'))
        self.assertEqual([m[0] for m in self.bbs.mails], ['MD2XYZ-1', 'MD3ABC', 'MD4DEF'])
        self.assertEqual(PrMailTarget('pr_mail', {'call': 'MD2XYZ, X'}).problem(), 'receiver call not valid')
        many = ', '.join(f'MD{i}ABC' for i in range(1, 9))
        self.assertEqual(len(PrMailTarget('pr_mail', {'call': many}).receivers()), 5)

    def test_partly_refused_is_no_retry(self):
        calls = []

        class Box:
            def queue_system_pn(self, call, topic, text):
                calls.append(call)
                return call != 'MD3ABC'
        bbs_mail.set_bbs_provider(lambda: Box())
        self.assertTrue(PrMailTarget('pr_mail', {'call': 'MD2XYZ, MD3ABC'}).send('x'))
        bbs_mail.set_bbs_provider(lambda: FakeBBS(ok=False))
        self.assertFalse(PrMailTarget('pr_mail', {'call': 'MD2XYZ, MD3ABC'}).send('x'))

    def test_problems(self):
        with patch('core.notify.bbs_mail.sysop_call', lambda: ''):
            self.assertEqual(PrMailTarget('pr_mail', {}).problem(), 'no receiver call')
        self.assertEqual(PrMailTarget('pr_mail', {'call': 'NO CALL!'}).problem(), 'receiver call not valid')
        bbs_mail.set_bbs_provider(lambda: None)
        self.assertEqual(PrMailTarget('pr_mail', {}).problem(), 'BBS not running')
        bbs_mail.set_bbs_provider(lambda: object())
        self.assertEqual(PrMailTarget('pr_mail', {}).problem(), 'BBS cannot take system mail')
        bbs_mail.set_bbs_provider(None)
        self.assertEqual(PrMailTarget('pr_mail', {}).problem(), 'BBS not running')

    def test_provider_error_is_no_crash(self):
        def broken():
            raise RuntimeError('closing')
        bbs_mail.set_bbs_provider(broken)
        target = PrMailTarget('pr_mail', {})
        self.assertEqual(target.problem(), 'BBS not running')
        self.assertFalse(target.send('x'))

    def test_full_queue_is_a_failed_try(self):
        self.bbs.ok = False
        self.assertFalse(PrMailTarget('pr_mail', {}).send('x'))


def _hub_cfg(targets, **over):
    cfg = getNew_notify_cfg()
    cfg['enabled'] = True
    cfg['targets'] = targets
    for cat in cfg['categories']:
        cfg['categories'][cat] = True
    cfg.update(over)
    return cfg


class TestHubWithPrMail(_BBSCase):
    def make(self, cfg):
        self.clock = Clock()
        hub = NotifyHub(lambda: cfg, lang=lambda: 'EN', station_call=lambda: 'MD1ABC', clock=self.clock)
        hub._cfg = hub.cfg()
        return hub

    def test_no_mail_about_mail(self):
        hub = self.make(_hub_cfg({'pr_mail': {'enabled': True}}))
        hub.publish('pms_mail', 'New PMS mail')
        hub.publish('pms_fwd', 'PMS forward')
        hub.process()
        self.assertEqual(self.bbs.mails, [])
        hub.publish('port_down', 'Port 1 is not running')
        hub.process()
        self.assertEqual([m[1] for m in self.bbs.mails], ['PoPT: Port 1 is not running'])

    def test_throttled(self):
        hub = self.make(_hub_cfg({'pr_mail': {'enabled': True}}))
        hub.publish('port_down', 'a', key='1')
        hub.publish('port_down', 'b', key='2')
        hub.process()
        self.assertEqual(len(self.bbs.mails), 1)
        self.clock.t += bbs_mail.MIN_GAP_S
        hub.process()
        self.assertEqual(len(self.bbs.mails), 2)

    def test_details_only_when_on_and_masked(self):
        hub = self.make(_hub_cfg({'pr_mail': {'enabled': True}}))
        hub.publish('security', 'Security alert', detail='from 192.0.2.9 MD3ABC')
        hub.process()
        self.assertEqual(self.bbs.mails[0][2].split('\n')[0], 'Security alert')
        self.assertNotIn('MD3ABC', self.bbs.mails[0][2])
        hub = self.make(_hub_cfg({'pr_mail': {'enabled': True, 'details': True}}))
        self.clock.t += 100
        hub.publish('security', 'Security alert 2', detail='from 192.0.2.9 MD3ABC')
        hub.process()
        body = self.bbs.mails[-1][2]
        self.assertIn('MD3ABC', body)
        self.assertNotIn('192.0.2.9', body)

    def test_problem_logged_once(self):
        bbs_mail.set_bbs_provider(lambda: None)
        hub = self.make(_hub_cfg({'pr_mail': {'enabled': True}}))
        hub.publish('port_down', 'a')
        with self.assertLogs(logger, 'INFO') as logs:
            hub.process()
            hub.process()
        self.assertEqual(len([r for r in logs.output if 'BBS not running' in r]), 1)
        self.assertTrue(all(r.startswith('INFO') for r in logs.output if 'BBS not running' in r))   # it waits (R71)
        self.assertEqual(hub.status()['problems'], {'pr_mail': 'BBS not running'})


class TestPopupTarget(unittest.TestCase):
    def setUp(self):
        popup.reset()

    def tearDown(self):
        popup.reset()

    def test_with_gui_queued(self):
        popup.set_gui_app(True)
        target = make_target('popup', {'enabled': True})
        self.assertIsInstance(target, PopupTarget)
        self.assertTrue(target.local)
        self.assertTrue(target.send('Port 1 is not running'))
        items = popup.take()
        self.assertEqual([t for _w, t in items], ['Port 1 is not running'])
        self.assertEqual(popup.take(), [])

    def test_without_gui_dropped_with_one_line(self):
        with self.assertLogs(logger, 'INFO') as logs:
            target = PopupTarget('popup', {'enabled': True})
        self.assertIn('no GUI', logs.output[0])
        self.assertTrue(target.send('x'))           # never retried
        self.assertEqual(popup.take(), [])

    def test_queue_bounded(self):
        popup.set_gui_app(True)
        for n in range(popup.QUEUE_MAX + 5):
            popup.put(f'm{n}', now=float(n))
        items = popup.take()
        self.assertEqual(len(items), popup.QUEUE_MAX)
        self.assertEqual(items[0][1], 'm5')

    def test_hub_to_queue(self):
        popup.set_gui_app(True)
        cfg = _hub_cfg({'popup': {'enabled': True, 'details': True}})
        hub = NotifyHub(lambda: cfg, lang=lambda: 'EN', station_call=lambda: 'MD1ABC', clock=Clock())
        hub._cfg = hub.cfg()
        hub.publish('sysop_bell', 'Sysop bell on channel 2', detail='MD3ABC: hello')
        hub.process()
        self.assertEqual([t for _w, t in popup.take()], ['Sysop bell on channel 2\nMD3ABC: hello'])


class TestCreateNotify(unittest.TestCase):
    def tearDown(self):
        popup.reset()
        bbs_mail.set_bbs_provider(None)

    def test_providers_from_the_core(self):
        bbs = FakeBBS()

        class Core:
            def __init__(self, gui):
                self.gui = gui

            def is_gui_app(self):
                return self.gui

            def get_bbs(self):
                return bbs

        class Cfg:
            @staticmethod
            def get_notify_cfg():
                return getNew_notify_cfg()

        with patch('core.notify.port_states', lambda core: {}):
            notify.create_notify(Cfg, popt_core=Core(False))
            self.assertFalse(popup.gui_app())
            self.assertIs(bbs_mail._bbs(), bbs)
            notify.create_notify(Cfg, popt_core=Core(True))
            self.assertTrue(popup.gui_app())
        notify.uninstall()
        self.assertIsNone(bbs_mail._bbs())


class TestPopupList(unittest.TestCase):
    def test_ack_and_rows(self):
        lst = PopupList()
        lst.add([(0.0, 'one'), (1.0, 'two\nsecond line'), (2.0, 'three\x1b[31m')])
        self.assertEqual(len(lst), 3)
        rows = lst.rows()
        self.assertTrue(rows[1].endswith('two | second line'))
        self.assertNotIn('\x1b', rows[2])
        self.assertNotIn('\x1b', lst.text(2))
        self.assertEqual(lst.text(1), 'two\nsecond line')
        self.assertTrue(lst.ack(1))
        self.assertFalse(lst.ack(5))
        self.assertEqual([r.split('  ', 1)[1] for r in lst.rows()], ['one', 'three?[31m'])
        lst.ack_all()
        self.assertEqual(len(lst), 0)
        self.assertEqual(lst.text(0), '')

    def test_bounded(self):
        lst = PopupList(list_max=3)
        lst.add([(float(n), f'm{n}') for n in range(5)])
        self.assertEqual(len(lst), 3)
        self.assertEqual(lst.lost, 2)
        self.assertTrue(lst.rows()[0].endswith('m2'))


if __name__ == '__main__':
    unittest.main()
