import cli  # noqa: F401  (import order: avoids circular imports)
""" Sketch accepted by the user 22.12. (KOORDINATION): side frame with 6 main tabs and inner tabs, Global with quick
switches in three groups (FWD on, DX mode, block / station / sound and display). Tk part: xvfb-run -a. """
import inspect
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.guiMain.frames import side_global as sg
from gui.guiMain.frames import side_pages as sp


class TestPages(unittest.TestCase):
    def test_six_main_tabs_all_pages_once(self):
        self.assertEqual([g for g, _ in sp.GROUPS], ['kanal', 'global', 'stations', 'net', 'post', 'plot'])
        listed = [g for g, inner in sp.GROUPS if not inner] + [p for _, inner in sp.GROUPS for p in inner]
        self.assertEqual(sorted(listed), sorted(sp.PAGES))

    def test_codes_round_trip(self):
        for page in sp.PAGES:
            self.assertEqual(sp.page_of(sp.code_of(page)), page)

    def test_old_flat_index_is_read(self):
        self.assertEqual(sp.page_of(0), 'kanal')
        self.assertEqual(sp.page_of(3), 'monitor')
        self.assertEqual(sp.page_of(9), 'bbs')
        self.assertEqual(sp.page_of(11), 'boxmail')
        self.assertIsNone(sp.page_of(12))
        self.assertIsNone(sp.page_of(None))
        self.assertIsNone(sp.page_of(sp.CODE_BASE + 99))

    def test_groups(self):
        self.assertEqual(sp.group_of('mh'), 'stations')
        self.assertEqual(sp.group_of('schema'), 'net')
        self.assertEqual(sp.group_of('prp'), 'post')
        self.assertEqual(sp.group_of('global'), 'global')


class _Bbs:
    def __init__(self, on=True):
        self.on = on

    def is_fwd_enabled(self):
        return self.on

    def set_fwd_enabled(self, on):
        self.on = on


class TestCoreAccess(unittest.TestCase):
    def test_fwd(self):
        bbs = _Bbs(True)
        self.assertTrue(sg.fwd_state(bbs))
        self.assertTrue(sg.set_fwd(bbs, False))
        self.assertFalse(sg.fwd_state(bbs))

    def test_fwd_old_bbs_has_no_switch(self):
        self.assertIsNone(sg.fwd_state(SimpleNamespace()))
        self.assertIsNone(sg.fwd_state(None))
        self.assertFalse(sg.set_fwd(SimpleNamespace(), False))

    def test_dx(self):
        calls = []
        dx = SimpleNamespace(start=lambda by: calls.append(('start', by)) or True,
                             stop=lambda by: calls.append(('stop', by)) or True,
                             status=lambda: {'ports': [1]})
        self.assertTrue(sg.set_dx(dx, True))
        self.assertTrue(sg.set_dx(dx, False))
        self.assertEqual(calls, [('start', 'hand'), ('stop', 'hand')])
        self.assertTrue(sg.dx_active(dx))
        self.assertFalse(sg.dx_active(None))
        self.assertFalse(sg.set_dx(None, True))


