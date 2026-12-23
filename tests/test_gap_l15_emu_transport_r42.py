"""Gap audit r42 part 2, L15 (KOORDINATION>TNC-19): TNC2-EMU client device problems the sysop never saw.

Serial 'open failed' (every 60 s) and a pty link not made stood only in the log; the port looked running, the
client got no connection. The real /dev/pts/N (new with every start) was shown nowhere. Now: the transport
reports events (on_notice), the port turns them into one monitor line (throttled), and the port settings show
the device of the running port or what fails (tnc2emu_model.live_device).
Counter checks: a link that is made gives no failure line; the serial line comes once, not every attempt.
"""
import os
import shutil
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_ports import port_notice
from ax25.ax25_ports.ax25Port_TNC2EMU import TNC2EMUPort
from ax25.ax25_ports.tnc_emu.transport import PtyTransport, SerialTransport
from cfg.string_tab import STR_TABLE
from gui.settings.port_settings import tnc2emu_model

PORT_ID = 6


def recorder():
    seen = []
    return seen, lambda key, *args: seen.append((key,) + args)


@unittest.skipUnless(hasattr(os, 'openpty') and sys.platform != 'win32', 'no pty here')
class TestPty(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='l15_')
        self.addCleanup(shutil.rmtree, self.dir, True)

    def _open(self, link):
        tr = PtyTransport({'pty_link': link}, PORT_ID)
        seen, tr.on_notice = recorder()
        with self.assertLogs('PoPT', 'INFO'):
            tr.open()
        self.addCleanup(tr.close)
        return tr, seen

    def test_ready_names_the_device(self):
        link = os.path.join(self.dir, 'tnc')
        tr, seen = self._open(link)
        self.assertEqual(seen, [('t2e_sysmsg_pty_ready', tr.slave_name, link)])
        self.assertTrue(tr.slave_name.startswith('/dev/'))
        self.assertEqual(tr.device_name(), f'{tr.slave_name} ({link})')
        self.assertEqual(tr.problem, '')

    def test_link_not_made(self):
        link = os.path.join(self.dir, 'plainfile')
        with open(link, 'w') as fh:
            fh.write('x')
        tr, seen = self._open(link)
        self.assertEqual(seen[0][0], 't2e_sysmsg_pty_link_failed')
        self.assertEqual(seen[0][1], link)
        self.assertEqual(seen[0][3], tr.slave_name)
        self.assertEqual(seen[1], ('t2e_sysmsg_pty_ready', tr.slave_name, '-'))
        self.assertIn(link, tr.problem)
        self.assertEqual(tnc2emu_model.live_device(SimpleNamespace(transport=tr)), (tr.slave_name, tr.problem))

    def test_closed_no_device(self):
        tr = PtyTransport({}, PORT_ID)
        self.assertEqual(tr.device_name(), '')


class TestSerial(unittest.TestCase):
    def test_open_failed_reported_each_attempt_and_cleared(self):
        now = [0.0]
        tr = SerialTransport({'ser_dev': '/dev/nonexistent-l15'}, PORT_ID, clock=lambda: now[0])
        seen, tr.on_notice = recorder()
        with mock.patch.object(tr, '_open_device', side_effect=OSError('no such device')), \
                self.assertLogs('PoPT', 'WARNING'):
            tr.poll(0)
            now[0] += 61
            tr.poll(0)
        self.assertEqual([s[0] for s in seen], ['t2e_sysmsg_ser_open_failed'] * 2)
        self.assertIn('no such device', tr.problem)
        now[0] += 61
        with mock.patch.object(tr, '_open_device', return_value=mock.Mock()), self.assertLogs('PoPT', 'INFO'):
            tr.poll(0)
        self.assertEqual(tr.problem, '')


class TestPortLine(unittest.TestCase):
    def setUp(self):
        port_notice.reset()
        self.addCleanup(port_notice.reset)
        self.sent = []
        self.port = SimpleNamespace(port_id=PORT_ID, _popt_handler=SimpleNamespace(
            api=SimpleNamespace(sysmsg_to_gui=self.sent.append)))

    def test_one_line_per_event_throttled(self):
        for _n in range(5):
            TNC2EMUPort._on_transport_notice(self.port, 't2e_sysmsg_ser_open_failed', '/dev/ttyS9', 60.0)
        self.assertEqual(len(self.sent), 1)
        self.assertIn('/dev/ttyS9', self.sent[0])
        self.assertIn('60', self.sent[0])

    def test_new_pty_name_new_line(self):
        TNC2EMUPort._on_transport_notice(self.port, 't2e_sysmsg_pty_ready', '/dev/pts/3', '-')
        TNC2EMUPort._on_transport_notice(self.port, 't2e_sysmsg_pty_ready', '/dev/pts/4', '-')
        self.assertEqual(len(self.sent), 2)


class TestLiveDevice(unittest.TestCase):
    def test_none(self):
        self.assertEqual(tnc2emu_model.live_device(None), ('', ''))
        self.assertEqual(tnc2emu_model.live_device(SimpleNamespace(transport=None)), ('', ''))


class TestTexts(unittest.TestCase):
    def test_every_language(self):
        for key, args in (('t2e_sysmsg_pty_ready', ('6', '/dev/pts/3', '-')),
                          ('t2e_sysmsg_pty_link_failed', ('6', '/x', 'why', '/dev/pts/3')),
                          ('t2e_sysmsg_ser_open_failed', ('6', '/dev/ttyS0', 60.0)),
                          ('t2e_live_device', ('/dev/pts/3',)), ('t2e_live_problem', ('x',))):
            texts = STR_TABLE[key]
            self.assertEqual(len(texts), 11, key)
            for text in texts:
                text.format(*args)


if __name__ == '__main__':
    unittest.main()
