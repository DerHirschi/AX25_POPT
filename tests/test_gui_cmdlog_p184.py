"""PRIO 184 (rest c): the window 'Command log' (gui/cmdlog) - the model (filters, rows, the filter 'only BBS'), the
window over the real query cmdlog.page (core/ui_port/cmdlog_port: ring and file), the live rows of the event cmd_log
through the Tk collector, the gap of left out rows, paging, the menu and the register (admin only remote), and the fit
rule GUI-290 (11 languages x every theme, +10 %, two sizes, the tightest rest). Invented calls MD<n>xxx only."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import tkinter as tk
import tkinter.font as tkfont
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from cfg.constant import LANG_IND
from cli import cli_cmd_log
from core.ui_port import cmdlog_port as cp
from core.ui_port.queries import QUERIES
from fnc import date_fmt
from gui.cmdlog import model
from tests.display_ok import display_ok

LANG = 'gui.guiToplevelBase.POPT_CFG.get_guiCFG_language'
SIZES = ((1000, 560), (1280, 720))


def row(cmd='MH', cli='NODE', res='ok', t=1767000000.0, own='MD1ABC', peer='MD2BBB', args='', **kw):
    out = {'t': t, 'port': 1, 'ch': 3, 'own': own, 'peer': peer, 'cli': cli, 'cmd': cmd, 'args': args, 'res': res,
           'sysop': False, 'ip': ''}
    out.update(kw)
    return out


def emit(cmd='MH', cli='NODE', res='ok', t=None, words=()):
    conn = SimpleNamespace(port_id=1, ch_index=3, my_call_str='MD1ABC', to_call_str='MD2BBB')
    ev = cli_cmd_log.make_event(conn, cli, cmd, list(words), res, False, '')
    if t is not None:
        ev['time'] = t
    cli_cmd_log.emit(ev)


class TestModel(unittest.TestCase):
    def test_filter_args(self):
        self.assertEqual(model.Filter().args(), {'day': '', 'limit': model.PAGE, 'res': '', 'cli': '', 'text': '',
                                                 'before': 0.0})
        got = model.Filter('261230', True, 'denied', '  md1  ').args(50, pos=99)
        self.assertEqual(got, {'day': '261230', 'limit': 50, 'res': 'denied', 'cli': 'BOX', 'text': 'md1', 'pos': 99})
        self.assertEqual(model.Filter('../x', res='maybe').args()['day'], '')
        self.assertEqual(model.Filter(text='x' * 100).text, 'x' * model.TEXT_MAX)

    def test_args_pass_the_core_checks(self):
        q = QUERIES['cmdlog.page']
        for flt in (model.Filter(), model.Filter('261230', True, 'unknown', 'MD1')):
            q.check_args(flt.args(model.PAGE, 5.0, 7))

    def test_matches_as_the_core(self):
        flt = model.Filter(only_bbs=True)
        self.assertTrue(flt.matches(row(cli='BOX')))
        self.assertFalse(flt.matches(row(cli='NODE')))
        self.assertTrue(model.Filter(res='denied').matches(row(res='denied')))
        self.assertFalse(model.Filter(res='denied').matches(row()))
        self.assertTrue(model.Filter(text='md2b').matches(row()))
        self.assertFalse(model.Filter('261230').matches(row()))         # a file: no live rows

    def test_cells(self):
        date_fmt.set_style('iso')
        self.addCleanup(date_fmt.set_style, 'de')
        got = model.cells(model.clean_row(row(sysop=True, ch=None, port=-1)))
        self.assertTrue(got[0].startswith('25-12-29') or got[0].startswith('25-12-30'), got[0])
        self.assertEqual(got[1:], ('', '', 'MD1ABC>MD2BBB', 'NODE', 'MH', '', 'ok', '✓', ''))
        self.assertEqual(model.cells(model.clean_row(row(peer='')))[3], 'MD1ABC')

    def test_broken_rows_left_out(self):
        answer = {'rows': [row(), 'x', {'t': 'abc'}, None, row(port=True, ch='3')], 'days': ['261230', 'x', 5]}
        rows = model.answer_rows(answer)
        self.assertEqual(len(rows), 2)
        self.assertEqual((rows[1]['port'], rows[1]['ch']), (-1, None))
        self.assertEqual(model.answer_days(answer), ['261230'])
        self.assertEqual(model.answer_rows(None), [])

    def test_day_text(self):
        self.assertEqual(model.day_text('261230'), '30.12.26')
        date_fmt.set_style('us')
        self.addCleanup(date_fmt.set_style, 'de')
        self.assertEqual(model.day_text('261230'), '12/30/26')
        self.assertEqual(model.day_text('bad'), 'bad')

    def test_menu_and_register(self):
        from gui.gui_modules import OWNER
        from gui.guiMain import menubar_model
        from gui.guiMain.guiMain_ToplevelManager import WINDOW_NEEDS
        actions = [a for _h, _l, a, _acc in menubar_model.entries()]
        self.assertIn('cmd_log', actions)
        self.assertEqual((OWNER['menu']['cmd_log'], OWNER['window']['cmd_log']), ('tools', 'tools'))
        self.assertEqual(WINDOW_NEEDS['cmd_log'], 'cmdlog.page')
        from tests.gui_compare.windows import MENU_KEY
        self.assertEqual(MENU_KEY['cmd_log'], 'window:cmd_log')

    def test_collector_hands_the_event_to_the_windows(self):
        from gui.guiMain.ui_events_tk import CMD_LOG_METHOD, TkUiCollector
        col = TkUiCollector.__new__(TkUiCollector)
        seen = []
        with patch.object(TkUiCollector, '_to_windows', lambda self, m, *a: seen.append((m, a))):
            col.handle('cmd_log', {'row': row(), 'dropped': 2})
        self.assertEqual(seen, [(CMD_LOG_METHOD, (row(), 2))])


class FacadeCase(unittest.TestCase):
    """ the window's queries go to the real cmdlog.page at once (as a local query that is not slow) """

    def setUp(self):
        cp._ring.clear()
        cp._rate.update(second=0, sent=0, dropped=0)
        self.addCleanup(cp.attach(SimpleNamespace(publish=lambda *a, **k: None)))      # the ring fills
        self.asked = []

        def query_then(_owner, name, done, **args):
            self.asked.append(args)
            q = QUERIES[name]
            try:
                answer = q.call(None, 'test', q.check_args(args))
            except Exception as ex:     # noqa: BLE001 - as the collector hands a refusal over
                done(False, f'{type(ex).__name__}: {ex}', None)
                return -1
            done(True, '', answer)
            return -1
        p = patch('gui.cmdlog.window.core_query_then', query_then)
        p.start()
        self.addCleanup(p.stop)


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestWindow(FacadeCase):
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

    def open(self):
        from gui.cmdlog.window import CmdLogWindow
        root_win = SimpleNamespace(main_win=self.root, toplevel_manager=SimpleNamespace(cmd_log_win=None), style=None)
        win = CmdLogWindow(root_win)
        self.addCleanup(lambda: win.destroy_win() if win._alive else None)
        self.assertIs(root_win.toplevel_manager.cmd_log_win, win)
        return win

    def shown(self, win, col=5):
        return [win._tree.item(i, 'values')[col] for i in win._tree.get_children('')]

    def test_ring_and_live_rows(self):
        emit('MH', t=1.0)
        emit('LIST', cli='BOX', t=2.0)
        win = self.open()
        self.assertEqual(self.shown(win), ['LIST', 'MH'])
        win.cmd_log_row(row('NEW', t=3.0))
        self.assertEqual(self.shown(win), ['NEW', 'LIST', 'MH'])
        win._bbs_var.set(True)
        win._reload()
        self.assertEqual(self.shown(win), ['LIST'])
        self.assertEqual(self.asked[-1]['cli'], 'BOX')
        win.cmd_log_row(row('XYZ', cli='NODE', t=4.0))          # not BBS: not shown
        win.cmd_log_row(row('READ', cli='BOX', t=5.0))
        self.assertEqual(self.shown(win), ['READ', 'LIST'])

    def test_gap_in_the_status(self):
        win = self.open()
        win.cmd_log_row(row('A'), dropped=7)
        self.assertIn('7', win._status.cget('text'))
        win._reload()
        self.assertNotIn('7', win._status.cget('text'))

    def test_pages_of_the_ring(self):
        for i in range(model.PAGE + 30):
            emit(f'C{i}', t=float(i + 1))
        win = self.open()
        self.assertEqual(len(win._rows), model.PAGE)
        self.assertEqual(str(win._older.cget('state')), 'normal')
        win._load_older()
        self.assertEqual(len(win._rows), model.PAGE + 30)
        self.assertEqual(self.shown(win)[-1], 'C0')
        self.assertEqual(str(win._older.cget('state')), 'disabled')

    def test_file_source(self):
        import os
        import shutil
        import tempfile
        folder = tempfile.mkdtemp(prefix='cmdlog_win_')
        self.addCleanup(shutil.rmtree, folder, True)
        with open(os.path.join(folder, 'cmd261229.log'), 'w', encoding='utf-8') as f:
            f.write('2026-12-29 10:00:00.000 INFO     Port 1 CH 3 MD1ABC>MD2BBB: BOX cmd=LIST res=ok sysop=0\n'
                    '2026-12-29 10:00:05.000 INFO     Port 1 CH 3 MD1ABC>MD2BBB: NODE cmd=MH res=ok sysop=0\n')
        with patch.object(cp, '_folder', lambda: folder + os.sep):
            win = self.open()
            self.assertEqual(list(win._source.cget('values'))[1:], [model.day_text('261229')])
            win._source.current(1)
            win._reload()
            self.assertEqual(self.shown(win), ['MH', 'LIST'])
            self.assertEqual(self.asked[-1]['day'], '261229')
            win.cmd_log_row(row('LIVE'))                    # a file is shown: no live rows
            self.assertEqual(self.shown(win), ['MH', 'LIST'])

    def test_refusal_in_the_status(self):
        win = self.open()
        win._text_var.set('x' * 200)          # the model cuts it: no refusal
        win._reload()
        self.assertNotIn('Error', win._status.cget('text'))
        with patch.object(cp, 'TEXT_MAX', 3):
            win._text_var.set('abcdef')
            win._reload()
        self.assertTrue(win._error)

    def test_closed_window_ignores_late_answers(self):
        win = self.open()
        win.destroy_win()
        win._answer(model.Filter(), True, '', {'rows': [row()]})
        win.cmd_log_row(row())


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestCmdLogFits(FacadeCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()
        from tkinter import ttk
        cls.style = ttk.Style(cls.root)
        cls.themes = __import__('fit_themes').ready(cls.style)
        cls.theme = cls.style.theme_use()
        import fit_rest
        cls.tracker = fit_rest.Tracker('Command log window (PRIO 184 rest c)')

    @classmethod
    def tearDownClass(cls):
        cls.tracker.report()
        cls.style.theme_use(cls.theme)
        cls.root.destroy()

    def misfits(self, tag=''):
        from gui.cmdlog.window import CmdLogWindow
        from gui.gui_classes import guiCL_fit
        for i in range(3):
            emit('CONNECT', words=['MD5QQQ', 'MD6RRR'], t=float(i + 1))
        rows = []
        for theme in self.themes:
            self.style.theme_use(theme)
            for lang in range(len(LANG_IND)):
                with patch(LANG, return_value=lang):
                    root_win = SimpleNamespace(main_win=self.root, toplevel_manager=SimpleNamespace(), style=None)
                    win = CmdLogWindow(root_win)
                    try:
                        win._more, win._loading, win._dropped = True, False, 12345
                        win._error = 'ValueError: text: at most 64 characters'      # the longest status
                        win._render()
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
