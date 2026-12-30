""" Direwolf monitor view (R40, variant B): drawing, fit rule, strings. Needs a display (xvfb-run). """
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cfg.string_tab_direwolf import STR_TABLE_DIREWOLF
from core.ext_process import manager as m
from core.ext_process.manager import ExtProcessInstance, ExtProcessSpec
from gui.guiMain import dw_monitor_model as dm
from tests.display_ok import display_ok

# monitor columns of the main window at 1280x720 and 1536x810 (DEV-GUI test_gui_pane.MONITOR_ROOMS)
MONITOR_ROOMS = ((780, 330), (1000, 380), (600, 330))
PANE_HEIGHTS = (100, 110, 200)      # minimum height (sketch §7), default, opened wide


class FakeMgr:
    def __init__(self):
        self.inst = {}
        self.state = {}

    def add(self, name, state=m.STATE_RUNNING):
        self.inst[name] = ExtProcessInstance(ExtProcessSpec(name=name, argv=['x'], profile='direwolf'))
        self.state[name] = state
        return self.inst[name]

    def snapshot(self):
        return [dict(name=n, profile='direwolf', state=self.state[n], pid=4711, uptime=7980.0,
                     next_restart_in=4.0 if self.state[n] == m.STATE_CRASHED else None) for n in self.inst]

    def get_log_since(self, name, seq=0, limit=None):
        inst = self.inst.get(name)
        return inst.get_log_since(seq, limit) if inst is not None else None


PORTS = {3: dict(parm_PortName='DW-2m', parm_ext_instance='dw1'),
         4: dict(parm_PortName='DW-70', parm_ext_instance='dw2'),
         5: dict(parm_PortName='DW-70b', parm_ext_instance='dw2')}


class TestStrings(unittest.TestCase):
    def test_all_texts_in_all_languages(self):
        keys = set(dm.TEXTS) | {f'dwmon_st_{s}' for s in m.ALL_STATES} | {
            'dwmon_title', 'dwmon_none', 'dwmon_pause', 'dwmon_resume', 'dwmon_clear', 'dwmon_copy',
            'dwmon_select_all', 'dwmon_more', 'dwmon_jump'}
        self.assertEqual(sorted(k for k in keys if k not in STR_TABLE_DIREWOLF), [])
        for k in keys:
            self.assertEqual(len(STR_TABLE_DIREWOLF[k]), 11, k)
            for txt in STR_TABLE_DIREWOLF[k]:
                self.assertEqual(txt.count('{}'), dm.TEXTS.get(k, '').count('{}'), (k, txt))

    def test_model_uses_the_table(self):
        mod = dm.DwMonitorModel(text=lambda k: STR_TABLE_DIREWOLF[k][0])
        self.assertEqual(mod.state_text(m.STATE_RUNNING), 'läuft')
        self.assertEqual(mod.tr('dwmon_restart_in', 5), 'Neustart in 5 s')
        broken = dm.DwMonitorModel(text=lambda k: 'kaputt {} {}')
        self.assertEqual(broken.tr('dwmon_restart_in', 5), 'restart in 5 s')     # wrong placeholders: fallback


class _TkCase(unittest.TestCase):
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

    def make(self, width=780, height=110, ports=None, lang=1, **kw):
        import tkinter as tk
        from gui.guiMain.dw_monitor_view import DwMonitorView
        top = tk.Toplevel(self.root)
        top.geometry(f'{width}x{height}+0+0')
        self.addCleanup(top.destroy)
        self.grips = []
        view = DwMonitorView(top, get_manager=lambda: self.mgr, get_port_cfgs=lambda: PORTS if ports is None
                             else ports, text=lambda k: STR_TABLE_DIREWOLF[k][lang], poll_ms=60000,
                             on_grip=lambda t, c: self.grips.append((t, c)), **kw)
        view.pack(fill='both', expand=True)
        top.update()
        return top, view

    def setUp(self):
        self.mgr = FakeMgr()
        self.dw1 = self.mgr.add('dw1')
        self.mgr.add('dw2', m.STATE_CRASHED)


