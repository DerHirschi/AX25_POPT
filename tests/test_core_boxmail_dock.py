""" KOORDINATION>CORE-107 (R62b, BBS-146): the docking points of the core's box mail hub, with a fake hub """
import inspect
import os
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order)
from ax25.ax25_l3.ax25Connection import AX25Conn
from ax25.ax25_netrom.l4_session import NetRomL4Session as L4Session
from core.boxmail import hub as H
from core.core_tasker import PoPTCoreTasker
from core.popt_core import PoPTCore
from core.ui_port import areas, events, roles
from log_assert import assert_no_logs

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class FakeHub:
    def __init__(self, on=True, fail=False):
        self.on, self.fail, self.fed, self.ticks = on, fail, [], 0

    def feed(self, conn, kind, data):
        if self.fail:
            raise RuntimeError('broken hub')
        self.fed.append((kind, data))

    def tick(self):
        self.ticks += 1


class Buf:
    def __init__(self):
        self.got = []

    def buffer_write(self, item):
        self.got.append(item)


def conn(**kw):
    fields = dict(ft_obj=None, pipe=None, app_bind=None, rx_tx_buf_guiData=Buf())
    fields.update(kw)
    return SimpleNamespace(**fields)


class HubCase(unittest.TestCase):
    def use(self, fake):
        H.attach(SimpleNamespace(), hub=fake)
        self.addCleanup(H.detach)
        return fake


class TestTaps(HubCase):
    PATHS = ((AX25Conn, '_send_gui_QSO_rx', 'RX'), (AX25Conn, '_send_gui_QSO_tx', 'TX'),
             (L4Session, '_send_gui_QSO_rx', 'RX'), (L4Session, '_send_gui_QSO_tx', 'TX'))

    def test_every_path_feeds_the_hub_and_the_qso(self):
        for cls, name, kind in self.PATHS:
            with self.subTest(cls=cls.__name__, name=name):
                fake, c = self.use(FakeHub()), conn(ch_index=3)
                getattr(cls, name)(c, b'hello')
                self.assertEqual(fake.fed, [(kind, b'hello')])
                # P151 (e44db5fb1): the entry carries the channel it was written on (streams.pump_qso files it there)
                self.assertEqual(c.rx_tx_buf_guiData.got, [(kind, b'hello', 3)])

    def test_after_the_ft_pipe_app_checks(self):
        for cls, name, _kind in self.PATHS:
            for kw in ({'ft_obj': object()}, {'pipe': object()}):
                with self.subTest(cls=cls.__name__, name=name, kw=list(kw)):
                    fake = self.use(FakeHub())
                    getattr(cls, name)(conn(**kw), b'x')
                    self.assertEqual(fake.fed, [])
        fake = self.use(FakeHub())
        AX25Conn._send_gui_QSO_rx(conn(app_bind=object()), b'x')
        self.assertEqual(fake.fed, [])

    def test_off_or_not_attached_no_feed(self):
        fake = self.use(FakeHub(on=False))
        AX25Conn._send_gui_QSO_rx(conn(), b'x')
        self.assertEqual(fake.fed, [])
        H.detach()
        c = conn(ch_index=2)
        L4Session._send_gui_QSO_tx(c, b'x')
        self.assertEqual(c.rx_tx_buf_guiData.got, [('TX', b'x', 2)])         # P151: with its channel

    def test_failing_hub_never_breaks_the_path(self):
        for cls, name, kind in self.PATHS:
            with self.subTest(cls=cls.__name__, name=name):
                self.use(FakeHub(fail=True))
                c = conn(ch_index=5)
                with mock.patch.object(H, 'log_throttled') as log:      # throttled: patched to see each call
                    getattr(cls, name)(c, b'y')
                log.assert_called_once()
                self.assertEqual(c.rx_tx_buf_guiData.got, [(kind, b'y', 5)])


class TestCore(HubCase):
    def test_attach_at_start_detach_at_end(self):
        made = []
        with mock.patch.object(H, 'BoxMailHub', side_effect=lambda **kw: made.append(kw) or FakeHub()):
            PoPTCore._attach_boxmail(SimpleNamespace())
        self.addCleanup(H.detach)
        self.assertIsInstance(H.get_hub(), FakeHub)
        PoPTCore._detach_boxmail()
        self.assertIsNone(H.get_hub())

    def test_failing_attach_logged_start_goes_on(self):
        with mock.patch.object(H, 'BoxMailHub', side_effect=RuntimeError('no hub')), \
                self.assertLogs('PoPT', 'ERROR'):
            PoPTCore._attach_boxmail(SimpleNamespace())
        self.assertIsNone(H.get_hub())

    def test_close_detaches_unconditionally(self):
        src = inspect.getsource(PoPTCore.close_popt)
        line = next(ln for ln in src.splitlines() if "step('box mail hub'" in ln)
        self.assertEqual(len(line) - len(line.lstrip()), 8)        # not under an if: also after a half start
        self.assertIn('self._attach_boxmail()', inspect.getsource(PoPTCore._init_parts))

    def test_tasker_ticks_the_hub(self):
        fake = self.use(FakeHub())
        PoPTCoreTasker._boxmail_task()
        self.assertEqual(fake.ticks, 1)
        self.assertIn('self._add_task_to_q(self._boxmail_task)', inspect.getsource(PoPTCoreTasker._1sec_task))
        H.detach()
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            PoPTCoreTasker._boxmail_task()


class TestFacade(unittest.TestCase):
    def test_area_event_role_tk_handler(self):
        self.assertIn('core.boxmail.boxmail_ui_port', areas.AREA_MODULES)
        self.assertEqual(events.KINDS['boxmail_changed'], ('own', 'box'))
        self.assertEqual(roles.KIND_ROLE['boxmail_changed'], 'operator')
        with open(os.path.join(REPO, 'gui', 'guiMain', 'ui_events_tk.py'), encoding='utf-8') as f:
            self.assertIn('def _ev_boxmail_changed(self, f: dict):', f.read())    # Tk not imported here


if __name__ == '__main__':
    unittest.main()
