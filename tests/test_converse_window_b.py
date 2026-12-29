""" Converse window variant B (N118): tree navigation, link and channel pages, rights, protection, trace
with hidden user texts, and the fit rule (every page in every GUI language at 1180x680 and 1280x720, also
with 10 % wider fonts, no cut widget). Two real LocalConverse stations; callsigns invented (MD<n>xxx). """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import importlib
import os
import sys
import re
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch, MagicMock

from cfg.converse_cfg import normalize_converse_cfg
from cfg.string_tab_converse import STR_TABLE_CONVERSE, _WINDOW_B
from gui.converse_win import model
import converse.converse_ui_port as CP
from converse_win_facade import use_facade
from tests import test_converse_links as tl
from tests.test_converse_window import _tk_root
from tests.display_ok import display_ok


LATE_IMPORTS = ('gui.converse_win.window', 'gui.schema.detail_frame', 'gui.schema.detail_converse',
                'gui.schema.canvas', 'gui.routing.common')


def tr(key):
    return STR_TABLE_CONVERSE[key][1]


class _Stations:
    """ station A dialing B (test_converse_links), the converse cfg of A in a dict instead of POPT_CFG """

    def setUp(self):
        tl.TestTransport.setUp(self)
        # A's settings as its station was built: a stored change must keep its partner
        self.store = {'cfg': normalize_converse_cfg(
            tl.cfg(host_links=[tl.link_cfg('md2nod', 'MD2NOD', port_id=1, via=['MD5DIG'])]))}
        cfg_mock = MagicMock()
        cfg_mock.get_converse_cfg.side_effect = lambda: dict(self.store['cfg'])
        cfg_mock.set_converse_cfg.side_effect = lambda c: self.store.__setitem__('cfg', normalize_converse_cfg(c))
        cfg_mock.get_guiCFG_language.return_value = 1
        # modules that bind POPT_CFG at import and that the window imports late (the network plan page): imported
        # here before the patch, else they keep the mock for every later test of the run (DEV-Testwache,
        # KOORDINATION>CONVERSE-49: gui.routing.common)
        for name in LATE_IMPORTS:
            importlib.import_module(name)
        p = patch('cfg.popt_config.POPT_CFG', cfg_mock)
        p.start()
        self.addCleanup(p.stop)
        p = patch('core.security.get_security', return_value=MagicMock())
        p.start()
        self.addCleanup(p.stop)

    tick = tl.TestTransport.tick
    connect = tl.TestTransport.connect

    def users(self):
        sent = []
        self.A.lc.engine.login('ua', 'MD1AAA', sent.append, channel=5)
        self.B.lc.engine.login('ub', 'MD2BBB', sent.append, channel=5)
        self.wire.pump()
        return sent


