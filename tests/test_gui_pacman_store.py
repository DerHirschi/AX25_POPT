"""Pacman (side frame tab, live connect paths) keeps its paths in the GUI (KOORDINATION>GUI-183, R57):
gui/plots/pacman_store reads the area gui_pacman once - the paths the core's autosave stored until R57 are taken
over - the main window writes it with save_all, and the core's netplan learns the changed nodes over
mh.netplan_add (DEV-Statistik STATISTIK>GUI-31) instead of set_pacman_ch_data on the live MH list."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import inspect
import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace
from unittest import mock

from gui.plots import pacman_store as ps
from log_assert import assert_no_logs

# as the core's MH list wrote it into gui_pacman (save_pacman_data): {ch_id: (paths, last_hop, seed)}
OLD = {1: ({'HOME': ['MD2AAA'], 'MD2AAA': ['MD3BBB']}, 'MD3BBB', 7), 3: ({}, 'HOME', 42)}


class TestStore(unittest.TestCase):
    def test_old_core_data_taken_over(self):
        """ the condition of the coordination: nothing stored before gets lost; last_hop back to HOME, as the
            MH list loaded it (_load_path_data) """
        store = ps.PacmanStore(OLD)
        self.assertEqual(store.get(1), ({'HOME': ['MD2AAA'], 'MD2AAA': ['MD3BBB']}, 'HOME', 7))
        self.assertEqual(store.get(3), ({}, 'HOME', 42))
        cfg = store.to_config()
        self.assertEqual(cfg[1], ({'HOME': ['MD2AAA'], 'MD2AAA': ['MD3BBB']}, 'HOME', 7))
        self.assertEqual(ps.PacmanStore(cfg).to_config(), cfg)          # written back, read again: the same

    def test_broken_record_skipped(self):
        with self.assertLogs('PoPT', 'WARNING'):
            store = ps.PacmanStore({1: OLD[1], 2: ('only two', 'x'), 'x': OLD[1]})
        self.assertEqual(sorted(store.to_config()), [1])
        self.assertEqual(ps.PacmanStore(None).to_config(), {})

    def test_new_channel_keeps_its_seed(self):
        """ MH.get_pacman_ch_data made a new random seed on every read of an unknown channel: the layout jumped """
        store = ps.PacmanStore()
        seed = store.get(5)[2]
        self.assertEqual([store.get(5)[2] for _ in range(5)], [seed] * 5)

    def test_get_hands_out_a_copy(self):
        store = ps.PacmanStore(OLD)
        paths, _hop, _seed = store.get(1)
        paths['HOME'].append('MD9ZZZ')
        paths['NEW'] = []
        self.assertEqual(store.get(1)[0], {'HOME': ['MD2AAA'], 'MD2AAA': ['MD3BBB']})

    def test_reset_and_new_seed(self):
        store = ps.PacmanStore(OLD)
        with mock.patch.object(ps.random, 'randint', return_value=99):
            store.new_seed(1)
            self.assertEqual(store.get(1), ({'HOME': ['MD2AAA'], 'MD2AAA': ['MD3BBB']}, 'HOME', 99))
            store.reset(1)
        self.assertEqual(store.get(1), ({}, 'HOME', 99))

    def test_channels_without_paths_not_stored(self):
        """ review P5 (R58): drawing a channel stored an entry with a new seed; the config kept every channel ever
            drawn """
        store = ps.PacmanStore(OLD)
        for ch_id in range(10, 30):
            store.get(ch_id)
        self.assertEqual(sorted(store.to_config()), [1])               # channel 3 had no paths either
        store.set(12, {'HOME': ['MD2AAA']}, 'MD2AAA', store.get(12)[2])
        self.assertEqual(sorted(store.to_config()), [1, 12])
        store.reset(12)
        self.assertEqual(sorted(store.to_config()), [1])
        self.assertEqual(store.get(12)[:2], ({}, 'HOME'))

    def test_paths_of_a_channel_have_limits(self):
        many = {'HOME': ['MD1AAA']}
        many.update({f'MD{i}XYZ': [f'MD{j}HOP' for j in range(ps.NODE_HOPS_MAX + 10)]
                     for i in range(ps.CHANNEL_NODES_MAX + 20)})
        store = ps.PacmanStore()
        store.set(1, many, 'HOME', 7)
        paths = store.get(1)[0]
        self.assertEqual(len(paths), ps.CHANNEL_NODES_MAX)
        self.assertIn('HOME', paths)                                    # HOME stays, the oldest others go
        self.assertNotIn('MD0XYZ', paths)
        self.assertIn(f'MD{ps.CHANNEL_NODES_MAX + 19}XYZ', paths)
        self.assertEqual(paths['MD100XYZ'], [f'MD{j}HOP' for j in range(10, ps.NODE_HOPS_MAX + 10)])
        stored = ps.PacmanStore({1: (many, 'X', 7)}).get(1)[0]          # loaded the same way
        self.assertEqual(len(stored), ps.CHANNEL_NODES_MAX)

    def test_netplan_paths_newest_hops(self):
        hops = [f'MD{i}AAA' for i in range(40)]
        self.assertEqual(ps.netplan_paths('HOME', hops), {'HOME': hops[-ps.NETPLAN_HOPS_MAX:]})
        self.assertEqual(ps.netplan_paths('MD2AAA', ('MD3BBB',)), {'MD2AAA': ['MD3BBB']})

    def test_netplan_limit_as_in_the_core(self):
        from ax25.ax25_util import mh_ui_port
        limit = getattr(mh_ui_port, 'NETPLAN_HOPS_MAX', None)
        if limit is None:
            self.skipTest('mh.netplan_add (DEV-Statistik d688d5faf) not in this tree')
        self.assertEqual(ps.NETPLAN_HOPS_MAX, limit)


class _Tk(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()

    def tearDown(self):
        self.root.destroy()

    def tab(self, stored=OLD, read_fails=False):
        from gui.plots import guiLiveConnPath as lcp

        def get_pacman_data():
            if read_fails:
                raise OSError('config not readable')
            return stored
        nb = ttk.Notebook(self.root)
        nb.pack()
        with mock.patch.object(lcp, 'mirror_of', return_value=SimpleNamespace(get_pacman_data=get_pacman_data)):
            tab = lcp.LiveConnPath(SimpleNamespace(channel_index=1), nb)
        nb.add(tab, text='x')
        return tab


class TestTab(_Tk):
    def test_tab_starts_with_the_stored_paths(self):
        tab = self.tab()
        self.assertEqual(tab._get_ch_data(1), ({'HOME': ['MD2AAA'], 'MD2AAA': ['MD3BBB']}, 'HOME', 7))
        self.assertEqual(tab.path_config()[1][0], OLD[1][0])

    def test_unreadable_config_saves_nothing(self):
        """ a failed read must not let the first save_all overwrite the stored paths with nothing """
        with self.assertLogs('PoPT', 'WARNING'):
            tab = self.tab(read_fails=True)
        self.assertIsNone(tab.path_config())

    def test_live_path_event_feeds_store_and_netplan(self):
        from gui.plots import guiLiveConnPath as lcp
        tab = self.tab(stored={})
        calls = []
        with mock.patch.object(lcp, 'core_call_then',
                               lambda owner, name, done, **kw: calls.append((name, kw, done)) or 1), \
                mock.patch.object(tab, 'update_plot_f_ch'):
            tab.add_LivePath_plot_task(('MD3BBB', 1, 2, ['MD2AAA']))
        paths, last_hop, _seed = tab._get_ch_data(1)
        self.assertEqual((paths, last_hop), ({'HOME': ['MD2AAA'], 'MD2AAA': ['MD3BBB']}, 'MD3BBB'))
        # one command per event and port, every changed node in it
        self.assertEqual([(c[0], c[1]) for c in calls],
                         [('mh.netplan_add', {'port_id': 2, 'paths': {'HOME': ['MD2AAA'], 'MD2AAA': ['MD3BBB']}})])
        self.assertEqual(tab.path_config()[1][1], 'MD3BBB')
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            calls[0][2](True, '')
        with self.assertLogs('PoPT', 'WARNING'):
            tab._netplan_done(False, 'mh_no_list')                      # a failed one (N1: the same job only once)

    def _calls(self, tab, answer=1):
        from gui.plots import guiLiveConnPath as lcp
        calls = []
        patchers = [mock.patch.object(lcp, 'core_call_then',
                                      lambda owner, name, done, **kw: calls.append((name, kw, done)) or answer()),
                    mock.patch.object(tab, 'update_plot_f_ch')]
        for p in patchers:
            p.start()
            self.addCleanup(p.stop)
        return calls

    def test_one_command_at_a_time(self):
        """ the core keeps one waiting job per command name: a second mh.netplan_add before the first ran would be
            refused - the tab waits for the job_done and sends the merged rest then """
        tab = self.tab(stored={})
        calls = self._calls(tab, answer=lambda: 1)
        tab.add_LivePath_plot_task(('MD3BBB', 1, 2, ['MD2AAA']))
        tab.add_LivePath_plot_task(('MD4CCC', 3, 2, []))                # other channel, same port, still waiting
        tab.add_LivePath_plot_task(('MD5DDD', 1, 5, []))                # other port
        self.assertEqual(len(calls), 1)
        calls[0][2](True, '')
        self.assertEqual(calls[1][1], {'port_id': 2, 'paths': {'HOME': ['MD4CCC']}})
        calls[1][2](True, '')
        # the whole path table of channel 1 for port 5 (as set_pacman_ch_data with port_id did)
        self.assertEqual(calls[2][1], {'port_id': 5, 'paths': {'HOME': ['MD2AAA'], 'MD2AAA': ['MD3BBB'],
                                                               'MD3BBB': ['MD5DDD']}})
        calls[2][2](True, '')
        self.assertEqual(len(calls), 3)

    def test_only_new_hops_per_port(self):
        """ review P4 (R58): the whole path table went with every event; now only the hops the port has not got -
            a new port still gets the known edges of the channel once """
        tab = self.tab(stored={})
        calls = self._calls(tab, answer=lambda: 1)
        tab.add_LivePath_plot_task(('MD3BBB', 1, 2, ['MD2AAA']))
        calls[0][2](True, '')
        tab.add_LivePath_plot_task(('MD4CCC', 1, 2, []))                 # MD3BBB -> MD4CCC is all that is new
        self.assertEqual(calls[1][1], {'port_id': 2, 'paths': {'MD3BBB': ['MD4CCC']}})
        calls[1][2](True, '')
        tab.resetHome_LivePath_plot_task(1)
        tab.add_LivePath_plot_task(('MD3BBB', 1, 2, ['MD2AAA']))         # the same way again: nothing new
        self.assertEqual(len(calls), 2)
        tab.add_LivePath_plot_task(('MD5DDD', 1, 7, []))                 # other port: the table once
        self.assertEqual(calls[2][1]['paths'], {'HOME': ['MD2AAA'], 'MD2AAA': ['MD3BBB'],
                                                'MD3BBB': ['MD4CCC', 'MD5DDD']})

    def test_waiting_changes_keep_every_edge(self):
        tab = self.tab(stored={})
        calls = self._calls(tab, answer=lambda: 1)
        tab.add_LivePath_plot_task(('MD2AAA', 1, 2, []))                 # sent
        tab.add_LivePath_plot_task(('MD3BBB', 3, 2, []))                 # waits: HOME -> MD3BBB
        tab._store.reset(3)                                              # 'delete' on channel 3 meanwhile
        tab.resetHome_LivePath_plot_task(3)
        tab.add_LivePath_plot_task(('MD4CCC', 3, 2, []))                 # waits: HOME -> MD4CCC
        calls[0][2](True, '')
        self.assertEqual(calls[1][1]['paths'], {'HOME': ['MD3BBB', 'MD4CCC']})

    def test_refused_at_once_is_kept(self):
        tab = self.tab(stored={})
        answers = [0, 1]
        calls = self._calls(tab, answer=lambda: answers.pop(0))
        tab.add_LivePath_plot_task(('MD2AAA', 1, 2, []))                 # no core yet: refused
        self.assertEqual(tab.path_config()[1][1], 'MD2AAA')             # save_all tries again: sent now
        self.assertEqual([c[1] for c in calls], [{'port_id': 2, 'paths': {'HOME': ['MD2AAA']}}] * 2)

    def test_lost_job_done_blocks_not_for_ever(self):
        from gui.plots import guiLiveConnPath as lcp
        tab = self.tab(stored={})
        calls = self._calls(tab, answer=lambda: 1)
        tab.add_LivePath_plot_task(('MD2AAA', 1, 2, []))
        tab.add_LivePath_plot_task(('MD3BBB', 3, 2, []))
        self.assertEqual(len(calls), 1)
        with mock.patch.object(lcp.time, 'monotonic', return_value=lcp.time.monotonic() + lcp.NETPLAN_WAIT_S + 1):
            tab.add_LivePath_plot_task(('MD4CCC', 4, 2, []))
        self.assertEqual(calls[1][1]['paths'], {'HOME': ['MD3BBB', 'MD4CCC']})

    def test_not_taken_goes_again(self):
        """ N1 (R57 Nachpruefung): hops counted as sent when learnt; a command the core did not take (ok False)
            lost them for good """
        tab = self.tab(stored={})
        calls = self._calls(tab, answer=lambda: 1)
        tab.add_LivePath_plot_task(('MD2AAA', 1, 2, []))
        from gui.plots import guiLiveConnPath as lcp
        with mock.patch.object(lcp, 'log_throttled') as warn:          # throttled across tests: patched
            calls[0][2](False, 'job failed')
        warn.assert_called_once()
        tab.add_LivePath_plot_task(('MD3BBB', 1, 2, []))
        self.assertEqual(calls[1][1]['paths'], {'HOME': ['MD2AAA'], 'MD2AAA': ['MD3BBB']})
        calls[1][2](True, '')
        tab.add_LivePath_plot_task(('MD4CCC', 1, 2, []))                 # taken: not again
        self.assertEqual(calls[2][1]['paths'], {'MD3BBB': ['MD4CCC']})

    def test_lost_job_done_goes_again(self):
        """ N1: no job_done within NETPLAN_WAIT_S - not known whether taken, sent again; its late job_done changes
            nothing for the command waited for then """
        from gui.plots import guiLiveConnPath as lcp
        tab = self.tab(stored={})
        calls = self._calls(tab, answer=lambda: 1)
        tab.add_LivePath_plot_task(('MD2AAA', 1, 2, []))
        later = lcp.time.monotonic() + lcp.NETPLAN_WAIT_S + 1
        with mock.patch.object(lcp.time, 'monotonic', return_value=later):
            tab.add_LivePath_plot_task(('MD3BBB', 1, 2, []))
            self.assertEqual(calls[1][1]['paths'], {'HOME': ['MD2AAA'], 'MD2AAA': ['MD3BBB']})
            calls[0][2](True, '')                                       # late
            self.assertGreater(tab._netplan_wait, later)                # still waits for the second
            tab.add_LivePath_plot_task(('MD4CCC', 1, 2, []))
        self.assertEqual(len(calls), 2)

    def test_delete_clears_the_red_path(self):
        """ N2: 'delete' left the connected path of the channel - red edges in the next table """
        tab = self.tab(stored={})
        self._calls(tab, answer=lambda: 1)
        tab.add_LivePath_plot_task(('MD3BBB', 1, 2, ['MD2AAA']))
        with mock.patch.object(tab, '_update_graph'):
            tab._reset_btn()
        self.assertEqual(tab._connected_path[1], ['HOME'])
        tab.add_LivePath_plot_task(('MD3BBB', 1, 2, []))
        self.assertFalse(tab._is_conn_path(1, ('HOME', 'MD2AAA')))
        self.assertTrue(tab._is_conn_path(1, ('HOME', 'MD3BBB')))

    def test_many_nodes_split(self):
        tab = self.tab(stored={})
        calls = self._calls(tab, answer=lambda: 1)
        tab._netplan = {2: {f'MD{i}AAA': ['MD1XYZ'] for i in range(70)}}
        tab._send_netplan()
        calls[0][2](True, '')
        self.assertEqual([len(c[1]['paths']) for c in calls], [ps.NETPLAN_NODES_MAX, 70 - ps.NETPLAN_NODES_MAX])

    def test_reset_home_and_delete(self):
        from gui.plots import guiLiveConnPath as lcp
        tab = self.tab()
        with mock.patch.object(lcp, 'core_call_then') as call, mock.patch.object(tab, 'update_plot_f_ch'), \
                mock.patch.object(tab, '_update_graph'):
            tab.add_LivePath_plot_task(('MD4CCC', 1, None, []))         # no port: nothing for the netplan
            self.assertEqual(tab._get_ch_data(1)[1], 'MD4CCC')
            tab.resetHome_LivePath_plot_task(1)
            self.assertEqual(tab._get_ch_data(1)[1], 'HOME')
            tab._reset_btn()
        call.assert_not_called()
        self.assertEqual(tab._get_ch_data(1)[:2], ({}, 'HOME'))

    def test_no_live_mh_list(self):
        import ast
        from gui.plots import guiLiveConnPath as lcp
        names = {n.attr for n in ast.walk(ast.parse(inspect.getsource(lcp))) if isinstance(n, ast.Attribute)}
        doors = {'get_MH', 'get_mh', 'get_pacman_ch_data', 'set_pacman_ch_data', 'reset_pacman_ch_data',
                 'pacman_new_ch_seed_', 'save_pacman_data'}
        self.assertEqual(names & doors, set())


class TestNetplanNames(unittest.TestCase):
    """ review P3 (R58): a name the core drops (_netplan_name) is not sent; the GUI keeps the rule of the core """
    SAMPLES = ['MD2AAA', 'MD2AAA-15', 'HOME', 'md2aaa', ' MD2AAA ', '', ' ', 'MD2 AAA', 'MD2\tAAA', 'MD\u00c4AA',
               'A' * 16, 'A' * 17, ' ' + 'A' * 16, 'ALIAS:MD2AAA', 'MD2AAA\n', 'X', None, 7, b'MD2AAA']

    def test_same_rule_as_the_core(self):
        try:
            from ax25.ax25_util.mh_ui_port import NETPLAN_NAME_MAX, _netplan_name
        except ImportError:
            self.skipTest('core rule _netplan_name (DEV-Statistik d4cb1819f) not in this tree')
        self.assertEqual(ps.NETPLAN_NAME_MAX, NETPLAN_NAME_MAX)
        for value in self.SAMPLES:
            with self.subTest(value=value):
                self.assertEqual(ps.netplan_name_ok(value), _netplan_name(value) is not None)

    def test_invalid_names_not_sent(self):
        self.assertEqual(ps.netplan_paths('MD2AAA', ['MD3 BBB', 'MD4CCC', 'A' * 17]), {'MD2AAA': ['MD4CCC']})
        self.assertEqual(ps.netplan_paths('MD2 AAA', ['MD4CCC']), {})
        self.assertEqual(ps.netplan_paths('MD2AAA', ['MD\u00c4AA']), {})

    def test_tab_sends_the_rest(self):
        """ one odd name cost the whole batch of 64 nodes before (ValueError in the core) """
        from gui.plots import guiLiveConnPath as lcp
        tab = lcp.LiveConnPath.__new__(lcp.LiveConnPath)
        tab._netplan = {}
        tab._netplan_merge(2, 'MD2AAA', ['MD3 BBB', 'MD4CCC'])
        tab._netplan_merge(2, 'NO NAME', ['MD4CCC'])
        self.assertEqual(tab._netplan, {2: {'MD2AAA': ['MD4CCC']}})


class TestNetplanContract(_Tk):
    """ the same live path events give the same netplan as before R57 (set_pacman_ch_data with port_id in every
        change_node), now over the real command mh.netplan_add (DEV-Statistik d688d5faf) """

    def test_same_netplan_as_the_old_way(self):
        from ax25.ax25_util import mh_ui_port  # noqa: F401 - registers the mh.* commands
        from ax25.ax25_util.ax25Statistics import MH
        from core.ui_port.commands import COMMANDS
        from gui.plots import guiLiveConnPath as lcp
        if 'mh.netplan_add' not in COMMANDS or not hasattr(MH, 'add_netplan_paths'):
            self.skipTest('mh.netplan_add (DEV-Statistik d688d5faf) not in this tree')

        class Netplan:
            add_netplan_paths, get_netplan_data = MH.add_netplan_paths, MH.get_netplan_data

            def __init__(self):
                self._path_data = {}
        old, new = Netplan(), Netplan()
        cmd, core, sent = COMMANDS['mh.netplan_add'], SimpleNamespace(get_mh=lambda: new), []
        tab = self.tab(stored={})
        change = tab.change_node

        def old_change_node(ch_id, node, port_id):        # what the tab did until R57, after its own change
            if not change(ch_id=ch_id, node=node, port_id=port_id):
                return False
            # as set_pacman_ch_data(..., port_id) did; it is gone from the core since STATISTIK-76 (review P10)
            old.add_netplan_paths(port_id, tab._get_ch_data(ch_id)[0])
            return True
        tab.change_node = old_change_node
        events = [('MD3BBB', 1, 2, ['MD2AAA']), ('MD4CCC', 1, 2, []), ('MD2AAA', 3, 2, []),
                  ('MD5DDD-7', 3, 4, ['MD2AAA']), ('MD3BBB', 1, 2, ['MD2AAA']), ('MD6EEE', 5, 2, ['MD2AAA'])]
        with mock.patch.object(lcp, 'core_call_then', lambda owner, name, done, **kw: sent.append((kw, done)) or 1), \
                mock.patch.object(tab, 'update_plot_f_ch'):
            for i, event in enumerate(events):
                tab.add_LivePath_plot_task(event)
                if i == 3:
                    tab.resetHome_LivePath_plot_task(1)
                while sent:                                 # the core round: the job runs, its job_done comes
                    kw, done = sent.pop(0)
                    cmd.fnc(core, **cmd.check_args(kw))
                    done(True, '')
        self.assertEqual(new.get_netplan_data(), old.get_netplan_data())
        self.assertTrue(new.get_netplan_data())


class TestMainWindowSaves(unittest.TestCase):
    def test_save_all_writes_gui_pacman(self):
        from gui.guiMain import guiMain as gm
        cfg = {1: OLD[1]}
        with mock.patch.object(gm, 'gui_cfg_set') as gset:
            gm.PoPT_GUI_Main._save_pacman(SimpleNamespace(Pacman=SimpleNamespace(path_config=lambda: cfg)))
            gset.assert_called_once()
            self.assertEqual(gset.call_args[0][1:], ('gui_pacman', cfg))
            gset.reset_mock()
            gm.PoPT_GUI_Main._save_pacman(SimpleNamespace(Pacman=SimpleNamespace(path_config=lambda: None)))
            gm.PoPT_GUI_Main._save_pacman(SimpleNamespace())                 # no tab (yet)
            gset.assert_not_called()

    def test_save_all_data_calls_it(self):
        """ behaviour, not source text (R65: save_all_data saves its parts in a loop, each on its own): the
        Pacman paths are saved, also when another part raises """
        from gui.guiMain import guiMain as gm
        for bad in ('', '_save_GUIvars', '_save_pw_pos', 'save_Channel_Vars', 'sysmsg'):
            calls = []

            def part(name):
                def f(*_a, **_k):
                    calls.append(name)
                    if name == bad:
                        raise RuntimeError('x')
                return f
            win = SimpleNamespace(monFrame=SimpleNamespace(sysMsg_to_monitor_task=part('sysmsg')),
                                  _save_pacman=part('_save_pacman'), _save_GUIvars=part('_save_GUIvars'),
                                  _save_pw_pos=part('_save_pw_pos'),
                                  guiChannels=SimpleNamespace(save_Channel_Vars=part('save_Channel_Vars')))
            with mock.patch.object(gm, 'core_call') as call, mock.patch.object(gm.logger, 'exception'):
                gm.PoPT_GUI_Main.save_all_data(win, save_cfg=False)
            self.assertIn('_save_pacman', calls, bad or 'nothing raises')
            call.assert_not_called()                    # save_cfg=False: no cfg.save


if __name__ == '__main__':
    unittest.main()
