"""Fern-GUI S2 order 5 (SKIZZE_FERN_GUI §6), window 4: the APRS monitor (window, IGate/DIGI tabs, IGate status,
analysis, telemetry, filter) reaches the core only over the facade. The packets still come over the local events
(closed for clients until U8d); on opening and on a click the window asks with queries of
ax25aprs/aprs_ui_port.py, never once per packet. The station symbols follow the rule of the core's node table.
Nothing is sent; calls MD<n>xxx only."""
import cli  # noqa: F401  (test convention: import cli first)
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from aprs_ui_client import AprsUiClient, aprs_core, aprs_gui
from test_aprs_mon_window import T0, _AIS, _Chat, _Map, pk

FILES = ['gui/aprs/guiAPRS_Monitor/%s.py' % n
         for n in ('guiAPRSmon', 'guiAPRSmon_DIGI_Tab', 'guiAPRSmon_ownIGate_Mon', 'guiAPRSmon_IGate_Tab',
                   'mon_tabs', 'mon_core', 'mon_stats_tab', 'telem_tab')]
QUERIES = ('aprs.rx_buffer', 'aprs.mon_tables', 'aprs.rx_packets', 'aprs.decisions', 'aprs.mon_stats',
           'aprs.telemetry', 'aprs.digi_mon', 'aprs.igate_mon', 'aprs.igates', 'aprs.igate', 'aprs.userdb_typ',
           'aprs.mon_text')


def telemetry_store():
    import aprslib
    from ax25aprs.aprs_telemetry import TelemetryStore, parse_report
    store = TelemetryStore(limits=(50, 10))
    store.add_report('MD1TEL', parse_report('T#007,1200,20,,,,10'), '1', 'RF', rx_time=T0.timestamp())
    store.add_definition('MD1TEL', aprslib.parse('MD1TEL>APRS::MD1TEL   :PARM.Akku,Temp'))
    return store


class TestFacade(unittest.TestCase):
    def setUp(self):
        self.ais = _AIS()
        self.client = AprsUiClient(aprs_core(self.ais), slow_jobs=True)     # R58: aprs.mon_text is slow

    def test_roles(self):
        from core.ui_port import COMMANDS
        from core.ui_port import QUERIES as ALL
        for name in QUERIES:
            with self.subTest(name):
                self.assertEqual((ALL[name].role, ALL[name].local_only), ('operator', True))
        cmd = COMMANDS['aprs.rx_buffer_delete']
        self.assertEqual((cmd.role, cmd.local_only), ('operator', True))

    def test_answers_without_aprs(self):
        client = AprsUiClient(aprs_core(None))
        self.assertIsNone(client.query('aprs.rx_buffer'))
        self.assertEqual(client.query('aprs.mon_tables'), {'nodes': [], 'objects': []})
        self.assertEqual(client.query('aprs.rx_packets', call='MD3ABC'), [])
        for name, empty in (('aprs.decisions', {}), ('aprs.digi_mon', []), ('aprs.igate_mon', []),
                            ('aprs.igates', {}), ('aprs.userdb_typ', '')):
            args = {'text': 'x'} if name == 'aprs.decisions' else {'call': 'MD3ABC'} if 'userdb' in name else {}
            self.assertEqual(client.query(name, **args), empty, name)
        self.assertIsNone(client.query('aprs.mon_stats'))
        self.assertIsNone(client.query('aprs.telemetry'))

    def test_packets_of_one_sender_unpacked_as_before(self):
        from gui.aprs.aprs_ui import unpacked
        got = unpacked(self.client.query('aprs.rx_packets', call='MD2MSG'))
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]['rx_time'], self.ais.ais_rx_buff[2]['rx_time'])     # datetime again
        self.assertEqual(got[0]['addresse'], 'MD3ABC')                                # core key again
        self.assertNotIn('addresse', str(self.client.query('aprs.rx_buffer')))       # renamed on the wire

    def test_views_answer_like_the_core_objects(self):
        from ax25aprs.aprs_mon_stats import APRSmonStats
        from gui.aprs.guiAPRS_Monitor.mon_core import MonCore
        self.ais.mon_stats = APRSmonStats()
        self.ais.mon_stats.add_packet(pk('MD6ANA'))
        self.ais.telemetry = store = telemetry_store()
        win = aprs_gui(self.client)
        stats, telem = MonCore(win).stats(), MonCore(win).telemetry()
        self.assertEqual(stats.snapshot('1h')['total'], self.ais.mon_stats.snapshot('1h')['total'])
        self.assertEqual(stats.snapshot('nonsense')['window'], '10m')
        self.assertEqual([s['call'] for s in telem.stations()], [s['call'] for s in store.stations()])
        self.assertEqual(telem.reports('md1tel')[0]['analog'], store.reports('MD1TEL')[0]['analog'])
        self.assertEqual(telem.definition('MD9NON'), store.definition('MD9NON'))     # the core's default
        self.assertEqual(telem.definition('MD1TEL')['names'], store.definition('MD1TEL')['names'])

    def test_buffer_delete_is_a_command(self):
        self.ais.del_ais_rx_buff = mock.Mock()
        self.client.call('aprs.rx_buffer_delete')
        self.ais.del_ais_rx_buff.assert_called_once_with()


