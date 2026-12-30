"""
R83 user bug (KOORDINATION): "New connection" in the remote GUI showed the favourites and the history of the
computer it runs on, not those of the remote station (gui_main_parm runtime sub keys, P142). Now:

  * cfg/new_conn_lists: the station's two lists; entries checked (network) or tidied (own config); add moves an
    entry to the newest, the newest 100 kept, at most 20 favourites; every write a new value (copy on write)
  * facade area newconn (core/new_conn_ui_port): contract; operator reads and writes over the net, viewer nothing
    (names_for / check)
  * the real remote path (NetClient over loopback, two stations): the remote GUI's lists are the station's, never
    the ones of its own computer; its changes (favourites, a connect, delete, clear) land in the station's config,
    where the local window of the station reads them (shared); a viewer gets empty lists and changes nothing;
    favourites are never stored over the station's before its list came
  * the dialog: the lists arrive after it opened and are shown; a connect / delete goes to the lists as that one
    change; the main window's save no longer writes the lists (they are written at each change)
Calls MD<n>xxx, loopback only.
"""
import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
import copy
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg import new_conn_lists as lists
from ui_port_area_check import AreaContract

STATION = 'MD5STA'


def ent(dest, port=0, own=STATION, **more):
    return dict({'own_call': own, 'ssid': 0, 'dest_call': dest, 'address_str': dest, 'port_id': port}, **more)


class _CfgCase(unittest.TestCase):
    """ the station's config: gui_main_parm with both lists, restored after the test """

    def setUp(self):
        from cfg.popt_config import POPT_CFG
        self.cfg = POPT_CFG
        old = copy.deepcopy(POPT_CFG._config.get('gui_main_parm'))
        self.addCleanup(lambda: POPT_CFG._config.__setitem__('gui_main_parm', old))
        POPT_CFG.set_guiPARM_main({lists.FAVS_KEY: [ent('MD2FAV'), ent('MD3FAV')],
                                   lists.HISTORY_KEY: {'MD2FAV': ent('MD2FAV', last=1.0),
                                                       'MD4HIS MD6DIG': ent('MD4HIS', address_str='MD4HIS MD6DIG',
                                                                            last=2.0)}})

    def station(self) -> dict:
        return lists.read()


class TestContract(AreaContract, unittest.TestCase):
    MODULE = 'core.new_conn_ui_port'
    AREA = 'newconn'
    SAMPLE_ARGS = {'favs': [lists.to_wire(ent('MD2FAV'))], 'path': 'MD2FAV', 'entry': lists.to_wire(ent('MD2FAV'))}


class TestLists(_CfgCase):
    def test_read_is_a_copy(self):
        got = self.station()
        got['favs'].append(ent('MD9XXX'))
        got['history'].clear()
        self.assertEqual(len(self.station()['favs']), 2)
        self.assertEqual(len(self.station()['history']), 2)

    def test_check_entry_refuses_what_is_no_entry(self):
        for bad in ({}, {'address_str': ''}, ent('MD2FAV', evil='x'), ent('MD2FAV', port='0x'),
                    ent('MD2FAV', own_call='M' * 200), 'MD2FAV', ent('MD2FAV', local='yes')):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    lists.check_entry(bad)
        self.assertEqual(lists.check_entry(ent('MD2FAV', ssid='7'))['ssid'], 7)      # PRIO 28: old string SSID
        self.assertEqual(lists.check_entry(ent('MD2FAV', last=5))['last'], 5.0)
        with self.assertRaises(ValueError):
            lists.check_key('M' * 200)

    def test_own_config_entries_tidied_not_dropped(self):
        lists.set_favs([ent('MD2FAV', old_field=1), 'junk', ent('MD2FAV')])      # double one and junk out
        self.assertEqual(self.station()['favs'], [ent('MD2FAV')])

    def test_favs_at_most_20(self):
        lists.set_favs([ent(f'MD{n % 9 + 1}F{chr(65 + n)}') for n in range(25)])
        self.assertEqual(len(self.station()['favs']), lists.FAV_MAX)

    def test_add_moves_up_and_keeps_100(self):
        lists.add_history('MD2FAV', ent('MD2FAV', last=9.0))
        self.assertEqual(list(self.station()['history']), ['MD4HIS MD6DIG', 'MD2FAV'])      # newest last
        for n in range(lists.HIST_MAX + 5):
            lists.add_history(f'MD7H{n}', ent(f'MD7H{n}', last=float(n)))
        hist = self.station()['history']
        self.assertEqual(len(hist), lists.HIST_MAX)
        self.assertNotIn('MD2FAV', hist)
        self.assertIn(f'MD7H{lists.HIST_MAX + 4}', hist)

    def test_del_and_clear(self):
        self.assertTrue(lists.del_history('MD2FAV'))
        self.assertFalse(lists.del_history('MD2FAV'))
        self.assertEqual(list(self.station()['history']), ['MD4HIS MD6DIG'])
        lists.clear_history()
        self.assertEqual(self.station()['history'], {})

    def test_copy_on_write(self):
        before = self.cfg._config['gui_main_parm'][lists.HISTORY_KEY]
        lists.add_history('MD8NEW', ent('MD8NEW'))
        self.assertNotIn('MD8NEW', before)              # a reader of the old value never sees it change


