"""Characterisation of what the APRS core TRANSMITS today (digi, IGate, messages, tracer).

These tests pin the current send behaviour byte for byte, including known deviations from the
APRS specs (report DEV-APRS BERICHT_APRS_ANALYSE.md, R1-R6, F1). Round A1 must not change any of
them; rounds that change sending on purpose (A2 digi, A3 IGate, A8 messages) update these tests
together with the user's decision.
"""
import logging
import unittest
from unittest import mock

import aprslib

from aprs_fakes import (CfgStore, FakeHandler, FakeIS, aprs_cfg_patch, ax25_conf, digi_cfg, igate_cfg,
                        make_aprs_main)

POS = '!5130.00N/00730.00E-test'


class _Base(unittest.TestCase):
    digi = dict(digi_ports=[0])
    igate = dict(igate_ports=[])

    def setUp(self):
        self.store = CfgStore(digi=digi_cfg(**self.digi), igate=igate_cfg(**self.igate))
        self._p = aprs_cfg_patch(self.store)
        self._p.__enter__()
        self.handler = FakeHandler(stat_calls={0: ['MD9OWN']})
        self.main, _ = make_aprs_main(self.handler)
        self.port = self.handler.ports[0]

    def tearDown(self):
        self._p.__exit__(None, None, None)

    def rx(self, from_call, to_call, path, info, port_id=0):
        self.main.aprs_ax25frame_rx(port_id, ax25_conf(from_call, to_call, path, info))

    def sent(self):
        return [(s['own_call'], s['add_str'], s['text'], s['digi']) for s in self.port.sent]


class TestDigiSendLock(_Base):

    def test_wide2_2(self):
        # R1: destination is replaced by APZPOP (A2)
        self.rx('MD1AAA', 'APDR16', ['WIDE2-2'], POS)
        self.assertEqual(self.sent(), [('MD1AAA', 'APDR16 MD9DIG* WIDE2-1', POS.encode(), True)])

    def test_fillin_wide1_1_direct(self):
        self.rx('MD1AAA', 'APDR16', ['WIDE1-1', 'WIDE2-1'], POS)
        self.assertEqual(self.sent(), [('MD1AAA', 'APDR16 MD9DIG* WIDE2-1', POS.encode(), True)])

    def test_after_used_digi(self):
        self.rx('MD1AAA', 'APDR16', ['MD3CCC*', 'WIDE2-1'], POS)
        self.assertEqual(self.sent(), [('MD1AAA', 'APDR16 MD3CCC* MD9DIG*', POS.encode(), True)])

    def test_wide7_7_hop_limit(self):
        # R4: default fill-in + trace_all digipeats any WIDEn-N (A2); R80 (user decision 29.12.): at most
        # digi_max_hops (default 2) hops in total, WIDE7-7 goes on as WIDE2-1 (doc/protokolle/aprs_digi_hops.md)
        self.rx('MD1AAA', 'APDR16', ['WIDE7-7'], POS)
        self.assertEqual(self.sent()[0][1], 'APDR16 MD9DIG* WIDE2-1')

    def test_unused_explicit_digi_not_jumped_over(self):
        # digipeater.md 5.2 (CORE-337 DG83-4, replaces R3): only the first element without H counts - an
        # unrepeated foreign digi in front is not jumped over (before: 'MD2BBB MD9DIG*', H behind an unrepeated call)
        self.rx('MD1AAA', 'APDR16', ['MD2BBB', 'WIDE2-1'], POS)
        self.assertEqual(self.port.sent, [])

    def test_dupe_same_path_blocked_other_path_blocked(self):
        # R2 / A2 (Fehlerjagd r42, user decision): the dupe key is source, destination and info, path ignored
        self.rx('MD1AAA', 'APRS', ['MD3CCC*', 'WIDE2-1'], '>dup')
        self.rx('MD1AAA', 'APRS', ['MD3CCC*', 'WIDE2-1'], '>dup')
        self.rx('MD1AAA', 'APRS', ['MD4DDD*', 'WIDE2-1'], '>dup')
        self.assertEqual(len(self.port.sent), 1)

    def test_own_station_not_digipeated(self):
        self.rx('MD9OWN', 'APDR16', ['WIDE2-2'], POS)
        self.assertEqual(self.port.sent, [])

    def test_port_not_in_digi_ports(self):
        self.handler.ports[1] = self.handler.ports[0]
        self.rx('MD1AAA', 'APDR16', ['WIDE2-2'], POS, port_id=1)
        self.assertEqual(self.port.sent, [])

    def test_mycall_in_path_not_digipeated(self):
        # our call repeated (H set): loop / own copy, never again (digipeater.md 5.5)
        self.rx('MD1AAA', 'APDR16', ['MD9DIG*', 'WIDE2-1'], POS)
        self.assertEqual(self.port.sent, [])

    def test_mycall_explicit_next_digipeated(self):
        # digipeater.md 5.7 (CORE-337 DG83-7, decided): our call as the next element is repeated, the rest stays
        self.rx('MD1AAA', 'APDR16', ['MD9DIG', 'WIDE2-1'], POS)
        self.assertEqual(self.sent()[0][1], 'APDR16 MD9DIG* WIDE2-1')


