"""
S1 U7 (CORE>APRS-5): the APRS core no longer calls the Tk window, it publishes UI events (core/ui_port); the Tk
adapter serves the same window methods as before. Kinds:

    aprs_monitor(pack)                     -> APRS monitor .pack_to_mon(pack)
    aprs_tree(tree='igate'|'digi', pack)   -> APRS monitor .igate_tree_update / .digi_tree_update
    aprs_tab(tab='node', node, obj)        -> APRS monitor .update_node_tab(node, obj)
    aprs_tab(tab='igate', call)            -> APRS monitor .update_igate_tab(call)
    aprs_ais_changed()                     -> APRS monitor .set_ais_obj()
    aprs_msg(pack)                         -> main window .update_aprs_msg_win(pack)
    alarm(name='aprs_mail', on=True)       -> main window .set_aprsMail_alarm()
"""
import threading
import time
import unittest

from aprs_fakes import CfgStore, FakeHandler, aprs_cfg_patch, ax25_conf, digi_cfg, igate_cfg, make_aprs_main
from core.ui_port.events import UiEvents
from gui.guiMain.ui_events_tk import TkUiCollector
from ui_tk_fakes import tk_subscribe


class _Mon:
    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        if name in ('pack_to_mon', 'igate_tree_update', 'digi_tree_update', 'update_node_tab',
                    'update_igate_tab', 'set_ais_obj'):
            return lambda *args: self.calls.append((name,) + args)
        raise AttributeError(name)


class _Main:
    def __init__(self, mon=None):
        self.mon = mon
        self.calls = []

    def get_ais_mon_gui(self):
        return self.mon

    def update_aprs_msg_win(self, pack):
        self.calls.append(('update_aprs_msg_win', pack))

    def set_aprsMail_alarm(self):
        self.calls.append(('set_aprsMail_alarm',))


class _Core(unittest.TestCase):
    def setUp(self):
        self.store = CfgStore(digi=digi_cfg(digi_ports=[]), igate=igate_cfg(igate_ports=[]))
        self._p = aprs_cfg_patch(self.store)
        self._p.__enter__()
        self.addCleanup(self._p.__exit__, None, None, None)
        self.handler = FakeHandler(stat_calls={0: ['MD9OWN']})
        self.handler.ui_events = UiEvents()
        self.events = []
        self.handler.ui_events.subscribe(lambda kind, f: self.events.append((kind, f)), name='rec')
        self.main, _ = make_aprs_main(self.handler)

    def kinds(self):
        return [k for k, _f in self.events]


class TestPublish(_Core):
    def test_rx_publishes_monitor_and_node_tab(self):
        self.main.aprs_ax25frame_rx(0, ax25_conf('MD1AAA', 'APZPOP', ['WIDE1-1'],
                                                 '!5000.00N/00800.00E>test'))
        self.assertIn('aprs_monitor', self.kinds())
        mon = [f for k, f in self.events if k == 'aprs_monitor'][0]
        self.assertEqual(mon['pack']['from'], 'MD1AAA')
        tabs = [f for k, f in self.events if k == 'aprs_tab' and f['tab'] == 'node']
        self.assertTrue(tabs)
        node = tabs[0]['node']
        self.assertEqual(node.get('node_id'), 'MD1AAA')
        # a copy: the store keeps its own entry (no live object leaves the store lock)
        live = self.main._aprs_node_tab.get_node_tab().get('MD1AAA')
        self.assertIsNot(node, live)

    def test_trees(self):
        self.main.gui_add_igate_mon_pack({'from': 'MD1AAA'})
        self.main.gui_add_digi_mon_pack({'from': 'MD2DIG'})
        self.assertEqual(self.events, [('aprs_tree', {'tree': 'igate', 'pack': {'from': 'MD1AAA'}}),
                                       ('aprs_tree', {'tree': 'digi', 'pack': {'from': 'MD2DIG'}})])

    def test_server_client_packet_is_a_copy(self):
        pack = {'from': 'MD3LAN', 'raw': 'x'}
        self.main._srv_client_packet(pack, store=False)
        (kind, f), = self.events
        self.assertEqual((kind, f['pack']['port_id']), ('aprs_monitor', 'SRV'))
        self.assertIsNot(f['pack'], pack)

    def test_message_window_and_realarm(self):
        self.main.aprs_sms.send_pn_msg({'from': 'MD9OWN', 'addresse': 'MD1AAA', 'port_id': '0',
                                        'path': ['WIDE1-1']}, 'hallo')
        self.assertIn('aprs_msg', self.kinds())
        self.events.clear()
        sms = self.main.aprs_sms
        sms._bln_realarm_at = 1.0
        sms.bulletin_unread_count = lambda alarmed=False: 1
        import ax25aprs.aprs_sms as mod
        orig = mod.bln_alarm_params
        mod.bln_alarm_params = lambda cfg=None: (True, 300, False)
        try:
            sms._bulletin_realarm(10.0)
        finally:
            mod.bln_alarm_params = orig
        self.assertEqual(self.events, [('alarm', {'name': 'aprs_mail', 'on': True})])

    def test_no_bus_no_error(self):
        self.handler.ui_events = None
        self.main.gui_add_igate_mon_pack({'from': 'MD1AAA'})
        self.main.aprs_ax25frame_rx(0, ax25_conf('MD1AAA', 'APZPOP', ['WIDE1-1'], '>status'))
        self.assertEqual(self.events, [])