class TestRights(unittest.TestCase):
    NAMES = {'newconn.favs_store': {'favs': []},
             'newconn.history_add': {'path': 'MD2FAV', 'entry': lists.to_wire(ent('MD2FAV'))},
             'newconn.history_del': {'path': 'MD2FAV'}, 'newconn.history_clear': {}}

    def test_operator_over_the_net_viewer_never(self):
        import core.new_conn_ui_port  # noqa: F401
        from core.ui_port.commands import COMMANDS, CommandRefused, check
        from core.ui_port.queries import QUERIES, names_for
        self.assertEqual((QUERIES['newconn.lists'].role, QUERIES['newconn.lists'].local_only), ('operator', False))
        self.assertIn('newconn.lists', names_for('net', 'operator'))
        self.assertNotIn('newconn.lists', names_for('net', 'viewer'))
        for name, args in self.NAMES.items():
            with self.subTest(name):
                self.assertEqual((COMMANDS[name].role, COMMANDS[name].local_only), ('operator', False))
                check('net', 'operator', name, args)
                with self.assertRaises(CommandRefused):
                    check('net', 'viewer', name, args)

    def test_bad_entries_from_the_net_refused_before_storing(self):
        from core import new_conn_ui_port as port
        wire = lists.to_wire
        for fnc, args in ((port._favs_store, {'favs': [wire(ent('MD2FAV', evil=1))]}),
                          (port._favs_store, {'favs': [wire(ent(f'MD2F{n}')) for n in range(21)]}),
                          (port._favs_store, {'favs': [ent('MD2FAV')]}),          # not the wire form
                          (port._history_add, {'path': 'MD2FAV', 'entry': {'target': 'MD2FAV', 'x': 1}}),
                          (port._history_del, {'path': ''})):
            with self.subTest(args=args):
                with mock.patch.object(lists, '_store') as store, self.assertRaises(ValueError):
                    fnc(None, **args)
                store.assert_not_called()


# ------------------------------------------------------------------ the real remote path
def _net_env():
    from test_gui_listener_loopback_r66 import Env
    return Env


