import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 142 (user, R75): the connect dialog in two columns - left the form (port buttons 'Nr Name' wrapping
after 5, target, own via field, AXIP, own call / SSID / channel), right favourites (at most 20, order by hand) and
the history ('Recent', newest first by 'last'). F1 840x320, F2 via field ('target digi' typed still works),
F3 20 favourites by hand, F4 a click fills, a double click connects; (b) the sysop call is the default own call.
Favourites are gui_main_parm 'gui_parm_connect_favs', a runtime sub key (an import keeps the local ones).
Fake facade (tests/fake_ui_client), calls MD<n>xxx, addresses RFC 5737, ports from 10093."""
import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace
from unittest import mock

from core.ui_port.plain import freeze
from gui import guiNewConnWin as nc
from gui import new_conn_local as nl
from gui import new_conn_model as m
from gui.guiMain import guiMain_ToplevelManager as tlm
from tests.fake_ui_client import FakeUiClient, patch_client_of

PORTS = {
    0: {'port_id': 0, 'name': 'KISS-VHF', 'type': 'KISSSER', 'running': True},
    2: {'port_id': 2, 'name': 'AXIP2', 'type': 'AXIP', 'running': True},
}
STATIONS = {'MD1XYZ': {'stat_parm_cli': 'NODE'}, 'MD2SYS-2': {'stat_parm_cli': 'USER'},
            'MD3BOX': {'stat_parm_cli': 'BOX'}}
LOCAL = [{'call': 'MD1XYZ', 'alias': '', 'cli': 'NODE', 'enabled': True, 'hidden': False, 'target': True},
         {'call': 'MD3BOX', 'alias': 'BBS', 'cli': 'BOX', 'enabled': True, 'hidden': False, 'target': True},
         {'call': 'MD1XYZ-2', 'alias': '', 'cli': 'USER', 'enabled': True, 'hidden': False, 'target': True}]
DIGIS8 = ' '.join(f'MD{n}DIG' for n in range(1, 9))


def entry(dest, port=0, own='MD1XYZ', ssid=0, via=''):
    addr = f'{dest} {via}'.strip()
    return nc.getNew_ConnHistory(own, ssid, dest, addr, port)


class TestModel(unittest.TestCase):
    def test_split_and_join(self):
        self.assertEqual(m.split_target(' md7usr  md9dig md8dig'), ('MD7USR', ['MD9DIG', 'MD8DIG']))
        self.assertEqual(m.split_target(''), ('', []))
        self.assertEqual(m.join_target('md7usr', ['md9dig md8dig']), 'MD7USR MD9DIG MD8DIG')
        self.assertEqual(m.join_target('MD7USR MD9DIG', ['MD8DIG']), 'MD7USR MD9DIG MD8DIG')
        self.assertEqual(m.join_target('', ['']), '')

    def test_favourites_twenty_by_hand(self):
        favs, why = m.add_fav([], entry('MD5XYZ'))
        self.assertEqual((len(favs), why), (1, ''))
        self.assertEqual(m.add_fav(favs, entry('md5xyz'))[1], 'known')
        self.assertEqual(m.add_fav(favs, entry('MD5XYZ', port=2))[1], '')      # another port: another target
        full = [entry(f'MD{n % 9 + 1}X{chr(65 + n)}') for n in range(m.FAV_MAX)]
        self.assertEqual(m.add_fav(full, entry('MD9NEW')), (full, 'full'))
        moved, new = m.move_fav(full, 0, 1)
        self.assertEqual((moved[1]['dest_call'], new), (full[0]['dest_call'], 1))
        self.assertEqual(m.move_fav(full, 0, -1), (full, 0))                    # at the top nothing moves
        self.assertEqual(len(m.remove_fav(full, 3)), m.FAV_MAX - 1)
        self.assertEqual(m.clean_favs([None, 'x', {'address_str': ''}, entry('MD5XYZ'), entry('MD5XYZ')]),
                         [entry('MD5XYZ')])
        self.assertEqual(len(m.clean_favs(full + [entry('MD9MOR')])), m.FAV_MAX)

    def test_history_newest_first(self):
        hist = {'MD1OLD': entry('MD1OLD'), 'MD2OLD': entry('MD2OLD'),
                'MD3NEW': m.stamp(entry('MD3NEW'), 200.0), 'MD4NEW': m.stamp(entry('MD4NEW'), 300.0)}
        self.assertEqual([k for k, _e in m.history_rows(hist)], ['MD4NEW', 'MD3NEW', 'MD2OLD', 'MD1OLD'])

    def test_sysop_default(self):
        self.assertEqual(m.sysop_call(STATIONS), 'MD2SYS')
        self.assertEqual(m.sysop_call(freeze(STATIONS)), 'MD2SYS')
        self.assertEqual(m.sysop_call({}), '')
        self.assertEqual(m.default_own_call(['MD1XYZ', 'MD2SYS-2'], 'MD2SYS'), 'MD2SYS-2')
        self.assertEqual(m.default_own_call(['MD1XYZ'], 'MD2SYS'), 'MD1XYZ')
        self.assertEqual(m.default_own_call([], 'MD2SYS'), '')

    def test_refusal_and_rows(self):
        ok = lambda _x: True        # noqa: E731
        no = lambda _x: False       # noqa: E731
        loc = nl.hist_entry('MD1XYZ', 'MD3BOX', 'MD3BOX (LOKAL)')
        self.assertEqual(m.fav_refusal(loc, True, ok, ok), 'local')
        self.assertEqual(m.fav_refusal(loc, False, no, no), '')
        self.assertEqual(m.fav_refusal(entry('MD5XYZ'), False, no, ok), 'port')
        self.assertEqual(m.fav_refusal(entry('MD5XYZ'), True, ok, no), 'call')
        self.assertEqual(m.fav_refusal(entry('MD5XYZ'), False, ok, no), '')
        self.assertEqual(m.row_values(entry('MD5XYZ', via='MD6DIG'), PORTS, 'lokal'),
                         ('MD5XYZ', 'via MD6DIG', '0 KISS-VHF'))
        self.assertEqual(m.row_values(loc, PORTS, 'lokal'), ('MD3BOX', '', 'lokal'))

    def test_local_ssids_of_own_stations_only(self):
        calls = ['MD1XYZ', 'MD3BOX', 'MD1XYZ-2', 'md1xyz-10']
        self.assertEqual(m.local_bases(calls), ['MD1XYZ', 'MD3BOX'])
        self.assertEqual(m.local_ssids(calls, 'md1xyz'), ['0', '2', '10'])
        self.assertEqual(m.local_ssids(calls, 'MD3BOX'), ['0'])
        self.assertEqual(m.local_ssids(['MD4ABC-3'], 'MD4ABC'), ['3'])          # no station without SSID
        self.assertEqual((m.local_call('md1xyz', '2'), m.local_call('MD1XYZ', '0'), m.local_call('MD1XYZ', '')),
                         ('MD1XYZ-2', 'MD1XYZ', 'MD1XYZ'))

    def test_runtime_sub_key_everywhere(self):
        from cfg.default_config import getNew_maniGUI_parm
        from cfg.schema import RUNTIME_SUBKEYS
        from prp.prp_admin import cfg_apply
        self.assertIn(m.FAVS_KEY, RUNTIME_SUBKEYS['gui_main_parm'])
        self.assertIn(m.FAVS_KEY, cfg_apply.RUNTIME_SUBKEYS['gui_main_parm'])
        self.assertEqual(getNew_maniGUI_parm()[m.FAVS_KEY], [])

    def test_texts_in_every_language(self):
        from cfg.string_tab import STR_TABLE
        for key in ('gtab_newcon_via', 'gtab_newcon_via_hint', 'gtab_newcon_favs', 'gtab_newcon_recent',
                    'gtab_newcon_fav_add', 'gtab_newcon_fav_del', 'gtab_newcon_up', 'gtab_newcon_down',
                    'gtab_newcon_hist_del', 'gtab_newcon_fav_full', 'gtab_newcon_fav_known', 'gtab_newcon_fav_no',
                    'gtab_newcon_why_local', 'gtab_newcon_why_port', 'gtab_newcon_why_call', 'gtab_newcon_as',
                    'gtab_newcon_connect', 'gtab_newcon_axip_only', 'gtab_newcon_col_dest',
                    'gtab_newcon_no_station'):
            texts = STR_TABLE[key]
            self.assertEqual(len(texts), 11, key)
            self.assertTrue(all(isinstance(t, str) and t.strip() for t in texts), key)


class _Dialog(unittest.TestCase):
    def setUp(self):
        try:
            self.tk_root = tk.Tk()
        except tk.TclError as ex:
            raise unittest.SkipTest(f'no display: {ex}')
        self.tk_root.withdraw()
        self.addCleanup(self.tk_root.destroy)
        self.ui = FakeUiClient(queries={'ports': dict(PORTS), 'free_ssids': lambda call: [0, 1, 7] if call else [],
                                        'mh_axip': lambda call: ['', 0], 'local_stations': freeze(LOCAL)})
        self.qso, self.status = [], []
        self.root = SimpleNamespace(main_win=self.tk_root, style=None, get_ui_client=lambda: self.ui,
                                    get_PH_mainGUI=lambda: None,
                                    connect_history={}, connect_favs=[], channel_index=1,
                                    guiChannels=SimpleNamespace(get_free_channel=lambda _i: 2,
                                                                get_all_free_channels=lambda: [2, 3]),
                                    sysMsg_to_qso=lambda text, ch: self.qso.append((text, ch)),
                                    sysMsg_to_monitor=lambda text: self.qso.append((text, None)),
                                    ch_status_update=lambda: self.status.append(1))
        patch_client_of(self)
        self.tm = tlm.ToplevelManager(self.root)
        self.root.toplevel_manager = self.tm
        self.calls = {0: ['MD1XYZ', 'MD2SYS-2'], 2: ['MD1XYZ']}
        for patch in (mock.patch.object(nc.POPT_CFG, 'get_stationCalls_fm_port',
                                        side_effect=lambda pid: self.calls.get(pid, [])),
                      mock.patch.object(nc.POPT_CFG, 'get_stat_CFGs', return_value=STATIONS),
                      mock.patch.object(nc.POPT_CFG, 'get_guiCFG_language', return_value=0)):
            patch.start()
            self.addCleanup(patch.stop)

    def open(self):
        self.tm.open_new_conn_win()
        win = self.tm.new_conn_win
        self.addCleanup(lambda: win.winfo_exists() and win.destroy_win())
        return win

    @staticmethod
    def rows(tree):
        return [tuple(tree.item(i, 'values')) for i in tree.get_children()]


class TestForm(_Dialog):
    def test_size_and_two_columns(self):
        win = self.open()
        win.update_idletasks()
        self.assertEqual(win.geometry().split('+')[0], '840x320')
        self.assertEqual((win._left.grid_info()['column'], win._right.grid_info()['column']), (0, 1))
        self.assertEqual(win._port_btn[0].cget('text'), '0 KISS-VHF')

    def test_sysop_call_is_the_default(self):
        win = self.open()
        self.assertEqual(win._own_call_var.get(), 'MD2SYS-2')
        win._set_port_index(2)
        self.assertEqual(win._own_call_var.get(), 'MD1XYZ')     # not on this port: the first call

    def test_via_field_and_typed_path(self):
        win = self.open()
        win._call_txt_inp_var.set('md7usr md9dig')
        win._via_var.set('md8dig')
        win._split_target()
        self.assertEqual((win._call_txt_inp_var.get(), win._via_var.get()), ('MD7USR', 'MD9DIG MD8DIG'))
        win._process_new_conn_win()
        args = self.ui.calls_named('chan.connect')[0]
        self.assertEqual((args['dest_call'], args['via']), ('MD7USR', ['MD9DIG', 'MD8DIG']))
        self.ui.finish(ok=True)
        win._poll_ui()
        self.assertIn('MD7USR MD9DIG MD8DIG', self.root.connect_history)
        self.assertIsInstance(self.root.connect_history['MD7USR MD9DIG MD8DIG']['last'], float)

    def test_typed_path_without_leaving_the_field(self):
        win = self.open()
        win._call_txt_inp_var.set('MD7USR MD9DIG')
        win._process_new_conn_win()
        self.assertEqual(self.ui.calls_named('chan.connect')[0]['via'], ['MD9DIG'])

    def test_duplicate_digi_over_both_fields(self):
        win = self.open()
        win._call_txt_inp_var.set('MD7USR MD9DIG')
        win._via_var.set('MD9DIG')
        with mock.patch.object(nc.messagebox, 'showerror'):
            win._process_new_conn_win()
        self.assertEqual(self.ui.calls_named('chan.connect'), [])

    def test_axip_row_keeps_its_place(self):
        win = self.open()
        win.update_idletasks()
        self.assertTrue(win._axip_frame.winfo_ismapped())
        self.assertEqual(str(win._ax_ip_ip[1].cget('state')), 'disabled')
        self.assertTrue(win._axip_hint.cget('text'))
        win._set_port_index(2)
        self.assertEqual(str(win._ax_ip_ip[1].cget('state')), 'normal')
        self.assertEqual(win._axip_hint.cget('text'), '')

    def test_local_ssid_choice(self):
        """ (a) Koordination 28.12.: beside the call an SSID choice - only SSIDs an own station has """
        win = self.open()
        win._set_local()
        win.update_idletasks()
        self.assertTrue(win._local_ssid_frame.winfo_ismapped())
        self.assertFalse(win._ssid_frame.winfo_ismapped())                  # the port's free SSIDs: not here
        menu = win._own_call_dd_men['menu']
        self.assertEqual([menu.entrycget(i, 'label') for i in range(menu.index('end') + 1)], ['MD1XYZ', 'MD3BOX'])
        smenu = win._local_ssid_men['menu']
        self.assertEqual([smenu.entrycget(i, 'label') for i in range(smenu.index('end') + 1)], ['0', '2'])
        win._local_ssid_var.set('2')
        self.assertIn('MD1XYZ', list(win._call_txt_inp.cget('values')))     # MD1XYZ is a target of MD1XYZ-2
        win._call_txt_inp_var.set('BBS:MD3BOX')
        win._process_new_conn_win()
        self.assertEqual(self.ui.calls_named('chan.connect')[0]['own_call'], 'MD1XYZ-2')
        win._own_call_var.set('MD3BOX')
        self.assertEqual(win._local_ssid_var.get(), '0')                    # MD3BOX has no SSID station
        win._set_port_index(0)
        win.update_idletasks()
        self.assertFalse(win._local_ssid_frame.winfo_ismapped())

    def test_local_ssid_without_station_says_so(self):
        key = nl.hist_key('MD3BOX', 'lokal')
        self.root.connect_favs = [nl.hist_entry('MD1XYZ-7', 'MD3BOX', key)]     # no station MD1XYZ-7
        win = self.open()
        win._fav_tree.selection_set(win._fav_tree.get_children()[0])
        win._on_fav_pick(connect=True)
        self.assertEqual(self.ui.calls_named('chan.connect'), [])
        self.assertIn('MD1XYZ-7', win._note.cget('text'))
        self.assertIn('MD1XYZ-7', self.qso[-1][0])

    def test_local_hides_via_and_axip(self):
        win = self.open()
        win._set_local()
        win.update_idletasks()
        self.assertFalse(win._via_frame.winfo_ismapped())
        self.assertFalse(win._axip_frame.winfo_ismapped())
        win._set_port_index(0)
        win.update_idletasks()
        self.assertTrue(win._via_frame.winfo_ismapped())


class TestLists(_Dialog):
    def test_click_fills_double_click_connects(self):
        self.root.connect_history.update({
            'MD5XYZ MD6DIG': m.stamp(entry('MD5XYZ', port=0, ssid=7, via='MD6DIG'), 100.0),
            'MD4ABC': m.stamp(entry('MD4ABC'), 200.0)})
        win = self.open()
        self.assertEqual(self.rows(win._hist_tree), [('MD4ABC', '', '0 KISS-VHF'),
                                                     ('MD5XYZ', 'via MD6DIG', '0 KISS-VHF')])
        iid = win._hist_tree.get_children()[1]
        win._hist_tree.selection_set(iid)
        win._on_hist_pick()
        self.assertEqual((win._call_txt_inp_var.get(), win._via_var.get(), win._port_index), ('MD5XYZ', 'MD6DIG', 0))
        self.assertEqual(win._own_ssid_var.get(), '7')
        self.assertEqual(self.ui.calls_named('chan.connect'), [])            # F4: a click only fills
        win._on_hist_pick(connect=True)
        args = self.ui.calls_named('chan.connect')[0]
        self.assertEqual((args['dest_call'], args['via'], args['port_id'], args['own_call']),
                         ('MD5XYZ', ['MD6DIG'], 0, 'MD1XYZ-7'))

    def test_favourite_keep_move_remove(self):
        win = self.open()
        for dest in ('MD5XYZ', 'MD6XYZ', 'MD7XYZ'):
            win._call_txt_inp_var.set(dest)
            win.add_fav()
        self.assertEqual([r[0] for r in self.rows(win._fav_tree)], ['MD5XYZ', 'MD6XYZ', 'MD7XYZ'])
        self.assertEqual([f['dest_call'] for f in self.root.connect_favs], ['MD5XYZ', 'MD6XYZ', 'MD7XYZ'])
        win.add_fav()                                                    # the same once more
        self.assertIn('Favorit', self.qso[-1][0])
        win._fav_tree.selection_set(win._fav_tree.get_children()[2])
        win.move_fav(-1)
        win.move_fav(-1)
        win.move_fav(-1)                                                 # at the top: stays
        self.assertEqual([f['dest_call'] for f in self.root.connect_favs], ['MD7XYZ', 'MD5XYZ', 'MD6XYZ'])
        self.assertEqual(win._fav_tree.item(win._fav_tree.selection()[0], 'values')[0], 'MD7XYZ')
        win.remove_fav()
        self.assertEqual([f['dest_call'] for f in self.root.connect_favs], ['MD5XYZ', 'MD6XYZ'])

    def test_ctrl_arrows_move(self):
        self.root.connect_favs = [entry('MD5XYZ'), entry('MD6XYZ')]
        win = self.open()
        win._fav_tree.selection_set(win._fav_tree.get_children()[1])
        # key events need the focus, which xvfb does not always give (vps): the bound handler, called as Tk would
        binds = win._fav_tree.bind()
        self.assertIn('<Control-Key-Up>', binds)
        self.assertIn('<Control-Key-Down>', binds)
        win.move_fav(-1)
        self.assertEqual([f['dest_call'] for f in self.root.connect_favs], ['MD6XYZ', 'MD5XYZ'])

    def test_full_at_twenty(self):
        self.root.connect_favs = [entry(f'MD{n % 9 + 1}X{chr(65 + n)}') for n in range(m.FAV_MAX)]
        win = self.open()
        win._call_txt_inp_var.set('MD9NEW')
        win.add_fav()
        self.assertEqual(len(self.root.connect_favs), m.FAV_MAX)
        self.assertIn('20', self.qso[-1][0])

    def test_grey_favourite_does_not_connect(self):
        self.root.connect_favs = [entry('MD5XYZ', port=5), entry('MD6XYZ')]     # port 5 is gone
        win = self.open()
        first, second = win._fav_tree.get_children()
        self.assertIn('grey', win._fav_tree.item(first, 'tags'))
        self.assertNotIn('grey', win._fav_tree.item(second, 'tags'))
        win._fav_tree.selection_set(first)
        win._on_fav_pick(connect=True)
        self.assertEqual(self.ui.calls_named('chan.connect'), [])
        self.assertIn('Port', self.qso[-1][0])
        win._fav_tree.selection_set(second)
        win._on_fav_pick(connect=True)
        self.assertEqual(self.ui.calls_named('chan.connect')[0]['dest_call'], 'MD6XYZ')

    def test_operator_greys_local_and_foreign_call(self):
        loc = nl.hist_entry('MD1XYZ', 'MD3BOX', 'MD3BOX (LOKAL)')
        self.root.connect_favs = [loc, entry('MD5XYZ', own='MD9OTH')]
        with mock.patch.object(nc, 'net_operator', return_value=True), \
                mock.patch.object(nc, 'own_calls', side_effect=lambda _m, calls: [c for c in calls
                                                                                 if c.startswith('MD1')]):
            win = self.open()
            tags = [win._fav_tree.item(i, 'tags') for i in win._fav_tree.get_children()]
        self.assertTrue(all('grey' in t for t in tags))

    def test_history_to_favourite_and_delete(self):
        self.root.connect_history['MD5XYZ'] = m.stamp(entry('MD5XYZ'), 100.0)
        win = self.open()
        win.hist_to_fav('MD5XYZ')
        self.assertEqual(len(self.root.connect_favs), 1)
        self.assertNotIn('last', self.root.connect_favs[0])
        win.delete_hist('MD5XYZ')
        self.assertEqual(self.rows(win._hist_tree), [])
        self.assertEqual(list(win._call_txt_inp.cget('values') or ()), [])

    def test_local_favourite_brings_local_back(self):
        key = nl.hist_key('MD3BOX', 'lokal')
        self.root.connect_favs = [nl.hist_entry('MD1XYZ', 'MD3BOX', key)]
        win = self.open()
        win._fav_tree.selection_set(win._fav_tree.get_children()[0])
        win._on_fav_pick()
        self.assertTrue(win._local)
        self.assertEqual(win._call_txt_inp_var.get(), 'BBS:MD3BOX')


class TestFit(_Dialog):
    """ no window scroll: 12 ports (two rows), 20 favourites, 100 history entries with 8 digis, 11 languages,
    fonts 1.0 / 1.1, the themes; the window fits 1280x720 """
    def load(self):
        ports = {n: {'port_id': n, 'name': f'VHF-1200-{n:02d}', 'type': 'AXIP' if n % 3 else 'KISSSER',
                     'running': True} for n in range(12)}
        self.ui.queries['ports'] = ports
        self.calls = {n: ['MD1XYZ', 'MD2SYS-2'] for n in ports}
        self.root.connect_favs = [entry(f'MD{n % 9 + 1}F{chr(65 + n)}', port=n % 12, via=DIGIS8)
                                  for n in range(m.FAV_MAX)]
        self.root.connect_history.update({f'MD{n % 9 + 1}H{n:02d} {DIGIS8}': m.stamp(
            entry(f'MD{n % 9 + 1}H{n:02d}', port=n % 12, via=DIGIS8), float(n)) for n in range(nc.CONN_HISTORY_MAX)})

    def test_fits_with_load_languages_fonts_themes(self):
        import tkinter.font as tkfont
        from gui.gui_classes import guiCL_fit
        from tests.test_gui_newconn_local_n191 import TestDialog as N191
        self.load()
        style = ttk.Style(self.tk_root)
        theme0 = style.theme_use()
        themes = list(__import__('fit_themes').ready(style))      # TESTWACHE-174: all 6
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        try:
            for scale in (1.0, 1.1):
                if scale != 1.0:
                    guiCL_fit.scale_fonts(self.tk_root, scale)
                for lang in range(11):
                    style.theme_use(themes[lang % len(themes)])
                    with mock.patch.object(nc.POPT_CFG, 'get_guiCFG_language', return_value=lang):
                        win = self.open()
                        win.deiconify()
                        win.update()
                        self.assertEqual(len(win._fav_tree.get_children()), m.FAV_MAX)
                        self.assertEqual(len(win._hist_tree.get_children()), nc.CONN_HISTORY_MAX)
                        self.assertGreater(win._port_btn[11].grid_info()['row'], 0)      # second row of buttons
                        for local in (False, True):
                            if local:
                                win._set_local()
                            win.update()
                            self.assertEqual(guiCL_fit.overflow(win), [], (scale, lang, local))
                            self.assertEqual(N191.tight_rows(N191, win), [], (scale, lang, local))
                        self.assertLessEqual(win.winfo_width(), 1280)
                        self.assertLessEqual(win.winfo_height(), 720)
                        win.destroy_win()
        finally:
            style.theme_use(theme0)
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)


class TestSaved(unittest.TestCase):
    def test_main_window_saves_and_loads_the_favourites(self):
        import inspect
        from gui.guiMain import guiMain
        src = inspect.getsource(guiMain)
        # R83 user bug: the lists are the station's (gui/new_conn_lists.ConnLists): each change goes to the core at
        # once (newconn.*), the main window's save no longer writes them (tests/test_newconn_remote_lists_r83.py)
        self.assertRegex(src, r'self\.conn_lists\s*= ConnLists\(self\)')
        self.assertNotIn("guiCfg['gui_parm_connect_favs']", src)

    def test_import_keeps_the_local_favourites(self):
        """ export leaves runtime sub keys out, import keeps the local values (cfg.schema RUNTIME_SUBKEYS) """
        from cfg import cfg_schema
        for key in (m.FAVS_KEY, 'gui_parm_connect_history'):
            self.assertTrue(cfg_schema.is_runtime_path(f'gui_main_parm.{key}'), key)
            self.assertTrue(cfg_schema.is_runtime_path(f'gui_main_parm.{key}.0'), key)


if __name__ == '__main__':
    unittest.main()
