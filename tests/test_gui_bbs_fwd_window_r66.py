"""PRIO 87 R4 (N166, user 26.12.): the BBS forward window chooses with switches instead of sub tabs.
- three tabs: Queue, Routes, Statistic (FWD-Ports with one tab per port and BBS and the connection history tab are
  gone); Routes has a port and a partner switch and a view switch Next-Q / FWD-Q / Connections, Statistic a switch
  per partner / connection history
- nothing grows with the partners: 30 partners on 3 ports give the same widgets as one
- every tab and view fits at 1280x720 and 1536x810, also with 10 % wider fonts, 11 languages, built-in themes
- the jumps: open_bbs_fwd(tab, partner) and "Show in route audit" (right click, button)
Invented calls only (MD<n>xxx)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import tkinter as tk
import tkinter.font as tkfont
import unittest
from types import SimpleNamespace
from tkinter import ttk
from unittest import mock

from cfg.constant import CLI_TYP_BOX, CLI_TYP_TASK_FWD, LANG_IND
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.bbs_gui import bbs_fwd_jump as jump
from tests.display_ok import display_ok

SIZES = ((1280, 720), (1536, 810))
KEYS = ('bbs_fwdw_partner', 'bbs_fwdw_view', 'bbs_fwdw_per_partner', 'bbs_fwdw_conns', 'bbs_fwdw_audit',
        'bbs_fwdw_no_partner', 'bbs_fwdw_speed', 'bbs_fwdw_runs', 'bbs_fwdw_fail_since', 'bbs_fwdw_last_good',
        'bbs_fwdw_balance', 'bbs_fwdw_bl_group', 'bbs_fwdw_on', 'bbs_fwdw_off')
BIG = 10 ** 9      # long counters


def partner(port, n=1):
    st = {k: BIG for k in ('mail_pn_rx', 'mail_pn_tx', 'mail_bl_rx', 'mail_bl_tx', 'mail_rx_hold', 'mail_tx_hold',
                           'mail_rx_rej', 'mail_tx_rej', 'mail_rx_error', 'mail_tx_error', 'mail_bytes_rx',
                           'mail_bytes_tx', 'bytes_rx', 'bytes_tx', 'connect_c', 'connect_e')}
    return {'port_id': port, 'byte_c': BIG, 'error_c': BIG, 'timeout': 0, 'done': BIG,
            'next_q': [f'B{n}{i}_MD{n % 9 + 1}BBS' for i in range(20)],
            'queue': [(f'B{n}{i}_MD{n % 9 + 1}BBS', 'P', 1000, 500) for i in range(20)], 'statistic': st,
            # PRIO 101 c: the longest partner values (tab 'Partner')
            'info': {'bps': 99999, 'measured': 9, 'runs': 999, 'aborts': 999, 'fail_since': 1.8e9,
                     'last_good': 1.8e9, 'balance_pn': False, 'bl_group': 'G' * 20}}


def state(n_partners=1, ports=(1,)):
    partners = {f'MD{i % 9 + 1}B{i:02d}': partner(ports[i % len(ports)], i) for i in range(n_partners)}
    return {'ports': {p: {'block_timer': 0, 'block_byte_c': BIG, 'block_tasks': 3} for p in ports},
            'partners': partners}


class TestTexts(unittest.TestCase):
    def test_every_new_text_in_every_language(self):
        for key in KEYS:
            texts = [get_strTab(key, lang) for lang in range(len(LANG_IND))]
            self.assertEqual(len(texts), 11)
            for lang, text in enumerate(texts):
                self.assertTrue(text and text != key, (key, lang))


class TestStartSize(unittest.TestCase):
    """ GUI-2>BBS-12: the window started 1430 px wide, 150 px past a 1280 screen """

    def test_never_wider_than_the_screen(self):
        from tests.bbs_fwdq_window import start_geometry
        self.assertEqual(start_geometry(1280, 0, 0), (1240, 0, 0))
        self.assertEqual(start_geometry(1920, 100, 50), (1430, 100, 50))
        self.assertEqual(start_geometry(1536, 600, 10), (1430, 106, 10))     # moved left to stay on the screen
        self.assertEqual(start_geometry(None, 5, -3), (1430, 5, 0))          # no screen size: as before


class FakeManager:
    def __init__(self, win=None, audit=None):
        self.opened = []
        self.BBS_fwd_q_list = None
        self.bbs_win = None
        self.route_audit_win = None
        self._win, self._audit = win, audit

    def open_window(self, key):
        self.opened.append(key)
        if key == jump.FWD_WIN_KEY:         # PRIO 120: the BBS window, its forward panel
            self.BBS_fwd_q_list = self._win
            self.bbs_win = None if self._win is None else SimpleNamespace(fwdq=lambda: self._win)
        elif key == jump.AUDIT_WIN_KEY:
            self.route_audit_win = self._audit


class TestJumps(unittest.TestCase):
    def test_open_at_partner(self):
        win = mock.MagicMock()
        win.select_partner.return_value = True
        root = mock.MagicMock(toplevel_manager=FakeManager(win))
        self.assertIs(jump.open_bbs_fwd(root, 'routes', 'MD2BBS'), win)
        win.select_partner.assert_called_once_with('MD2BBS')
        win.select_tab.assert_not_called()
        self.assertEqual(root.toplevel_manager.opened, ['pms_fwq_q'])

    def test_unknown_partner_opens_the_tab(self):
        win = mock.MagicMock()
        win.select_partner.return_value = False
        root = mock.MagicMock(toplevel_manager=FakeManager(win))
        jump.open_bbs_fwd(root, 'statistic', 'MD9XXX')
        win.select_tab.assert_called_once_with('statistic')

    def test_no_window_no_crash(self):
        root = mock.MagicMock(toplevel_manager=FakeManager(None))
        self.assertIsNone(jump.open_bbs_fwd(root, 'routes', 'MD2BBS'))
        self.assertIsNone(jump.show_in_route_audit(root, 'MD2BBS'))

    def test_audit_with_show_area(self):
        """ PRIO 101 c: the forward network frame first; a window without it (False) -> 'BBS routes' """
        audit = mock.MagicMock()
        audit.show_area.return_value = False
        root = mock.MagicMock(toplevel_manager=FakeManager(audit=audit))
        jump.show_in_route_audit(root, 'MD2BBS')
        self.assertEqual(audit.show_area.call_args_list, [mock.call('net_fwd', search='MD2BBS'),
                                                          mock.call('bbs_routes', search='MD2BBS')])
        audit.show_area.reset_mock()
        audit.show_area.return_value = True
        jump.show_in_route_audit(root, 'MD2BBS')
        audit.show_area.assert_called_once_with('net_fwd', search='MD2BBS')

    def test_audit_without_show_area_selects_the_area(self):
        audit = mock.MagicMock(spec=['model'])
        root = mock.MagicMock(toplevel_manager=FakeManager(audit=audit))
        jump.show_in_route_audit(root, 'MD2BBS')
        audit.model.select.assert_called_once_with('bbs_routes')

    def test_audit_error_stays_in_the_audit(self):
        audit = mock.MagicMock()
        audit.show_area.side_effect = RuntimeError('gone')
        root = mock.MagicMock(toplevel_manager=FakeManager(audit=audit))
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertIs(jump.show_in_route_audit(root, 'MD2BBS'), audit)


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestWindow(unittest.TestCase):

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

    def setUp(self):
        self.lang = 0
        self.state = state()
        self.root_win = mock.MagicMock(main_win=self.root, style=None)
        self.root_win.guiIcon.get_conn_typ_icon_16.return_value = {}
        self.root_win.guiIcon.get_fwd_q_icon_16.return_value = {}
        from tests.bbs_fwdq_window import FwdQWindow as BBS_fwd_Q
        self.real_tasker = BBS_fwd_Q.tasker
        for patch in (mock.patch.object(POPT_CFG, 'get_guiCFG_language', lambda: self.lang),
                      mock.patch.object(BBS_fwd_Q, 'tasker', lambda _self: None),
                      # TW-P147-3: the state has {call: port}, the rest comes by bbs.fwd_q_partner / _stats pages
                      mock.patch.object(BBS_fwd_Q, '_state', lambda _self: self.slim()),
                      mock.patch.object(BBS_fwd_Q, '_counters_of', lambda _self, call: self.counters(call)),
                      mock.patch('gui.bbs_gui.guiBBS_fwd_q.PageReader.start',
                                 lambda reader, args, on_page=None, done=None: self.pages(reader, args, on_page, done)),
                      mock.patch.object(BBS_fwd_Q, '_read_conn_his', lambda _self: None)):
            patch.start()
            self.addCleanup(patch.stop)

    def slim(self):
        return {'ports': self.state['ports'],
                'partners': {c: v['port_id'] for c, v in self.state['partners'].items()}}

    def counters(self, call):
        var = self.state['partners'].get(call)
        if not var:
            return {}
        return dict({k: v for k, v in var.items() if k not in ('queue', 'next_q')},
                    queue_n=len(var['queue']), next_n=len(var['next_q']), queue_bytes=0)

    def pages(self, reader, args, on_page=None, done=None):
        """ PageReader.start answered at once from self.state """
        parts = self.state['partners']
        if reader._name == 'bbs.fwd_q_stats':
            rows = [[c, v['statistic']] for c, v in sorted(parts.items())]
        elif reader._name == 'bbs.fwd_q_partner':
            var = parts.get(args.get('call'), {})
            rows = [list(r) for r in var.get('queue', ())] if args.get('view') == 'queue' else \
                [[b] for b in var.get('next_q', ())]
        else:
            rows = []
        page = {'rows': rows, 'more': False, 'active_only': True, 'ts': 0}
        if on_page is not None and on_page(rows, page) is False:
            return
        if done is not None:
            done(rows, page)

    def build(self, width=1280, height=720):
        from tests.bbs_fwdq_window import FwdQWindow as BBS_fwd_Q
        win = BBS_fwd_Q(self.root_win)
        # PRIO 120: the panel lives in the BBS window only - its height (the old window had 420 px)
        win.geometry(f'{min(1430, width)}x{height}+0+0')
        for _ in range(3):
            win.update()
        return win

    @staticmethod
    def walk(widget):
        for child in widget.winfo_children():
            yield child
            yield from TestWindow.walk(child)

    def test_starts_inside_a_1280_screen(self):
        from tests.bbs_fwdq_window import FwdQWindow as BBS_fwd_Q
        with mock.patch.object(BBS_fwd_Q, 'winfo_screenwidth', return_value=1280):
            win = BBS_fwd_Q(self.root_win)
        self.addCleanup(win.destroy)
        win.update_idletasks()
        self.assertTrue(win.geometry().startswith('1240x420'), win.geometry())

    def test_three_tabs_no_sub_tabs(self):
        win = self.build()
        self.addCleanup(win.destroy)
        self.assertEqual([win._tabctl.tab(t, 'text') for t in win._tabctl.tabs()],
                         [get_strTab('fwd_list', 0), get_strTab('bbs_fwdw_partner', 0), get_strTab('statistic', 0)])
        self.assertEqual([w for w in self.walk(win) if isinstance(w, ttk.Notebook)], [win._tabctl])

    def test_nothing_grows_with_the_partners(self):
        win = self.build()
        one = len(list(self.walk(win)))
        win.destroy()
        self.state = state(30, ports=(1, 2, 3))
        win = self.build()
        self.addCleanup(win.destroy)
        self.assertEqual(len(list(self.walk(win))), one)
        win.select_tab('routes')
        win._update_routes()
        # PRIO 120 rest 1b: one partner list (every port) instead of the port / partner comboboxes - rows, no widgets
        rows = win._plist.get_children()
        self.assertEqual(len(rows), 30)
        self.assertEqual(sorted({win._plist.set(r, 'port') for r in rows}), ['1', '2', '3'])

    def test_partner_list_chooses_port_and_partner(self):
        # was: the port switch lists its partners (comboboxes) - now the list names the port of each partner
        self.state = state(4, ports=(1, 2))
        win = self.build()
        self.addCleanup(win.destroy)
        win.select_tab('routes')
        win._update_routes()
        self.assertEqual(list(win._plist.get_children()), ['MD1B00', 'MD3B02', 'MD2B01', 'MD4B03'])   # by port
        self.assertEqual(win._bbs_sel_var.get(), 'MD1B00')                       # the first, chosen
        win._plist.selection_set('MD2B01')
        win.update()
        self.assertEqual(win._bbs_sel_var.get(), 'MD2B01')
        self.assertEqual(win._port_sel_var.get(), '2')
        self.assertEqual(win._get_bbs_tab(), 'MD2B01')

    def test_no_partner_says_so(self):
        # PRIO 120 rest 1b: one list of every port's partners - a port of its own is no choice any more; without
        # any partner the list is empty and says so (was: a port without partner)
        self.state = {'ports': {5: {'block_timer': 0, 'block_byte_c': 0, 'block_tasks': 0}}, 'partners': {}}
        win = self.build()
        self.addCleanup(win.destroy)
        win.select_tab('routes')
        win._update_routes()
        self.assertEqual(win._plist.get_children(), ())
        self.assertEqual(win._bbs_sel_var.get(), '')
        self.assertEqual(win._no_partner_lbl.cget('text'), get_strTab('bbs_fwdw_no_partner', 0))
        self.assertEqual(win._route_vars['q'].get(), '')
        self.assertEqual(win._get_bbs_tab(), '')

    def test_select_partner(self):
        self.state = state(4, ports=(1, 2))
        win = self.build()
        self.addCleanup(win.destroy)
        self.assertTrue(win.select_partner('md4b03'))
        self.assertEqual((win._port_sel_var.get(), win._bbs_sel_var.get(), win._tabctl_i), ('2', 'MD4B03', 'routes'))
        self.assertEqual(str(win._tabctl.select()), str(win._tab_frames['routes']))
        self.assertFalse(win.select_partner('MD9XXX'))
        self.assertFalse(win.select_tab('nope'))

    def test_views_of_the_routes_tab(self):
        win = self.build()
        self.addCleanup(win.destroy)
        win.select_tab('routes')
        win._update_routes()
        self.assertEqual(len(win._route_trees['next_q'].get_children()), 20)
        self.assertFalse(win._route_views['fwd_q'].winfo_ismapped())
        win._route_view_var.set('FWD-Q')
        win._show_route_view()
        win.update()
        self.assertTrue(win._route_views['fwd_q'].winfo_ismapped())
        self.assertFalse(win._route_views['next_q'].winfo_ismapped())
        self.assertEqual(win._route_trees['fwd_q'].item(win._route_trees['fwd_q'].get_children()[0], 'values')[1],
                         'P')

    def test_connections_view_shows_the_partner_only(self):
        win = self.build()
        self.addCleanup(win.destroy)
        call = 'MD1B00'
        for from_call, typ in ((call, CLI_TYP_TASK_FWD), (f'{call}-2', CLI_TYP_BOX), ('MD7USR', CLI_TYP_BOX)):
            win._conn_entries.append({'from_call': from_call, 'typ': typ, 'port_id': 1, 'time': None, 'via': []})
        win.select_tab('routes')
        win._update_routes()
        win._show_route_view('conns')
        rows = [win._route_trees['conns'].item(i, 'values') for i in win._route_trees['conns'].get_children()]
        self.assertEqual([r[2] for r in rows], [CLI_TYP_BOX, CLI_TYP_TASK_FWD])     # newest first, MD7USR not

    def test_statistic_switch(self):
        win = self.build()
        self.addCleanup(win.destroy)
        win.select_tab('statistic')
        win.update()
        self.assertTrue(win._stat_tree.winfo_ismapped())
        win._stat_view_var.set(get_strTab('connection_history', 0))
        with mock.patch.object(win, '_update_conn_his') as hist:
            win._show_stat_view()
        hist.assert_called_once_with()
        win.update()
        self.assertTrue(win._conn_his_tab.winfo_ismapped())
        self.assertFalse(win._stat_tree.winfo_ismapped())

    def test_tasker_follows_the_tab(self):
        win = self.build()
        self.addCleanup(win.destroy)
        for tab, name in (('queue', '_update_fwdQ_tree'), ('routes', '_update_routes'),
                          ('statistic', '_update_stat_tab')):
            win._tabctl.select(win._tab_frames[tab])
            win.update()
            self.assertEqual(win._tabctl_i, tab)
            with mock.patch.object(win, name) as fnc:
                self.real_tasker(win)
            fnc.assert_called_once_with()

    def test_audit_jump_from_button_and_menu(self):
        win = self.build()
        self.addCleanup(win.destroy)
        win._update_routes()
        labels = [win._partner_menu.entrycget(i, 'label') for i in range(win._partner_menu.index('end') + 1)]
        self.assertEqual(labels, [get_strTab('bbs_fwdw_audit', 0)])
        with mock.patch('gui.bbs_gui.guiBBS_fwd_q.show_in_route_audit') as show:
            win._partner_menu.invoke(0)
        show.assert_called_once_with(self.root_win, win._bbs_sel_var.get())
        self.assertTrue(win._bbs_sel_var.get())
        win._bbs_sel_var.set('')
        with mock.patch('gui.bbs_gui.guiBBS_fwd_q.show_in_route_audit') as show:
            win._show_in_audit()
        show.assert_not_called()

    def test_right_click_through_the_popup_helper(self):
        """ R66 (test_gui_popup): the menu opens through guiCL_popup.popup_menu, not tk_popup + grab_release """
        win = self.build()
        self.addCleanup(win.destroy)
        win._update_routes()
        event = mock.Mock(x_root=11, y_root=22)
        with mock.patch('gui.bbs_gui.guiBBS_fwd_q.popup_menu') as popup:
            win._partner_menu_at(event)
            win._bbs_sel_var.set('')
            win._partner_menu_at(event)                 # no partner chosen: no menu
        popup.assert_called_once_with(win._partner_menu, 11, 22)

    def test_reset_and_start_on_the_partner_chosen(self):
        self.state = state(2, ports=(1, 2))
        win = self.build()
        self.addCleanup(win.destroy)
        win.select_partner('MD2B01')
        with mock.patch('gui.bbs_gui.guiBBS_fwd_q.ui_access.core_call') as call:
            win._do_timeout_reset()
            win._do_block_reset()
        self.assertEqual(call.call_args_list, [mock.call(self.root_win, 'bbs.timeout_reset', call='MD2B01'),
                                               mock.call(self.root_win, 'bbs.port_block_reset', port_id=2)])
        with mock.patch.object(win._start_watch, 'start') as start:
            win._do_fwd_to()
        self.assertEqual(start.call_args[0][0], ['MD2B01'])

    # ------------------------------------------------------------------ fit
    def views(self, win):
        """ every tab and view in turn """
        yield 'queue', lambda: win.select_tab('queue')
        for view in ('next_q', 'fwd_q', 'conns'):
            yield f'routes/{view}', lambda v=view: (win.select_tab('routes'), win._update_routes(),
                                                   win._show_route_view(v))
        for view in ('partner', 'history'):
            yield f'statistic/{view}', lambda v=view: (win.select_tab('statistic'), win._show_stat_view(v))

    def misfits(self):
        from gui.gui_classes import guiCL_fit
        style = ttk.Style(self.root)
        theme0 = style.theme_use()
        rows = []
        try:
            for theme in list(__import__('fit_themes').ready(style)):
                style.theme_use(theme)
                for lang in range(len(LANG_IND)):
                    self.lang = lang
                    for width, height in SIZES:
                        win = self.build(width, height)
                        win._update_routes()
                        win._no_partner_lbl.configure(text=get_strTab('bbs_fwdw_no_partner', lang))
                        for name, show in self.views(win):
                            show()
                            win.update()
                            rows += [(theme, lang, width, name, r) for r in guiCL_fit.overflow(win)]
                        win.destroy()
        finally:
            style.theme_use(theme0)
        return rows

    def test_fits(self):
        self.assertEqual(self.misfits(), [])

    def test_fits_with_ten_percent_wider_fonts(self):
        from gui.gui_classes import guiCL_fit
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        try:
            guiCL_fit.scale_fonts(self.root, 1.1)
            self.assertEqual(self.misfits(), [])
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)


if __name__ == '__main__':
    unittest.main()