class TestModelB(_Stations, unittest.TestCase):

    def test_tree_detail_members(self):
        self.connect()
        self.tick(70)
        self.users()
        data = CP.collect(self.A.lc)
        nodes = model.tree_nodes(data, tr)
        self.assertEqual([n[0] for n in nodes],
                         ['schema', 'links', 'link:md2nod', 'channels', 'chan:5', 'dests', 'users', 'rights', 'guard',
                          'stats', 'trace'])
        detail = dict(model.link_detail(data, 'md2nod', tr))
        self.assertEqual(detail[tr('cw_col_state')], tr('cv_state_up'))
        self.assertNotEqual(detail[tr('cw_last_pong')], '-')        # PONG seen
        self.assertEqual(detail[tr('cw_ups_24h')], '1')
        behind = model.behind_rows(data, 'md2nod')
        self.assertEqual([b[0] for b in behind], ['md2nod', 'md2bbb@md2nod'])
        self.assertEqual(model.member_rows(data, 5),
                         [('MD1AAA', 'md1nod', '@', model.member_rows(data, 5)[0][3], ''),
                          ('md2bbb', 'md2nod', '@', '', '')])
        self.assertEqual(dict(model.channel_detail(data, 5, tr))[tr('cw_col_members')], '2')
        self.assertEqual(model.link_detail(data, 'nope', tr), [])

    def test_roles_and_guard_rows(self):
        self.A.lc.set_roles(admins=['md1sys'], chanops=[{'call': 'md1ccc', 'channel': 7}], who='MD1SYS')
        self.A.lc.set_guard_rules(rates={'rate_user': 30}, filters=[{'kind': 'word', 'value': 'spam'}])
        self.A.lc.ban_set('call', 'md9xyz', 'test', 10, who='MD1SYS')
        data = CP.collect(self.A.lc)
        self.assertEqual(model.admin_rows(data), [('MD1SYS',)])
        self.assertEqual(model.chanop_rows(data), [('MD1CCC', '7')])
        self.assertEqual(model.filter_rows(data, tr), [(tr('cw_fk_word'), 'spam', tr('cw_fd_both'), tr('cw_fa_drop'), '')])
        self.assertEqual(model.ban_rows(data, tr), [(tr('cw_bk_call'), 'md9xyz', '10m', 'test')])
        self.assertEqual(model.guard_rates(data)['rate_user'], 30)

    def test_mask_line(self):
        cases = (('/..CMSG md2bbb 5 hallo welt', '/..CMSG md2bbb 5 <…>'),
                 ('/..UMSG md2bbb md1aaa geheim', '/..UMSG md2bbb md1aaa <…>'),
                 ('/..AWAY md2bbb md2nod 1700000000 bin weg', '/..AWAY md2bbb md2nod 1700000000 <…>'),
                 ('/..AWAY md2bbb md2nod 1700000000', '/..AWAY md2bbb md2nod 1700000000'),
                 ('/..TOPI md2bbb md2nod 1700000000 5 Thema', '/..TOPI md2bbb md2nod 1700000000 5 <…>'),
                 ('/..USER md2bbb md2nod 1700000000 -1 5 Name QTH', '/..USER md2bbb md2nod 1700000000 -1 5 <…>'),
                 ('/..UADD md2bbb md2nod nick -1 ~~', '/..UADD md2bbb md2nod nick -1 ~~'),
                 ('/..PING', '/..PING'), ('/..DEST md3nod 5 2.0', '/..DEST md3nod 5 2.0'),
                 ('free text', 'free text'))
        for line, want in cases:
            self.assertEqual(model.mask_line(line), want)
        self.assertEqual(model.TraceBuffer.text((1, 0, '>', 'md2nod', '/..CMSG a 5 x'))[-14:], '/..CMSG a 5 <…>'[-14:])

    def test_converse_name(self):
        from gui.converse_win.window import converse_name
        self.assertEqual([converse_name(c) for c in ('MD1AAA-2', 'md2bbb', '', None)], ['md1aaa', 'md2bbb', '', ''])

    def test_texts_b(self):
        for key, row in _WINDOW_B.items():
            self.assertEqual(len(row), 11, key)
            self.assertTrue(all(row), key)
            braces = len(re.findall(r'\{\}', row[0]))
            for text in row:
                self.assertEqual(len(re.findall(r'\{\}', text)), braces, (key, text))


