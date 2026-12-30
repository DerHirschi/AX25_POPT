"""
PRIO 35c: targets of the TNC terminal window (core/tnc_term_targets.py since R62b/R65).
* find_targets picks the running TNC2-EMU ports (EmuTarget), other kinds can be added (fake kinds here);
* TermModel only talks to the target: connect/refuse/send/take/closed/state, an exclusive target needs a
  confirmation (confirm_text), the window asks before it connects (Tk, skipped without a display);
* the window texts exist in every language.
The real TNC2-EMU port end to end: tests/test_tnc_emu_term.py.
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from ax25.ax25_ports.tnc_emu.config import PORT_TYPE
from fnc.str_fnc import get_strTab
from core.tnc_term_targets import LocalTargets, EmuTarget, TARGET_KINDS, TermTarget, find_targets
from gui.tnc_term.term_model import TermModel
from tests.display_ok import display_ok

TERM_KEYS = ('t2e_term_title', 't2e_term_open', 't2e_term_port', 't2e_term_connect', 't2e_term_disconnect',
             't2e_term_channel', 't2e_term_esc', 't2e_term_esc_hint', 't2e_term_send', 't2e_term_no_ports',
             't2e_term_connected', 't2e_term_disconnected', 't2e_term_busy', 't2e_term_stopped', 't2e_term_closed',
             't2e_term_full', 't2e_term_no_host', 't2e_term_no_kiss', 't2e_term_locked')


class Handler:
    def __init__(self, ports):
        self.ports = ports

    def get_all_ports(self):
        return self.ports


def emu_port(name='TF', running=True):
    return SimpleNamespace(port_kind=PORT_TYPE, device_is_running=running, portname=name)


class FakeTarget(TermTarget):
    """ a second kind of target, like the later real TNC: exclusive, asks first """
    kind = 'fake'
    exclusive = True
    refuse = ()

    def __init__(self, port_id, port):
        super().__init__(port_id, port)
        self.sent, self.out, self.is_closed, self.attached = [], [b'cmd:'], False, False

    @classmethod
    def matches(cls, port):
        return getattr(port, 'port_kind', '') == 'KISSSER'

    def confirm_text(self):
        return 't2e_term_busy', (self.port_id, 'PoPT')

    def attach(self):
        if self.refuse:
            return self.refuse
        self.attached = True
        return ()

    def detach(self):
        self.attached = False

    @property
    def closed(self):
        return self.is_closed

    def send(self, data):
        self.sent.append(data)
        return True

    def take(self):
        return self.out.pop(0) if self.out else b''

    def mode(self):
        return 'terminal'


class TestFindTargets(unittest.TestCase):
    def test_only_running_emu_ports(self):
        ports = {3: emu_port('B'), 1: emu_port('A'), 2: emu_port(running=False),
                 4: SimpleNamespace(port_kind='KISSSER', device_is_running=True)}
        found = find_targets(Handler(ports))
        self.assertEqual(list(found), [1, 3])
        self.assertTrue(all(isinstance(t, EmuTarget) for t in found.values()))
        self.assertEqual(found[1].label, '1: A')
        self.assertEqual(TARGET_KINDS[0], EmuTarget)          # 45c: SerialTncTarget follows

    def test_more_kinds_and_broken_handler(self):
        ports = {1: emu_port(), 4: SimpleNamespace(port_kind='KISSSER', device_is_running=True)}
        found = find_targets(Handler(ports), (EmuTarget, FakeTarget))
        self.assertEqual({pid: t.kind for pid, t in found.items()}, {1: 'emu', 4: 'fake'})

        class Broken:
            def get_all_ports(self):
                raise RuntimeError('gone')
        self.assertEqual(find_targets(Broken()), {})
        self.assertEqual(find_targets(None), {})

    def test_emu_target_attach_refused(self):
        port = emu_port()
        port.attach_local = lambda: (None, 'stopped')
        self.assertEqual(EmuTarget(5, port).attach(), ('t2e_term_stopped', (5,)))
        port.attach_local = lambda: (None, 'tcp 127.0.0.1')
        self.assertEqual(EmuTarget(5, port).attach(), ('t2e_term_busy', (5, 'tcp 127.0.0.1')))
        self.assertFalse(EmuTarget.exclusive)


class TestModelOnTargets(unittest.TestCase):
    def setUp(self):
        self.handler = Handler({4: SimpleNamespace(port_kind='KISSSER', device_is_running=True, portname='TNC')})
        self.model = TermModel(LocalTargets(self.handler, kinds=(FakeTarget,)))

    def test_confirm_connect_send_take(self):
        self.assertEqual(self.model.ports(), [(4, '4: TNC')])
        self.assertEqual(self.model.confirm_text(4), ('t2e_term_busy', (4, 'PoPT')))
        self.assertEqual(self.model.confirm_text(9), ())
        self.assertTrue(self.model.connect(4))
        target = self.model.target
        self.assertTrue(target.attached)
        self.assertTrue(self.model.send_line('V', command=True))
        self.assertEqual(target.sent, [b'\x1bV\r'])
        self.assertEqual(self.model.poll(), 'cmd:')
        self.model.disconnect()
        self.assertFalse(target.attached)
        self.assertFalse(self.model.connected)

    def test_refused_and_closed(self):
        FakeTarget.refuse = ('t2e_term_stopped', (4,))
        try:
            self.assertFalse(self.model.connect(4))
            self.assertEqual(self.model.message, ('t2e_term_stopped', (4,)))
        finally:
            FakeTarget.refuse = ()
        self.assertTrue(self.model.connect(4))
        self.model.target.is_closed = True
        self.model.poll()
        self.assertFalse(self.model.connected)
        self.assertEqual(self.model.message, ('t2e_term_closed', (4,)))

    def test_emu_target_is_not_confirmed(self):
        model = TermModel(LocalTargets(Handler({1: emu_port()})))
        self.assertEqual(model.confirm_text(1), ())


class TestTexts(unittest.TestCase):
    def test_every_language(self):
        same = ('t2e_term_esc', 't2e_term_port', 't2e_term_title', 't2e_term_connect', 't2e_term_send')
        for key in TERM_KEYS:
            texts = [get_strTab(key, lang) for lang in range(11)]
            self.assertTrue(all(texts), key)
            if key not in same:
                self.assertTrue(any(text != texts[1] for text in texts[2:]), f'{key}: not translated')
            if '{}' in texts[1]:
                for lang, text in enumerate(texts):
                    self.assertEqual(text.count('{}'), texts[1].count('{}'), (key, lang))


class TestWindowConfirm(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not display_ok():
            raise unittest.SkipTest('no display (use xvfb-run)')
        import tkinter as tk
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def make_win(self):
        """ the window without the PoPT main window around it: widgets and actions only """
        import tkinter as tk
        from gui.tnc_term.term_win import TncTermWin
        handler = Handler({4: SimpleNamespace(port_kind='KISSSER', device_is_running=True, portname='TNC')})
        model = TermModel(LocalTargets(handler, kinds=(FakeTarget,)))
        win = TncTermWin.__new__(TncTermWin)
        tk.Toplevel.__init__(win, self.root)
        self.addCleanup(win.destroy)
        win._getTabStr = lambda key: get_strTab(key, 1)
        win._model, win._after_id, win._closed, win._port_ids, win._shown = model, None, False, [], None
        win._build()
        win._refresh_ports()
        return win, model

    def test_exclusive_target_asks_first(self):
        win, model = self.make_win()
        with patch('gui.tnc_term.term_win.askokcancel', return_value=False) as ask:
            win._on_connect()
        ask.assert_called_once()
        self.assertFalse(model.connected)
        with patch('gui.tnc_term.term_win.askokcancel', return_value=True):
            win._on_connect()
        self.assertTrue(model.connected)
        model.disconnect()


if __name__ == '__main__':
    unittest.main()
