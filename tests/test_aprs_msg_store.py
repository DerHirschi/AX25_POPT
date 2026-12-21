"""APRS messages and bulletins, PRIO 32 M1 (BESTAND_APRS_MSG E1-E5, E8, T1, T2, T4): store helpers and
the receive side of APRSsms. Send behaviour stays as it is (test_aprs_send_lock). Invented calls MD<n>xxx."""
import threading
import unittest
from datetime import datetime, timedelta

import aprslib

from aprs_fakes import CfgStore, FakeHandler, aprs_cfg_patch, ax25_conf, digi_cfg, igate_cfg, make_aprs_main
from ax25aprs.aprs_dec import extract_ack
from ax25aprs.aprs_msg_store import (BLN_KEEP_DAYS_DEFAULT, MSG_KEEP_DAYS_DEFAULT, MSG_MAX_DEFAULT, bulletin_id,
                                     prune, split_msg_no, store_limits, upsert_bulletin)

T0 = datetime(2026, 6, 1, 12, 0, 0)


class TestHelpers(unittest.TestCase):

    def test_split_msg_no(self):
        self.assertEqual(split_msg_no('hi{12'), ('hi', '12', None))
        self.assertEqual(split_msg_no('hi{12}'), ('hi', '12', None))
        self.assertEqual(split_msg_no('hi{12}AB'), ('hi', '12', 'AB'))
        self.assertEqual(split_msg_no('hi{ABCDE'), ('hi', 'ABCDE', None))
        self.assertEqual(split_msg_no('a {x} b'), ('a {x} b', None, None))     # not at the end: text
        self.assertEqual(split_msg_no('hi'), ('hi', None, None))
        self.assertEqual(split_msg_no(None), ('', None, None))

    def test_extract_ack_usual_form(self):
        # E4: before, only '{12}' (with closing bracket) was found
        self.assertEqual(extract_ack('hi{12'), ('hi', '12'))
        self.assertEqual(extract_ack('hi{12}AB'), ('hi', '12'))
        self.assertEqual(extract_ack('{7'), ('', '7'))
        self.assertEqual(extract_ack('hi'), ('hi', None))

    def test_bulletin_ids_from_aprslib(self):
        for raw, bid in ((':BLN1     :x', 'BLN1'), (':BLNA     :x', 'BLNA'), (':BLN3WX   :x', 'BLN3WX')):
            with self.subTest(raw=raw):
                self.assertEqual(bulletin_id(aprslib.parse('MD1AAA>APRS:' + raw)), bid)

    def test_upsert(self):
        a = {'from': 'MD1AAA', 'format': 'bulletin', 'bid': '1', 'message_text': 'x', 'rx_time': T0}
        board, status = upsert_bulletin([], a, now=T0)
        self.assertEqual((board, status), ([a], 'new'))
        same, status = upsert_bulletin(board, dict(a), now=T0 + timedelta(hours=1))
        self.assertEqual(status, 'same')
        self.assertIs(same, board)
        self.assertEqual(board[0]['last_rx'], T0 + timedelta(hours=1))
        b = dict(a, message_text='y')
        changed, status = upsert_bulletin(board, b)
        self.assertEqual((changed, status), ([b], 'changed'))
        self.assertEqual(board, [a])                                    # the list given is not changed
        other, status = upsert_bulletin(changed, dict(a, **{'from': 'MD2BBB'}))
        self.assertEqual((len(other), status), (2, 'new'))

    def test_prune(self):
        old = {'rx_time': T0 - timedelta(days=10)}
        heard = {'rx_time': T0 - timedelta(days=10), 'last_rx': T0}
        new = {'rx_time': T0}
        no_time = {}
        self.assertEqual(prune([old, heard, new, no_time], 7, now=T0), [heard, new, no_time])
        self.assertEqual(prune([old, new], 0, now=T0), [old, new])
        self.assertEqual(prune([old, heard, new], 0, 2, now=T0), [heard, new])

    def test_store_limits(self):
        self.assertEqual(store_limits({}), (MSG_KEEP_DAYS_DEFAULT, MSG_MAX_DEFAULT, BLN_KEEP_DAYS_DEFAULT))
        self.assertEqual(store_limits({'aprs_msg_keep_days': 'x', 'aprs_msg_max': -1, 'aprs_bln_keep_days': 0}),
                         (MSG_KEEP_DAYS_DEFAULT, 0, 0))

    def test_defaults_in_config(self):
        from cfg.default_config import getNew_APRS_ais_cfg
        cfg = getNew_APRS_ais_cfg()
        self.assertEqual(store_limits(cfg), (90, 5000, 7))