class TestWindowB(_Stations, unittest.TestCase):

    def setUp(self):
        super().setUp()
        self.tk_root = _tk_root()
        self.addCleanup(self.tk_root.destroy)
        self.manager = SimpleNamespace(converse_win=None)
        self.conv_now = self.A.lc       # R64: the window reads it over the facade
        use_facade(self, lambda: self.conv_now)
        self.root_win = SimpleNamespace(main_win=self.tk_root, toplevel_manager=self.manager)

    def open(self):
        from gui.converse_win.window import ConverseWin
        win = ConverseWin(self.root_win, start=lambda target: target())
        self.addCleanup(lambda: self.manager.converse_win and self.manager.converse_win.destroy_win())
        return win

    def pump(self, until, seconds=3.0):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.tk_root.update()
            if until():
                return True
            time.sleep(0.02)
        return False

    def done(self, win):
        return self.pump(lambda: win._action.cget('text') not in ('', None))

    def test_navigation_and_channel_actions(self):
        self.connect()
        self.tick(70)
        self.users()
        win = self.open()
        win._refresh()
        self.assertTrue(win._nav.exists('link:md2nod') and win._nav.exists('chan:5'))
        win._goto('link:md2nod')
        self.tk_root.update()
        self.assertEqual(win._page, 'link')
        self.assertEqual(win._link_title.cget('text'), 'md2nod')
        self.assertEqual(len(win._history.tree.get_children()), 2)
        self.assertEqual(len(win._behind.tree.get_children()), 2)
        # PING now
        win._action.configure(text='')
        win._ping()
        self.assertTrue(self.done(win))
        self.assertEqual(win._action.cget('text'), tr('cw_done'))
        # channel page: topic goes out once confirmed; the second action asks no more
        win._goto('chan:5')
        self.tk_root.update()
        self.assertEqual(win._page, 'chan')
        self.assertEqual(len(win._members.tree.get_children()), 2)
        win._chan_text.insert(0, 'Wartung')
        with patch.object(_win().messagebox, 'askyesno', return_value=False) as ask:
            win._set_topic()
        self.assertEqual(ask.call_args.args[1], tr('cw_send_ask').format('topic 5 Wartung'))
        self.assertEqual(self.A.lc.engine._channels[5].topic, '')          # refused: nothing sent
        with patch.object(_win().messagebox, 'askyesno', return_value=True) as ask:
            win._action.configure(text='')
            win._set_topic()
            self.assertTrue(self.done(win))
            self.wire.pump()
            self.assertEqual(self.B.lc.engine._channels[5].topic, 'Wartung')
            win._cmd_var.set(tr('cw_cmd_mode'))                   # R72: the command line instead of the mode field
            win._cmd_changed()
            win._par_entry.insert(0, '+t')
            win._action.configure(text='')
            win._send_cmd()
            self.assertTrue(self.done(win))
            self.assertEqual(ask.call_count, 1)
        self.wire.pump()
        self.assertIn('t', self.B.lc.engine._channels[5].flags)
        # kick: only local users
        win._poll_result()
        tree = win._members.tree
        remote = [i for i in tree.get_children() if tree.set(i, 'cv_name') == 'md2bbb'][0]
        tree.selection_set(remote)
        win._kick_member()
        self.assertEqual(win._action.cget('text'), tr('cw_only_local'))
        local = [i for i in tree.get_children() if tree.set(i, 'cv_name') == 'MD1AAA'][0]
        tree.selection_set(local)
        with patch.object(_win().messagebox, 'askyesno', return_value=True):
            win._action.configure(text='')
            win._kick_member()
            self.assertTrue(self.done(win))
        self.assertIsNone(self.A.lc.engine.find_login('md1aaa'))

    def test_rights_and_protection(self):
        win = self.open()
        win._refresh()
        win._goto('rights')
        self.tk_root.update()
        win._needs_sys.set(True)
        win._needs_sys_switch()
        self.assertTrue(self.pump(lambda: self.store['cfg']['admin_needs_sys'] is True))
        win._needs_sys.set(False)
        win._needs_sys_switch()
        self.assertTrue(self.pump(lambda: self.store['cfg']['admin_needs_sys'] is False))
        win._admin_call.insert(0, 'md1sys-3')
        win._admin_add()
        self.assertTrue(self.pump(lambda: self.store['cfg']['admins'] == ['MD1SYS']))
        win._chanop_call.insert(0, 'x!')
        win._chanop_add()
        self.assertEqual(win._action.cget('text'), tr('cw_err_call'))
        win._chanop_call.delete(0, 'end')
        win._chanop_call.insert(0, 'md1ccc')
        win._chanop_chan.set('7')
        win._chanop_add()
        self.assertTrue(self.pump(lambda: self.store['cfg']['chanops'] == [{'call': 'MD1CCC', 'channel': 7}]))
        win._refresh()
        self.assertEqual(len(win._admins.tree.get_children()), 1)
        win._admins.tree.selection_set(win._admins.tree.get_children()[0])
        win._admin_del()
        self.assertTrue(self.pump(lambda: self.store['cfg']['admins'] == []))
        # protection: rates, filter, ban
        win._refresh()
        win._rate_vars['rate_user'].set('33')
        win._rates_apply()
        self.assertTrue(self.pump(lambda: self.store['cfg']['guard']['rate_user'] == 33))
        win._f_value.insert(0, 'spamwort')
        win._filter_add()
        self.assertTrue(self.pump(lambda: len(self.store['cfg']['guard']['filters']) == 1))
        win._refresh()
        self.assertEqual(win._rate_vars['rate_user'].get(), '33')
        win._b_value.insert(0, 'md9xyz')
        with patch.object(_win().messagebox, 'askyesno', return_value=True):
            win._ban_add()
        self.assertTrue(self.pump(lambda: self.store['cfg']['guard']['bans']))
        win._refresh()
        win._bans.tree.selection_set(win._bans.tree.get_children()[0])
        win._ban_lift()
        self.assertTrue(self.pump(lambda: not self.store['cfg']['guard']['bans']))
        # wait until the last answer is shown, else a late 'Done.' lands in the cleared status line below (R51
        # Last-Wackler, Testwache); R64: the answers come over the facade in the Tk thread
        self.assertTrue(self.pump(lambda: win._result is None, 5.0))
        # an invalid filter is refused with its reason
        win._f_kind.current(1)
        win._f_value.insert(0, '(a+)+')
        win._action.configure(text='')
        win._filter_add()
        self.assertTrue(self.done(win))
        self.assertEqual(win._action.cget('text'), tr('cw_failed').format('invalid filter 2'))

    def test_rate_spinboxes_range_as_the_core(self):
        """ R72 gap audit: rate_window 1..120 (cfg/converse_cfg.GUARD_RANGES), not 0..2000 as the other rates """
        from cfg.converse_cfg import GUARD_RANGES
        win = self.open()

        def boxes(w):
            for child in w.winfo_children():
                if child.winfo_class() == 'TSpinbox':
                    yield child
                yield from boxes(child)
        by_var = {str(b.cget('textvariable')): b for b in boxes(win)}
        for key, var in win._rate_vars.items():
            box = by_var[str(var)]
            self.assertEqual((float(box.cget('from')), float(box.cget('to'))),
                             tuple(float(v) for v in GUARD_RANGES[key]), key)

    def test_trace_hides_user_texts_and_saves_hidden(self):
        self.connect()
        win = self.open()
        win._refresh()
        win._trace_on.set(True)
        win._trace_switch()
        self.assertTrue(self.pump(lambda: self.A.lc.engine._trace_subs))
        self.users()
        self.B.lc.engine.on_line('ub', b'geheimer Text')
        self.wire.pump()
        self.assertTrue(self.pump(lambda: '/..CMSG' in win._trace_text.get('1.0', 'end')))
        shown = win._trace_text.get('1.0', 'end')
        self.assertNotIn('geheimer', shown)
        self.assertIn('/..CMSG md2bbb 5 <…>', shown)
        win._goto('link:md2nod')
        self.assertTrue(self.pump(lambda: '/..CMSG' in win._ltrace_text.get('1.0', 'end')))
        path = os.path.join(tempfile.mkdtemp(), 'trace.txt')
        self.addCleanup(lambda: os.path.exists(path) and os.remove(path))
        with patch.object(_win().filedialog, 'asksaveasfilename', return_value=path):
            win._trace_save()
        saved = open(path, encoding='utf-8').read()
        self.assertIn('/..CMSG md2bbb 5 <…>', saved)
        self.assertNotIn('geheimer', saved)
        self.assertEqual(win._action.cget('text'), tr('cw_saved').format(path))


