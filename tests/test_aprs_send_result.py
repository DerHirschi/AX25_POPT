"""
Fehlerjagd r42 (CLEANUP>APRS-3, MUSS): the result of an APRS send is no longer dropped.

    - APRSmain.send_it() returns True only if the APRS-IS connection or the port took the packet
    - a message without ack that did not go out is 'unsent' (before: shown as sent, lost silently)
    - a spooler try that did not go out leaves 'queued'; given up without any try out -> 'unsent'
    - the tries and their times stay exactly as before (send behaviour unchanged)
    - the new message window stays open with a warning when the recipient is invalid or nothing was sent
Example calls MD<n>xxx only; APRS-IS is never connected (fakes).
"""
import datetime
import unittest
from types import SimpleNamespace
from unittest import mock

from aprs_fakes import CfgStore, FakeHandler, aprs_cfg_patch, digi_cfg, igate_cfg, make_aprs_main


class _Base(unittest.TestCase):
    def setUp(self):
        self.store = CfgStore(digi=digi_cfg(digi_ports=[]), igate=igate_cfg(igate_ports=[]))
        self.store.ais['aprs_msg_retry_max'] = 3
        self._p = aprs_cfg_patch(self.store)
        self._p.__enter__()
        self.addCleanup(self._p.__exit__, None, None, None)
        self.handler = FakeHandler(stat_calls={0: ['MD9OWN']})
        self.main, _ = make_aprs_main(self.handler)
        self.sms = self.main.aprs_sms
        self.port = self.handler.ports[0]

    def pool(self):
        return self.main.get_aprs_msg_pool()['message']

    @staticmethod
    def pack(port_id='0'):
        # port ids are strings in received packets and in the message windows
        return {'from': 'MD9OWN', 'to': 'APZPOP', 'addresse': 'MD1AAA', 'port_id': port_id, 'path': ['WIDE1-1']}

    def run_spooler(self, rounds):
        for _ in range(rounds):
            with self.sms._spool_lock:
                for entry in self.sms._spooler_buffer.values():
                    entry['send_timer'] = 0         # the next try is due now (no waiting in tests)
            self.sms._spooler_task()


class TestSendIt(_Base):
    def test_port_result(self):
        raw = {'from': 'MD9OWN', 'to': 'APZPOP', 'path': [], 'raw_message_text': '>test'}
        self.assertTrue(self.main.send_it(dict(raw, port_id='0')))
        self.assertFalse(self.main.send_it(dict(raw, port_id='9')))        # no such port
        self.assertEqual(len(self.port.sent), 1)

    def test_aprs_is_result(self):
        raw = {'from': 'MD9OWN', 'to': 'APZPOP', 'path': [], 'raw_message_text': '>test', 'port_id': 'I-NET'}
        self.assertFalse(self.main.send_it(raw))                         # no APRS-IS connection
        ais = mock.Mock()
        self.main._ais = ais
        self.assertTrue(self.main.send_it(raw))
        ais.sendall.assert_called_once_with('MD9OWN>APZPOP,TCPIP*:>test')


class TestWithoutAck(_Base):
    def test_sent_message_has_no_state(self):
        self.assertTrue(self.sms.send_pn_msg(self.pack(), 'hallo'))
        self.assertNotIn('ack_state', self.pool()[-1])
        self.assertEqual(len(self.port.sent), 1)

    def test_not_sent_is_marked(self):
        for port_id in ('9', 'I-NET'):
            with self.subTest(port_id=port_id):
                self.assertFalse(self.sms.send_pn_msg(self.pack(port_id), 'hallo'))
                self.assertEqual(self.pool()[-1]['ack_state'], 'unsent')
        self.assertEqual(self.port.sent, [])

    def test_state_does_not_leak_to_the_next_line(self):
        pack = self.pack()
        pack['ack_state'] = 'unsent'                # left over from an earlier call with this dict
        self.assertTrue(self.sms.send_pn_msg(pack, 'eins'))
        self.assertNotIn('ack_state', self.pool()[-1])