class TestDigiFillInOnly(_Base):
    digi = dict(digi_ports=[0], digi_trace_all=False)

    def test_wide2_not_digipeated(self):
        self.rx('MD1AAA', 'APDR16', ['WIDE2-2'], POS)
        self.assertEqual(self.port.sent, [])

    def test_wide1_1_digipeated(self):
        self.rx('MD1AAA', 'APDR16', ['WIDE1-1'], POS)
        self.assertEqual(self.sent()[0][1], 'APDR16 MD9DIG*')


class TestIGateSendLock(_Base):
    digi = dict(digi_ports=[])
    igate = dict(igate_ports=[0])

    def setUp(self):
        super().setUp()
        self.ais = FakeIS()
        self.main._ais = self.ais

    def test_rf_to_is_digipeated_packet(self):
        self.rx('MD1AAA', 'APDR16', ['MD3CCC*', 'WIDE2-1'], POS)
        self.assertEqual(self.ais.lines, [f'MD1AAA>APDR16,MD3CCC*,WIDE2-1,qAR,MD9DIG:{POS}'])

    def test_rf_to_is_direct_heard_gated(self):
        # user decision N59 (before: F1/A3 not gated): heard directly -> to APRS-IS like every IGate
        self.rx('MD1AAA', 'APDR16', ['WIDE1-1', 'WIDE2-1'], POS)
        self.assertEqual(self.ais.lines, [f'MD1AAA>APDR16,WIDE1-1,WIDE2-1,qAR,MD9DIG:{POS}'])
        self.assertEqual(self.port.sent, [])

    def test_rf_to_is_nogate(self):
        self.rx('MD1AAA', 'APDR16', ['MD3CCC*', 'NOGATE'], POS)
        self.assertEqual(self.ais.lines, [])

    def test_rf_to_is_rate_limit(self):
        for n in range(35):
            self.rx('MD1AAA', 'APDR16', ['MD3CCC*'], f'>status {n}')
        self.assertEqual(len(self.ais.lines), 30)     # APRS_IGATE_RATE_LIMIT (R80: 31 got through before)

    def test_is_to_rf_locked(self):
        # IS -> RF is locked until A3 (user decision N8 / question 5): no send attempt at all,
        # even with a frame that the port would accept
        self.rx('MD1AAA', 'APDR16', ['WIDE1-1'], POS)
        pack = aprslib.parse('MD5ZZZ>APRS,TCPIP*,qAC,T2TEST::MD1AAA   :hallo{7')
        pack['raw_message_text'] = ':MD1AAA   :hallo{7'
        self.main.callback(pack)
        self.assertEqual(self.port.sent + self.port.refused, [])

    def test_is_to_rf_lock_logged(self):
        from log_capture import LogCapture
        with LogCapture() as logs:
            self.main._i_gate.reinit()
        self.assertEqual(len([m for m in logs.messages(logging.WARNING) if 'IS→RF' in m]), 1)

    def test_is_to_rf_sends_nothing_unlocked(self):
        # R5 (behaviour behind the lock): the decision says "gate", but the packet has no
        # raw_message_text -> the port refuses the frame, nothing on air
        self.rx('MD1AAA', 'APDR16', ['WIDE1-1'], POS)
        pack = aprslib.parse('MD5ZZZ>APRS,TCPIP*,qAC,T2TEST::MD1AAA   :hallo{7')
        with mock.patch('ax25aprs.aprs_constant.APRS_IGATE_IS_TO_RF_ALLOWED', True):
            self.main.callback(pack)
        self.assertEqual(self.port.sent, [])
        self.assertEqual(len(self.port.refused), 1)
        self.assertEqual(self.port.refused[0]['own_call'], 'MD5ZZZ')

    def test_is_to_rf_off(self):
        self.store.igate['igate_is_to_rf'] = False
        self.main._i_gate.reinit()
        self.rx('MD1AAA', 'APDR16', ['WIDE1-1'], POS)
        self.main.callback(aprslib.parse('MD5ZZZ>APRS,TCPIP*,qAC,T2TEST::MD1AAA   :hallo{7'))
        self.assertEqual(self.port.sent + self.port.refused, [])


