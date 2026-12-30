"""PRIO 184 (rest e): the window 'Plot export' (gui/plot_export) - the model (names, checks, the config written
back), the window (list, form, plan dialog hook, save over cfg_tx, 'Export now' as sched.trigger of a saved task),
the menu and the register, and the fit rule GUI-290 (11 languages x every theme, +10 %, two sizes, the tightest
rest). Invented names only."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import contextlib
import tkinter as tk
import tkinter.font as tkfont
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from cfg.constant import LANG_IND
from cfg.plot_export_cfg import TASKS_MAX, getNew_plot_task
from gui.plot_export import model

LANG = 'gui.guiToplevelBase.POPT_CFG.get_guiCFG_language'
CFG = 'cfg.popt_config.POPT_CFG.get_plot_export_cfg'
SIZES = ((820, 430), (1280, 720))


def cfg_with(*names, **kw):
    tasks = []
    for name in names:
        task = getNew_plot_task(name)
        task.update(kw)
        tasks.append(task)
    return {'tasks': tasks}


class TestModel(unittest.TestCase):
    def test_new_names_and_full(self):
        tasks = model.tasks_of(cfg_with('plot1', 'plot3'))
        self.assertEqual(model.add_task(tasks), 2)
        self.assertEqual(tasks[2]['name'], 'plot2')
        while len(tasks) < TASKS_MAX:
            model.add_task(tasks)
        self.assertEqual(model.add_task(tasks), -1)

    def test_validate(self):
        tasks = model.tasks_of(cfg_with('a', 'b'))
        self.assertEqual(model.validate(tasks), [])
        tasks[1].update(name='A')
        self.assertEqual([k for _i, k, _a in model.validate(tasks)], ['pe_err_twice'])
        tasks[1].update(name='../x', keep='0', port_id='x')
        self.assertEqual([k for _i, k, _a in model.validate(tasks)], ['pe_err_name', 'pe_err_keep', 'pe_err_port'])

    def test_to_cfg_and_rows(self):
        tasks = model.tasks_of(cfg_with('ports'))
        tasks[0].update(keep='7', port_id='2', kind='mh_paths', fmt='svg')
        cfg = model.to_cfg(tasks)
        self.assertEqual({k: cfg['tasks'][0][k] for k in ('keep', 'port_id', 'kind', 'fmt')},
                         {'keep': 7, 'port_id': 2, 'kind': 'mh_paths', 'fmt': 'svg'})
        self.assertEqual(model.row(cfg['tasks'][0], lambda k: k),
                         ('ports', 'pe_kind_mh_paths', 'pe_period_day', 'SVG', '7', '✓'))
        self.assertEqual(model.eid_of(cfg['tasks'][0]), 'plot:ports')

    def test_texts(self):
        from cfg.string_tab import STR_TABLE
        for key in list(model.KIND_KEYS.values()) + list(model.PERIOD_KEYS.values()) + [
                'pe_win_title', 'pe_err_name', 'pe_err_keep', 'pe_now', 'pe_schedule']:
            self.assertEqual(len(STR_TABLE[key]), 11, key)
            self.assertTrue(all(STR_TABLE[key]), key)

    def test_menu_and_register(self):
        from gui.guiMain import menubar_model as mb
        from gui import gui_modules
        items = [it[1] for it in dict(mb.MENUBAR)['mb_network'] if it is not mb.SEP]
        self.assertEqual(items[items.index('planner') + 1], 'plot_export')
        self.assertEqual(gui_modules.OWNER['menu']['plot_export'], 'auto')
        import gui_compare.windows as gw
        self.assertEqual(gw.MENU_KEY['plot_export'], 'window:plot_export')


class TkCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def open(self, cfg):
        from gui.plot_export.window import PlotExportWindow
        root_win = SimpleNamespace(main_win=self.root, toplevel_manager=SimpleNamespace(plot_export_win=None),
                                   style=None)
        with patch(CFG, return_value=cfg):
            win = PlotExportWindow(root_win)
        self.addCleanup(lambda: win.destroy_win() if win._alive else None)
        return win


class FakeTx:
    def __init__(self):
        self.sets, self.done = [], []

    def set_plot_export_cfg(self, cfg):
        self.sets.append(cfg)

    def on_done(self, fnc):
        self.done.append(fnc)


class TestWindow(TkCase):
    def test_list_form_and_save(self):
        win = self.open(cfg_with('ports', 'routes', kind='mh_paths'))
        self.assertEqual(len(win._tree.get_children()), 2)
        self.assertEqual(win._vars['name'].get(), 'ports')
        self.assertEqual(str(win._now_btn['state']), 'normal')
        win._vars['keep'].set('5')
        win._form_changed()
        self.assertEqual(str(win._now_btn['state']), 'disabled')         # changed: save first
        tx = FakeTx()
        with patch('gui.plot_export.window.cfg_tx', lambda owner: contextlib.nullcontext(tx)):
            win._save()
        self.assertEqual(tx.sets[0]['tasks'][0]['keep'], 5)
        tx.done[0]([])
        self.assertEqual(win._status['text'], win._getTabStr('pe_saved'))
        self.assertEqual(str(win._now_btn['state']), 'normal')

    def test_bad_name_blocks_saving(self):
        win = self.open(cfg_with('ports'))
        win._vars['name'].set('a/b')
        win._form_changed()
        self.assertEqual(str(win._save_btn['state']), 'disabled')
        self.assertIn('a/b', win._status['text'])

    def test_new_delete_and_empty(self):
        win = self.open({'tasks': []})
        self.assertEqual(str(win._del_btn['state']), 'disabled')
        win._new()
        self.assertEqual(win._vars['name'].get(), 'plot1')
        self.assertEqual(win._status['text'], win._getTabStr('pe_unsaved'))
        win._delete()
        self.assertEqual(win._tasks, [])
        self.assertEqual(win._index, -1)

    def test_export_now_is_sched_trigger(self):
        win = self.open(cfg_with('ports'))
        calls = []

        def call_then(owner, name, done, **args):
            calls.append((name, args))
            done(True, '')
            return 1
        with patch('gui.plot_export.window.core_call_then', call_then):
            win._export_now()
        self.assertEqual(calls, [('sched.trigger', {'eid': 'plot:ports'})])
        self.assertEqual(win._status['text'], win._getTabStr('pe_now_sent'))
        with patch('gui.plot_export.window.core_call_then', lambda *a, **k: 0):
            win._export_now()
        self.assertEqual(win._status['text'], win._getTabStr('pe_now_refused'))

    def test_schedule_dialog_hook(self):
        win = self.open(cfg_with('ports'))
        win.schedule_config = dict(win._tasks[0]['scheduler_cfg'], repeat_min=60)
        win.scheduler_config_save_task()
        self.assertEqual(win._tasks[0]['scheduler_cfg']['repeat_min'], 60)


class TestPlotExportFits(TkCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        from tkinter import ttk
        cls.style = ttk.Style(cls.root)
        cls.themes = __import__('fit_themes').ready(cls.style)
        cls.theme = cls.style.theme_use()
        import fit_rest
        cls.tracker = fit_rest.Tracker('Plot export window (PRIO 184 rest e)')

    @classmethod
    def tearDownClass(cls):
        cls.tracker.report()
        cls.style.theme_use(cls.theme)
        super().tearDownClass()

    def misfits(self, tag=''):
        from gui.gui_classes import guiCL_fit
        from gui.plot_export.window import PlotExportWindow
        cfg = cfg_with('MD1ABC_port-stats', 'routes_long_1', kind='fwd_paths', period='month')
        rows = []
        for theme in self.themes:
            self.style.theme_use(theme)
            for lang in range(len(LANG_IND)):
                with patch(LANG, return_value=lang), patch(CFG, return_value=cfg):
                    root_win = SimpleNamespace(main_win=self.root, toplevel_manager=SimpleNamespace(), style=None)
                    win = PlotExportWindow(root_win)
                    try:
                        win._status.configure(text=win._getTabStr('pe_now_refused'))      # the longest status
                        for width, height in SIZES:
                            win.geometry(f'{width}x{height}+0+0')
                            for _ in range(3):
                                win.update()
                            self.tracker.add((tag, theme, lang, width), win)
                            rows += [(theme, lang, width, r) for r in guiCL_fit.overflow(win)]
                    finally:
                        win.destroy_win()
        return rows

    def test_fits(self):
        self.assertEqual(self.misfits(), [])

    def test_fits_with_ten_percent_wider_fonts(self):
        from gui.gui_classes import guiCL_fit
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        try:
            guiCL_fit.scale_fonts(self.root, 1.1)
            self.assertEqual(self.misfits('+10%'), [])
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)


if __name__ == '__main__':
    unittest.main()
