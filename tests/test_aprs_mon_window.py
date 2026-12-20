"""APRS monitor window (PRIO 23 G3b) under xvfb: filter bar, the tables on MonTable, the filter acting on
rows and the text monitor already shown (M1), pause/resume, row menu actions. The map (would load tiles
from the internet) and the APRS chat frame are fakes; the APRS station is a fake with invented calls."""
import cli  # noqa: F401  (import order: avoids circular imports)
import gc
import tkinter as tk
import unittest
from collections import deque
from datetime import datetime, timedelta
from tkinter import ttk
from types import SimpleNamespace
from unittest import mock

T0 = datetime.now().replace(microsecond=0)


def pk(call, minutes=0, port='1', fmt='uncompressed', **kw):
    out = {'from': call, 'to': 'APDR16', 'port_id': port, 'format': fmt, 'path': ['MD1DIG*', 'WIDE2-1'],
           'via': '', 'raw': f'{call}>APDR16,MD1DIG*,WIDE2-1:!5130.00N/00730.00E>Test {call}',
           'comment': f'Test {call}', 'locator': 'JO31AA', 'distance': 4.2,
           'rx_time': T0 - timedelta(minutes=minutes), 'symbol_table': '/', 'symbol': '>'}
    out.update(kw)
    return out


class _Map(ttk.Frame):
    def __init__(self, root_win=None, master=None, **_kw):
        super().__init__(master)
        self.running = True
        self.image_load_queue_tasks = []
        self.image_load_queue_results = []

    def set_position(self, *_a):
        pass

    def set_zoom(self, *_a):
        pass

    def get_threads(self):
        return []

    def set_marker(self, *_a, **_kw):
        return SimpleNamespace(delete=lambda: None, set_position=lambda *a: None)

    def set_path(self, *_a, **_kw):
        return SimpleNamespace(delete=lambda: None)

    def fit_bounding_box(self, *_a):
        pass


class _Chat(ttk.Frame):
    def __init__(self, master, _handler):
        super().__init__(master)

    def update_aprs_msg_frame(self):
        pass


class _AIS:
    ais_loc = 'JO31AA'

    def __init__(self):
        self.ais_rx_buff = deque([
            pk('MD3ABC', 5),
            pk('MD1WXA', 4, port='I-NET', weather={'temperature': 5.0}),
            pk('MD2MSG', 3, fmt='message', addresse='MD3ABC', message_text='Hallo'),
            pk('MD4POS', 2, port='2'),
        ])
        self.nodes = {
            'MD3ABC': {'node_id': 'MD3ABC', 'port_id': '1', 'path': [], 'locator': 'JO31AA', 'distance': 9.0,
                       'rx_time': T0, 'symbol': ('/', '>')},
            'MD4POS': {'node_id': 'MD4POS', 'port_id': '2', 'path': [], 'locator': 'JO31AB', 'distance': 10.0,
                       'rx_time': T0, 'symbol': ('/', '>')},
        }

    def get_node_tab(self):
        return dict(self.nodes)

    def get_obj_tab(self):
        return {}

    def get_symbol_fm_node_tab(self, _call):
        return '', ''

    def get_igates_tab(self):
        return {}

    def get_igate_mon(self):
        return []

    def get_digi_mon(self):
        return []

    def get_decisions(self, raw):
        if raw.startswith('MD4POS'):
            return {'igate': [(T0.timestamp(), 'ig_nogate', '')],
                    'digi': [(T0.timestamp(), 'digi_ok', 'MD9DIG*')]}
        return {'igate': [], 'digi': []}