class TestMessageSendLock(_Base):
    digi = dict(digi_ports=[])

    def _answer_pack(self):
        return {'addresse': 'MD1AAA', 'from': 'MD9OWN', 'path': ['WIDE1-1'], 'port_id': '0'}

    def test_without_ack_sent_once(self):
        self.main.send_aprs_text_msg(self._answer_pack(), 'hallo', with_ack=False)
        self.assertEqual(self.sent(), [('MD9OWN', 'APZPOP WIDE1-1', b':MD1AAA   :hallo', False)])

    def tick(self, t):
        with mock.patch('ax25aprs.aprs_sms.time.time', return_value=t):
            self.main.aprs_sms.aprs_sms_tasker()
        return len(self.port.sent)

    def test_with_ack_spooler_q2_schema(self):
        # PRIO 32 M2, user decision Q2 (before: 3 tries every 60 s, then the entry stayed for ever):
        # tries after 30, 60, 120, 240, 480 s, at most 6, given up after the wait of the last try
        self.main.send_aprs_text_msg(self._answer_pack(), 'hallo', with_ack=True)
        self.assertEqual(self.port.sent, [])
        t0 = 1000
        tries = [0, 30, 90, 210, 450, 930]
        sends = [(self.tick(t0 + t - 1) if t else 0, self.tick(t0 + t)) for t in tries]
        self.assertEqual(sends, [(0, 1), (1, 2), (2, 3), (3, 4), (4, 5), (5, 6)])
        self.assertEqual(self.sent()[0], ('MD9OWN', 'APZPOP WIDE1-1', b':MD1AAA   :hallo{0', False))
        self.assertEqual(len(set(self.sent())), 1)                    # the same frame every time
        self.assertEqual(self.tick(t0 + 1409), 6)
        self.assertIn('0', self.main.get_spooler_buffer())
        self.assertEqual(self.tick(t0 + 1410), 6)                     # given up, nothing sent
        self.assertEqual(self.main.get_spooler_buffer(), {})
        self.assertEqual(self.main.get_aprs_msg_pool()['message'][-1]['ack_state'], 'timeout')

    def test_given_up_message_frees_the_address(self):
        # before, the next message to the same station waited for ever behind the given up one
        self.main.send_aprs_text_msg(self._answer_pack(), 'eins', with_ack=True)
        self.main.send_aprs_text_msg(self._answer_pack(), 'zwei', with_ack=True)
        for t in (0, 30, 90, 210, 450, 930):
            self.tick(1000 + t)
        self.assertEqual([s[2] for s in self.sent()], [b':MD1AAA   :eins{0'] * 6)
        self.assertEqual(self.tick(1000 + 1410), 7)
        self.assertEqual(self.sent()[-1][2], b':MD1AAA   :zwei{1')

    def test_retry_schema_from_config(self):
        self.store.ais.update(aprs_msg_retry_first=10, aprs_msg_retry_cap=15, aprs_msg_retry_max=3)
        self.main.send_aprs_text_msg(self._answer_pack(), 'hallo', with_ack=True)
        self.assertEqual([self.tick(1000 + t) for t in (0, 9, 10, 24, 25, 39, 40)], [1, 1, 2, 2, 3, 3, 3])
        self.assertEqual(self.main.get_spooler_buffer(), {})

    def test_ack_for_received_message(self):
        # PRIO 32 M2, user decision Q3: our default path, not the reversed receive path (before: 'MD3CCC')
        self.rx('MD1AAA', 'APDR16', ['MD3CCC*', 'WIDE2-1'], ':MD9OWN   :hi{12')
        self.assertEqual(self.sent(), [('MD9OWN', 'APZPOP WIDE1-1 WIDE2-1', b':MD1AAA   :ack12', False)])

    def test_ack_for_each_copy(self):
        self.rx('MD1AAA', 'APDR16', ['WIDE1-1'], ':MD9OWN   :hi{12')
        self.rx('MD1AAA', 'APDR16', ['MD3CCC*', 'WIDE2-1'], ':MD9OWN   :hi{12')
        self.assertEqual([s[1:3] for s in self.sent()], [('APZPOP WIDE1-1 WIDE2-1', b':MD1AAA   :ack12')] * 2)

    def test_ack_path_from_config(self):
        self.store.ais.update(aprs_msg_path='WIDE2-2', aprs_msg_port_paths={0: ''})
        self.rx('MD1AAA', 'APDR16', ['WIDE1-1'], ':MD9OWN   :hi{12')
        self.assertEqual(self.sent(), [('MD9OWN', 'APZPOP', b':MD1AAA   :ack12', False)])   # port 0: direct
        self.store.ais.update(aprs_msg_port_paths={})
        self.rx('MD1AAA', 'APDR16', ['WIDE1-1'], ':MD9OWN   :hi{13')
        self.assertEqual(self.sent()[-1][1], 'APZPOP WIDE2-2')

    def test_incoming_ack_clears_spooler(self):
        self.main.send_aprs_text_msg(self._answer_pack(), 'hallo', with_ack=True)
        with mock.patch('ax25aprs.aprs_sms.time.time', return_value=1000):
            self.main.aprs_sms.aprs_sms_tasker()
        self.rx('MD1AAA', 'APDR16', ['WIDE1-1'], ':MD9OWN   :ack0')
        with mock.patch('ax25aprs.aprs_sms.time.time', return_value=2000):
            self.main.aprs_sms.aprs_sms_tasker()
        self.assertEqual(len(self.port.sent), 1)
        self.assertEqual(self.main.get_spooler_buffer(), {})



