import cli  # noqa: F401
"""N128 user bulletin lines (ax25aprs/aprs_bln_users.py, DEV-Rechte): who may send (6.3) and the limits (6.4),
each with a counter-check."""
import unittest
from unittest import mock

from ax25aprs import aprs_bln_users as u
from ax25aprs.aprs_bln_tx import BlnError

DAY = 86400
T0 = 20 * 365 * DAY + 3600          # a fixed UTC time, 01:00
ON = {'aprs_bln_tx_active': True, 'aprs_bln_user_tx': True, 'aprs_bln_user_ports': [1],
      'aprs_bln_user_allow': [], 'aprs_bln_user_block': []}
OWN = ('MD1XYZ-1', 'MD1XYZ')


def start(state, call='MD2ABC-7', token=('3', ''), text='hello', now=T0, hours=None):
    return u.start(state, call, token[0], token[1], text, [1], 'MD1XYZ-1', now, hours)


class TestWhoMaySend(unittest.TestCase):
    def test_proven_call_may(self):
        self.assertEqual(u.sender_refusal('MD2ABC-7', True, ON, OWN), '')

    def test_refusals(self):
        cases = [
            (('MD2ABC', False, ON, OWN), u.R_UNPROVEN),
            (('NOCALL', True, ON, OWN), u.R_CALL),
            (('BLN1', True, ON, OWN), u.R_CALL),
            (('QST', True, ON, OWN), u.R_CALL),
            (('MD1XYZ-5', True, ON, OWN), u.R_OWN),
            (('MD2ABC', True, dict(ON, aprs_bln_user_tx=False), OWN), u.R_OFF),
            (('MD2ABC', True, dict(ON, aprs_bln_tx_active=False), OWN), u.R_OFF),
            (('MD2ABC', True, dict(ON, aprs_bln_user_ports=[]), OWN), u.R_OFF),
            (('MD2ABC-3', True, dict(ON, aprs_bln_user_block=['MD2ABC']), OWN), u.R_BLOCKED),
            (('MD2ABC', True, dict(ON, aprs_bln_user_allow=['MD3DEF']), OWN), u.R_NOT_ALLOWED),
        ]
        for args, why in cases:
            with self.subTest(args=args[:2], why=why):
                self.assertEqual(u.sender_refusal(*args), why)
        self.assertEqual(u.sender_refusal('MD2ABC', True, ON, OWN, locked=True), u.R_LOCKED)
        # counter-check: the allow list lets the listed call through
        self.assertEqual(u.sender_refusal('MD3DEF-2', True, dict(ON, aprs_bln_user_allow=['MD3DEF']), OWN), '')


class TestLimits(unittest.TestCase):
    def test_two_active_per_user(self):
        st = u.new_state()
        start(st, token=('1', ''))
        start(st, token=('2', ''))
        with self.assertRaises(BlnError) as ctx:
            start(st, token=('3', ''))
        self.assertEqual(str(ctx.exception), u.R_LIMIT_USER)
        start(st, call='MD3DEF', token=('3', ''))         # counter-check: another user may

    def test_four_starts_a_utc_day_survive_ssid_and_restart(self):
        st = u.new_state()
        for i in range(4):
            start(st, call=f'MD2ABC-{i}', token=(str(i), ''))
            u.stop(st, 'MD2ABC', str(i), '', T0)
        st = u.clean_state(st)                              # a restart: the stored state comes back
        with self.assertRaises(BlnError) as ctx:
            start(st, token=('5', ''))
        self.assertEqual(str(ctx.exception), u.R_LIMIT_DAY)
        start(st, token=('5', ''), now=T0 + DAY)            # the next UTC day

    def test_three_changes(self):
        st = u.new_state()
        self.assertEqual(start(st)[0], 'started')
        for i in range(3):
            self.assertEqual(start(st, text=f'v{i}')[0], 'changed')
        with self.assertRaises(BlnError) as ctx:
            start(st, text='v4')
        self.assertEqual(str(ctx.exception), u.R_LIMIT_CHANGES)
        self.assertEqual(u.find(st, 'MD2ABC', '3', '')['text'], 'v2')

    def test_six_per_station(self):
        st = u.new_state()
        for i in range(6):
            start(st, call=f'MD{i}AB', token=('1', ''))
        with self.assertRaises(BlnError) as ctx:
            start(st, call='MD7AB', token=('1', ''))
        self.assertEqual(str(ctx.exception), u.R_LIMIT_STATION)

    def test_text_and_port(self):
        st = u.new_state()
        with self.assertRaises(BlnError) as ctx:
            start(st, text='a{1')
        self.assertTrue(str(ctx.exception).startswith(u.R_TEXT))
        self.assertRaises(BlnError, u.start, st, 'MD2ABC', '3', '', 'x', [], 'MD1XYZ', T0)
        self.assertEqual(st['lines'], [])


