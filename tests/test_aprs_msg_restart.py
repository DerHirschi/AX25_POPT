"""
Fehlerjagd r42 (message retry and ack over a restart). The spooler lives in memory only.

    - a message still waiting at the end ('sent' / 'queued') kept its hourglass for ever after a restart,
      counted as open and could not be sent again; now: 'timeout' (a try went out) / 'unsent' (none went out)
    - nothing is sent at the start (no retry after a restart: send behaviour unchanged)
    - an ack that comes in after the restart still sets 'ack'
    - the message number counter goes on after the restart (no number used twice)
Example calls MD<n>xxx only; APRS-IS is never connected (fakes).
"""
import unittest

from aprs_fakes import CfgStore, FakeHandler, aprs_cfg_patch, ax25_conf, digi_cfg, igate_cfg, make_aprs_main
from ax25aprs.aprs_msg_store import can_resend


class TestRestart(unittest.TestCase):
    def setUp(self):
        self.store = CfgStore(digi=digi_cfg(digi_ports=[]), igate=igate_cfg(igate_ports=[]))
        self._p = aprs_cfg_patch(self.store)
        self._p.__enter__()
        self.addCleanup(self._p.__exit__, None, None, None)

    def start(self):
        handler = FakeHandler(stat_calls={0: ['MD9OWN']})
        main, _ = make_aprs_main(handler)
        return main, handler

    @staticmethod
    def pack(dest, port_id='0'):
        return {'from': 'MD9OWN', 'to': 'APZPOP', 'addresse': dest, 'port_id': port_id, 'path': ['WIDE1-1']}

    @staticmethod
    def mine(main):
        return {m['addresse']: m for m in main.get_aprs_msg_pool()['message'] if m.get('from') == 'MD9OWN'}

    def test_open_messages_given_up_and_ack_still_counts(self):
        main, _handler = self.start()
        sms = main.aprs_sms
        sms.send_pn_msg(self.pack('MD1AAA'), 'hello', with_ack=True)
        sms.send_pn_msg(self.pack('MD2BBB', port_id='9'), 'no port', with_ack=True)    # never goes out
        sms._spooler_task()
        before = self.mine(main)
        self.assertEqual((before['MD1AAA']['ack_state'], before['MD2BBB']['ack_state']), ('sent', 'queued'))
        first_no = before['MD1AAA']['msgNo']
        self.assertTrue(sms.save_runtime())

        main2, handler2 = self.start()                      # restart: same runtime store
        after = self.mine(main2)
        self.assertEqual(after['MD1AAA']['ack_state'], 'timeout')
        self.assertEqual(after['MD2BBB']['ack_state'], 'unsent')
        self.assertTrue(can_resend(after['MD1AAA']))
        self.assertEqual(main2.aprs_sms.msg_open_count(), 0)
        main2.aprs_sms._spooler_task()
        self.assertEqual(handler2.ports[0].sent, [])          # nothing is sent because of the restart

        # the ack of the first message comes in late, after the restart
        main2.aprs_ax25frame_rx(0, ax25_conf('MD1AAA', 'APZPOP', [], f':MD9OWN   :ack{first_no}'))
        self.assertEqual(self.mine(main2)['MD1AAA']['ack_state'], 'ack')

        # numbering goes on
        main2.aprs_sms.send_pn_msg(self.pack('MD3CCC'), 'next', with_ack=True)
        used = {before['MD1AAA']['msgNo'], before['MD2BBB']['msgNo']}
        self.assertNotIn(self.mine(main2)['MD3CCC']['msgNo'], used)

    def test_final_states_untouched(self):
        main, _ = self.start()
        pool = main.get_aprs_msg_pool()['message']
        for n, state in enumerate(('ack', 'rej', 'timeout', 'unsent', 'resent')):
            pool.append({'from': 'MD9OWN', 'addresse': f'MD{n + 1}AAA', 'msgNo': str(n), 'ack_state': state,
                         'message_text': 'x', 'rx_time': None})
        pool.append({'from': 'MD9OWN', 'addresse': 'MD7AAA', 'message_text': 'no ack', 'rx_time': None})
        main.aprs_sms.save_runtime()
        main2, _ = self.start()
        states = {m['addresse']: m.get('ack_state') for m in main2.get_aprs_msg_pool()['message']}
        self.assertEqual(states, {'MD1AAA': 'ack', 'MD2AAA': 'rej', 'MD3AAA': 'timeout', 'MD4AAA': 'unsent',
                                  'MD5AAA': 'resent', 'MD7AAA': None})


if __name__ == '__main__':
    unittest.main()