class TestSymbols(unittest.TestCase):
    def test_rule_of_the_node_table(self):
        from gui.aprs.guiAPRS_Monitor.mon_core import Symbols
        sym = Symbols(limit=2)
        self.assertEqual(sym.get('MD1ABC'), ('', ''))
        sym.node({'node_id': 'MD1ABC', 'symbol': ['/', '>']})               # list after the wire
        self.assertEqual(sym.get('MD1ABC'), ('/', '>'))
        sym.packet({'from': 'MD1ABC', 'format': 'message'})                 # no symbol: the old one stays
        self.assertEqual(sym.get('MD1ABC'), ('/', '>'))
        sym.packet({'from': 'MD1ABC', 'format': 'object', 'symbol_table': '/', 'symbol': 'W'})
        self.assertEqual(sym.get('MD1ABC'), ('/', '>'))                     # an object is not the station
        sym.packet({'from': 'MD1ABC', 'symbol_table': '\\', 'symbol': '_'})
        self.assertEqual(sym.get('MD1ABC'), ('\\', '_'))
        sym.packet({'from': 'MD2ABC', 'symbol_table': '/', 'symbol': '-'})
        sym.packet({'from': 'MD3ABC', 'symbol_table': '/', 'symbol': '-'})
        self.assertEqual(sym.get('MD1ABC'), ('', ''))                       # bounded: the oldest goes