class TestCatalogue(unittest.TestCase):
    def test_aprs_kinds_in_kinds(self):
        from core.ui_port.events import KINDS
        for kind in ('aprs_monitor', 'aprs_tree', 'aprs_tab', 'aprs_msg', 'aprs_ais_changed', 'alarm'):
            self.assertIn(kind, KINDS)
            self.assertTrue(hasattr(TkUiCollector, '_ev_' + kind), kind)


class TestAdapter(unittest.TestCase):
    def setUp(self):
        self.mon = _Mon()
        self.gui = _Main(self.mon)
        self.ev = UiEvents()
        self.sub = tk_subscribe(self.ev, self.gui, name='tk')

    def test_same_window_methods_as_before(self):
        self.ev.publish('aprs_monitor', pack={'from': 'A'})
        self.ev.publish('aprs_tree', tree='igate', pack={'from': 'B'})
        self.ev.publish('aprs_tree', tree='digi', pack={'from': 'C'})
        self.ev.publish('aprs_tab', tab='node', node={'node_id': 'D'}, obj=None)
        self.ev.publish('aprs_tab', tab='igate', call='E')
        self.ev.publish('aprs_ais_changed')
        self.ev.publish('aprs_msg', pack={'from': 'F'})
        self.ev.publish('alarm', name='aprs_mail', on=True)
        self.assertEqual(self.mon.calls, [('pack_to_mon', {'from': 'A'}), ('igate_tree_update', {'from': 'B'}),
                                          ('digi_tree_update', {'from': 'C'}),
                                          ('update_node_tab', {'node_id': 'D'}, None),
                                          ('update_igate_tab', 'E'), ('set_ais_obj',)])
        self.assertEqual(self.gui.calls, [('update_aprs_msg_win', {'from': 'F'}), ('set_aprsMail_alarm',)])
        self.assertEqual(self.sub.failed, 0)

    def test_monitor_closed_nothing_happens(self):
        self.gui.mon = None
        self.ev.publish('aprs_monitor', pack={'from': 'A'})
        self.ev.publish('aprs_tab', tab='igate', call='E')
        self.assertEqual((self.mon.calls, self.sub.failed), ([], 0))

    def test_unknown_tree_or_tab_is_logged_not_raised(self):
        self.ev.publish('aprs_tree', tree='x', pack={})
        self.ev.publish('aprs_tab', tab='x')
        self.assertEqual(self.sub.failed, 2)
        self.assertEqual(self.mon.calls, [])

    def test_from_another_thread_waits_for_the_owner(self):
        t = threading.Thread(target=lambda: self.ev.publish('aprs_tree', tree='digi', pack={'from': 'Z'}))
        t.start()
        t.join(2)
        self.assertEqual(self.mon.calls, [])                     # not in the RX thread
        end = time.monotonic() + 2
        while not self.mon.calls and time.monotonic() < end:
            self.ev.drain_owned()
        self.assertEqual(self.mon.calls, [('digi_tree_update', {'from': 'Z'})])


if __name__ == '__main__':
    unittest.main()
