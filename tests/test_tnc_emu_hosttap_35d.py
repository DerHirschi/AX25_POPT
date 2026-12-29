"""
PRIO 35d: watch the host mode of a TNC2-EMU port in the TNC terminal window (read only).
* HostTap (ax25/ax25_ports/tnc_emu/hosttap.py): memory only, bounded (oldest first, counted), stop forgets;
* HostTrace (gui/tnc_term/host_trace.py): readable lines, polls hidden on request, ^X for control bytes;
* the port: off by default, copies only bytes exchanged in host mode, never changes the traffic, stopped with
  the port; the model: start/stop, lines forgotten on stop, not while the window is the terminal;
* nothing of the trace reaches a log.
"""
import logging
import socket
import time
import unittest

import cli  # noqa: F401  import order (circular imports in PoPT)
from ax25.ax25_ports.tnc_emu.hostmode import build_block, resp_short, resp_text, resp_data, C_MSG, C_CONN_INFO
from ax25.ax25_ports.tnc_emu.hosttap import HostTap, IN, OUT
from gui.tnc_term.host_trace import HostTrace, show
from core.tnc_term_targets import LocalTargets
from gui.tnc_term.term_model import TermModel
from tests.test_tnc_emu_port import PORT_ID, setup_port_cfg, make_handler
from tests.test_tnc_emu_term import PortHandler
from tests.display_ok import display_ok

SECRET = b'geheimer Nutzertext'


class TestHostTap(unittest.TestCase):
    def test_put_take_bound_stop(self):
        tap = HostTap(max_bytes=10)
        tap.put(IN, b'abc')
        tap.put(OUT, b'')
        tap.put(OUT, b'defgh')
        self.assertEqual(tap.take(), [(IN, b'abc'), (OUT, b'defgh')])
        self.assertEqual(tap.take(), [])
        tap.put(IN, b'123456')
        tap.put(IN, b'7890ab')               # 12 > 10: the oldest chunk goes
        self.assertEqual(tap.take(), [(IN, b'7890ab')])
        self.assertEqual(tap.dropped, 6)
        tap.put(IN, b'x')
        tap.stop()
        tap.put(IN, b'y')
        self.assertEqual(tap.take(), [])
        self.assertTrue(tap.stopped)


class TestHostTrace(unittest.TestCase):
    def test_lines(self):
        trace = HostTrace(hide_polls=True)
        chunks = [(IN, build_block(0, True, b'G')), (OUT, resp_short(0)),
                  (IN, build_block(1, True, b'C MD1ABC')), (OUT, resp_text(1, C_MSG, 'CONNECTED to MD1ABC')),
                  (IN, build_block(1, False, b'hallo\r')), (OUT, resp_data(1, C_CONN_INFO, b'ok\r'))]
        self.assertEqual(trace.decode(chunks), ['-> ch  1 CMD   C MD1ABC', '<- ch  1 MSG   CONNECTED to MD1ABC',
                                                '-> ch  1 D6    hallo^M', '<- ch  1 DATA  ok^M'])
        self.assertEqual(trace.hidden, 2)
        trace.hide_polls = False
        self.assertEqual(trace.decode([(IN, build_block(0, True, b'G')), (OUT, resp_short(0))]),
                         ['-> ch  0 CMD   G', '<- ch  0 OK'])

    def test_split_blocks_and_garbage(self):
        trace = HostTrace()
        block = build_block(2, True, b'I MD1XYZ')
        self.assertEqual(trace.decode([(IN, block[:4])]), [])
        self.assertEqual(trace.decode([(IN, block[4:])]), ['-> ch  2 CMD   I MD1XYZ'])
        lines = trace.decode([(OUT, b'\x01\x09zz')])         # unknown code: shown raw, reader starts over
        self.assertTrue(lines[0].startswith('<- ?'))
        self.assertEqual(trace.decode([(OUT, resp_text(0, C_MSG, 'x'))]), ['<- ch  0 MSG   x'])
        self.assertEqual(show(b'a\x00\x1b\x7f\xe4'), 'a^@^[^?ä')


