"""PRIO 53 X-G: DX mode switch - Tk-free view (automation/dx_mode_view.py) and the small window
(gui/automation/guiDxMode.py), against a fake of the core (core/dx_mode.DxMode, DEV-Core)."""
import gc
import time
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from automation import dx_mode_view as view
from cfg.string_tab_automation import STR_TABLE_AUTOMATION

NOW = time.mktime((2026, 12, 21, 22, 0, 0, 0, 0, -1))


class FakeDx:
    """ the parts of DxMode the GUI uses: start/stop/status/cfg/was_active """

    def __init__(self, clock=lambda: NOW, radio=(1, 2)):
        self._clock = clock
        self._radio = set(radio)
        self.ports, self.by, self.since, self.until, self.tail = [], '', 0.0, 0.0, 0.0
        self.was_active = 0.0
        self.acks = 0
        self.calls = []
        self.max_min = 120

    def cfg(self):
        return {'max_min': self.max_min, 'ports': []}

    def start(self, ports=None, by='hand', max_min=None):
        self.calls.append(('start', ports, by, max_min))
        chosen = [p for p in ports if p in self._radio]
        if not chosen:
            return False
        if not self.ports:
            self.by, self.since = by, self._clock()
            self.until = self._clock() + max_min * 60 if max_min else 0.0
        self.ports = sorted(set(self.ports) | set(chosen))
        return True

    def ack_was_active(self):
        self.acks += 1
        self.was_active = 0.0

    def stop(self, by='hand', reason=''):
        self.calls.append(('stop', by, reason))
        was = bool(self.ports)
        self.ports, self.until, self.tail = [], 0.0, 0.0
        return was

    def status(self):
        return {'ports': list(self.ports), 'by': self.by, 'since': self.since, 'until': self.until,
                'left_s': 0, 'tail_until': self.tail}


class Broken:
    def status(self):
        raise RuntimeError('boom')

    def stop(self, **kw):
        raise RuntimeError('boom')

    def start(self, *a, **kw):
        raise RuntimeError('boom')

    def cfg(self):
        raise RuntimeError('boom')