class TestMessageStatus(_Base):
    """ PRIO 32 M2 rest: status per message and Neu-Senden (user decision Q2: given up -> resend by button) """
    digi = dict(digi_ports=[])

    def _answer_pack(self):
        return {'addresse': 'MD1AAA', 'from': 'MD9OWN', 'path': ['WIDE1-1'], 'port_id': '0'}

    def tick(self, t):
        with mock.patch('ax25aprs.aprs_sms.time.time', return_value=t):
            self.main.aprs_sms.aprs_sms_tasker()
        return len(self.port.sent)

    def last(self):
        return self.main.get_aprs_msg_pool()['message'][-1]

    def give_up(self, t0=1000):
        for t in (0, 30, 90, 210, 450, 930, 1410):
            self.tick(t0 + t)

    def test_states_while_sending(self):
        from ax25aprs.aprs_msg_store import msg_status, msg_status_text
        self.main.send_aprs_text_msg(self._answer_pack(), 'ohne', with_ack=False)
        self.assertEqual(msg_status(self.last()), 'noack')
        self.main.send_aprs_text_msg(self._answer_pack(), 'hallo', with_ack=True)
        self.assertEqual((self.last()['ack_state'], self.last()['tries']), ('queued', 0))
        self.tick(1000)
        self.tick(1030)
        self.assertEqual((self.last()['ack_state'], self.last()['tries']), ('sent', 2))
        self.assertEqual(msg_status_text(self.last(), max_tries=6), '⏳ 2/6')
        self.rx('MD1AAA', 'APDR16', ['WIDE1-1'], ':MD9OWN   :ack0')
        self.assertEqual((self.last()['ack_state'], self.last()['tries']), ('ack', 2))

    def test_rej_state(self):
        self.main.send_aprs_text_msg(self._answer_pack(), 'hallo', with_ack=True)
        self.tick(1000)
        self.rx('MD1AAA', 'APDR16', ['WIDE1-1'], ':MD9OWN   :rej0')
        self.assertEqual(self.last()['ack_state'], 'rej')
        self.assertEqual(self.main.get_spooler_buffer(), {})

    def test_resend_after_give_up(self):
        self.main.send_aprs_text_msg(self._answer_pack(), 'hallo', with_ack=True)
        self.give_up()
        self.assertEqual((self.last()['ack_state'], self.last()['tries']), ('timeout', 6))
        self.assertTrue(self.main.aprs_sms.resend_msg('MD9OWN', 'MD1AAA', '0'))
        pool = self.main.get_aprs_msg_pool()['message']
        self.assertEqual([(m['msgNo'], m['ack_state']) for m in pool], [('0', 'resent'), ('1', 'queued')])
        self.assertEqual(pool[0]['resent_as'], '1')
        self.assertEqual(self.tick(5000), 7)                          # new number, same text, port and path
        self.assertEqual(self.sent()[-1], ('MD9OWN', 'APZPOP WIDE1-1', b':MD1AAA   :hallo{1', False))
        self.assertEqual(self.main.get_spooler_buffer()['1']['N'], 1)

    def test_resend_only_rej_or_timeout_and_only_once(self):
        self.main.send_aprs_text_msg(self._answer_pack(), 'hallo', with_ack=True)
        self.assertFalse(self.main.aprs_sms.resend_msg('MD9OWN', 'MD1AAA', '0'))          # still queued
        self.tick(1000)
        self.rx('MD1AAA', 'APDR16', ['WIDE1-1'], ':MD9OWN   :ack0')
        self.assertFalse(self.main.aprs_sms.resend_msg('MD9OWN', 'MD1AAA', '0'))          # acked
        self.main.send_aprs_text_msg(self._answer_pack(), 'zwei', with_ack=True)
        self.tick(2000)
        self.rx('MD1AAA', 'APDR16', ['WIDE1-1'], ':MD9OWN   :rej1')
        self.assertTrue(self.main.aprs_sms.resend_msg('MD9OWN', 'MD1AAA', '1'))
        self.assertFalse(self.main.aprs_sms.resend_msg('MD9OWN', 'MD1AAA', '1'))          # already resent
        self.assertFalse(self.main.aprs_sms.resend_msg('MD9OWN', 'MD2BBB', '1'))          # other station
        self.assertFalse(self.main.aprs_sms.resend_msg('MD9OWN', 'MD1AAA', '99'))
        self.assertEqual(sorted(self.main.get_spooler_buffer()), ['2'])

    def test_nothing_is_resent_by_itself(self):
        self.main.send_aprs_text_msg(self._answer_pack(), 'hallo', with_ack=True)
        self.give_up()
        n = len(self.port.sent)
        for t in range(3000, 20000, 500):
            self.tick(t)
        self.assertEqual(len(self.port.sent), n)