class TestPortTap(unittest.TestCase):
    """ a real TNC2-EMU port with an external host mode client over TCP """
    def setUp(self):
        from ax25.ax25_ports.ax25Port_TNC2EMU import TNC2EMUPort
        setup_port_cfg({'start_mode': 'terminal', 'channels': 4})
        self.port = TNC2EMUPort(PORT_ID, make_handler())
        self.model = TermModel(LocalTargets(PortHandler(self.port)))
        self.sock = socket.create_connection(self.port.transport.local_address, timeout=2)
        self.sock.settimeout(0.05)
        self.spin(lambda: self.port.transport.connected)
        self.got = b''

    def tearDown(self):
        self.sock.close()
        self.model.stop_tap()
        self.port.close_device()

    def spin(self, cond, limit=2.0):
        end = time.monotonic() + limit
        while time.monotonic() < end:
            self.port._rx()
            try:
                self.got += self.sock.recv(4096) or b''
            except (socket.timeout, OSError, AttributeError):
                pass
            if cond():
                return True
        return False

    def host_on(self):
        self.sock.sendall(b'\x1bJHOST1\r')
        self.assertTrue(self.spin(lambda: self.port.session.mode == 'host'))

    def test_off_by_default_and_unchanged_traffic(self):
        self.assertIsNone(self.port.host_tap)
        self.host_on()
        self.got = b''
        self.sock.sendall(build_block(1, True, b'I MD1XYZ') + build_block(1, True, b'I'))
        self.spin(lambda: False, 0.3)
        without = self.got
        self.assertTrue(without)
        self.got = b''
        self.assertTrue(self.model.start_tap(PORT_ID))
        self.sock.sendall(build_block(1, True, b'I MD1XYZ') + build_block(1, True, b'I'))
        self.spin(lambda: False, 0.3)
        self.assertEqual(self.got, without)                  # the tap changes nothing on the wire

    def test_trace_only_in_host_mode(self):
        self.assertTrue(self.model.start_tap(PORT_ID))
        self.assertTrue(self.model.tap_waiting())
        self.sock.sendall(b'\x1bI MD1ABC\r')                 # terminal mode: not copied
        self.spin(lambda: False, 0.2)
        self.assertEqual(self.model.poll(), '')
        self.host_on()
        self.assertFalse(self.model.tap_waiting())
        self.sock.sendall(build_block(0, True, b'G') + build_block(1, True, b'I MD1XYZ'))
        text = ''
        end = time.monotonic() + 2
        while 'MD1XYZ' not in text and time.monotonic() < end:
            self.spin(lambda: True, 0.05)
            text += self.model.poll()
        self.assertIn('-> ch  1 CMD   I MD1XYZ', text)
        self.assertNotIn('CMD   G', text)                    # polls hidden by default
        self.assertNotIn('JHOST', text)
        self.assertNotIn('MD1ABC', text)

    def test_stop_forgets_and_no_log(self):
        self.host_on()
        self.assertTrue(self.model.start_tap(PORT_ID))
        tap = self.port.host_tap
        with self.assertLogs(level=logging.DEBUG) as logs:
            logging.getLogger().debug('marker')
            self.sock.sendall(build_block(1, False, SECRET))
            self.spin(lambda: bool(tap._chunks), 1.0)
            self.model.poll()
            self.model.stop_tap()
        self.assertTrue(all(SECRET.decode() not in line for line in logs.output))
        self.assertIsNone(self.port.host_tap)
        self.assertTrue(tap.stopped)
        self.assertEqual(tap.take(), [])
        self.assertEqual(list(self.model.lines), [])
        self.assertEqual(self.model.message, ('t2e_term_tap_off', ()))

    def test_not_while_terminal_and_port_stop(self):
        self.sock.close()
        self.spin(lambda: not self.port.transport.connected)
        self.assertTrue(self.model.connect(PORT_ID))
        self.assertFalse(self.model.start_tap(PORT_ID))
        self.model.disconnect()
        self.assertTrue(self.model.start_tap(PORT_ID))
        self.port.close_device()
        self.model.poll()
        self.assertFalse(self.model.tapping)
        self.assertEqual(self.model.message, ('t2e_term_closed', (PORT_ID,)))


class TestTapTexts(unittest.TestCase):
    def test_every_language(self):
        from fnc.str_fnc import get_strTab
        for key in ('t2e_term_tap', 't2e_term_tap_tip', 't2e_term_tap_polls', 't2e_term_tap_polls_tip',
                    't2e_term_tap_on', 't2e_term_tap_wait', 't2e_term_tap_off'):
            texts = [get_strTab(key, lang) for lang in range(11)]
            self.assertTrue(all(texts), key)
            if key != 't2e_term_tap_polls':
                self.assertGreater(len(set(texts)), 8, key)
            for text in texts:
                self.assertEqual(text.count('{}'), texts[1].count('{}'), key)


class TestWindowTap(unittest.TestCase):
    """ the switch in the window: off at start, on/off, text cleared when switched off """
    @classmethod
    def setUpClass(cls):
        import os
        import tkinter as tk
        if not display_ok():
            raise unittest.SkipTest('no display (use xvfb-run)')
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def test_switch(self):
        import tkinter as tk
        from fnc.str_fnc import get_strTab
        from ax25.ax25_ports.ax25Port_TNC2EMU import TNC2EMUPort
        from gui.tnc_term.term_win import TncTermWin
        setup_port_cfg({'start_mode': 'host', 'channels': 4})
        port = TNC2EMUPort(PORT_ID, make_handler())
        self.addCleanup(port.close_device)
        win = TncTermWin.__new__(TncTermWin)
        tk.Toplevel.__init__(win, self.root)
        self.addCleanup(win.destroy)
        win._getTabStr = lambda key: get_strTab(key, 1)
        win._model, win._after_id, win._closed, win._port_ids, win._shown = \
            TermModel(LocalTargets(PortHandler(port))), None, False, [], None
        win._build()
        win._refresh_ports()
        self.assertFalse(win._tap_var.get())
        self.assertIsNone(port.host_tap)
        win._tap_var.set(True)
        win._on_tap()
        self.assertIsNotNone(port.host_tap)
        self.assertEqual(str(win._conn_btn.cget('state')), 'disabled')
        win._append('-> ch  1 CMD   I MD1XYZ\n')
        win._tap_var.set(False)
        win._on_tap()
        self.assertIsNone(port.host_tap)
        self.assertEqual(win._text.get('1.0', 'end').strip(), '')
        self.assertEqual(str(win._conn_btn.cget('state')), 'normal')


if __name__ == '__main__':
    unittest.main()