class TestView(_TkCase):
    def test_choice_lines_tags(self):
        _top, view = self.make()
        self.assertEqual(view.model.key, 'dw1')
        self.assertEqual(len(view.choice.cget('values')), 2)
        self.dw1._add_log('[PoPT] started, PID 4711', gen=1)
        self.dw1._add_log('Dire Wolf version 1.7', gen=1)
        self.dw1._add_log('Could not open audio device', gen=1)
        self.dw1._add_log('Warning: x', gen=1)
        view.poll()
        text = view.txt.get('1.0', 'end')
        self.assertIn('Dire Wolf version 1.7', text)
        self.assertIn('✖ Could not open audio device', text)
        line = int(view.txt.search('Could not', '1.0').split('.')[0])
        self.assertIn('err', view.txt.tag_names(f'{line}.3'))
        line = int(view.txt.search('Warning', '1.0').split('.')[0])
        self.assertIn('warn', view.txt.tag_names(f'{line}.3'))
        self.assertIn('popt', view.txt.tag_names('1.3'))            # start separator
        self.assertEqual(view.items['problems'].cget('text'), '✖1 ⚠1')
        self.assertTrue(self.grips and self.grips[-1][0].startswith('P3 DW-2m running'), self.grips)
        self.assertEqual(view.txt.cget('state'), 'disabled')

    def test_language(self):
        _top, view = self.make(lang=0)
        view.poll()
        self.assertEqual(view.items['state'].cget('text'), 'läuft')

    def test_choose_other_instance_clears(self):
        _top, view = self.make()
        self.dw1._add_log('one')
        view.poll()
        self.mgr.inst['dw2']._add_log('two')
        view.choice.current(1)
        view._on_choice()
        self.assertEqual(view.model.key, 'dw2')
        self.assertEqual(view.txt.get('1.0', 'end').strip(), 'two')
        self.assertEqual(view.items['restart'].cget('text'), 'Restart in 4 s')

    def test_no_dw_port(self):
        _top, view = self.make(ports={1: dict(parm_PortName='HF')})
        view.poll()
        self.assertEqual(view.model.key, '')
        self.assertEqual(view.grip()[0], 'No Dire Wolf port')
        self.assertEqual(view.txt.get('1.0', 'end').strip(), '')

    def test_pause_clear_copy_trim(self):
        _top, view = self.make()
        view.model.set_max_lines(dm.LINES_MIN)
        for i in range(dm.LINES_MIN + 50):
            self.dw1._add_log(f'l{i}')
        while view.model.poll(self.mgr):
            pass
        view.model.select('')
        view.model.select('dw1')
        view._clear_text()
        view.poll()
        view.poll()
        n = int(view.txt.index('end-1c').split('.')[0]) - 1
        self.assertLessEqual(n, dm.LINES_MIN)
        self.assertEqual(view._menu.entrycget(0, 'label'), view._tr('dwmon_pause'))
        view.toggle_pause()
        self.assertEqual(view._menu.entrycget(0, 'label'), view._tr('dwmon_resume'))     # Lücken-Audit K
        self.assertEqual(view._pause_key(), 'dwmon_resume')
        self.dw1._add_log('during pause')
        view.poll()
        self.assertNotIn('during pause', view.txt.get('1.0', 'end'))
        view.toggle_pause()
        self.assertEqual(view._menu.entrycget(0, 'label'), view._tr('dwmon_pause'))
        view.poll()
        self.assertIn('during pause', view.txt.get('1.0', 'end'))
        view.clear()
        self.assertEqual(view.txt.get('1.0', 'end').strip(), '')
        self.dw1._add_log('after clear')
        view.poll()
        view.copy()
        self.assertEqual(view.clipboard_get().strip(), 'after clear')

    def test_saved_choice(self):
        _top, view = self.make(gui_cfg={dm.CFG_KEY: 'dw2', dm.CFG_LINES: 2000})
        self.assertEqual(view.model.key, 'dw2')
        self.assertEqual(view.save({}), {dm.CFG_KEY: 'dw2', dm.CFG_LINES: 2000})

    def test_current_port_wins(self):
        _top, view = self.make(get_current_port=lambda: 5, gui_cfg={dm.CFG_KEY: 'dw1'})
        self.assertEqual(view.model.key, 'dw2')


class TestFit(_TkCase):
    """ sketch §7 / GUI>DIREWOLF-5: header one line, nothing cut, only the text scrolls """
    def _fill(self, view):
        self.dw1._add_log('Warning: x')
        self.dw1._add_log('Could not y')
        for i in range(30):
            self.dw1._add_log(f'Ready to accept KISS TCP client application {i} on port 10097 ' * 3)
        view.poll()

    def _check(self, scale):
        from gui.gui_classes import guiCL_fit
        guiCL_fit.scale_fonts(self.root, scale)
        try:
            for lang in (0, 1, 3, 9):       # DE, EN, FR, UA: long words
                for width, _h in MONITOR_ROOMS:
                    for height in PANE_HEIGHTS:
                        with self.subTest(lang=lang, width=width, height=height, scale=scale):
                            top, view = self.make(width, height, lang=lang)
                            self._fill(view)
                            top.update()
                            self.assertEqual(guiCL_fit.overflow(top), [])
                            self.assertLessEqual(view.head.winfo_reqheight(), view.head.winfo_height() + 2)
                            self.assertGreaterEqual(view.txt.winfo_height(), 20)
                            top.destroy()
        finally:
            guiCL_fit.scale_fonts(self.root, 1.0 / scale)

    def test_rooms_normal(self):
        self._check(1.0)

    def test_rooms_plus_10(self):
        self._check(1.1)

    def test_drop_order_measured(self):
        top, view = self.make(1000, 110)
        self._fill(view)
        top.update()
        full = list(view.shown_header)
        self.assertIn(view.items['uptime'], full)
        self.assertFalse(view.menu_mode)
        for width, gone in ((330, view.items['uptime']), (290, view.items['pid'])):
            top.geometry(f'{width}x110')
            top.update()
            view.fit_header()
            self.assertNotIn(gone, view.shown_header, width)
            self.assertIn(view.choice, view.shown_header)
            self.assertIn(view.dot, view.shown_header)
            self.assertIn(view.items['problems'], view.shown_header)
        top.geometry('170x110')
        top.update()
        view.fit_header()
        self.assertTrue(view.menu_mode)
        self.assertNotIn(view.items['state'], view.shown_header)


if __name__ == '__main__':
    unittest.main()