class TestTracerSendLock(_Base):
    digi = dict(digi_ports=[])

    def test_tracer_beacon(self):
        self.store.ais.update(be_tracer_station='MD9OWN', be_tracer_port=0, be_tracer_wide=1,
                              ais_lat=51.5, ais_lon=7.5)
        self.main._aprs_tracer.reinit()
        with mock.patch('ax25aprs.aprs_tracer.time.time', return_value=1234.5):
            self.main.tracer_sendit()
        self.assertEqual(len(self.port.sent), 1)
        own, add, text, digi = self.sent()[0]
        self.assertEqual((own, add, digi), ('MD9OWN', 'APZPOP WIDE1-1', False))
        self.assertTrue(text.startswith(b'='))
        self.assertTrue(text.endswith(b'%PoPT-Tracer ##1234.5#'))

    def test_tracer_station_not_on_port(self):
        self.store.ais.update(be_tracer_station='MD9XXX', be_tracer_port=0)
        self.main._aprs_tracer.reinit()
        self.main.tracer_sendit()
        self.assertEqual(self.port.sent, [])



class TestMessageTxPath(_Base):
    """ PRIO 32 S3: no '*' (H-bit), no TCPIP/TCPXX, no q-construct + IGate call in a path we send """
    digi = dict(digi_ports=[])

    def test_clean_tx_path(self):
        from ax25aprs.aprs_sms import clean_tx_path
        self.assertEqual(clean_tx_path(['MD1DIG*', 'WIDE2-1*', 'WIDE2-1']), ['MD1DIG', 'WIDE2-1', 'WIDE2-1'])
        self.assertEqual(clean_tx_path(['MD1DIG*', 'qAR', 'MD7IG', 'MD2DIG']), ['MD1DIG', 'MD2DIG'])
        self.assertEqual(clean_tx_path(['TCPIP*', 'qAC', 'T2TEST']), [])
        self.assertEqual(clean_tx_path(['TCPXX*']), [])
        self.assertEqual(clean_tx_path([' ', '', None]), [])
        self.assertEqual(clean_tx_path(None), [])
        self.assertEqual(clean_tx_path(['WIDE1-1', 'NOGATE']), ['WIDE1-1', 'NOGATE'])

    def test_send_pn_msg_path_without_hbit(self):
        # as the monitor's chat tab sends: path of a received message, '*' included
        pack = {'from': 'MD9OWN', 'addresse': 'MD1AAA', 'port_id': '0', 'path': ['MD3CCC*', 'WIDE2-1*']}
        self.main.aprs_sms.send_pn_msg(pack, 'hallo', with_ack=False)
        self.assertEqual(self.sent(), [('MD9OWN', 'APZPOP MD3CCC WIDE2-1', b':MD1AAA   :hallo', False)])

    def test_ack_path_without_igate_parts(self):
        # Q3: the ack no longer takes anything from the receive path
        self.rx('MD1AAA', 'APDR16', ['MD3CCC*', 'qAR', 'MD7IG'], ':MD9OWN   :hi{12')
        self.assertEqual(self.sent(), [('MD9OWN', 'APZPOP WIDE1-1 WIDE2-1', b':MD1AAA   :ack12', False)])



