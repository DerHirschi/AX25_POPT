import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""N191 (KOORDINATION, user wish): the connect dialog has a button 'Local (internal)' after the port buttons. It
connects an own station to another own station of this PoPT over the local interlink (DEV-Core fb556e312:
chan.connect local=True, port_id -1, no via/AXIP; query local_stations). With it the path, AXIP and SSID go away;
the destination is a choice of the other own stations, those without a CLI or switched off marked; the history
keeps 'local' and choosing such an entry brings Local back. Texts in 11 languages, help topic 'newconn', the dialog
does not scroll. Fake facade (tests/fake_ui_client), calls MD<n>xxx, addresses RFC 5737."""
import os
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from core.ui_port.plain import freeze
from gui import guiNewConnWin as nc
from gui import new_conn_local as nl
from gui.guiMain import guiMain_ToplevelManager as tlm
from tests.fake_ui_client import FakeUiClient, patch_client_of

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LANGS = ('de', 'en', 'nl', 'fr', 'cz', 'pl', 'pt', 'it', 'ru', 'ua', 'esp')
PORTS = {
    0: {'port_id': 0, 'name': 'KISS0', 'type': 'KISSSER', 'running': True},
    2: {'port_id': 2, 'name': 'AXIP2', 'type': 'AXIP', 'running': True},
}
STATIONS = [
    {'call': 'MD1XYZ', 'alias': '', 'cli': 'USER', 'enabled': True, 'hidden': False, 'target': True},
    {'call': 'MD2BOX', 'alias': 'BBS', 'cli': 'BOX', 'enabled': True, 'hidden': False, 'target': True},
    {'call': 'MD3NOC', 'alias': '', 'cli': 'NO-CLI', 'enabled': True, 'hidden': False, 'target': False},
    {'call': 'MD4OFF', 'alias': '', 'cli': 'USER', 'enabled': False, 'hidden': True, 'target': False},
]


class TestModel(unittest.TestCase):

    def test_targets_all_marked(self):
        """ R83-1 C6: the own station is a target too (before: left out) """
        rows = nl.local_targets(freeze(STATIONS), 'MD1XYZ', '(no CLI)', '(off)')
        self.assertEqual(rows, [('MD1XYZ', 'MD1XYZ'), ('BBS:MD2BOX', 'MD2BOX'), ('MD3NOC (no CLI)', 'MD3NOC'),
                                ('MD4OFF (off)', 'MD4OFF')])
        self.assertEqual([c for _l, c in nl.local_targets(STATIONS, 'md2box', '', '')],
                         ['MD1XYZ', 'MD2BOX', 'MD3NOC', 'MD4OFF'])

    def test_first_target_and_own_calls(self):
        self.assertEqual(nl.first_target(freeze(STATIONS), 'MD1XYZ'), 'MD2BOX')
        self.assertEqual(nl.first_target(STATIONS, 'MD2BOX'), 'MD1XYZ')
        self.assertIsNone(nl.first_target(STATIONS[2:], 'MD1XYZ'))
        self.assertEqual(nl.first_target(STATIONS[:1], 'MD1XYZ'), 'MD1XYZ')     # R83-1 C6: only itself
        self.assertEqual(nl.own_calls(freeze(STATIONS)), ['MD1XYZ', 'MD2BOX', 'MD3NOC', 'MD4OFF'])
        self.assertEqual(nl.own_calls(None), [])

    def test_history(self):
        key = nl.hist_key('md2box', 'lokal')
        self.assertEqual(key, 'MD2BOX (LOKAL)')
        ent = nl.hist_entry('md1xyz', 'md2box', key)
        self.assertEqual(ent, {'own_call': 'MD1XYZ', 'ssid': 0, 'dest_call': 'MD2BOX', 'address_str': key,
                               'port_id': -1, 'local': True})
        self.assertTrue(nl.is_local(ent))
        self.assertFalse(nl.is_local(nc.getNew_ConnHistory('MD1XYZ', 0, 'MD5XYZ', 'MD5XYZ', 0)))
        self.assertFalse(nl.is_local(None))

    def test_texts_in_every_language(self):
        from cfg.string_tab import STR_TABLE
        for key in ('gtab_newcon_local', 'gtab_newcon_local_tip', 'gtab_newcon_no_cli', 'gtab_newcon_off',
                    'gtab_newcon_local_hist', 'gtab_newcon_no_target'):
            texts = STR_TABLE[key]
            self.assertEqual(len(texts), 11, key)
            self.assertTrue(all(isinstance(t, str) and t.strip() for t in texts), key)

    def test_help_topic_in_every_language(self):
        for lang in LANGS:
            path = os.path.join(ROOT, 'data', 'help', lang, 'topics', f'{nc.HELP_TOPIC}.txt')
            with open(path, encoding='utf-8') as fh:
                lines = fh.read().splitlines()
            self.assertTrue(lines[1].startswith('@short '), lang)
            self.assertTrue(all(len(line) <= 79 for line in lines), lang)
            self.assertTrue(any('MH' in line for line in lines), lang)

    def test_facade_names(self):
        from core.ui_port import commands, queries
        import core.ui_port.conn_port      # noqa: F401  registers its queries and commands
        self.assertIn('local_stations', queries.QUERIES)
        self.assertIn('chan.connect', commands.COMMANDS)


class TestDialog(unittest.TestCase):

    def setUp(self):
        try:
            self.tk_root = tk.Tk()
        except tk.TclError as ex:
            raise unittest.SkipTest(f'no display: {ex}')
        self.tk_root.withdraw()
        self.addCleanup(self.tk_root.destroy)
        self.ui = FakeUiClient(queries={'ports': PORTS, 'free_ssids': lambda call: [0, 1, 7] if call else [],
                                        'mh_axip': lambda call: ['', 0], 'local_stations': freeze(STATIONS)})
        self.qso, self.status = [], []
        self.root = SimpleNamespace(main_win=self.tk_root, style=None, get_ui_client=lambda: self.ui,
                                    get_PH_mainGUI=lambda: None,
                                    connect_history={}, channel_index=1,
                                    guiChannels=SimpleNamespace(get_free_channel=lambda _i: 2,
                                                                get_all_free_channels=lambda: [2, 3]),
                                    sysMsg_to_qso=lambda text, ch: self.qso.append((text, ch)),
                                    sysMsg_to_monitor=lambda text: self.qso.append((text, None)),
                                    ch_status_update=lambda: self.status.append(1))
        patch_client_of(self)                           # S3.4b: the dialog goes over ui_access
        self.tm = tlm.ToplevelManager(self.root)
        self.root.toplevel_manager = self.tm
        p = mock.patch.object(nc.POPT_CFG, 'get_stationCalls_fm_port',
                              side_effect=lambda pid: {0: ['MD1XYZ'], 2: ['MD1XYZ']}.get(pid, []))
        p.start()
        self.addCleanup(p.stop)
        lang = mock.patch.object(nc.POPT_CFG, 'get_guiCFG_language', return_value=0)     # texts in German
        lang.start()
        self.addCleanup(lang.stop)

    def open(self):
        self.tm.open_new_conn_win()
        win = self.tm.new_conn_win
        self.addCleanup(lambda: win.winfo_exists() and win.destroy_win())
        return win

    def test_local_hides_path_axip_ssid_and_lists_own_stations(self):
        win = self.open()
        self.assertEqual(str(win._local_btn.cget('bg')), 'red')
        win._set_local()
        win.update_idletasks()
        self.assertEqual(str(win._local_btn.cget('bg')), 'green')
        self.assertTrue(all(str(b.cget('bg')) == 'red' for b in win._port_btn.values()))
        self.assertFalse(win._axip_frame.winfo_ismapped())
        self.assertFalse(win._ssid_frame.winfo_ismapped())
        self.assertEqual(str(win._call_txt_inp.cget('state')), 'readonly')
        self.assertEqual(win._own_call_var.get(), 'MD1XYZ')
        labels = list(win._call_txt_inp.cget('values'))
        self.assertEqual(len(labels), 4)
        self.assertEqual(labels[:2], ['MD1XYZ', 'BBS:MD2BOX'])          # R83-1 C6: the own station is a target
        self.assertIn('MD3NOC (keine CLI)', labels)
        self.assertIn('MD4OFF (aus)', labels)
        self.assertEqual(win._call_txt_inp_var.get(), 'BBS:MD2BOX')     # another station first
        # another own call: the list stays (every own station), the chosen destination too
        win._own_call_var.set('MD2BOX')
        labels = list(win._call_txt_inp.cget('values'))
        self.assertIn('BBS:MD2BOX', labels)
        self.assertIn('MD1XYZ', labels)
        self.assertEqual(win._call_txt_inp_var.get(), 'BBS:MD2BOX')

    def test_local_own_call_is_the_sysop_call(self):
        """ R83-1 C6 (KOORDINATION>CORE-346): the preselected own call of a local connect is the sysop call """
        win = self.open()
        win._sysop = 'MD2BOX'
        win._set_local()
        self.assertEqual(win._own_call_var.get(), 'MD2BOX')
        win._leave_local()
        win._sysop = 'MD9NON'                                           # no own station: the first one
        win._set_local()
        self.assertEqual(win._own_call_var.get(), 'MD1XYZ')

    def test_local_connect_command_and_history(self):
        win = self.open()
        win._set_local()
        win._process_new_conn_win()
        self.assertEqual(self.ui.calls_named('chan.connect'), [
            {'ch_id': 2, 'dest_call': 'MD2BOX', 'own_call': 'MD1XYZ', 'via': [], 'port_id': -1, 'local': True}])
        self.ui.finish(ok=True)
        win._poll_ui()
        self.assertFalse(win.winfo_exists())
        self.assertIsInstance(self.root.connect_history['MD2BOX (LOKAL)'].pop('last'), float)     # PRIO 142
        self.assertEqual(self.root.connect_history, {'MD2BOX (LOKAL)': {
            'own_call': 'MD1XYZ', 'ssid': 0, 'dest_call': 'MD2BOX', 'address_str': 'MD2BOX (LOKAL)', 'port_id': -1,
            'local': True}})

    def test_refusal_in_the_qso_dialog_stays(self):
        win = self.open()
        win._set_local()
        win._call_txt_inp_var.set('MD3NOC (keine CLI)')
        win._process_new_conn_win()
        self.assertEqual(self.ui.calls_named('chan.connect')[0]['dest_call'], 'MD3NOC')
        self.ui.finish(ok=False, error='*** Failure with MD3NOC')
        win._poll_ui()
        self.assertTrue(win.winfo_exists())
        self.assertEqual(self.qso, [('*** Failure with MD3NOC', 2)])
        self.assertEqual(self.root.connect_history, {})

    def test_only_station_connects_to_itself(self):
        """ R83-1 C6: one own station only - it is the target itself (before: no target, no command) """
        self.ui.queries['local_stations'] = [STATIONS[0]]
        win = self.open()
        win._set_local()
        self.assertEqual(list(win._call_txt_inp.cget('values') or ()), ['MD1XYZ'])
        win._process_new_conn_win()
        self.assertEqual(self.ui.calls_named('chan.connect'), [
            {'ch_id': 2, 'dest_call': 'MD1XYZ', 'own_call': 'MD1XYZ', 'via': [], 'port_id': -1, 'local': True}])

    def test_back_to_a_port(self):
        win = self.open()
        win._set_local()
        win._set_port_index(0)
        win.update_idletasks()
        self.assertFalse(win._local)
        self.assertEqual(str(win._local_btn.cget('bg')), 'red')
        self.assertEqual(str(win._port_btn[0].cget('bg')), 'green')
        self.assertTrue(win._axip_frame.winfo_ismapped())
        self.assertTrue(win._ssid_frame.winfo_ismapped())
        self.assertEqual(str(win._call_txt_inp.cget('state')), 'normal')
        win._call_txt_inp_var.set('MD5XYZ')
        win._process_new_conn_win()
        self.assertEqual(self.ui.calls_named('chan.connect')[0]['port_id'], 0)
        self.assertNotIn('local', self.ui.calls_named('chan.connect')[0])

    def test_history_entry_brings_local_back(self):
        key = nl.hist_key('MD1XYZ', 'lokal')
        self.root.connect_history.update({key: nl.hist_entry('MD2BOX', 'MD1XYZ', key)})
        win = self.open()
        self.assertIn(key, list(win._call_txt_inp.cget('values')))
        win._call_txt_inp_var.set(key)
        win._set_fm_conn_hist(None)
        self.assertTrue(win._local)
        self.assertEqual(win._own_call_var.get(), 'MD2BOX')
        self.assertEqual(win._call_txt_inp_var.get(), 'MD1XYZ')
        win._process_new_conn_win()
        self.assertEqual(self.ui.calls_named('chan.connect')[0]['own_call'], 'MD2BOX')

    def test_query_refused_nothing_listed(self):
        del self.ui.queries['local_stations']         # the core says no (role, older core)
        win = self.open()
        win._set_local()
        self.assertEqual(list(win._call_txt_inp.cget('values') or ()), [])

    WIDTH_RESERVE = 24      # px: font metrics differ between machines (vps cut 6 px where ws had 4 px left)

    @staticmethod
    def _pad(info) -> int:
        pad = info.get('padx', 0)
        pad = [int(p) for p in str(pad).split()] if isinstance(pad, str) else pad
        return sum(int(p) for p in pad) if isinstance(pad, (tuple, list)) else 2 * int(pad)

    def tight_rows(self, win) -> list:
        """ rows of the dialog's form (with their padx) closer than WIDTH_RESERVE to the room of the form column
        (PRIO 142: two columns with grid - the form on the left, the lists on the right) """
        left, right = win._left, win._right
        room = win.winfo_width() - right.winfo_reqwidth() - self._pad(right.grid_info()) - self._pad(left.grid_info())
        out = []
        for row in left.winfo_children():
            if not row.winfo_ismapped():
                continue
            need = row.winfo_reqwidth() + self._pad(row.grid_info())
            if need > room - self.WIDTH_RESERVE:
                out.append((str(row), need, room))
        return out

    def test_fits_in_every_language(self):
        """ no scroll: the dialog at its own size shows everything, port mode and local mode, 11 languages, also
        with 10 % wider fonts """
        import tkinter.font as tkfont
        from gui.gui_classes import guiCL_fit
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        try:
            for scale in (1.0, 1.1):
                if scale != 1.0:
                    guiCL_fit.scale_fonts(self.tk_root, scale)
                for lang in range(11):
                    with mock.patch.object(nc.POPT_CFG, 'get_guiCFG_language', return_value=lang):
                        win = self.open()
                        win.deiconify()
                        win.update()
                        for local in (False, True):
                            if local:
                                win._set_local()
                            win.update()
                            self.assertEqual(guiCL_fit.overflow(win), [], (scale, lang, local))
                            self.assertEqual(self.tight_rows(win), [], (scale, lang, local))
                        win.destroy_win()
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)


if __name__ == '__main__':
    unittest.main()