class _GUI:
    def __init__(self):
        self.packs = []

    def update_aprs_msg_win(self, pack):
        self.packs.append(pack)


class TestReceive(unittest.TestCase):

    def setUp(self):
        self.store = CfgStore(digi=digi_cfg(digi_ports=[]), igate=igate_cfg(igate_ports=[]))
        self._p = aprs_cfg_patch(self.store)
        self._p.__enter__()
        self.gui = _GUI()
        self.handler = FakeHandler(gui=self.gui, stat_calls={0: ['MD9OWN']})
        self.main, _ = make_aprs_main(self.handler)
        self.sms = self.main.aprs_sms
        self.port = self.handler.ports[0]

    def tearDown(self):
        self._p.__exit__(None, None, None)

    def rx(self, info, from_call='MD1AAA'):
        self.main.aprs_ax25frame_rx(0, ax25_conf(from_call, 'APDR16', ['WIDE1-1'], info))

    def pool(self, typ):
        return self.main.get_aprs_msg_pool()[typ]

    def send_with_ack(self, text='hallo', to_call='MD1AAA'):
        pack = {'from': 'MD9OWN', 'addresse': to_call, 'port_id': 0, 'path': ['WIDE1-1']}
        self.sms.send_pn_msg(pack, text, with_ack=True)
        return pack['msgNo']

    # E1 / E5
    def test_announcement_and_group_bulletin_kept(self):
        self.rx(':BLNA     :Treffen Samstag')
        self.rx(':BLN3WX   :Sturmwarnung')
        self.rx(':BLN1     :Netz heute 20 Uhr')
        self.assertEqual([b['bln_id'] for b in self.pool('bulletin')], ['BLNA', 'BLN3WX', 'BLN1'])
        self.assertEqual([p.get('bln_id') for p in self.gui.packs], ['BLNA', 'BLN3WX', 'BLN1'])   # T4

    def test_bulletin_replaced_by_same_sender_and_id(self):
        self.rx(':BLN1     :alt')
        self.rx(':BLN1     :alt')
        self.rx(':BLN1     :neu')
        self.rx(':BLN1     :anders', from_call='MD2BBB')
        self.assertEqual([(b['from'], b['message_text']) for b in self.pool('bulletin')],
                         [('MD1AAA', 'neu'), ('MD2BBB', 'anders')])
        self.assertEqual(len(self.gui.packs), 3)                        # the repeat is not shown again

    # E2
    def test_rej_is_not_ack(self):
        msg_no = self.send_with_ack()
        self.assertIn(msg_no, self.sms.get_spooler_buffer())
        self.rx(f':MD9OWN   :rej{msg_no}')
        self.assertEqual(self.sms.get_spooler_buffer(), {})
        self.assertEqual(self.pool('message')[-1]['ack_state'], 'rej')
        self.assertEqual(self.gui.packs[-1]['ack_state'], 'rej')

    def test_ack(self):
        msg_no = self.send_with_ack()
        self.rx(f':MD9OWN   :ack{msg_no}')
        self.assertEqual(self.sms.get_spooler_buffer(), {})
        self.assertEqual(self.pool('message')[-1]['ack_state'], 'ack')

    def test_ack_from_other_station_ignored(self):
        msg_no = self.send_with_ack()
        self.rx(f':MD9OWN   :ack{msg_no}', from_call='MD2BBB')
        self.assertIn(msg_no, self.sms.get_spooler_buffer())
        self.assertNotIn('ack_state', self.pool('message')[-1])

    # E3
    def test_reply_ack_acknowledges_our_message(self):
        msg_no = self.send_with_ack()
        self.rx(f':MD9OWN   :ja gerne{{7}}{msg_no}')
        self.assertEqual(self.sms.get_spooler_buffer(), {})
        self.assertEqual(self.pool('message')[-2]['ack_state'], 'ack')
        self.assertEqual(self.pool('message')[-1]['message_text'], 'ja gerne')
        self.assertEqual(self.port.sent[-1]['text'], b':MD1AAA   :ack7')          # our ack: unchanged (M2)

    def test_reply_ack_capable_without_ack(self):
        msg_no = self.send_with_ack()
        self.rx(':MD9OWN   :ok{8}')
        self.assertIn(msg_no, self.sms.get_spooler_buffer())
        self.assertEqual(self.pool('message')[-1]['msgNo'], '8')

    # E8
    def test_message_count_limit(self):
        self.store.ais['aprs_msg_max'] = 3
        for n in range(5):
            self.rx(f':MD2BBB   :nachricht {n}')
        self.assertEqual([m['message_text'] for m in self.pool('message')],
                         ['nachricht 2', 'nachricht 3', 'nachricht 4'])

    def test_age_limit_on_load(self):
        now = datetime.now()
        pool = {
            'message': [{'from': 'MD1AAA', 'addresse': 'MD2BBB', 'message_text': 'alt', 'format': 'message',
                         'rx_time': now - timedelta(days=91)},
                        {'from': 'MD1AAA', 'addresse': 'MD2BBB', 'message_text': 'neu', 'format': 'message',
                         'rx_time': now}],
            'bulletin': [{'from': 'MD1AAA', 'bid': '1', 'format': 'bulletin', 'message_text': 'b',
                          'rx_time': now - timedelta(days=8)}]}
        with self.store.runtime.locked() as data:
            data['aprs_msg_pool'] = pool
        main, _ = make_aprs_main(FakeHandler())
        pool = main.get_aprs_msg_pool()
        self.assertEqual([m['message_text'] for m in pool['message']], ['neu'])
        self.assertEqual(pool['bulletin'], [])

    # T1
    def test_spooler_buffer_is_a_copy(self):
        msg_no = self.send_with_ack()
        buf = self.sms.get_spooler_buffer()
        buf[msg_no]['N'] = 99
        buf.clear()
        self.assertEqual(self.sms.get_spooler_buffer()[msg_no]['N'], 0)

    def test_spooler_threads(self):
        errors = []

        def reader():
            try:
                for _ in range(300):
                    for pack in self.sms.get_spooler_buffer().values():
                        pack['N']
            except Exception as ex:         # pragma: no cover
                errors.append(ex)

        def writer():
            try:
                for n in range(150):
                    self.send_with_ack(f'x{n}', to_call=f'MD{n % 9}XXX')
                    self.sms._reset_address_in_spooler({'addresse': 'MD9OWN', 'from': 'MD1XXX'})
            except Exception as ex:         # pragma: no cover
                errors.append(ex)

        threads = [threading.Thread(target=reader), threading.Thread(target=writer),
                   threading.Thread(target=self.sms.aprs_sms_tasker)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(10)
        self.assertEqual(errors, [])



class TestChatAckMark(unittest.TestCase):
    """ E2: the chat tab shows a rejected message as rejected (before: like an acknowledged one) """

    def test_marks(self):
        from types import SimpleNamespace
        from gui.aprs.guiAPRS_SMS_frame import APRSChatFrame
        spool = {'5': {'N': 1}, '6': {'N': 3}}
        frame = SimpleNamespace(_aprs_main=SimpleNamespace(get_spooler_buffer=lambda: spool))
        mark = lambda **m: APRSChatFrame._get_ack(frame, m)       # noqa: E731
        self.assertEqual(mark(msgNo='7', ack_state='rej'), '⛔')
        self.assertEqual(mark(msgNo='7', ack_state='ack'), '✔')
        self.assertEqual(mark(msgNo='5'), '⏳')
        self.assertEqual(mark(msgNo='6'), '❌')
        self.assertEqual(mark(), '')

if __name__ == '__main__':
    unittest.main()