class TestReplyAckSend(_Base):
    """ PRIO 32 Q4 (APRS 1.1 replyacks.txt): reply-acks only to stations that use them themselves;
    option 'aprs_msg_reply_ack', on by default (user decision); switched off nothing changes on air """
    digi = dict(digi_ports=[])

    def tick(self, t=1000):
        with mock.patch('ax25aprs.aprs_sms.time.time', return_value=t):
            self.main.aprs_sms.aprs_sms_tasker()

    def send(self):
        self.main.send_aprs_text_msg({'addresse': 'MD1AAA', 'from': 'MD9OWN', 'path': [], 'port_id': '0'},
                                     'hallo', with_ack=True)
        self.tick()
        return self.sent()[-1][2]

    def test_default_on(self):
        from ax25aprs.aprs_msg_store import reply_ack_on
        from cfg.default_config import getNew_APRS_ais_cfg
        self.assertTrue(reply_ack_on(getNew_APRS_ais_cfg()))
        self.assertTrue(reply_ack_on({}))

    def test_off_unchanged(self):
        self.store.ais['aprs_msg_reply_ack'] = False
        self.rx('MD1AAA', 'APDR16', ['WIDE1-1'], ':MD9OWN   :hi{12}AB')
        self.assertEqual(self.sent()[-1][2], b':MD1AAA   :ack12')
        self.assertEqual(self.send(), b':MD1AAA   :hallo{0')

    def test_on_to_station_with_reply_acks(self):
        self.store.ais['aprs_msg_reply_ack'] = True
        self.rx('MD1AAA', 'APDR16', ['WIDE1-1'], ':MD9OWN   :hi{12}AB')
        self.assertEqual(self.sent()[-1][2], b':MD1AAA   :ack12}AB')          # #4: exact copy
        self.assertEqual(self.send(), b':MD1AAA   :hallo{0}12')              # #1/#5: newest number of the station
        self.rx('MD1AAA', 'APDR16', ['WIDE1-1'], ':MD9OWN   :noch was{13}')
        self.assertEqual(self.sent()[-1][2], b':MD1AAA   :ack13}')
        self.tick(1030)                                                       # retry: AA taken at sending
        self.assertEqual(self.sent()[-1][2], b':MD1AAA   :hallo{0}13')

    def test_on_to_station_without_reply_acks(self):
        self.store.ais['aprs_msg_reply_ack'] = True
        self.rx('MD1AAA', 'APDR16', ['WIDE1-1'], ':MD9OWN   :hi{12')
        self.assertEqual(self.sent()[-1][2], b':MD1AAA   :ack12')
        self.assertEqual(self.send(), b':MD1AAA   :hallo{0')
        from ax25aprs.aprs_msg_store import reply_ack_field
        self.assertEqual(reply_ack_field('MD1AAA>APRS::MD9OWN   :hi{12}AB\r\n'), '12}AB')
        self.assertIsNone(reply_ack_field('MD1AAA>APRS::MD9OWN   :hi{12'))