class TestNoMockLeak(unittest.TestCase):
    """ KOORDINATION>CONVERSE-49: a window test run first in a process left the POPT_CFG mock in
    gui.routing.common (imported late by the network plan page) """

    def test_routing_common_keeps_the_real_config(self):
        """ in a process of its own (R64, Testwache block 28): the window test first, then the late import of
            gui.routing.common must still see the real POPT_CFG. Dropping and importing modules again in this
            process (patch.dict(sys.modules)) left stale attributes on the parent packages - under Python 3.8
            mock resolves 'gui.schema...' paths over them, later tests patched the wrong module """
        import subprocess
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        code = ("import sys, unittest\n"
                "sys.path[:0] = ['.', 'tests']\n"
                "import cli\n"
                "import cfg.popt_config as pc\n"
                "from tests import test_converse_window_b as wb\n"
                "result = unittest.TestResult()\n"
                "unittest.defaultTestLoader.loadTestsFromName('test_navigation_and_channel_actions',"
                " wb.TestWindowB).run(result)\n"
                "for _test, text in result.errors + result.failures:\n"
                "    print(text)\n"
                "if result.skipped:\n"
                "    print('SKIPPED', result.skipped[0][1]); sys.exit(3)\n"
                "same = sys.modules['gui.routing.common'].POPT_CFG is pc.POPT_CFG\n"
                "print('SAME', same)\n"
                "sys.exit(0 if same and not (result.errors or result.failures) else 1)\n")
        run = subprocess.run([sys.executable, '-c', code], cwd=root, capture_output=True, text=True, timeout=120)
        if run.returncode == 3:
            self.skipTest(run.stdout.strip()[-200:])
        self.assertEqual(run.returncode, 0, run.stdout[-3000:] + run.stderr[-3000:])
        self.assertIn('SAME True', run.stdout)