class TestRealRemote(_net_env(), _CfgCase):
    """ station: this test's core (POPT_CFG with MD2FAV/MD3FAV); the remote GUI's own computer: other lists (its
    way into the local config, ConnLists._read_local, answers MD7OWN - a remote GUI must never take it) """

    def setUp(self):
        _net_env().setUp(self)
        _CfgCase.setUp(self)
        from test_gui_net_api_r66 import PW
        self.pw = PW
        self.acc.users['MD3VIW'] = ['viewer', PW, 'h4', False]
        from gui.new_conn_lists import ConnLists
        self.station_read = ConnLists._read_local         # the station's own window reads this (its process)

        def own_config(cl):
            cl._favs, cl._hist, cl.loaded = [ent('MD7OWN')], {'MD7OWN': ent('MD7OWN')}, True
        self.own = mock.Mock(side_effect=own_config)
        patch = mock.patch.object(ConnLists, '_read_local', lambda cl: self.own(cl))
        patch.start()
        self.addCleanup(patch.stop)

    def main(self, call='MD1GUI'):
        from core.ui_port.net.client import NetClient
        from gui.new_conn_lists import ConnLists
        from test_gui_listener_loopback_r66 import LOCAL
        from test_gui_net_client_r71 import wait_for
        c = NetClient(LOCAL, self.port, tls=False)
        self.addCleanup(c.close)
        got = []
        c.login_async(call, self.pw, lambda ok, error, info: got.append(ok))
        wait_for(self, c, lambda: got and c.state == 'connected')
        main = SimpleNamespace(ui_client=c)
        main.conn_lists = ConnLists(main)
        return main

    def wait(self, main, cond):
        from test_gui_net_client_r71 import wait_for
        wait_for(self, main.ui_client, cond)

    def loaded(self, main):
        came = []
        self.assertTrue(main.conn_lists.refresh(lambda: came.append(1)))
        self.wait(main, lambda: came)
        return main.conn_lists

    def test_remote_shows_the_stations_lists_not_its_own(self):
        cl = self.loaded(self.main())
        self.assertTrue(cl.remote())
        self.assertEqual([f['dest_call'] for f in cl.favs()], ['MD2FAV', 'MD3FAV'])
        self.assertEqual(list(cl.history()), ['MD2FAV', 'MD4HIS MD6DIG'])
        self.assertNotIn('MD7OWN', str(cl.favs()) + str(cl.history()))
        self.assertEqual(cl.history()['MD4HIS MD6DIG']['address_str'], 'MD4HIS MD6DIG')     # not masked ('***')

    def test_remote_changes_land_at_the_station_and_never_in_its_own_config(self):
        main = self.main()
        cl = self.loaded(main)
        cl.set_favs(cl.favs() + [ent('MD5NEW')])
        self.wait(main, lambda: len(self.station()['favs']) == 3)
        cl.add_history('MD5NEW', ent('MD5NEW', last=3.0))
        self.wait(main, lambda: list(self.station()['history'])[-1:] == ['MD5NEW'])
        cl.del_history('MD2FAV')
        self.wait(main, lambda: 'MD2FAV' not in self.station()['history'])
        cl.set_favs([f for f in cl.favs() if f['dest_call'] != 'MD2FAV'])
        self.wait(main, lambda: [f['dest_call'] for f in self.station()['favs']] == ['MD3FAV', 'MD5NEW'])
        cl.clear_history()
        self.wait(main, lambda: self.station()['history'] == {})
        self.own.assert_not_called()            # never the own computer's lists

    def test_local_window_of_the_station_shares_them(self):
        """ the station's own window (local client) reads its config: what the remote GUI stored is there; what it
        stores goes over the same commands and the remote GUI sees it """
        from core.ui_port.client import LocalClient
        from gui.new_conn_lists import ConnLists
        main = self.main()
        cl = self.loaded(main)
        cl.add_history('MD5NEW', ent('MD5NEW', last=3.0))
        self.wait(main, lambda: 'MD5NEW' in self.station()['history'])
        local = SimpleNamespace(ui_client=LocalClient(self.core))
        self.addCleanup(local.ui_client.close)
        with mock.patch.object(ConnLists, '_read_local', self.station_read):     # the station's own config
            local.conn_lists = ConnLists(local)
            self.assertFalse(local.conn_lists.remote())
            self.assertIn('MD5NEW', local.conn_lists.history())
            local.conn_lists.set_favs([ent('MD6LOC')])
            self.wait(main, lambda: [f['dest_call'] for f in self.station()['favs']] == ['MD6LOC'])
        self.assertEqual([f['dest_call'] for f in self.loaded(main).favs()], ['MD6LOC'])

    def test_viewer_gets_nothing_and_changes_nothing(self):
        main = self.main('MD3VIW')
        cl = self.loaded(main)
        self.assertEqual((cl.favs(), cl.history()), ([], {}))
        before = self.station()
        with mock.patch('gui.guiMain.ui_access.core_call') as call:
            cl.loaded = True
            cl.set_favs([ent('MD5NEW')])
            cl.add_history('MD5NEW', ent('MD5NEW'))
            cl.clear_history()
        call.assert_not_called()
        self.assertEqual(self.station(), before)

    def test_favs_never_stored_over_the_stations_before_its_list_came(self):
        main = self.main()
        with mock.patch('gui.guiMain.ui_access.core_call') as call:
            main.conn_lists.set_favs([ent('MD5NEW')])
        call.assert_not_called()
        self.assertEqual(len(self.station()['favs']), 2)


