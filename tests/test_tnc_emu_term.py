"""DEV-TNC PRIO 35: TNC terminal window - Tk free model (decoder, history, refused ESC lines, model against a
real TNC2-EMU port) and the window under xvfb (open, send, close)."""
import gc
import socket
import threading
import time
import tkinter as tk
import unittest
from types import SimpleNamespace

import cli  # noqa: F401  import order (circular imports in PoPT)
from core.tnc_term_targets import LocalTargets
from gui.tnc_term.term_model import TermDecoder, History, TermModel, refused_command, refused_line, MAX_LINES
from tests.test_tnc_emu_port import PORT_ID, setup_port_cfg, make_handler


class TestDecoder(unittest.TestCase):
    def test_line_ends_and_control_bytes(self):
        d = TermDecoder()
        self.assertEqual(d.decode(b'a\r\nb\rc\nd'), 'a\nb\nc\nd')
        self.assertEqual(d.decode(b'x\r'), 'x\n')
        self.assertEqual(d.decode(b'\ny'), 'y')                 # CR LF split over two chunks
        self.assertEqual(d.decode(b'\x07\x01\x1b\x7f\t\xe4'), '^A^[^?\tä')


class TestHistory(unittest.TestCase):
    def test_up_down(self):
        h = History(3)
        for line in ('a', 'b', 'b', 'c', 'd'):
            h.add(line)
        self.assertEqual([h.prev(), h.prev(), h.prev(), h.prev()], ['d', 'c', 'b', 'b'])
        self.assertEqual([h.next(), h.next(), h.next()], ['c', 'd', ''])
        self.assertEqual(History().prev(), '')


class TestRefused(unittest.TestCase):
    def test_esc_inside_pasted_text(self):
        """ review R21a/R22a SOLL-1: TF starts a command at any ESC of a line, not only at its start """
        self.assertEqual(refused_line('hallo\x1bJHOST1'), 't2e_term_no_host')
        self.assertEqual(refused_line('\x1bjhost 1'), 't2e_term_no_host')
        self.assertEqual(refused_line('x\x1bI MD1ABC\x1b@K'), 't2e_term_no_kiss')
        self.assertEqual(refused_line('JHOST1'), '')                  # plain text without ESC: data, harmless
        self.assertEqual(refused_line('\x1bI MD1ABC'), '')

    def test_host_and_kiss_refused(self):
        for line in ('JHOST1', 'jhost 1', ' JHOST01', '@K', '@k'):
            self.assertTrue(refused_command(line), line)
        for line in ('JHOST0', 'JHOST', 'I MD1ABC', 'S1', 'K 1'):
            self.assertEqual(refused_command(line), '', line)


class PortHandler:
    def __init__(self, port):
        self.port = port

    def get_all_ports(self):
        return {PORT_ID: self.port}