def _win():
    """ the window module as imported (sys.modules): patch.object on it, never a text path (Python 3.8 mock
        resolves those over the parent package's attribute, which another test may have left stale) """
    return importlib.import_module('gui.converse_win.window')


class TestFigureColumns(unittest.TestCase):
    """ key figures: as many pairs per row as fit (minimum size of the window, KOORDINATION>CONVERSE-45) """

    def test_columns(self):
        from gui.converse_win.window import ConverseWin
        sizes = [(100, 50)] * 6                 # each pair 100 + 6 + 50 + 16 = 172 px
        self.assertEqual(ConverseWin.figure_columns(sizes, 600, 3), 3)
        self.assertEqual(ConverseWin.figure_columns(sizes, 400, 3), 2)
        self.assertEqual(ConverseWin.figure_columns(sizes, 200, 3), 1)
        self.assertEqual(ConverseWin.figure_columns(sizes, 50, 3), 1)      # never 0
        wide = [(100, 50), (100, 300), (100, 50), (100, 50)]               # the widest value counts per column
        self.assertEqual(ConverseWin.figure_columns(wide, 600, 3), 2)
        self.assertEqual(ConverseWin.figure_columns([(10, 10)], 600, 3), 3)  # fewer pairs than columns


def tree_cuts(top) -> list:
    """ ('tree', path, column sum, table width) of every shown Treeview whose columns are wider than the table
    (GUI-2 tree fit R45: overflow() counts a Treeview as shrinkable, cut right columns were never reported) """
    from gui.gui_classes import guiCL_fit
    top.update_idletasks()
    out, todo = [], [top]
    while todo:
        widget = todo.pop()
        todo += widget.winfo_children()
        if widget.winfo_class() != 'Treeview' or not widget.winfo_ismapped() or widget.cget('xscrollcommand'):
            continue
        cols = widget.cget('displaycolumns')
        cols = widget.cget('columns') if not cols or cols in ('#all', ('#all',)) else cols
        total = sum(int(widget.column(c, 'width')) for c in cols)
        if widget.winfo_width() > 1 and total - widget.winfo_width() > guiCL_fit.TOLERANCE:
            out.append(('tree', str(widget), total, widget.winfo_width()))
    return out