class TestView(unittest.TestCase):
    def test_get_dx(self):
        dx = FakeDx()
        self.assertIs(view.get_dx(SimpleNamespace(get_dx_mode=lambda: dx)), dx)
        self.assertIsNone(view.get_dx(SimpleNamespace()))            # old core without the mode
        self.assertIsNone(view.get_dx(None))

        def boom():
            raise RuntimeError('x')
        self.assertIsNone(view.get_dx(SimpleNamespace(get_dx_mode=boom)))

    def test_status_line_short(self):
        dx = FakeDx()
        self.assertEqual(view.status_line(dx, 0), '')
        self.assertEqual(view.status_line(None, 0), '')
        dx.start([1], max_min=105)
        line = view.status_line(dx, 0)
        self.assertEqual(line, 'DX bis 23:45')
        self.assertLessEqual(len(line), 20)
        self.assertEqual(view.status_line(dx, 1), 'DX until 23:45')
        dx.tail = NOW + 10 * 60                                       # tail ends earlier
        self.assertEqual(view.status_line(dx, 0), 'DX bis 22:10')
        dx.until, dx.tail = 0.0, 0.0
        self.assertEqual(view.status_line(dx, 0), 'DX aktiv')

    def test_status_tip(self):
        dx = FakeDx()
        self.assertEqual(view.status_tip(dx, 0), '')
        dx.start([1, 2], max_min=60)
        tip = view.status_tip(dx, 0, clock=lambda: NOW + 15 * 60)
        self.assertIn('Ports 1, 2', tip)
        self.assertIn('seit 22:00', tip)
        self.assertIn('von Hand', tip)
        self.assertIn('noch 45 min', tip)

    def test_status_long(self):
        dx = FakeDx()
        dx.start([2], max_min=120)
        self.assertEqual(view.status_long(dx, 0), 'DX aktiv bis 00:00 (Port 2)')

    def test_stop_from_gui_never_raises(self):
        dx = FakeDx()
        self.assertFalse(view.stop_from_gui(dx))
        dx.start([1], max_min=10)
        self.assertTrue(view.stop_from_gui(dx))
        self.assertEqual(dx.calls[-1], ('stop', 'hand', 'gui'))
        self.assertFalse(view.stop_from_gui(None))
        self.assertFalse(view.stop_from_gui(Broken()))

    def test_broken_core_is_off(self):
        b = Broken()
        self.assertEqual(view.status_line(b, 0), '')
        self.assertEqual(view.status_tip(b, 0), '')
        self.assertEqual(view.max_min_of(b), view.MAX_MIN_DEFAULT)
        ok, text = view.start(b, [1], 10, 0)
        self.assertFalse(ok)
        self.assertIn('Fehler', text)

    def test_start(self):
        dx = FakeDx()
        ok, text = view.start(dx, [], 10, 0)
        self.assertFalse(ok)
        self.assertIn('Kein Funk-Port', text)
        ok, text = view.start(dx, [3], 10, 0)                         # no radio port
        self.assertFalse(ok)
        ok, text = view.start(dx, ['1'], '30', 0)
        self.assertTrue(ok)
        self.assertIn('Ende spaetestens 22:30', text)
        self.assertEqual(dx.calls[-1], ('start', [1], 'hand', 30))
        ok, text = view.start(FakeDx(), [1], 'x', 0)                  # bad number: default
        self.assertTrue(ok)
        dx2 = FakeDx()
        view.start(dx2, [1], 99999, 0)
        self.assertEqual(dx2.calls[-1][3], view.MAX_MIN_LIMIT)
        ok, text = view.start(None, [1], 10, 0)
        self.assertFalse(ok)

    def test_stop(self):
        dx = FakeDx()
        ok, text = view.stop(dx, 0)
        self.assertFalse(ok)
        self.assertIn('nicht aktiv', text)
        dx.start([1], max_min=10)
        ok, text = view.stop(dx, 0)
        self.assertTrue(ok)

    def test_hint_after_restart(self):
        dx = FakeDx()
        self.assertEqual(view.hint_line(dx, 0), '')
        dx.was_active = NOW - 3600
        hint = view.hint_line(dx, 0)
        self.assertIn('nicht wieder eingeschaltet', hint)
        self.assertIn('21:00', hint)
        dx.start([1], max_min=10)
        self.assertEqual(view.hint_line(dx, 0), '')                   # on again by hand: no hint
        self.assertEqual(view.hint_line(None, 0), '')

    def test_ack_hint(self):
        dx = FakeDx()
        dx.was_active = NOW
        self.assertTrue(view.ack_hint(dx))
        self.assertEqual(dx.was_active, 0.0)
        self.assertFalse(view.ack_hint(SimpleNamespace()))            # older core without it
        self.assertFalse(view.ack_hint(None))

    def test_radio_ports(self):
        cfgs = {1: {'parm_PortName': 'VHF'}, 2: {}}
        with mock.patch.object(view, '_is_radio', side_effect=lambda c: c.get('parm_PortName') == 'VHF'):
            self.assertEqual(view.radio_ports([2, 1], cfgs.get), [(1, 'VHF', True), (2, '', False)])

    def test_strings_11_languages(self):
        for key in ('dx_menu', 'dx_win_title', 'dx_info', 'dx_ports', 'dx_max_min', 'dx_start', 'dx_stop',
                    'dx_off', 'dx_no_radio', 'dx_na'):
            self.assertEqual(len(STR_TABLE_AUTOMATION[key]), 11, key)
            self.assertTrue(all(STR_TABLE_AUTOMATION[key]), key)