class TestModelOnPort(unittest.TestCase):
    def setUp(self):
        from ax25.ax25_ports.ax25Port_TNC2EMU import TNC2EMUPort
        setup_port_cfg({'start_mode': 'terminal', 'channels': 4})
        self.port = TNC2EMUPort(PORT_ID, make_handler())
        self.model = TermModel(LocalTargets(PortHandler(self.port)))
        self.sock = None

    def tearDown(self):
        if self.sock is not None:
            self.sock.close()
        self.model.disconnect()
        self.port.close_device()

    def run_port(self, cond, limit=2.0):
        text = ''
        end = time.monotonic() + limit
        while time.monotonic() < end:
            self.port._rx()
            text += self.model.poll()
            if cond(text):
                break
        return text

    def test_ports_and_connect(self):
        self.assertEqual(self.model.ports(), [(PORT_ID, f'{PORT_ID}: TF')])
        self.assertTrue(self.model.connect(PORT_ID))
        self.assertEqual(self.model.message, ('t2e_term_connected', (PORT_ID,)))
        self.assertIn('PoPT TNC2-Emulator', self.run_port(lambda t: 'Channel' in t))
        self.assertEqual(self.model.channel_count(), 4)
        self.assertEqual(self.model.locked(), ())

    def test_commands_and_channel(self):
        self.model.connect(PORT_ID)
        self.run_port(lambda t: 'Channel' in t)
        self.assertTrue(self.model.send_line('I MD1XYZ', command=True))
        self.assertIn('MD1XYZ', self.run_port(lambda t: 'MD1XYZ' in t))
        self.assertTrue(self.model.select_channel(2))
        self.run_port(lambda t: self.model.channel() == 2)
        self.assertEqual(self.model.channel(), 2)
        self.assertEqual(self.model.history.prev(), '\x1bI MD1XYZ')

    def test_pasted_esc_jhost_refused(self):
        """ the bypass from review R21a: ESC JHOST1 pasted into a text line """
        self.model.connect(PORT_ID)
        self.run_port(lambda t: 'Channel' in t)
        self.assertFalse(self.model.send_line('\x1bJHOST1'))
        self.assertFalse(self.model.send_line('I MD1ABC\x1bJHOST1', command=True))
        self.assertEqual(self.model.message, ('t2e_term_no_host', ()))
        self.run_port(lambda t: False, 0.2)
        self.assertEqual(self.port.session.mode, 'terminal')

    def test_jhost_refused_input_kept(self):
        self.model.connect(PORT_ID)
        self.assertFalse(self.model.send_line('JHOST1', command=True))
        self.assertEqual(self.model.message, ('t2e_term_no_host', ()))
        self.run_port(lambda t: False, 0.2)
        self.assertEqual(self.port.session.mode, 'terminal')
        self.assertEqual(self.model.history.prev(), '')

    def test_busy_when_tcp_client_is_there(self):
        self.sock = socket.create_connection(self.port.transport.local_address, timeout=2)
        end = time.monotonic() + 2
        while time.monotonic() < end and not self.port.transport.connected:
            self.port._rx()
        self.assertFalse(self.model.connect(PORT_ID))
        self.assertEqual(self.model.message, ('t2e_term_busy', (PORT_ID, 'tcp 127.0.0.1')))
        self.assertEqual(self.model.occupant(PORT_ID), 'tcp 127.0.0.1')

    def test_locked_in_host_start_mode(self):
        self.port.session.mode = 'host'
        self.model.connect(PORT_ID)
        self.assertEqual(self.model.locked(), ('t2e_term_locked', ('host',)))
        self.assertFalse(self.model.send_line('hallo'))

    def test_port_stops(self):
        self.model.connect(PORT_ID)
        self.run_port(lambda t: 'Channel' in t)
        self.port.close_device()
        self.model.poll()
        self.assertFalse(self.model.connected)
        self.assertEqual(self.model.message, ('t2e_term_closed', (PORT_ID,)))

    def test_refused_at_takeover_shows_busy(self):
        """ review R21a NIT-2: the port refused the window after all (a TCP client was faster) """
        self.model.connect(PORT_ID)
        local = self.model.target.local
        local.busy_with = 'tcp 127.0.0.1'
        local.close()
        self.model.poll()
        self.assertFalse(self.model.connected)
        self.assertEqual(self.model.message, ('t2e_term_busy', (PORT_ID, 'tcp 127.0.0.1')))

    def test_disconnect_frees_port(self):
        self.model.connect(PORT_ID)
        self.run_port(lambda t: 'Channel' in t)
        self.model.disconnect()
        self.run_port(lambda t: self.port.occupant() == '')
        self.assertEqual(self.port.occupant(), '')


def _tk_root():
    try:
        root = tk.Tk()
    except tk.TclError as ex:   # no display
        raise unittest.SkipTest(f'no display: {ex}')
    root.withdraw()
    return root