class TestMonitorWindow(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        for patch in (mock.patch('gui.aprs.guiAPRS_Monitor.guiAPRSmon.SafeTkinterMapView', _Map),
                      mock.patch('gui.aprs.guiAPRS_Monitor.guiAPRSmon.APRSChatFrame', _Chat)):
            patch.start()
            self.addCleanup(patch.stop)
        self.ais = _AIS()
        self.ais.get_symbol_fm_node_tab = mock.Mock(side_effect=AssertionError('read past the facade'))
        self.client = AprsUiClient(aprs_core(self.ais), slow_jobs=True)     # R58: aprs.mon_text is slow
        self.gui = aprs_gui(self.client, main_win=self.root, text_size=10,
                            guiIcon=SimpleNamespace(get_aprs_icon_tab_16=lambda: {}, get_aprs_icon_tab_24=lambda: {}),
                            add_win_gc=lambda w: None, add_thread_gc=lambda t: None)
        self.set_gui = mock.patch.object(self.gui.cfg_mirror, 'set_gui').start()
        self.addCleanup(mock.patch.stopall)
        from gui.aprs.guiAPRS_Monitor.guiAPRSmon import AISmonitor
        self.mon = AISmonitor(self.gui)
        self.addCleanup(lambda: tk.Toplevel.destroy(self.mon))
        self.drain()

    def drain(self):
        for _ in range(200):
            more = self.mon.tasker()
            self.client.deliver(self.gui)                   # R58: the answers of aprs.mon_text
            if (not more or not (self.mon._tasker_q or self.mon._tasker_q_prio or self.mon._tasker_q_init)) and not self.client.slow_results:
                break
        self.root.update()

    def test_opening_reads_over_queries(self):
        names = {q for q, _a in self.client.queries}
        self.assertTrue({'aprs.rx_buffer', 'aprs.mon_tables', 'aprs.igates', 'aprs.igate_mon',
                         'aprs.digi_mon'} <= names, names)
        self.assertEqual(self.mon.get_symbol_fm_node_tab('MD3ABC'), ('/', '>'))    # from the node table

    def test_no_query_per_packet(self):
        before = len(self.client.queries)
        for n in range(30):
            self.mon.pack_to_mon(pk('MD5W%02d' % n, port='1', weather={'temperature': 5.0},
                                    symbol_table='/', symbol='_'))
            self.mon.igate_tree_update(pk('MD6I%02d' % n))
        self.drain()
        asked = self.client.queries[before:]
        # R58: only the monitor text, and in batches (one open at a time), not one query per packet
        self.assertEqual({q for q, _a in asked}, {'aprs.mon_text'})
        self.assertLess(len(asked), 10)
        self.assertEqual(sum(len(a['packs']) for _q, a in asked), 30)
        self.assertIn('MD5W29', self.mon.text_widget.get('1.0', 'end'))
        self.assertIn('MD5W29', self.mon._tables['wx'].column_values('node_id'))
        self.assertEqual(self.mon.get_symbol_fm_node_tab('MD5W29'), ('/', '_'))   # before its node event

    def test_click_reads_the_sender_only(self):
        table = self.mon._tables['nodes']
        iid = next(i for i in table.tree.get_children() if table.row_key(i) == 'MD4POS')
        before = len(self.client.queries)
        table.tree.selection_set(iid)
        self.root.update()
        asked = self.client.queries[before:]
        self.assertIn(('aprs.rx_packets', {'call': 'MD4POS'}), asked)
        self.assertIn(('aprs.decisions', {'text': self.ais.ais_rx_buff[3]['raw']}), asked)
        self.assertIn('MD9DIG*', self.mon._detail.content())                      # the digi's decision
        self.assertEqual(self.mon._detail.pack_data['rx_time'], self.ais.ais_rx_buff[3]['rx_time'])

    def test_delete_and_filter_keep_out_of_the_core(self):
        with mock.patch('gui.aprs.guiAPRS_Monitor.guiAPRSmon.messagebox.askokcancel', return_value=True):
            self.mon._del_buffer()
        self.assertEqual([c for c, _a in self.client.calls], ['aprs.rx_buffer_delete'])
        self.assertEqual(self.mon.text_widget.get('1.0', 'end-1c'), '')
        self.mon._filter_bar.calls_var.set('MD3*')
        self.mon._filter_bar.apply()
        self.set_gui.assert_called()
        area, value = self.set_gui.call_args[0]
        self.assertEqual((area, value['gui_aprs_mon_filter']['calls']), ('gui_main_parm', 'MD3*'))
        self.assertEqual([c for c, _a in self.client.calls], ['aprs.rx_buffer_delete'])       # no cfg.set

    def test_igate_status_after_its_event(self):
        self.ais.get_igates_tab = lambda: {'MD7IG': {'software': 'MDGATE', 'last': {
            'rx_time': T0, 'data': {'MSG_CNT': 3, 'PKT_CNT': 9}}}}
        self.mon.update_igate_tab('MD7IG')
        self.drain()
        self.assertIn(('aprs.igate', {'call': 'MD7IG'}), self.client.queries)
        tree = self.mon._igate_tab.tree
        rows = [tree.item(i, 'values') for i in tree.get_children()]
        self.assertTrue(any(r[0] == 'MD7IG' and r[3] == '3' for r in rows), rows)

    # R56 (772ca65fe) counts more categories; what is left of them, exactly, so nothing new comes in
    # (KOORDINATION>APRS-54). runtime_import: pure helpers / limits of ax25aprs runtime modules (to 0: Tk-free
    # helper modules); POPT_CFG_read: the own station calls (to 0: a query or the mirror); live_singletons: READ_MARKS
    LEFT = {}

    def test_no_core_objects_in_the_monitor(self):
        import os
        from test_ui_port_arch_s2 import scan_source
        for path in FILES:
            with open(path, encoding='utf-8') as f:
                src = f.read()
            with self.subTest(path):
                self.assertEqual(scan_source(src), self.LEFT.get(os.path.basename(path), {}))
                for name in ('get_PH_mainGUI', 'port_handler', 'self._ais_obj', 'get_userDB', 'set_guiPARM_main'):
                    self.assertFalse(name in src, f'{path}: {name}')


if __name__ == '__main__':
    unittest.main()