class TestStopDelete(unittest.TestCase):
    def test_delete_only_after_stop(self):
        st = u.new_state()
        start(st)
        self.assertRaises(BlnError, u.delete, st, 'MD2ABC', '3', '')
        u.stop(st, 'MD2ABC-9', '3', '', T0 + 10)
        u.delete(st, 'MD2ABC', '3', '')
        self.assertEqual(st['lines'], [])

    def test_foreign_line_untouchable(self):
        st = u.new_state()
        start(st)
        self.assertRaises(BlnError, u.stop, st, 'MD3DEF', '3', '', T0)

    def test_expiry_and_removal_after_24h(self):
        st = u.new_state()
        start(st)                                            # 240 min lifetime
        u.sweep(st, T0 + 240 * 60 - 1)
        self.assertTrue(st['lines'][0]['active'])
        events = u.sweep(st, T0 + 240 * 60)
        self.assertEqual([e[0] for e in events], ['expired'])
        self.assertFalse(st['lines'][0]['active'])
        u.sweep(st, T0 + 240 * 60 + u.USER_DELETE_AFTER_S - 1)
        self.assertEqual(len(st['lines']), 1)
        u.sweep(st, T0 + 240 * 60 + u.USER_DELETE_AFTER_S)
        self.assertEqual(st['lines'], [])

    def test_inactive_without_stopped_at_ages_from_start(self):
        """ Security N128 SOLL 2: such a line (old or edited file) is removed 24 h after its start """
        st = u.new_state()
        start(st)
        st['lines'][0].update(active=False, stopped_at=None)
        u.sweep(st, T0 + u.USER_DELETE_AFTER_S - 1)
        self.assertEqual(len(st['lines']), 1)
        self.assertEqual([e[0] for e in u.sweep(st, T0 + u.USER_DELETE_AFTER_S)], ['removed'])
        self.assertEqual(st['lines'], [])

    def test_announcement_hours(self):
        st = u.new_state()
        _status, line = start(st, token=('A', ''), hours=3)
        self.assertEqual((line['interval_min'], line['duration_min']), (60, 180))

    def test_drop_port(self):
        st = u.new_state()
        start(st)
        self.assertEqual(len(u.drop_port(st, [2], T0)), 1)
        self.assertFalse(st['lines'][0]['active'])

    def test_clean_state_drops_broken_entries(self):
        st = u.clean_state({'lines': [{'call': 'MD2ABC'}, 'x'], 'counters': {'MD2ABC': 'x'}})
        self.assertEqual(st, u.new_state())


class TestStateBounded(unittest.TestCase):
    """ S8 (SECURITY>KOORDINATION-405): changing calls (ABTX 1 x, then ABTX STOP 1) must not grow the state """

    def test_stopped_lines_bounded(self):
        st = u.new_state()
        for n in range(u.STOPPED_MAX + 30):
            call = 'MD%dA%s' % (n % 10, chr(65 + n // 10 % 26) + chr(65 + n // 260))
            start(st, call=call, now=T0 + n)
            u.stop(st, call, '3', '', T0 + n + 1)
        u.sweep(st, T0 + 200)
        self.assertEqual(len(st['lines']), u.STOPPED_MAX)
        self.assertEqual(min(ln['stopped_at'] for ln in st['lines']), T0 + 30 + 1)      # the oldest went first

    def test_active_lines_not_dropped_by_the_bound(self):
        st = u.new_state()
        start(st, call='MD2ACT')
        for n in range(u.STOPPED_MAX + 5):
            st['lines'].append({'call': 'MD3S%02d' % n, 'id': '3', 'group': '', 'text': 'x', 'ports': [1],
                                'via': '', 'started': T0, 'duration_min': 240, 'interval_min': 30,
                                'active': False, 'stopped_at': T0 + n, 'changes': 0})
        u.sweep(st, T0 + 100)
        self.assertEqual(len(u.active_lines(st)), 1)
        self.assertEqual(len(st['lines']), u.STOPPED_MAX + 1)

    def test_old_day_counters_dropped(self):
        st = u.new_state()
        for n in range(20):
            call = 'MD%dCNT' % (n % 10) if n < 10 else 'MD%dCNX' % (n % 10)
            start(st, call=call, now=T0 + n)
            u.stop(st, call, '3', '', T0 + n)
        self.assertEqual(len(st['counters']), 20)
        u.sweep(st, T0 + DAY)
        self.assertEqual(st['counters'], {})
        start(st, call='MD4NEW', now=T0 + DAY + 1)
        self.assertEqual(list(st['counters']), ['MD4NEW'])

    def test_today_counter_kept(self):
        st = u.new_state()
        for n in range(u.USER_STARTS_PER_DAY):
            start(st, token=(str(n), ''), now=T0 + n)
            u.stop(st, 'MD2ABC', str(n), '', T0 + n)
        u.sweep(st, T0 + 60)
        self.assertRaises(BlnError, start, st, token=('9', ''), now=T0 + 61)    # the day limit still holds


    def test_day_counters_full_refuses_a_new_call(self):
        """ S8 KANN (SECURITY>KOORDINATION-413): full counters refuse a new call, they never push one out """
        st = u.new_state()
        with mock.patch.object(u, 'COUNTERS_MAX', 3):
            for call in ('MD1AAA', 'MD2AAA', 'MD3AAA'):
                start(st, call=call)
                u.stop(st, call, '3', '', T0)
            self.assertRaises(BlnError, start, st, call='MD4AAA', now=T0 + 1)
            self.assertEqual(sorted(st['counters']), ['MD1AAA', 'MD2AAA', 'MD3AAA'])
            start(st, call='MD1AAA', now=T0 + 2)                          # a known call may go on
            u.sweep(st, T0 + DAY)                                          # next day: room again
            start(st, call='MD4AAA', now=T0 + DAY + 1)

if __name__ == '__main__':
    unittest.main()