class TestWindow(unittest.TestCase):
    def setUp(self):
        from ax25.ax25_ports.ax25Port_TNC2EMU import TNC2EMUPort
        self.tk_root = _tk_root()
        setup_port_cfg({'start_mode': 'terminal'})
        self.port = TNC2EMUPort(PORT_ID, make_handler())
        self.manager = SimpleNamespace(tnc_term_win=None)
        # R62b: the window reaches the port only through the facade tncterm.* (a core of its own, jobs run in pump)
        import core.tnc_term_ui_port  # noqa: F401 (registers tncterm.*)
        from core.ui_port.client import LocalClient
        from tests.test_ui_port_s2_facade import fake_core
        self.core = fake_core()
        self.core.ui_tasker_thread = threading.current_thread()
        self.core.get_all_ports = lambda: {PORT_ID: self.port}
        ui = LocalClient(self.core)
        self.root_win = SimpleNamespace(main_win=self.tk_root, toplevel_manager=self.manager, style=None,
                                        get_ui_client=lambda: ui)

    def tearDown(self):
        self.port.close_device()
        # free the window's Tk variables here, in the main thread: collected later by the gc in a worker thread of
        # another test, each Variable.__del__ waits ~1 s for a Tk main loop ('main thread is not in main loop');
        # test_tnc_term_real_45c.test_shutdown_while_returning then missed its 2 s (R38, Koordination)
        gc.collect()
        self.tk_root.destroy()

    def pump(self, win, cond, limit=2.0):
        end = time.monotonic() + limit
        while time.monotonic() < end and not cond():
            self.core.ui_jobs.run_fast()
            self.port._rx()
            win._poll()
        return cond()

    def test_open_send_close(self):
        from gui.tnc_term.term_win import open_tnc_term
        win = open_tnc_term(self.root_win, PORT_ID)
        self.assertIs(self.manager.tnc_term_win, win)
        self.assertIs(open_tnc_term(self.root_win), win)            # second call: same window
        self.assertTrue(win._model.connected)
        text = lambda: win._text.get('1.0', 'end')                  # noqa: E731
        self.assertTrue(self.pump(win, lambda: 'Channel' in text()))
        win._esc_var.set(True)
        win._entry_var.set('I MD1XYZ')
        win._on_send()
        self.assertEqual(win._entry_var.get(), '')
        self.assertFalse(win._esc_var.get())
        self.assertTrue(self.pump(win, lambda: 'MD1XYZ' in text()))
        win._history(win._model.history.prev())
        self.assertEqual((win._entry_var.get(), win._esc_var.get()), ('I MD1XYZ', True))
        win._entry_var.set('JHOST1')
        win._on_send()
        self.assertEqual(win._entry_var.get(), 'JHOST1')               # refused, kept for correction
        win._append('x\n' * (MAX_LINES + 10))
        self.assertLessEqual(int(win._text.index('end-1c').split('.')[0]), MAX_LINES + 1)
        win.destroy_win()
        self.assertIsNone(self.manager.tnc_term_win)
        self.assert_port_free()

    def assert_port_free(self):
        end = time.monotonic() + 2
        while time.monotonic() < end and self.port.occupant():
            self.core.ui_jobs.run_fast()            # R62b: detach is a command of the facade
            self.port._rx()
        self.assertEqual(self.port.occupant(), '')

    def test_no_widget_work_without_change(self):
        """ review GUI>TNC-2 SOLL: polling does not rebuild the channel list while nothing changed """
        from gui.tnc_term.term_win import open_tnc_term
        win = open_tnc_term(self.root_win, PORT_ID)
        self.pump(win, lambda: 'Channel' in win._text.get('1.0', 'end'))
        calls = []
        configure = win._ch_box.configure
        win._ch_box.configure = lambda *a, **k: calls.append(k) or configure(*a, **k)
        for _ in range(5):
            win._poll()
        self.assertEqual(calls, [])
        win._model.select_channel(2)
        self.pump(win, lambda: calls)
        self.assertTrue(calls)                              # channel changed: shown again
        self.assertEqual(win._ch_var.get(), '2')
        win.destroy_win()
        self.assert_port_free()


if __name__ == '__main__':
    unittest.main()