class TestSpooler(_Base):
    def test_tries_out_then_timeout(self):
        self.sms.send_pn_msg(self.pack(), 'hallo', with_ack=True)
        self.run_spooler(1)
        msg = self.pool()[-1]
        self.assertEqual((msg['ack_state'], msg['tries']), ('sent', 1))
        self.run_spooler(3)
        self.assertEqual(self.pool()[-1]['ack_state'], 'timeout')
        self.assertEqual(len(self.port.sent), 3)

    def test_no_try_out_is_unsent(self):
        self.sms.send_pn_msg(self.pack('9'), 'hallo', with_ack=True)
        self.run_spooler(1)
        msg = self.pool()[-1]
        self.assertEqual((msg['ack_state'], msg['tries'], msg['tx_fail']), ('queued', 1, 1))
        self.run_spooler(3)
        self.assertEqual(self.pool()[-1]['ack_state'], 'unsent')
        self.assertEqual(self.sms.get_spooler_buffer(), {})

    def test_same_tries_whether_sent_or_not(self):
        """ the send behaviour (number and order of tries) does not depend on the result """
        calls = {}
        for port_id in ('0', '9'):
            with self.subTest(port_id=port_id):
                self.setUp()
                with mock.patch.object(self.main, 'send_it', wraps=self.main.send_it) as send:
                    self.sms.send_pn_msg(self.pack(port_id), 'hallo', with_ack=True)
                    self.run_spooler(5)
                calls[port_id] = [c.args[0].get('N') for c in send.call_args_list]
        self.assertEqual(calls['0'], [1, 2, 3])
        self.assertEqual(calls['0'], calls['9'])

    def test_unsent_can_be_sent_again(self):
        from ax25aprs.aprs_msg_store import can_resend, msg_status, msg_status_text
        self.sms.send_pn_msg(self.pack('9'), 'hallo', with_ack=True)
        self.run_spooler(4)
        msg = self.pool()[-1]
        self.assertEqual(msg_status(msg), 'unsent')
        self.assertEqual(msg_status_text(msg), '⚠')
        self.assertTrue(can_resend(msg))


class TestSideModel(unittest.TestCase):
    def test_unsent_row(self):
        from ax25aprs.aprs_msg_side import ReadMarks, side_rows, status_cell
        rows = side_rows([{'from': 'MD9OWN', 'addresse': 'MD1AAA', 'message_text': 'x', 'ack_state': 'unsent'}],
                         ['MD9OWN'], ReadMarks(since=0))
        self.assertEqual(rows[0]['status'], 'unsent')
        self.assertEqual(status_cell('unsent', lambda k: k), '⚠ aprs_side_st_unsent')


class TestNewMessageWindow(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.addCleanup(self.root.destroy)
        self.sent = []
        self.result = True
        ais = SimpleNamespace(send_pn_msg=lambda pack, msg, ack: self.sent.append((pack, msg, ack)) or self.result)
        # Fern-GUI S2 order 5: the window sends over the command aprs.msg_send (tests/aprs_ui_client.py)
        from aprs_ui_client import AprsUiClient, aprs_core, aprs_gui
        self.client = AprsUiClient(aprs_core(ais))
        self.aprs_root = aprs_gui(self.client, new_msg_win=None, style=None, winfo_x=lambda: 0,
                                  winfo_y=lambda: 0)
        for target in ('gui.aprs.guiAPRS_SMS.guiAPRSnewMSG.POPT_CFG.get_stat_CFG_keys',):
            p = mock.patch(target, return_value=['MD9OWN'])
            p.start()
            self.addCleanup(p.stop)
        warn = mock.patch('gui.aprs.guiAPRS_SMS.guiAPRSnewMSG.messagebox.showwarning')
        self.warn = warn.start()
        self.addCleanup(warn.stop)

    def _win(self, to_call):
        from gui.aprs.guiAPRS_SMS.guiAPRSnewMSG import NewMessageWindow
        win = NewMessageWindow(self.aprs_root)
        self.root.update()
        win._from_var.set('MD9OWN')
        win._port_var.set('0')
        win._to_call_var.set(to_call)
        win._msg_entry.insert('1.0', 'hallo')
        return win

    def test_invalid_recipient_keeps_window(self):
        win = self._win('MD1AAAAAAAAA')                 # 12 characters: no valid addressee
        win._send_message()
        self.assertTrue(win.winfo_exists())
        self.assertEqual(self.sent, [])
        self.assertEqual(self.warn.call_count, 1)
        self.assertEqual(win._msg_entry.get('1.0', 'end-1c'), 'hallo')

    def test_invalid_path_keeps_window(self):
        win = self._win('MD1AAA WIDE?')
        win._send_message()
        self.assertTrue(win.winfo_exists())
        self.assertEqual(self.sent, [])
        self.assertEqual(self.warn.call_count, 1)

    def test_not_sent_keeps_window(self):
        self.result = False
        win = self._win('MD1AAA')
        win._send_message()
        self.assertEqual(len(self.sent), 1)
        self.client.deliver(self.aprs_root)              # job_done ok False
        self.assertTrue(win.winfo_exists())
        self.assertEqual(self.warn.call_count, 1)

    def test_sent_closes(self):
        win = self._win('MD1AAA')
        win._send_message()
        self.assertEqual(len(self.sent), 1)
        pack, msg, ack = self.sent[0]
        self.assertEqual((pack['from'], pack['addresse'], msg, ack), ('MD9OWN', 'MD1AAA', 'hallo', True))
        self.assertIs(type(pack['rx_time']), datetime.datetime)      # packed for the wire, unpacked by the core
        self.assertIsNotNone(self.aprs_root.new_msg_win)            # closed when the core has sent it
        self.client.deliver(self.aprs_root)
        self.assertIsNone(self.aprs_root.new_msg_win)
        self.assertEqual(self.warn.call_count, 0)
        self.assertFalse(bool(win.winfo_exists()))


if __name__ == '__main__':
    unittest.main()