class TestAprsMonitorWindow(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.saved = []
        patches = [mock.patch('gui.aprs.guiAPRS_Monitor.guiAPRSmon.SafeTkinterMapView', _Map),
                   mock.patch('gui.aprs.guiAPRS_Monitor.guiAPRSmon.APRSChatFrame', _Chat),
                   mock.patch('gui.aprs.guiAPRS_Monitor.guiAPRSmon.load_filter_cfg', return_value={}),
                   mock.patch('gui.aprs.guiAPRS_Monitor.guiAPRSmon.save_filter_cfg',
                              side_effect=self.saved.append)]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.ais = _AIS()
        handler = SimpleNamespace(get_aprs_ais=lambda: self.ais, get_userDB=lambda: None)
        manager = SimpleNamespace(aprs_mon_win=None, aprs_pn_msg_frame=[])
        self.root_win = SimpleNamespace(main_win=self.root, text_size=10, toplevel_manager=manager,
                                        guiIcon=SimpleNamespace(get_aprs_icon_tab_16=lambda: {},
                                                                get_aprs_icon_tab_24=lambda: {}),
                                        get_PH_mainGUI=lambda: handler, add_win_gc=lambda w: None,
                                        add_thread_gc=lambda t: None)
        from gui.aprs.guiAPRS_Monitor.guiAPRSmon import AISmonitor
        self.mon = AISmonitor(self.root_win)
        self.drain()

    def tearDown(self):
        if hasattr(self, 'mon'):
            self.mon.destroy_win()
            tk.Toplevel.destroy(self.mon)
            self.root.destroy()
            del self.mon
            gc.collect()    # free the Tk variables here, not later in another test's thread

    def drain(self):
        for _ in range(200):
            if not self.mon.tasker() or not (self.mon._tasker_q or self.mon._tasker_q_prio):
                break
        self.root.update()

    def calls(self, table_id):
        return self.mon._tables[table_id].column_values('from' if table_id == 'packets' else 'node_id')

    def text(self):
        return self.mon.text_widget.get('1.0', tk.END)

    def test_tables_filled_from_buffer_and_node_tab(self):
        self.assertEqual(sorted(self.calls('packets')), ['MD1WXA', 'MD2MSG', 'MD3ABC', 'MD4POS'])
        self.assertEqual(self.calls('wx'), ['MD1WXA'])
        self.assertEqual(self.calls('msg'), ['MD2MSG'])
        self.assertEqual(sorted(self.calls('nodes')), ['MD3ABC', 'MD4POS'])
        self.assertIn('MD4POS', self.text())
        packets = self.mon._tables['packets']
        types = dict(zip(packets.column_values('from'), packets.column_values('typ')))
        self.assertEqual(types['MD1WXA'], 'WX')
        dists = packets.column_values('dist')
        self.assertTrue(all(d == '4.2' for d in dists), dists)                 # km as number column

    def test_filter_acts_on_shown_rows_and_monitor(self):
        bar = self.mon._filter_bar
        bar.calls_var.set('MD3*')
        bar.apply()
        # the message MD2MSG -> MD3ABC matches by its addressee
        self.assertEqual(sorted(self.calls('packets')), ['MD2MSG', 'MD3ABC'])
        self.assertEqual(self.calls('msg'), ['MD2MSG'])
        self.assertEqual(self.calls('nodes'), ['MD3ABC'])
        self.assertEqual(self.calls('wx'), [])
        self.assertNotIn('MD4POS', self.text())
        self.assertIn('MD3ABC', self.text())
        self.assertEqual(self.saved[-1]['calls'], 'MD3*')
        bar.reset()
        self.assertEqual(len(self.calls('packets')), 4)
        bar.source_var.set('is')
        bar.apply()
        self.assertEqual(self.calls('packets'), ['MD1WXA'])
        self.assertEqual(self.calls('nodes'), [])                              # stations: source still counts
        bar.reset()
        bar.type_vars['pos'].set(False)
        bar.apply()
        self.assertEqual(sorted(self.calls('packets')), ['MD1WXA', 'MD2MSG'])
        self.assertEqual(len(self.calls('nodes')), 2)                          # stations: no packet type
        bar.monitor_var.set(False)
        bar.apply()
        self.assertIn('MD4POS', self.text())                                   # tables only

    def test_new_packet_and_pause(self):
        self.mon.pack_to_mon(pk('MD5NEW', 0))
        self.drain()
        self.assertEqual(self.calls('packets')[0], 'MD5NEW')
        self.mon._filter_bar.toggle_pause()
        self.mon.pack_to_mon(pk('MD6WAIT', 0))
        self.drain()
        self.assertNotIn('MD6WAIT', self.calls('packets'))
        self.mon._filter_bar.toggle_pause()
        self.drain()
        self.assertEqual(self.calls('packets')[0], 'MD6WAIT')

    def test_pause_drop_reported_once_on_resume(self):
        from cfg.constant import APRS_MAX_TREE_ITEMS
        from log_capture import LogCapture
        self.mon._filter_bar.toggle_pause()
        with LogCapture() as logs:
            for n in range(APRS_MAX_TREE_ITEMS + 20):
                self.mon.pack_to_mon(pk(f'MD7P{n % 10}', 0))
            during = [r for r in logs.records if 'Warteschlange voll' in r.getMessage()]
            self.mon._filter_bar.toggle_pause()
            after = [r for r in logs.records if 'Pause' in r.getMessage() and 'verworfen' in r.getMessage()]
        self.assertEqual(during, [])
        self.assertEqual(len(after), 1)
        self.assertEqual(self.mon._tasker_q_dropped, 0)

    def test_row_menu_filter_and_copy_raw(self):
        table = self.mon._tables['packets']
        iid = next(i for i in table.shown_iids() if table.tree.set(i, 'from') == 'MD4POS')
        self.mon._copy_raw(table, iid)
        self.assertTrue(self.root.clipboard_get().startswith('MD4POS>APDR16'))
        self.mon._filter_on_row(table, iid)
        self.assertEqual(self.mon._filter_bar.calls_var.get(), 'MD4POS')
        self.assertEqual(self.calls('packets'), ['MD4POS'])

    def test_details_of_chosen_row(self):
        detail = self.mon._detail
        table = self.mon._tables['packets']
        iid = next(i for i in table.shown_iids() if table.tree.set(i, 'from') == 'MD4POS')
        table.tree.selection_set(iid)
        self.root.update()
        text = detail.content()
        self.assertIn('MD4POS>APDR16', text)
        self.assertIn('MD1DIG* → WIDE2-1', text)
        self.assertIn('IGate', text)
        self.assertIn('MD9DIG*', text)                                       # digi detail: new path
        detail.fields_var.set(True)
        detail._fields_toggled()
        self.assertIn('symbol_table', detail.content())
        detail.copy_raw()
        self.assertTrue(self.root.clipboard_get().startswith('MD4POS>APDR16'))
        detail._filter_station()
        self.assertEqual(self.mon._filter_bar.calls_var.get(), 'MD4POS')
        # station row (node tab entry, no RAW): its newest packet from the buffer
        nodes = self.mon._tables['nodes']
        self.mon._filter_bar.reset()
        iid = next(i for i in nodes.shown_iids() if nodes.tree.set(i, 'node_id') == 'MD3ABC')
        nodes.tree.selection_set(iid)
        self.root.update()
        self.assertIn('MD3ABC>APDR16', detail.content())

    def test_analysis_tab_refreshed_only_when_visible(self):
        from ax25aprs.aprs_mon_stats import APRSmonStats
        self.ais.mon_stats = APRSmonStats()
        self.ais.mon_stats.add_packet(pk('MD6ANA'))
        tab = self.mon._stats_tab
        self.assertIn(str(tab), self.mon._right_tabs.tabs())
        self.mon._1_sec_task_timer = 0.0
        self.mon.tasker()
        self.assertNotIn('MD6ANA', tab.text.get('1.0', 'end'))         # details tab in front: not refreshed
        self.mon._right_tabs.select(tab)
        self.mon._1_sec_task_timer = 0.0
        self.mon.tasker()
        self.assertIn('MD6ANA', tab.text.get('1.0', 'end'))

    def test_bad_regex_named_and_ignored(self):
        bar = self.mon._filter_bar
        bar.text_var.set('(a+)+')
        bar.regex_var.set(True)
        bar.apply()
        self.assertTrue(bar.status_var.get())
        self.assertEqual(len(self.calls('packets')), 4)


class TestFilterBarWidth(unittest.TestCase):
    """ GUI>APRS-7 #2: the whole filter bar fits 800 px in DE/EN/NL (the other languages use EN);
    narrower still, the buttons stay visible """

    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')

    def tearDown(self):
        if hasattr(self, 'root'):
            self.root.destroy()
            del self.root
            gc.collect()

    def test_fits_800_px_and_buttons_visible(self):
        from gui.aprs.guiAPRS_Monitor.mon_tabs import MonFilterBar
        for lang in (0, 1, 2):
            with self.subTest(lang=lang), \
                    mock.patch('gui.aprs.guiAPRS_Monitor.mon_tabs.POPT_CFG.get_guiCFG_language',
                               return_value=lang):
                bar = MonFilterBar(self.root, {}, ['1', '2'], on_apply=lambda f: None)
                bar.pack(fill='x')
                self.root.update_idletasks()
                self.assertLessEqual(bar.winfo_reqwidth(), 790, bar.winfo_reqwidth())
                self.root.geometry('700x200')
                self.root.update()
                for btn in (bar.pause_btn,):
                    self.assertTrue(btn.winfo_ismapped())
                    self.assertLessEqual(btn.winfo_rootx() + btn.winfo_width(),
                                         self.root.winfo_rootx() + self.root.winfo_width())
                bar.destroy()


if __name__ == '__main__':
    unittest.main()
