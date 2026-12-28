"""R58 (KOORDINATION>APRS-56 a): the APRS monitor text comes from the core (slow query aprs.mon_text,
aprs_dec.format_aprs_f_aprs_mon as before), the window only inserts it - in packet order, one batch open at a
time, nothing of an old filter after reset. Calls MD<n>xxx only."""
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest import mock

from gui.aprs.guiAPRS_Monitor import mon_text
from gui.aprs.guiAPRS_Monitor.mon_text import MonTextQueue

T0 = datetime(2026, 12, 25, 3, 0)


def pk(call, **kw):
    out = {'from': call, 'to': 'APDR16', 'port_id': '1', 'format': 'uncompressed', 'path': ['MD1DIG*'],
           'via': '', 'raw': f'{call}>APDR16,MD1DIG*:!5130.00N/00730.00E>x', 'comment': 'x', 'rx_time': T0,
           'latitude': 51.5, 'longitude': 7.5, 'symbol_table': '/', 'symbol': '>'}
    out.update(kw)
    return out


class _Core:
    """ answers like the core's job runner: the job is kept until answer() """
    def __init__(self, refuse=''):
        self.refuse = refuse
        self.open = []
        self.sent = []

    def send(self, packs, done):
        self.sent.append(list(packs))
        if self.refuse:
            return 0
        self.open.append((packs, done))
        return len(self.sent)

    def answer(self, ok=True):
        packs, done = self.open.pop(0)
        done(ok, '' if ok else 'boom', [p['from'] for p in packs] if ok else None)


class TestQueue(unittest.TestCase):
    def setUp(self):
        self.core = _Core()
        self.shown = []
        self.q = MonTextQueue(self.core.send, self.shown.extend)

    def test_order_and_one_batch_open(self):
        self.q.add([pk('MD1AAA')])
        self.q.add([pk('MD2AAA'), pk('MD3AAA')])
        self.assertEqual(len(self.core.sent), 1)                # the second waits for the first answer
        self.core.answer()
        self.assertEqual(len(self.core.sent), 1)                # R77: the next batch from the tasker, not the answer
        self.q.retry()
        self.assertEqual(len(self.core.sent), 2)
        self.core.answer()
        self.assertEqual(self.shown, ['MD1AAA', 'MD2AAA', 'MD3AAA'])
        self.assertEqual(self.q.pending(), 0)

    def test_batches_are_bounded(self):
        self.q.add([pk('MD1A%03d' % n) for n in range(mon_text.BATCH_MAX + 5)])
        self.assertEqual(len(self.core.sent[0]), mon_text.BATCH_MAX)
        self.core.answer()
        self.q.retry()
        self.assertEqual(len(self.core.sent[1]), 5)

    def test_reset_drops_the_old_answer(self):
        self.q.add([pk('MD1OLD')])
        self.q.reset()
        self.q.add([pk('MD2NEW')])
        self.assertEqual(len(self.core.sent), 2)                # the new generation does not wait for the old
        self.core.answer()                                      # MD1OLD comes late
        self.core.answer()
        self.assertEqual(self.shown, ['MD2NEW'])

    def test_failed_answer_goes_on(self):
        self.q.add([pk('MD1AAA')])
        self.q.add([pk('MD2AAA')])
        self.core.answer(ok=False)
        self.q.retry()
        self.core.answer()
        self.assertEqual(self.shown, ['MD2AAA'])

    def test_busy_is_asked_again(self):
        self.core.refuse = 'client local1: too many open queries'
        self.q.add([pk('MD1AAA'), pk('MD2AAA')])
        self.assertEqual(self.q.pending(), 2)
        self.core.refuse = ''
        self.q.retry()
        self.core.answer()
        self.assertEqual(self.shown, ['MD1AAA', 'MD2AAA'])

    def test_refused_without_connection_is_asked_again_in_order(self):
        self.core.refuse = 'no connection to the core'
        self.q.add([pk('MD1AAA')])
        self.q.add([pk('MD2AAA')])
        self.q.retry()
        self.assertEqual(self.q.pending(), 2)
        self.core.refuse = ''
        self.q.retry()
        self.core.answer()
        self.assertEqual(self.shown, ['MD1AAA', 'MD2AAA'])

    def test_window_asks_asynchronously(self):
        """ APRS-61: aprs.mon_text is slow - the window asks it with query_then (job_done.result) """
        from gui.aprs.guiAPRS_Monitor.guiAPRSmon import AISmonitor
        win = SimpleNamespace(_ais_loc=lambda: 'JO31AA')
        with mock.patch('gui.aprs.aprs_ui.query_then', return_value=7) as then:
            job = AISmonitor._ask_mon_text(win, [pk('MD1AAA')], 'done')
        self.assertEqual(job, 7)
        self.assertEqual(then.call_args[0][1:], ('aprs.mon_text', 'done'))

    def test_lost_answer_is_given_up(self):
        now = [100.0]
        q = MonTextQueue(self.core.send, self.shown.extend, clock=lambda: now[0])
        q.add([pk('MD1LOST')])
        q.add([pk('MD2AAA')])
        q.retry()
        self.assertEqual(len(self.core.sent), 1)
        now[0] += mon_text.OPEN_MAX_S + 1
        q.retry()
        self.assertEqual(len(self.core.sent), 2)
        self.core.answer()                                      # the lost one after all: dropped
        self.core.answer()
        self.assertEqual(self.shown, ['MD2AAA'])

    def test_waiting_is_bounded(self):
        self.core.refuse = 'too many open queries'
        with mock.patch.object(mon_text, 'WAIT_MAX', 3):
            self.q.add([pk('MD1A%02d' % n) for n in range(5)])
        self.assertEqual((self.q.pending(), self.q.dropped), (3, 2))