class TestChatPathChoice(unittest.TestCase):
    """ PRIO 32 S1: the chat tab offers a fixed, ordered list - no WIDE3-3..WIDE7-7, no random default """

    def setUp(self):
        import tkinter as tk
        from types import SimpleNamespace
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:      # pragma: no cover
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        msgs = [{'from': 'MD1AAA', 'addresse': 'MD9OWN', 'path': ['MD3CCC*', 'qAR', 'MD7IG'], 'message_text': 'x'}]
        self.ais = SimpleNamespace(get_aprs_msg_pool=lambda: {'message': msgs, 'bulletin': []},
                                   get_pn_msg_for_call=lambda call: msgs, get_spooler_buffer=lambda: {}, sent=[])
        self.ais.send_pn_msg = lambda pack, msg, ack: self.ais.sent.append(dict(pack))
        # Fern-GUI S2 order 5: the chat tab reaches the core over the facade (tests/aprs_ui_client.py)
        from aprs_ui_client import AprsUiClient, aprs_core, aprs_gui
        self.client = AprsUiClient(aprs_core(self.ais))
        self.gui = aprs_gui(self.client)
        mon = SimpleNamespace(_root_cl=self.gui)
        from gui.aprs.guiAPRS_SMS_frame import APRSChatFrame
        self.frame = APRSChatFrame(self.root, mon)

    def tearDown(self):
        import gc
        self.root.destroy()
        self.root = self.frame = None
        gc.collect()

    def test_presets_and_default(self):
        from gui.aprs.guiAPRS_SMS_frame import TX_PATH_PRESETS
        self.assertEqual(self.frame.path_var.get(), 'WIDE1-1>WIDE2-1')
        self.frame._current_call = 'MD1AAA'
        for _ in range(5):                                      # same result every time
            self.frame._update_paths()
            values = list(self.frame.path_combo['values'])
            self.assertEqual(values, list(TX_PATH_PRESETS) + ['MD3CCC'])
            self.assertEqual(self.frame.path_var.get(), 'WIDE1-1>WIDE2-1')
        self.assertFalse([v for v in values if v.startswith(('WIDE3', 'WIDE4', 'WIDE5', 'WIDE6', 'WIDE7'))])
        self.frame.path_var.set('MD3CCC')                       # user choice is kept
        self.frame._update_paths()
        self.assertEqual(self.frame.path_var.get(), 'MD3CCC')
        self.assertIn(('aprs.msg_for_call', {'call': 'MD1AAA'}), self.client.queries)

    def test_send_over_the_facade(self):
        """ Fern-GUI S2 order 5: the chat tab sends with the command aprs.msg_send (the core's send_pn_msg) """
        self.frame._current_call = 'MD1AAA'
        self.frame.mycall_var.set('MD9OWN')
        self.frame.port_var.set('1')
        self.frame.path_var.set('WIDE1-1>WIDE2-1')
        self.frame.entry.insert(0, 'hallo')
        self.frame._send()
        self.assertEqual(self.ais.sent, [{'from': 'MD9OWN', 'addresse': 'MD1AAA', 'port_id': '1',
                                          'path': ['WIDE1-1', 'WIDE2-1']}])
        self.assertEqual([c[0] for c in self.client.calls], ['aprs.msg_send'])
        self.assertEqual(self.frame.entry.get(), '')


if __name__ == '__main__':
    unittest.main()
