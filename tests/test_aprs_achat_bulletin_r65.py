"""
aprs_bulletins.md 12.1 (MUSS, Plan-Protokoll-189), test B20 of §10.2, and 12.2 (KANN):

  * ACHAT refuses every bulletin, announcement and weather service addressee (BLN0-9, BLNA-Z, BLNn<group>, NWS-,
    SKY, CWA, BOM - APRS 1.0.1 ch. 14); before, ACHAT BLN1 passed validate_ax25Call and went out with a message
    number into the retry spooler. A station call still gets its message.
  * send_pn_msg never gives such an addressee a message number (every caller: ACHAT, the message window over
    aprs.msg_send / msg_reply, resend); without ack it is sent as before (the sysop's own choice).
  * the ACHAT frame: source the user's base call, destination APZPOP, path <station call>* (H-bit) and the
    chat path - clean_tx_path had removed the '*', and since N162 the digi flag took the destination of the
    pack (none: nothing went out).
Calls MD<n>xxx only; APRS-IS is never connected (fakes).
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from types import SimpleNamespace
from unittest import mock

from aprs_fakes import CfgStore, FakeHandler, aprs_cfg_patch, digi_cfg, igate_cfg, make_aprs_main
from ax25aprs.aprs_constant import is_special_addressee
from cli.cli_commands.cli_cmd_aprsChat import CliCmdAprsChat
from fnc.str_fnc import get_strTab

INVALID = get_strTab('aprs_chat_invalid_target', 0)

SPECIAL = ('BLN1', 'BLNA', 'BLN2WX', 'BLN9', 'BLNZ', 'NWS-WARN', 'SKYCHI', 'CWA001', 'BOM123')
STATIONS = ('MD2ABC', 'MD2ABC-7', 'MD3BLN')            # BLN inside a call is no bulletin


class TestAddressees(unittest.TestCase):
    def test_special(self):
        for addr in SPECIAL + tuple(a.lower() for a in SPECIAL):
            with self.subTest(addr=addr):
                self.assertTrue(is_special_addressee(addr))

    def test_stations_and_cq_are_not_special(self):
        for addr in STATIONS + ('ALL', 'QST', 'CQ', '', None):
            with self.subTest(addr=addr):
                self.assertFalse(is_special_addressee(addr))


class _Aprs(unittest.TestCase):
    def setUp(self):
        self.store = CfgStore(digi=digi_cfg(digi_ports=[]), igate=igate_cfg(igate_ports=[]))
        self.store.ais['aprs_msg_retry_max'] = 3
        self._p = aprs_cfg_patch(self.store)
        self._p.__enter__()
        self.addCleanup(self._p.__exit__, None, None, None)
        self.handler = FakeHandler(stat_calls={0: ['MD1XYZ']})
        self.main, _ = make_aprs_main(self.handler)
        self.sms = self.main.aprs_sms
        self.port = self.handler.ports[0]

    def run_spooler(self, rounds=1):
        for _ in range(rounds):
            with self.sms._spool_lock:
                for entry in self.sms._spooler_buffer.values():
                    entry['send_timer'] = 0
            self.sms._spooler_task()


class TestSendPnMsg(_Aprs):
    @staticmethod
    def pack(addr):
        return {'from': 'MD1XYZ', 'to': 'APZPOP', 'addresse': addr, 'port_id': '0', 'path': ['WIDE1-1']}

    def test_no_message_number_for_special(self):
        for addr in ('BLN1', 'BLNA', 'NWS-WARN'):
            with self.subTest(addr=addr):
                self.assertFalse(self.sms.send_pn_msg(self.pack(addr), 'Treffen', with_ack=True))
        self.assertEqual(self.sms.get_spooler_buffer(), {})
        self.run_spooler(3)
        self.assertEqual(self.port.sent, [])

    def test_counter_check_station_gets_number(self):
        self.assertTrue(self.sms.send_pn_msg(self.pack('MD2ABC'), 'hallo', with_ack=True))
        self.assertEqual(len(self.sms.get_spooler_buffer()), 1)
        self.run_spooler()
        self.assertEqual(len(self.port.sent), 1)
        self.assertRegex(self.port.sent[0]['text'].decode(), r'^:MD2ABC   :hallo\{\d+$')

    def test_without_ack_unchanged(self):
        self.assertTrue(self.sms.send_pn_msg(self.pack('BLN1'), 'Treffen'))
        self.assertEqual(self.port.sent[-1]['text'], b':BLN1     :Treffen')

    def test_marked_via_after_cleaning(self):
        pack = self.pack('MD2ABC')
        pack['path'] = ['MD9OLD*', 'WIDE2-2']
        self.sms.send_pn_msg(pack, 'x', marked_via='md1xyz-1*')
        self.assertEqual(self.port.sent[-1]['add_str'], 'APZPOP MD1XYZ-1* MD9OLD WIDE2-2')


class TestAchat(_Aprs):
    """ the real command class over the real APRS core (fakes for port and config only) """

    def setUp(self):
        super().setUp()
        self.out = {}
        conn = SimpleNamespace(my_call_str='MD1XYZ-1', to_call_str='MD2USR-3')
        self.cli_main = SimpleNamespace(
            cli_name='NODE', connection=conn, popt_handler=SimpleNamespace(get_aprs_ais=lambda: self.main),
            userDB=None, userDB_ent=None, cli_encoding=('utf-8',), cli_lang=0, parameter=[], raw_input=b'',
            state_index=0, CliMonitor=SimpleNamespace(cleanup=lambda: None), call_unproven=lambda: False,
            change_cli_state=lambda sid: setattr(self.cli_main, 'state_index', sid),
            set_parameter=lambda p: setattr(self.cli_main, 'parameter', p), get_ts_prompt=lambda: '')
        self.cmd = CliCmdAprsChat(self.cli_main)
        self._may = mock.patch('cli.cli_commands.cli_cmd_aprsChat._user_may_send', return_value=True)
        self._may.start()
        self.addCleanup(self._may.stop)

    def achat(self, target):
        self.cli_main.parameter = [target.encode(), b'0']
        return self.cmd.cmd_aprs_chat()

    def say(self, text):
        self.cli_main.raw_input = text.encode()
        return self.cmd.aprs_chat_state()

    def test_b20_bulletins_refused(self):
        for target in ('BLN1', 'BLNA', 'BLN2WX', 'SKYCHI', 'CWA001'):
            with self.subTest(target=target):
                self.assertIn(INVALID, self.achat(target))
                self.assertEqual(self.cli_main.state_index, 0)         # no chat state
        self.assertEqual(self.sms.get_spooler_buffer(), {})

    def test_b20_counter_check_station(self):
        self.assertNotIn(INVALID, self.achat('MD2ABC'))
        self.assertEqual(self.say('hallo'), '')
        self.run_spooler()
        self.assertEqual(len(self.port.sent), 1)
        frame = self.port.sent[0]
        self.assertEqual(frame['own_call'], 'MD2USR-3')                # B2 (audit N8/14): full call with SSID
        self.assertEqual(frame['add_str'], 'APZPOP MD1XYZ-1* WIDE7-7')  # 12.2: station call marked
        self.assertTrue(frame['digi'])
        self.assertRegex(frame['text'].decode(), r'^:MD2ABC   :hallo\{\d+$')

    def pool(self):
        for frm, addr, text in (('MD2ABC', 'MD2USR-3', 'mine'), ('MD2ABC', 'MD2USR', 'base'),
                                ('MD2ABC', 'MD2USR-7', 'other')):
            self.sms.aprs_msg_pool['message'].append({'from': frm, 'addresse': addr, 'message_text': text})

    def test_b2_full_and_base_call_seen_other_ssid_not(self):
        """ B2 + KOORDINATION>APRS-87: MD2USR-3 sees messages to MD2USR-3 and to MD2USR, not to MD2USR-7 """
        self.pool()
        self.assertEqual(self.cmd._own_read_calls(), ('MD2USR-3', 'MD2USR'))
        listing = self.cmd._get_recent_aprs_msgs()
        self.assertIn('mine', listing)
        self.assertIn('base', listing)
        self.assertNotIn('other', listing)
        self.cli_main.parameter = []
        listing = self.cmd.cmd_aprs_msgs()                      # //AMSGS
        self.assertIn('base', listing)
        self.assertNotIn('other', listing)

    def test_b2_aclear_full_call_only(self):
        """ //ACLEAR of MD2USR-3 clears its own messages; the base call's stay (only a login without SSID) """
        self.pool()
        self.cmd.cmd_aprs_clear()
        self.assertEqual(sorted(m['message_text'] for m in self.sms.aprs_msg_pool['message']), ['base', 'other'])

    def test_b2_login_without_ssid_clears_base(self):
        self.pool()
        self.cmd._to_call_str = 'MD2USR'
        self.assertEqual(self.cmd._own_read_calls(), ('MD2USR',))
        self.cmd.cmd_aprs_clear()
        self.assertEqual(sorted(m['message_text'] for m in self.sms.aprs_msg_pool['message']), ['mine', 'other'])

    def test_cq_without_number(self):
        self.achat('ALL')
        self.say('cq cq')
        self.assertEqual(self.sms.get_spooler_buffer(), {})
        self.assertEqual(self.port.sent[-1]['text'], b':ALL      :cq cq')
        self.assertEqual(self.port.sent[-1]['add_str'], 'APZPOP MD1XYZ-1* WIDE7-7')


if __name__ == '__main__':
    unittest.main()