class TestQuery(unittest.TestCase):
    def _run(self, packs, loc='JO31AA'):
        from aprs_ui_client import aprs_core
        from core.ui_port.queries import QUERIES
        from gui.aprs import aprs_ui
        q = QUERIES['aprs.mon_text']
        return q.fnc(aprs_core(object()), **q.check_args({'packs': aprs_ui.packed(packs), 'loc': loc}))

    def test_slow_local_operator(self):
        from core.ui_port.queries import QUERIES
        from aprs_ui_client import aprs_core  # noqa: F401  (registers aprs.*)
        q = QUERIES['aprs.mon_text']
        self.assertEqual((q.role, q.local_only, q.slow), ('operator', True, True))

    def test_same_text_as_before(self):
        from ax25aprs.aprs_dec import format_aprs_f_aprs_mon
        packs = [pk('MD1AAA'), pk('MD2AAA', format='message', addresse='MD3ABC', message_text='Hallo')]
        with mock.patch('UserDB.UserDBmain.USER_DB') as db:
            db.get_distance.return_value = 0
            db.get_entry.return_value = None
            texts = self._run(packs)
            self.assertEqual(texts, [format_aprs_f_aprs_mon(dict(p), 'JO31AA', dist_fn=db.get_distance) for p in packs])
        self.assertIn('MD3ABC', texts[1])

    def test_monitor_text_writes_nothing_into_the_userdb(self):
        """ A1 (R57): the feed in the RX path is the only User-DB writer (N161: throttled, no objects) """
        entry = mock.Mock(TYP='', Lat=1.0, Lon=2.0)
        with mock.patch('UserDB.UserDBmain.USER_DB') as db:
            db.get_distance.return_value = 0
            db.get_entry.return_value = entry
            self._run([pk('MD1AAA'), pk('MD1AAA', latitude=53.0), pk('MD1AAA', format='object', latitude=10.0)])
        db.get_entry.assert_not_called()
        self.assertEqual((entry.Lat, entry.Lon), (1.0, 2.0))

    def test_odd_packet_costs_only_itself(self):
        with mock.patch('UserDB.UserDBmain.USER_DB') as db, self.assertLogs('PoPT', 'WARNING'):
            db.get_distance.return_value = 0
            db.get_entry.return_value = None
            texts = self._run([{'from': 'MD1BAD'}, pk('MD2AAA')])
        self.assertEqual(texts[0], '')
        self.assertIn('MD2AAA', texts[1])

    def test_batch_limit(self):
        from ax25aprs import aprs_ui_port
        with self.assertRaises(ValueError):
            self._run([pk('MD1AAA')] * (aprs_ui_port.MON_TEXT_MAX + 1))


if __name__ == '__main__':
    unittest.main()
