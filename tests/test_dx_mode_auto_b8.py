"""
B8 (gap audit R42): the automatic start of the DX mode at a station alarm (auto_on_dx_alarm, auto_reasons) is
switched in the DX mode window. Tk-free view (automation/dx_mode_view.py) and the window, against fakes of
the core; the setter DxMode.set_cfg comes with core 5acf2401 - without it the switch is greyed (counter check).
"""
import gc
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from automation import dx_mode_view as view
from cfg.string_tab_automation import STR_TABLE_AUTOMATION
from test_dx_mode_gui import FakeDx


class SettableDx(FakeDx):
    """ FakeDx with the setter of core 5acf2401 (unknown keys ignored, reasons as given) """

    def __init__(self, **kw):
        super().__init__(**kw)
        self.conf = {'auto_on_dx_alarm': False, 'auto_reasons': ['dx'], 'max_min': 120, 'ports': []}
        self.sets = []
        self.refuse = False

    def cfg(self):
        return dict(self.conf)

    def set_cfg(self, changes, by='hand', save=True):
        self.sets.append((dict(changes), by))
        if not self.refuse:
            self.conf.update(changes)
        return dict(self.conf)


class TestView(unittest.TestCase):
    def test_state_without_setter(self):
        self.assertEqual(view.auto_state(FakeDx()), (False, False, ['dx']))
        self.assertEqual(view.auto_state(None), (False, False, ['dx']))

    def test_state_with_setter(self):
        dx = SettableDx()
        dx.conf.update(auto_on_dx_alarm=True, auto_reasons=['rare', 'new', 'bogus'])
        self.assertEqual(view.auto_state(dx), (True, True, ['new', 'rare']))
        dx.conf['auto_reasons'] = 'back'
        self.assertEqual(view.auto_state(dx)[2], ['back'])
        dx.conf['auto_reasons'] = 5
        self.assertEqual(view.auto_state(dx)[2], ['dx'])

    def test_set(self):
        dx = SettableDx()
        self.assertEqual(view.set_auto(dx, True, ['list', 'dx']), (True, 'dx_auto_is_on'))
        self.assertEqual(dx.sets[-1], ({'auto_on_dx_alarm': True, 'auto_reasons': ['dx', 'list']}, 'GUI'))
        self.assertEqual(view.set_auto(dx, False, ['dx']), (True, 'dx_auto_is_off'))

    def test_refused(self):
        dx = SettableDx()
        self.assertEqual(view.set_auto(dx, True, []), (False, 'dx_auto_no_reason'))
        self.assertEqual(dx.sets, [])
        self.assertEqual(view.set_auto(FakeDx(), True, ['dx']), (False, 'dx_auto_na'))
        self.assertEqual(view.set_auto(None, True, ['dx']), (False, 'dx_auto_na'))
        dx.refuse = True
        self.assertEqual(view.set_auto(dx, True, ['dx']), (False, 'dx_auto_failed'))

    def test_broken_core(self):
        dx = SettableDx()
        dx.set_cfg = mock.Mock(side_effect=RuntimeError('cfg gone'))
        with self.assertLogs(level='ERROR'):
            self.assertEqual(view.set_auto(dx, True, ['dx']), (False, 'dx_auto_failed'))

    def test_reasons_as_core(self):
        from cfg.dx_mode_cfg import AUTO_REASONS
        self.assertEqual(view.AUTO_REASONS, AUTO_REASONS)

    def test_strings_11_languages(self):
        keys = ['dx_auto_frame', 'dx_auto_on', 'dx_auto_na', 'dx_auto_no_reason', 'dx_auto_failed',
                'dx_auto_is_on', 'dx_auto_is_off'] + ['dx_auto_r_' + r for r in view.AUTO_REASONS]
        for key in keys:
            self.assertEqual(len(STR_TABLE_AUTOMATION[key]), 11, key)
            self.assertTrue(all(str(x).strip() for x in STR_TABLE_AUTOMATION[key]), key)

    def test_texts_as_in_the_schema(self):
        # same words as the settings page (cfg/schema/dx_mode.py), DE and EN
        from cfg.schema import dx_mode as schema
        for reason in view.AUTO_REASONS:
            self.assertEqual(STR_TABLE_AUTOMATION['dx_auto_r_' + reason][:2], schema._REASON_TEXTS[reason], reason)
        entry = next(e for e in schema.ENTRIES if e['path'].endswith('auto_on_dx_alarm'))
        self.assertEqual(STR_TABLE_AUTOMATION['dx_auto_on'][:2], entry['label'])

    def test_real_core_setter(self):
        from core.dx_mode import DxMode
        if not callable(getattr(DxMode, 'set_cfg', None)):
            self.skipTest('core without DxMode.set_cfg (5acf2401 not merged yet)')
        from cfg.dx_mode_cfg import getNew_dx_mode_cfg, normalize_dx_mode_cfg
        store = {'cfg': getNew_dx_mode_cfg()}
        dx = DxMode(SimpleNamespace(), cfg_get=lambda: dict(store['cfg']),
                    cfg_set=lambda c: store.update(cfg=normalize_dx_mode_cfg(c)), cfg_save=lambda: None)
        with self.assertLogs(level='INFO'):
            self.assertEqual(view.set_auto(dx, True, ['rare']), (True, 'dx_auto_is_on'))
        self.assertEqual(view.auto_state(dx), (True, True, ['rare']))


