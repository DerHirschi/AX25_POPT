"""
    Statistics counters for the area aprs_traffic (DEV-Statistik, STATISTIK>APRS-11): 'msg:rx', 'msg:tx',
    'msg:ack', 'msg:rej', 'msg:timeout', 'msg:resent', 'bcn:tx' in the hour ring APRSmonStats.hourly and
    msg_open_count(). Counting only - what is sent stays as pinned in test_aprs_send_lock.
"""
import unittest
from unittest import mock

import test_aprs_send_lock as base
from schedule.tasks.APRSbeaconTask import APRSbeaconTask


class TestMessageCounters(base._Base):
    digi = dict(digi_ports=[])

    def _answer_pack(self):
        return {'addresse': 'MD1AAA', 'from': 'MD9OWN', 'path': ['WIDE1-1'], 'port_id': '0'}

    def tick(self, t):
        with mock.patch('ax25aprs.aprs_sms.time.time', return_value=t):
            self.main.aprs_sms.aprs_sms_tasker()

    def counts(self):
        out = {}
        for _hour, counts in self.main.mon_stats.hourly.hours():
            for name, n in counts.items():
                if name.startswith(('msg:', 'bcn:')):
                    out[name] = out.get(name, 0) + n
        return out

    def test_tx_ack_and_open_count(self):
        self.main.send_aprs_text_msg(self._answer_pack(), 'hallo', with_ack=True)
        self.assertEqual(self.main.msg_open_count(), 1)
        self.tick(1000)
        self.tick(1030)                                    # second try: still one message
        self.assertEqual(self.counts(), {'msg:tx': 1})
        self.assertEqual(self.main.msg_open_count(), 1)
        self.rx('MD1AAA', 'APDR16', ['WIDE1-1'], ':MD9OWN   :ack0')
        self.rx('MD1AAA', 'APDR16', ['WIDE1-1'], ':MD9OWN   :ack0')     # repeated ack counts once
        self.assertEqual(self.counts(), {'msg:tx': 1, 'msg:ack': 1})
        self.assertEqual(self.main.msg_open_count(), 0)

    def test_rej_timeout_resent(self):
        self.main.send_aprs_text_msg(self._answer_pack(), 'eins', with_ack=True)
        self.tick(1000)
        self.rx('MD1AAA', 'APDR16', ['WIDE1-1'], ':MD9OWN   :rej0')
        self.main.send_aprs_text_msg(self._answer_pack(), 'zwei', with_ack=True)
        for t in (0, 30, 90, 210, 450, 930, 1410):
            self.tick(2000 + t)
        self.assertTrue(self.main.aprs_sms.resend_msg('MD9OWN', 'MD1AAA', '1'))
        self.assertEqual(self.counts(), {'msg:tx': 2, 'msg:rej': 1, 'msg:timeout': 1, 'msg:resent': 1})
        self.assertEqual(self.main.msg_open_count(), 1)    # the resent copy is queued

    def test_rx_only_new_messages_to_us(self):
        self.rx('MD1AAA', 'APDR16', ['WIDE1-1'], ':MD9OWN   :hallo{5')
        self.rx('MD1AAA', 'APDR16', ['WIDE1-1'], ':MD9OWN   :hallo{5')   # duplicate
        self.rx('MD1AAA', 'APDR16', ['WIDE1-1'], ':MD2BBB   :fremd{6')   # not to us
        self.assertEqual(self.counts().get('msg:rx'), 1)

    def test_counter_error_does_not_reach_caller(self):
        self.main.mon_stats.hourly = None
        with mock.patch('ax25aprs.aprs_mon_stats.log_throttled') as log:
            self.main.count_stat('msg:rx')
        self.assertTrue(log.called)


class TestBeaconCounter(unittest.TestCase):
    def test_one_count_per_port_sent(self):
        ais = mock.Mock(spec=['send_it', 'count_stat'])
        handler = mock.Mock()
        handler.get_aprs_ais.return_value = ais
        task = APRSbeaconTask(handler, {'be_text': 'x', 'be_ports': [0, 1], 'be_from': 'MD9OWN',
                                        'be_via': '', 'be_wide': 1})
        with mock.patch('schedule.tasks.APRSbeaconTask.replace_StringVARS', side_effect=lambda t, **kw: t), \
                mock.patch.object(APRSbeaconTask, '_build_aprs_beacon', return_value='!5130.00N/00730.00E-x'):
            task.send_it()
        self.assertEqual(ais.send_it.call_count, 2)
        self.assertEqual(ais.count_stat.call_args_list, [mock.call('bcn:tx'), mock.call('bcn:tx')])

    def test_no_count_without_station(self):
        handler = mock.Mock()
        handler.get_aprs_ais.return_value = None
        task = APRSbeaconTask(handler, {'be_text': 'x', 'be_ports': [0], 'be_from': 'MD9OWN'})
        with mock.patch('schedule.tasks.APRSbeaconTask.replace_StringVARS', side_effect=lambda t, **kw: t), \
                mock.patch.object(APRSbeaconTask, '_build_aprs_beacon', return_value='!x'):
            task.send_it()      # nothing sent, nothing counted, no error


if __name__ == '__main__':
    unittest.main()