class TestDxModeWindow(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.dx = FakeDx()
        # Fern-S2 order 8: the window reaches the core only through the facade (tests/dx_facade_fake.py)
        from dx_facade_fake import DxFacade
        self.ui = DxFacade(self.dx)
        self.manager = SimpleNamespace(dx_mode_win=None)
        self.root_win = SimpleNamespace(main_win=self.root, toplevel_manager=self.manager,
                                        get_ui_client=lambda: self.ui)
        p = mock.patch('automation.dx_mode_view._is_radio', side_effect=lambda c: c.get('radio', False))
        p.start()
        self.addCleanup(p.stop)
        cfgs = {1: {'parm_PortName': 'VHF', 'radio': True}, 2: {'parm_PortName': 'UHF', 'radio': True},
                3: {'parm_PortName': 'AXIP'}}
        # R65 S2: the window reads the config over the main window's mirror (ui_access.mirror_of)
        mirror = SimpleNamespace(get_port_CFG_fm_id=lambda port_id: cfgs[port_id],
                                 get_dx_mode_cfg=lambda: self.dx.cfg())
        p2 = mock.patch('gui.automation.guiDxMode.mirror_of', lambda owner: mirror)
        p2.start()
        self.addCleanup(p2.stop)
        from gui.automation.guiDxMode import DxModeWin
        self.win = DxModeWin(self.root_win)
        self.root.update()

    def tearDown(self):
        if hasattr(self, 'win'):
            self.win.destroy_win()
            self.root.destroy()
            del self.win
            gc.collect()

    def test_open_registers_and_shows_off(self):
        self.assertIs(self.manager.dx_mode_win, self.win)
        self.assertEqual(sorted(self.win._port_vars), [1, 2, 3])
        self.assertFalse(self.win._port_vars[3][1])                    # AXIP: no radio
        self.assertIn(self.win._btn_stop.state(), (('disabled',), ('disabled', 'active')))

    def test_start_and_end(self):
        self.win._port_vars[1][0].set(True)
        self.win._port_vars[3][0].set(True)                            # disabled, never sent
        self.win._max_var.set('60')
        self.win._start()
        self.assertEqual(self.ui.calls_named('dx.start'), [{'ports': [1], 'max_min': 60}])
        self.assertEqual(self.dx.calls[-1], ('start', [1], 'hand', 60))
        self.win._poll()                                                # job_done of dx.start
        self.assertTrue(self.win._state.get().startswith('DX'))
        self.assertIn(view._ports_text([1], self.win._lang), self.win._msg.get())   # 'started ... until hh:mm'
        self.assertNotIn('disabled', self.win._btn_stop.state())
        self.win._stop()
        self.assertEqual(self.dx.calls[-1][0], 'stop')
        self.win._poll()
        self.assertEqual(self.dx.ports, [])
        self.assertEqual(self.win._msg.get(), view.t('stopped', self.win._lang))

    def test_start_refused_by_the_core(self):
        self.dx._radio = set()                                          # the core finds no radio port
        self.win._port_vars[1][0].set(True)
        self.win._start()
        self.win._poll()
        self.assertEqual(self.win._msg.get(), view.t('not_started', self.win._lang))

    def test_no_port_chosen_nothing_sent(self):
        self.win._start()
        self.assertEqual(self.ui.calls_named('dx.start'), [])
        self.assertEqual(self.win._msg.get(), view.t('no_port', self.win._lang))

    def test_core_without_dx_mode(self):
        self.ui.dx = None
        self.win._last = None
        self.win._refresh(reschedule=False)
        self.assertEqual(self.win._state.get(), self.win._getTabStr('dx_na'))
        self.assertIn('disabled', self.win._btn_start.state())
        self.win._stop()
        self.assertEqual(self.ui.calls_named('dx.stop'), [])

    def test_no_core_access_left(self):
        import inspect
        from gui.automation import guiDxMode
        src = inspect.getsource(guiDxMode)
        for name in ('get_PH_mainGUI', 'get_dx_mode()', 'get_all_port_ids', 'view.get_dx', 'view.start('):
            self.assertNotIn(name, src)

    def test_hint_acknowledged_on_close(self):
        self.win.destroy_win()
        self.root.destroy()
        del self.win
        self.root = tk.Tk()
        self.root.withdraw()
        self.root_win.main_win = self.root
        self.dx.was_active = NOW - 600
        from gui.automation.guiDxMode import DxModeWin
        self.win = DxModeWin(self.root_win)
        self.assertIn('21.12. 21:50', self.win._msg.get())          # GUI language of the test box: any
        self.assertEqual(self.dx.acks, 0)
        self.win.destroy_win()
        self.assertEqual(self.ui.calls_named('dx.ack_hint'), [{}])
        self.assertEqual(self.dx.acks, 1)
        self.root.destroy()
        del self.win

    def test_close_cancels_timer_and_unregisters(self):
        self.win.destroy_win()
        self.assertIsNone(self.manager.dx_mode_win)
        self.assertIsNone(self.win._after_id)
        del self.win
        self.root.destroy()


if __name__ == '__main__':
    unittest.main()