class TestGlobalTab(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.root.withdraw()
        r = self.root
        self.blocked = []
        self.bbs = _Bbs(True)
        bv = lambda v=False: tk.BooleanVar(r, value=v)      # noqa: E731
        self.main = SimpleNamespace(
            setting_bake=bv(), setting_tracer=bv(), setting_auto_tracer=bv(), setting_dx_alarm=bv(True),
            setting_rx_echo=bv(), setting_sound=bv(True), setting_noty_bell=bv(), setting_sprech=bv(),
            setting_sprech_gtts=bv(), setting_stat_bar_top=bv(True), setting_stat_bar_bottom=bv(True),
            setting_ax25_details=bv(True),
            get_tracer=lambda: False, set_dx_alarm=lambda: None, set_noty_bell_active=lambda: None,
            set_google_voice=lambda: None, apply_status_bars=lambda: None, apply_ax25_details=lambda: None,
            set_port_blocking=self.blocked.append,
            get_PH_mainGUI=lambda: SimpleNamespace(
                port_manager=SimpleNamespace(get_glb_port_blocking=lambda: self.blocked[-1] if self.blocked else 0)),
        )
        noop = lambda *a: None      # noqa: E731
        self.side = SimpleNamespace(_getTabStr=lambda k: k, _get_bbs=lambda: self.bbs, _chk_beacon=noop,
                                    _chk_tracer=noop, _chk_auto_tracer=noop, _set_rx_echo=noop, _chk_sound=noop,
                                    _chk_sprech_on=noop)
        self.parent = tk.Frame(r, width=425, height=150)
        self.parent.pack()
        with mock.patch.object(sg, 'dx_of', return_value=None):
            self.tab = sg.GlobalTab(self.parent, self.side, self.main)

    def tearDown(self):
        self.root.destroy()

    def test_three_groups_side_by_side_four_rows_at_most(self):
        groups = self.tab.frame.grid_slaves(row=0)
        self.assertEqual(len(groups), 3)
        for group in groups:
            self.assertLessEqual(len(group.pack_slaves()), 4)

    def test_fwd_switch(self):
        self.assertTrue(self.tab.fwd_var.get())
        self.tab.fwd_var.set(False)
        self.tab._on_fwd()
        self.assertFalse(self.bbs.on)

    def test_fwd_disabled_without_bbs_api(self):
        self.side._get_bbs = lambda: SimpleNamespace()
        with mock.patch.object(sg, 'dx_of', return_value=None):
            self.tab.sync()
        self.assertIn('disabled', self.tab.fwd_box.state())

    def test_sync_follows_the_core(self):
        self.bbs.on = False
        self.blocked.append(2)
        with mock.patch.object(sg, 'dx_of', return_value=None):
            self.tab.sync()
        self.assertFalse(self.tab.fwd_var.get())
        self.assertTrue(self.tab.block_var.get())
        self.assertIn('disabled', self.tab.dx_box.state())      # no DX mode core

    def test_block_switch(self):
        self.tab.block_var.set(True)
        with mock.patch.object(sg, 'dx_of', return_value=None):
            self.tab._on_block()
        self.assertEqual(self.blocked, [sg.BLOCK_STATE])
        self.tab.block_var.set(False)
        with mock.patch.object(sg, 'dx_of', return_value=None):
            self.tab._on_block()
        self.assertEqual(self.blocked[-1], 0)

    def test_dx_start_failure_opens_the_window(self):
        opened = []
        self.main.toplevel_manager = SimpleNamespace(open_window=opened.append)
        dx = SimpleNamespace(start=lambda by: False, stop=lambda by: False, status=lambda: {'ports': []})
        self.tab.dx_var.set(True)
        with mock.patch.object(sg, 'dx_of', return_value=dx):
            self.tab._on_dx()
        self.assertEqual(opened, ['dx_mode'])
        self.assertFalse(self.tab.dx_var.get())

    def test_bars_menu_has_the_three_bars(self):
        labels = [self.tab.bars_menu.entrycget(i, 'label') for i in range(self.tab.bars_menu.index('end') + 1)]
        self.assertEqual(labels, ['sbar_top', 'sbar_bottom', 'gtab_ax25d_switch'])

    def test_fits_in_every_language(self):
        """ ~150 px high, ~425 px wide at 1280x720: no group may be cut, in no language """
        from fnc.str_fnc import get_strTab
        self.root.deiconify()
        for lang in range(11):
            self.side._getTabStr = lambda k, lang=lang: get_strTab(k, lang)
            frame = tk.Frame(self.root)
            with mock.patch.object(sg, 'dx_of', return_value=None):
                tab = sg.GlobalTab(frame, self.side, self.main)
            self.root.update()
            self.assertLessEqual(tab.frame.winfo_reqheight(), 130, f'language {lang}')
            self.assertLessEqual(tab.frame.winfo_reqwidth(), 425, f'language {lang}')
            frame.destroy()


class TestSideFrameUsesIt(unittest.TestCase):
    def test_source(self):
        from gui.guiMain.frames import guiMain_TabbedSideFrame as m
        src = inspect.getsource(m)
        self.assertIn('GlobalTab(tab4_settings, self, self._root_class)', src)
        self.assertIn('for group, inner in GROUPS:', src)
        self.assertNotIn('.place(x=10, y=', src[src.index('# Global: quick switches'):src.index('# CH ECHO')])


if __name__ == '__main__':
    unittest.main()