class TestWindow(unittest.TestCase):
    def open(self, dx):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        from dx_facade_fake import DxFacade               # Fern-S2 order 8: through the facade
        self.ui = DxFacade(dx, port_ids=(1, 2)) if dx is not None else DxFacade(None, port_ids=(1, 2),
                                                                                  clock=lambda: 0)
        root_win = SimpleNamespace(main_win=self.root, toplevel_manager=SimpleNamespace(dx_mode_win=None),
                                   get_ui_client=lambda: self.ui)
        cfgs = {1: {'parm_PortName': 'VHF'}, 2: {'parm_PortName': 'UHF'}}
        for p in (mock.patch('automation.dx_mode_view._is_radio', return_value=True),
                  mock.patch('gui.automation.guiDxMode.mirror_of',      # R65 S2: over the mirror
                             lambda owner: SimpleNamespace(get_port_CFG_fm_id=lambda port_id: cfgs[port_id],
                                                           get_dx_mode_cfg=lambda: dx.cfg() if dx is not None
                                                           else {}))):
            p.start()
            self.addCleanup(p.stop)
        from gui.automation.guiDxMode import DxModeWin
        self.win = DxModeWin(root_win)
        self.root.update()
        return self.win

    def tearDown(self):
        if hasattr(self, 'win'):
            self.win.destroy_win()
            self.root.destroy()
            del self.win
            gc.collect()

    @staticmethod
    def disabled(widget):
        return 'disabled' in widget.state()

    def test_greyed_without_dx_mode(self):
        # Fern-S2: the facade always has dx.set_cfg; greyed when the core has no DX mode (dx_state not available)
        win = self.open(None)
        self.assertTrue(all(self.disabled(w) for w in win._auto_widgets))

    def test_switch_and_reasons(self):
        dx = SettableDx()
        win = self.open(dx)
        self.assertFalse(self.disabled(win._auto_widgets[0]))
        self.assertTrue(self.disabled(win._auto_widgets[1]))         # reasons only with the switch on
        win._auto_var.set(True)
        win._set_auto()
        self.assertEqual(self.ui.calls_named('dx.set_cfg'),
                         [{'changes': {'auto_on_dx_alarm': True, 'auto_reasons': ['dx']}}])
        win._poll()
        self.assertEqual(dx.sets[-1], ({'auto_on_dx_alarm': True, 'auto_reasons': ['dx']}, 'ui'))
        self.assertFalse(self.disabled(win._auto_widgets[1]))
        self.assertEqual(win._msg.get(), win._getTabStr('dx_auto_is_on'))
        win._reason_vars['rare'].set(True)
        win._set_auto()
        win._poll()
        self.assertEqual(dx.conf['auto_reasons'], ['rare', 'dx'])          # in the order of AUTO_REASONS

    def test_not_stored_shows_what_is_in_force(self):
        dx = SettableDx()
        dx.refuse = True
        win = self.open(dx)
        win._auto_var.set(True)
        win._set_auto()
        win._poll()
        self.assertEqual(win._msg.get(), win._getTabStr('dx_auto_failed'))
        self.assertFalse(win._auto_var.get())

    def test_last_reason_stays(self):
        dx = SettableDx()
        dx.conf['auto_on_dx_alarm'] = True
        win = self.open(dx)
        win._reason_vars['dx'].set(False)
        win._set_auto()
        self.assertEqual(dx.sets, [])
        self.assertTrue(win._reason_vars['dx'].get())                # shown as in force again
        self.assertEqual(win._msg.get(), win._getTabStr('dx_auto_no_reason'))

    def test_fits(self):
        # fixed window without scrolling: everything must fit into WIN_SIZE (and that into 1280x720)
        from gui.automation.guiDxMode import WIN_SIZE
        win = self.open(SettableDx())
        frame = win.winfo_children()[0]
        self.assertLessEqual(frame.winfo_reqheight(), WIN_SIZE[1])
        self.assertLessEqual(frame.winfo_reqwidth(), WIN_SIZE[0])
        self.assertLessEqual(WIN_SIZE[1], 720 - 100)


if __name__ == '__main__':
    unittest.main()
