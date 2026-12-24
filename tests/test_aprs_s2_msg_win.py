"""Fern-GUI S2 order 5 (SKIZZE_FERN_GUI §6), window 2: the APRS message windows (message window, new message,
chat tab of the monitor, side tab 'APRS', row menu) reach the core only over the facade - queries aprs.msg_pool,
aprs.spooler, aprs.msg_for_call, aprs.node_position, aprs.userdb_position, commands aprs.msg_reply,
aprs.msg_send, aprs.msg_resend, aprs.spooler_delete / _reset, aprs.bulletins_mark_read.
The core calls behind them are the same as before (send behaviour unchanged); nothing is sent (fake APRS core),
calls MD<n>xxx only."""
import cli  # noqa: F401  (test convention: import cli first)
import tkinter as tk
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest import mock

from aprs_ui_client import AprsUiClient, aprs_core, aprs_gui

FILES = ('gui/aprs/guiAPRS_SMS/guiAPRS_msg_win.py', 'gui/aprs/guiAPRS_SMS/guiAPRSnewMSG.py',
         'gui/aprs/guiAPRS_SMS_frame.py', 'gui/aprs/aprs_side_view.py', 'gui/aprs/aprs_row_actions.py')


class MsgAis:
    def __init__(self):
        self.calls = []
        self.result = True
        self.pool = {'message': [{'from': 'MD1AAA', 'addresse': 'MD9OWN', 'message_text': 'hallo',
                                  'rx_time': datetime(2026, 12, 24, 12, 0), 'path': ['MD2DIG*'], 'msgNo': '7'}],
                     'bulletin': [{'from': 'MD2WXC', 'bln_id': 'BLN1', 'message_text': 'Sturm',
                                   'rx_time': datetime(2026, 12, 24, 11, 0)}]}

    def get_aprs_msg_pool(self):
        return self.pool

    def get_spooler_buffer(self):
        return {4: {'msgNo': '4', 'N': 1, 'send_timer': 0, 'raw': b'\x01'}}

    def get_pn_msg_for_call(self, call):
        return [m for m in self.pool['message'] if m['addresse'] == call]

    def node_position(self, call):
        return {'MD1AAA': (50.0, 8.0)}.get(call)

    def send_aprs_text_msg(self, pack, msg, ack):
        self.calls.append(('reply', pack, msg, ack))
        return self.result

    def send_pn_msg(self, pack, msg, ack):
        self.calls.append(('send', pack, msg, ack))
        return None if self.result else False       # as the core: None when sent, False when not

    def resend_aprs_msg(self, own, dest, msg_no):
        self.calls.append(('resend', own, dest, msg_no))
        return self.result

    def del_spooler(self):
        self.calls.append(('del',))

    def reset_spooler(self):
        self.calls.append(('reset',))

    def bulletins_mark_read(self):
        self.calls.append(('read',))
        return 1


def handler(name):
    from core.ui_port import COMMANDS, QUERIES
    return (QUERIES.get(name) or COMMANDS.get(name)).fnc


