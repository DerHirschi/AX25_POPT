"""
PRIO 32 M5: view model of the message window (ax25aprs/aprs_msg_view.py) and the receive side extras:
copies of a message keep their way (_note_copy), our own message heard back marks the digis (_note_own_echo).
Send behaviour unchanged: acks as before, nothing extra is sent. Calls MD<n>xxx.
"""
import unittest
from datetime import datetime
from unittest import mock

from aprs_fakes import CfgStore, FakeHandler, aprs_cfg_patch, ax25_conf, digi_cfg, igate_cfg, make_aprs_main

from ax25aprs.aprs_msg_view import bubble_routes, conversations, thread


def _m(frm, to, text, ts, **kw):
    return dict({'from': frm, 'addresse': to, 'message_text': text, 'rx_time': datetime.fromtimestamp(ts),
                 'format': 'message'}, **kw)


class TestViewModel(unittest.TestCase):
    OWN = {'MD9OWN'}

    def test_conversations(self):
        msgs = [_m('MD1AAA', 'MD9OWN', 'hi', 1000), _m('MD9OWN', 'MD1AAA', 'ho', 1010, msgNo='3'),
                _m('MD2BBB', 'MD9OWN', 'x', 1020), _m('MD5XXX', 'MD4YYY', 'heard', 1030),
                _m('MD9OWN', 'MD1AAA', 'ack', 1040, is_ack=True)]
        rows = conversations(msgs, self.OWN, read_until={('MD9OWN', 'MD2BBB'): 2000})
        self.assertEqual([(r['own'], r['peer'], r['heard']) for r in rows],
                         [('MD9OWN', 'MD2BBB', False), ('MD9OWN', 'MD1AAA', False), ('MD4YYY', 'MD5XXX', True)])
        self.assertEqual((rows[1]['count'], rows[1]['new'], rows[1]['last_text']), (2, 1, 'ho'))
        self.assertEqual(rows[0]['new'], 0)                              # already read

    def test_thread_and_status(self):
        msgs = [_m('MD9OWN', 'MD1AAA', 'second', 1010, msgNo='3', ack_state='sent', tries=2),
                _m('MD1AAA', 'MD9OWN', 'first', 1000, port_id='1', via=''),
                _m('MD2BBB', 'MD9OWN', 'other', 1005)]
        bubbles = thread(msgs, 'MD9OWN', 'MD1AAA', self.OWN, spooled=['3'], max_tries=6)
        self.assertEqual([(b['dir'], b['text']) for b in bubbles], [('in', 'first'), ('out', 'second')])
        self.assertEqual(bubbles[1]['status'], 'sent')
        self.assertIn('2/6', bubbles[1]['status_text'])
        self.assertEqual(bubbles[0]['status_text'], '')

    def test_routes_with_copies_and_heard(self):
        rx = _m('MD1AAA', 'MD9OWN', 'hi', 1000, path=['MD2DIG*', 'WIDE1*'], port_id='1',
                copies=[{'path': ['MD2DIG*', 'qAR', 'MD3IG'], 'via': 'MD3IG', 'port_id': 'I-NET'}])
        routes = bubble_routes(rx, self.OWN)
        self.assertEqual(len(routes), 2)
        self.assertEqual([h['kind'] for h in routes[1]], ['sender', 'digi', 'igate', 'aprs-is', 'own'])
        tx = _m('MD9OWN', 'MD1AAA', 'ho', 1010, path=['WIDE1-1', 'WIDE2-1'], port_id='1', heard=['WIDE1'])
        route = bubble_routes(tx, self.OWN)[0]
        self.assertEqual([(h['call'], h['used']) for h in route],
                         [('MD9OWN', True), ('WIDE1-1', False), ('WIDE2-1', False), ('MD1AAA', False)])


class TestReceiveExtras(unittest.TestCase):
    def setUp(self):
        self.store = CfgStore(digi=digi_cfg(digi_ports=[]), igate=igate_cfg(igate_ports=[]))
        self._p = aprs_cfg_patch(self.store)
        self._p.__enter__()
        self.handler = FakeHandler()
        self.main, _ = make_aprs_main(self.handler)
        self.port = self.handler.ports[0]
        self.t = 100000.0

    def tearDown(self):
        self._p.__exit__(None, None, None)

    def rx(self, info, path=('WIDE1-1',), from_call='MD1AAA', dt=0):
        self.t += dt
        with mock.patch('ax25aprs.aprs_sms.time.time', return_value=self.t):
            self.main.aprs_ax25frame_rx(0, ax25_conf(from_call, 'APDR16', list(path), info))

    def pool(self):
        return self.main.get_aprs_msg_pool()['message']

    def test_copy_keeps_its_way_acks_unchanged(self):
        self.rx(':MD9OWN   :hi{12')
        self.rx(':MD9OWN   :hi{12', path=('MD3CCC*', 'WIDE2-1'), dt=5)
        self.rx(':MD9OWN   :hi{12', path=('MD3CCC*', 'WIDE2-1'), dt=5)        # same way again: not twice
        self.assertEqual(len(self.pool()), 1)
        self.assertEqual([c['path'] for c in self.pool()[0]['copies']], [['MD3CCC*', 'WIDE2-1']])
        self.assertEqual([s['text'] for s in self.port.sent], [b':MD1AAA   :ack12'] * 3)   # as before

    def test_own_echo_marks_digi_not_stored(self):
        aprs_sms = self.main.aprs_sms
        aprs_sms.send_pn_msg({'from': 'MD9OWN', 'addresse': 'MD1AAA', 'path': ['WIDE1-1'], 'port_id': '0'},
                             'hallo', with_ack=False)
        sent_before = len(self.port.sent)
        self.assertEqual(len(self.pool()), 1)
        self.rx(':MD1AAA   :hallo', path=('MD2DIG*', 'WIDE1*'), from_call='MD9OWN', dt=2)
        self.assertEqual(len(self.pool()), 1)                                # not stored a second time
        self.assertEqual(self.pool()[0]['heard'], ['MD2DIG', 'WIDE1'])
        self.assertEqual(len(self.port.sent), sent_before)                    # nothing sent because of it


if __name__ == '__main__':
    unittest.main()