class TestColumnWidths(unittest.TestCase):
    def test_widths(self):
        from gui.converse_win.window import ConverseWin, LINK_COLS
        self.assertEqual(ConverseWin.column_widths(LINK_COLS, 1225), [w for _k, w in LINK_COLS])
        self.assertLessEqual(sum(ConverseWin.column_widths(LINK_COLS, 1060)), 1060)
        small = ConverseWin.column_widths(LINK_COLS, 500)
        self.assertLessEqual(sum(small), 500)
        self.assertGreaterEqual(min(small), 40)
        self.assertEqual(ConverseWin.column_widths(LINK_COLS, 2450)[0], 180)   # wider tables widen the columns
        self.assertEqual(ConverseWin.column_widths(LINK_COLS, 0), [w for _k, w in LINK_COLS])


class TestFitB(_Stations, unittest.TestCase):
    """ Fit rule: no cut widget on any page and inner tab, every language, two sizes, also 10 % wider fonts """

    SIZES = ((1180, 680), (1280, 720))

    def setUp(self):
        if not display_ok():
            raise unittest.SkipTest('no display (use xvfb-run)')
        super().setUp()
        self.tk_root = _tk_root()
        self.addCleanup(self.tk_root.destroy)
        self.manager = SimpleNamespace(converse_win=None)
        self.conv_now = self.A.lc       # R64: the window reads it over the facade
        use_facade(self, lambda: self.conv_now)
        self.root_win = SimpleNamespace(main_win=self.tk_root, toplevel_manager=self.manager)
        self.connect()
        self.users()

    def misfits(self) -> list:
        from cfg.popt_config import POPT_CFG
        from gui.converse_win.window import ConverseWin, PAGES
        from gui.gui_classes import guiCL_fit
        from tests.settings_fit_base import all_langs
        rows = []
        for lang in all_langs():
            POPT_CFG.get_guiCFG_language.return_value = lang
            win = ConverseWin(self.root_win, start=lambda target: target())
            win._refresh()
            win._channel = 5
            for width, height in self.SIZES:
                win.geometry(f'{width}x{height}+0+0')
                for page in PAGES:
                    win._show_page(page)
                    for _ in range(3):
                        win.update()
                    for path in guiCL_fit.each_tab(win):
                        rows += [(lang, width, page, path, r) for r in guiCL_fit.overflow(win)]
                        rows += [(lang, width, page, path, r) for r in tree_cuts(win)]
            win.destroy_win()
        return rows

    def test_fits_all_languages(self):
        self.assertEqual(self.misfits(), [])

    def test_fits_wider_fonts(self):
        import tkinter.font as tkfont
        from gui.gui_classes import guiCL_fit
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        try:
            guiCL_fit.scale_fonts(self.tk_root, 1.1)
            self.assertEqual(self.misfits(), [])
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)

    def test_fits_the_minimum_size(self):
        """ GUI-2 (KOORDINATION>CONVERSE-45): at its minimum size (760x440 then) with 10 % wider fonts the third
        button of the host link list stood out of the window and the status line 12 px below it; with data
        also rates, rights, trace bar and the key figures of a link (every language) """
        import tkinter.font as tkfont
        from gui.converse_win.window import MIN_SIZE
        from gui.gui_classes import guiCL_fit
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        self.SIZES = (MIN_SIZE,)
        try:
            guiCL_fit.scale_fonts(self.tk_root, 1.1)
            self.assertEqual(self.misfits(), [])
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)

    def test_protection_fits_much_wider_fonts(self):
        """ vps (DejaVu, wider than the fonts of ws) cut the last filter button in FR with 10 % wider fonts
        (DEV-GUI, GUI>CONVERSE-9): the filter row is two rows now; checked with 20 % wider fonts """
        import tkinter.font as tkfont
        from gui.gui_classes import guiCL_fit
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        try:
            guiCL_fit.scale_fonts(self.tk_root, 1.2)
            # all pages as in the other fit tests (the layout of a page alone was not settled: no cut seen)
            self.assertEqual([r for r in self.misfits() if r[2] == 'guard'], [])
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)


if __name__ == '__main__':
    unittest.main()