class TestMsgFacade(unittest.TestCase):
    def setUp(self):
        self.ais = MsgAis()
        self.core = aprs_core(self.ais)

    def test_roles_and_local_only(self):
        from core.ui_port import COMMANDS, QUERIES
        for name in ('aprs.msg_pool', 'aprs.spooler', 'aprs.msg_for_call', 'aprs.userdb_position'):
            self.assertEqual((QUERIES[name].role, QUERIES[name].local_only), ('operator', True), name)
        self.assertEqual((QUERIES['aprs.node_position'].role, QUERIES['aprs.node_position'].local_only),
                         ('viewer', True))
        for name in ('aprs.msg_reply', 'aprs.msg_send', 'aprs.msg_resend', 'aprs.spooler_delete',
                     'aprs.spooler_reset', 'aprs.bulletins_mark_read'):
            self.assertEqual((COMMANDS[name].role, COMMANDS[name].local_only), ('operator', True), name)

    def test_pool_and_spooler_are_packed_plain_data(self):
        from core.ui_port.plain import plain
        from core.ui_port.streams import unpack
        pool = handler('aprs.msg_pool')(self.core)
        self.assertEqual(plain(pool), pool)
        self.assertEqual(pool['message'][0]['rx_time'], {'__time__': datetime(2026, 12, 24, 12, 0).timestamp()})
        self.assertEqual(unpack(pool)['message'][0]['rx_time'], datetime(2026, 12, 24, 12, 0))
        spool = handler('aprs.spooler')(self.core)
        self.assertEqual(list(spool), ['4'])                         # keys as text (the msg numbers)
        self.assertEqual(unpack(spool)['4']['raw'], b'\x01')
        self.assertEqual(len(handler('aprs.msg_for_call')(self.core, call='MD9OWN')), 1)
        self.assertEqual(handler('aprs.node_position')(self.core, call='MD1AAA'), [50.0, 8.0])
        self.assertIsNone(handler('aprs.node_position')(self.core, call='MD1BBB'))

    def test_without_aprs(self):
        from core.ui_port.jobs import JobFailed
        self.core.get_aprs_ais = lambda: None
        self.assertEqual(handler('aprs.msg_pool')(self.core), {'message': [], 'bulletin': []})
        self.assertEqual(handler('aprs.spooler')(self.core), {})
        self.assertEqual(handler('aprs.msg_for_call')(self.core, call='MD1AAA'), [])
        self.assertIsNone(handler('aprs.node_position')(self.core, call='MD1AAA'))
        handler('aprs.bulletins_mark_read')(self.core)                # nothing to mark: no error
        for name, args in (('aprs.msg_resend', {'own': 'MD9OWN', 'dest': 'MD1AAA', 'msg_no': '4'}),
                           ('aprs.spooler_delete', {}), ('aprs.spooler_reset', {}),
                           ('aprs.msg_send', {'pack': {'from': 'MD9OWN', 'dest': 'MD1AAA'}, 'text': 'x',
                                              'ack': True})):
            with self.subTest(name), self.assertRaises(JobFailed):
                handler(name)(self.core, **args)

    def test_send_same_core_calls(self):
        from core.ui_port.jobs import JobFailed
        handler('aprs.msg_reply')(self.core, from_call='MD9OWN', to_call='MD1AAA', path=['WIDE1-1'], port_id='1',
                                  text='hallo', ack=True)
        self.assertEqual(self.ais.calls[-1], ('reply', {'from': 'MD9OWN', 'addresse': 'MD1AAA', 'path': ['WIDE1-1'],
                                                        'port_id': '1'}, 'hallo', True))
        pack = {'from': 'MD9OWN', 'dest': 'MD1AAA', 'path': ['WIDE1-1'], 'port_id': '1',
                'rx_time': {'__time__': 0.0}}
        handler('aprs.msg_send')(self.core, pack=pack, text='hallo', ack=False)
        self.assertEqual(self.ais.calls[-1][0], 'send')
        self.assertIs(type(self.ais.calls[-1][1]['rx_time']), datetime)       # unpacked for the core
        self.assertEqual(self.ais.calls[-1][1]['addresse'], 'MD1AAA')         # the core's key again
        handler('aprs.msg_resend')(self.core, own='MD9OWN', dest='MD1AAA', msg_no='4')
        handler('aprs.spooler_delete')(self.core)
        handler('aprs.spooler_reset')(self.core)
        handler('aprs.bulletins_mark_read')(self.core)
        self.assertEqual([c[0] for c in self.ais.calls], ['reply', 'send', 'resend', 'del', 'reset', 'read'])
        self.ais.result = False
        for name, args in (('aprs.msg_reply', {'from_call': 'MD9OWN', 'to_call': 'MD1AAA', 'path': [],
                                               'port_id': '1', 'text': 'x', 'ack': True}),
                           ('aprs.msg_send', {'pack': pack, 'text': 'x', 'ack': True}),
                           ('aprs.msg_resend', {'own': 'MD9OWN', 'dest': 'MD1AAA', 'msg_no': '4'})):
            with self.subTest(name), self.assertRaises(JobFailed):
                handler(name)(self.core, **args)

    def test_send_limits(self):
        calls = len(self.ais.calls)
        for args in ({'pack': {'from': 'MD9OWN'}, 'text': 'x', 'ack': True},                  # no addressee
                     {'pack': {'from': 'MD9OWN', 'dest': 'MD1AAA'}, 'text': 'x' * 2001, 'ack': True},
                     {'pack': {'from': 'MD9OWN', 'dest': 'MD1AAA', 'path': ['WIDE1-1'] * 9}, 'text': 'x',
                      'ack': True}):
            with self.assertRaises(ValueError):
                handler('aprs.msg_send')(self.core, **args)
        self.assertEqual(len(self.ais.calls), calls)                  # nothing reached the core

    def test_recipient_keys_renamed_on_the_wire(self):
        """ CORE>APRS-10: no address key on the wire (leaks.ADDR_KEY stays strict), the core's keys inside """
        from ax25aprs.aprs_wire import from_wire, to_wire
        from core.ui_port import leaks
        from core.ui_port.streams import unpack
        self.ais.pool['message'][0].update(address='MD9OWN', address_str='MD1AAA:MD2ABC')
        self.ais.pool['message'][0]['copies'] = [{'addresse': 'MD2ABC', 'via': 'MD3IG'}]
        pool = handler('aprs.msg_pool')(self.core)
        spool = handler('aprs.spooler')(self.core)
        for value in (pool, spool, handler('aprs.msg_for_call')(self.core, call='MD9OWN')):
            self.assertEqual(leaks.find_secrets(value), [])
        row = pool['message'][0]
        self.assertEqual((row['dest'], row['dest_call'], row['dest_str'], row['copies'][0]['dest']),
                         ('MD9OWN', 'MD9OWN', 'MD1AAA:MD2ABC', 'MD2ABC'))
        self.assertNotIn('addresse', row)
        self.assertEqual(from_wire(unpack(pool))['message'][0], self.ais.pool['message'][0])     # the way back
        self.assertEqual(leaks.find_secrets(to_wire({'addresse': 'MD2ABC', 'message_text': 'hallo'})), [])
        self.assertTrue(self.ais.pool['message'][0]['addresse'])                 # the core's packet untouched

    def test_userdb_position(self):
        class DB:
            @staticmethod
            def get_location(call):
                if call == 'MD1XYZ':
                    raise KeyError(call)
                return (50.0, 8.0, 'JO40') if call == 'MD1AAA' else (0, 0, '')
        self.core.get_userDB = lambda: DB()
        fnc = handler('aprs.userdb_position')
        self.assertEqual(fnc(self.core, call='MD1AAA'), [50.0, 8.0])
        self.assertIsNone(fnc(self.core, call='MD1BBB'))
        self.assertIsNone(fnc(self.core, call='MD1XYZ'))
        self.core.get_userDB = lambda: None
        self.assertIsNone(fnc(self.core, call='MD1AAA'))

    # R56 (772ca65fe) counts more categories; what is left of them, exactly, so nothing new comes in
    # (KOORDINATION>APRS-54). runtime_import: pure helpers / limits of ax25aprs runtime modules (to 0: Tk-free
    # helper modules); POPT_CFG_read: the own station calls (to 0: a query or the mirror); live_singletons: READ_MARKS
    LEFT = {
        'aprs_side_view.py': {'POPT_CFG_read': 1,                   # get_stat_CFG_keys
                              'live_singletons': 1,                 # READ_MARKS (read marks of the side view)
                              'runtime_import': 1},                 # aprs_msg_side
        'guiAPRS_SMS_frame.py': {'POPT_CFG_read': 2,                # get_stat_CFG_keys (from choice)
                                 'runtime_import': 3},              # aprs_dec, aprs_msg_store, aprs_sms helpers
        'guiAPRS_msg_win.py': {'POPT_CFG_read': 2,                  # get_stat_CFG_keys, get_CFG_aprs_ais
                               'live_singletons': 1,                # READ_MARKS
                               'runtime_import': 3},                # aprs_msg_side, aprs_msg_store, aprs_msg_view
        'guiAPRSnewMSG.py': {'POPT_CFG_read': 4,                    # get_stat_CFG_keys (from choice)
                             'runtime_import': 2},                  # aprs_dec parser, aprs_msg_store path
    }

    def test_no_core_objects_in_the_windows(self):
        import os
        from test_ui_port_arch_s2 import scan_source
        for path in FILES:
            with open(path, encoding='utf-8') as f:
                src = f.read()
            with self.subTest(path):
                self.assertEqual(scan_source(src), self.LEFT.get(os.path.basename(path), {}))
                for name in ('get_AIS_mainGUI', 'get_aprs_ais', 'get_PH_guiAPRS_msg_sys', '_aprs_ais.'):
                    self.assertNotIn(name, src)