# ------------------------------------------------------------------ the dialog and the main window
class TestDialog(_CfgCase):
    def test_main_save_leaves_the_lists_alone(self):
        """ the window state save of the main window (also in the remote GUI) no longer writes the lists """
        import inspect
        from gui.guiMain import guiMain
        src = inspect.getsource(guiMain.PoPT_GUI_Main._save_GUIvars)
        self.assertNotIn("guiCfg['gui_parm_connect_favs']", src)
        self.assertNotIn("guiCfg['gui_parm_connect_history']", src)

    def test_main_properties_go_to_conn_lists(self):
        from gui.guiMain.guiMain import PoPT_GUI_Main
        from gui.new_conn_lists import ConnLists
        main = PoPT_GUI_Main.__new__(PoPT_GUI_Main)
        from core.ui_port.client import UiClient
        main.ui_client = mock.Mock(spec=UiClient, origin='local', role='admin')     # the local window
        main.conn_lists = ConnLists(main)
        self.assertEqual([f['dest_call'] for f in main.connect_favs], ['MD2FAV', 'MD3FAV'])
        with mock.patch('gui.guiMain.ui_access.core_call') as call:     # one way: the facade, also locally
            main.connect_favs = [ent('MD6LOC')]
            main.connect_history = {}
        self.assertEqual([f['dest_call'] for f in main.connect_favs], ['MD6LOC'])     # shown at once
        self.assertEqual(main.connect_history, {})
        self.assertEqual([c.args[1] for c in call.call_args_list], ['newconn.favs_store', 'newconn.history_clear'])
        self.assertEqual(call.call_args_list[0].kwargs['favs'], [lists.to_wire(ent('MD6LOC'))])
        self.assertEqual(len(self.station()['favs']), 2)           # the config only through the core

    def test_without_a_client_nothing_is_stored(self):
        from gui.new_conn_lists import ConnLists
        main = SimpleNamespace(ui_client=None)
        cl = ConnLists(main)
        with mock.patch('gui.guiMain.ui_access.core_call') as call:
            cl.set_favs([ent('MD6LOC')])
            cl.add_history('MD6LOC', ent('MD6LOC'))
        call.assert_not_called()

    def test_gui_side_imports_no_runtime_module_of_the_core(self):
        """ S2: the GUI side checks entries with the schema module, the store is the core's """
        import inspect
        from gui import new_conn_lists
        src = inspect.getsource(new_conn_lists)
        self.assertNotIn('from cfg import new_conn_lists', src)
        self.assertNotIn('cfg.new_conn_lists', src.replace('(cfg/new_conn_lists.py', ''))


if __name__ == '__main__':
    unittest.main()


def _dialog_base():
    from test_gui_newconn_r75_142 import _Dialog
    return _Dialog


class TestDialogRemoteLists(_dialog_base()):
    """ the real dialog with a main whose lists come later (remote GUI): shown when they come, a connect and a
    delete go to the lists as that one change """

    class Lists:
        def __init__(self, root):
            self.root, self.later, self.added, self.deleted = root, [], [], []

        def refresh(self, done):
            self.later.append(done)
            return True

        def add_history(self, key, ent):
            self.added.append((key, ent))

        def del_history(self, key):
            self.deleted.append(key)

    def setUp(self):
        super().setUp()
        self.lists = self.Lists(self.root)
        self.root.conn_lists = self.lists

    def open(self):
        self.tm.open_new_conn_win()
        win = self.tm.new_conn_win
        self.addCleanup(lambda: win.winfo_exists() and win.destroy_win())
        return win

    def test_lists_shown_when_they_come(self):
        from test_gui_newconn_r75_142 import entry
        win = self.open()
        self.assertEqual(len(self.lists.later), 1)
        self.assertEqual(win._fav_tree.get_children(), ())
        self.root.connect_favs = [entry('MD2FAV')]
        self.root.connect_history = {'MD4HIS': entry('MD4HIS')}
        self.lists.later[0]()
        self.assertEqual(len(win._fav_tree.get_children()), 1)
        self.assertEqual(len(win._hist_tree.get_children()), 1)
        self.assertIn('MD4HIS', list(win._call_txt_inp.cget('values')))

    def test_connect_and_delete_are_single_changes(self):
        from test_gui_newconn_r75_142 import entry
        self.root.connect_history = {'MD4HIS': entry('MD4HIS')}
        win = self.open()
        win._call_txt_inp_var.set('MD7USR')
        win._process_new_conn_win()
        self.ui.finish(ok=True)
        win._poll_ui()
        self.assertEqual([k for k, _e in self.lists.added], ['MD7USR'])
        self.assertIsInstance(self.lists.added[0][1]['last'], float)
        win2 = self.open()
        win2.delete_hist('MD4HIS')
        self.assertEqual(self.lists.deleted, ['MD4HIS'])