class TestWindowsWithoutCore(unittest.TestCase):
    """ no UiClient (core gone, closing): the windows open empty and send nothing """

    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def test_message_window_and_chat_tab(self):
        from gui.aprs.guiAPRS_SMS.guiAPRS_msg_win import APRSMessageWindow
        from gui.aprs.guiAPRS_SMS_frame import APRSChatFrame
        mgr = SimpleNamespace(aprs_pn_msg_win=None, aprs_pn_msg_frame=[])
        main = SimpleNamespace(main_win=self.root, style=None, style_name='default', toplevel_manager=mgr)
        with mock.patch('cfg.popt_config.POPT_CFG.set_CFG_aprs_ais', side_effect=AssertionError('direct write')):
            win = APRSMessageWindow(main)
            self.root.update()
            self.assertEqual(win._conv_tree.get_children(), ())
            self.assertEqual(win._out_tree.get_children(), ())
            win._destroy_win()
        frame = APRSChatFrame(self.root, SimpleNamespace(_root_cl=main))
        self.assertEqual(sorted(frame.call_list.get(0, 'end')), ['ALL', 'CQ', 'QST'])     # no messages
        self.assertEqual(mgr.aprs_pn_msg_frame, [frame])


class TestNewMessageRefused(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        warn = mock.patch('gui.aprs.guiAPRS_SMS.guiAPRSnewMSG.messagebox.showwarning')
        self.warn = warn.start()
        self.addCleanup(warn.stop)
        keys = mock.patch('gui.aprs.guiAPRS_SMS.guiAPRSnewMSG.POPT_CFG.get_stat_CFG_keys', return_value=['MD9OWN'])
        keys.start()
        self.addCleanup(keys.stop)

    def test_refused_command_keeps_window_and_warns(self):
        from gui.aprs.guiAPRS_SMS.guiAPRSnewMSG import NewMessageWindow
        ais = MsgAis()
        client = AprsUiClient(aprs_core(ais))
        client.call = lambda name, /, **args: 0                        # refused at once (same job still waiting)
        root = aprs_gui(client, new_msg_win=None, style=None, winfo_x=lambda: 0, winfo_y=lambda: 0)
        win = NewMessageWindow(root)
        self.assertEqual(win._port_var.get(), '1')                     # first radio port (snapshot 'ports')
        win._to_call_var.set('MD1AAA')
        win._msg_entry.insert('1.0', 'hallo')
        win._send_message()
        self.assertTrue(win.winfo_exists())
        self.assertIs(root.new_msg_win, win)
        self.assertEqual(self.warn.call_count, 1)
        self.assertEqual(ais.calls, [])


if __name__ == '__main__':
    unittest.main()
