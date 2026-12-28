"""
PRIO 162 S1 (KOORDINATION>DIREWOLF-39/-40, spec DW_EMPFANGSGUETE 5.1 / 7.1): the Dire Wolf receive quality kept
with the MH entry - day values in RxAggregate (take_days), the pure merge for MHList.put_rxq (apply_rxq), the
decoder share and the display helpers of rx_quality_view (MH cell, sorting, column, tooltip, day series).
Synthetic values only (MD<n>xxx), a fixed clock.
"""
import unittest
from datetime import date, datetime

import cli  # noqa: F401  (import order: avoids circular imports)
from core.ext_process import rx_quality as rq
from core.ext_process import rx_quality_view as rqv

T0 = datetime(2026, 12, 20, 10, 0, 0).timestamp()      # local time: the day boundary is the local one
DAY0 = date(2026, 12, 20).toordinal()


class Clock:
    def __init__(self, t=T0):
        self.t = t

    def __call__(self):
        return self.t


def smp(call='MD1ABC', level=50, fec=rq.FEC_PLAIN, field='_|||||___'):
    return rq.Sample(call, 0, level, fec, field, 0.0)


class DecoderShare(unittest.TestCase):
    def test_share(self):
        self.assertAlmostEqual(rq.decoder_share('_|||||___'), 5 / 9)
        self.assertAlmostEqual(rq.decoder_share('20000+___'), 6 / 9)      # FX.25: digits and '+' decoded
        self.assertAlmostEqual(rq.decoder_share('|:__'), 0.5)
        self.assertEqual(rq.decoder_share('_________'), 0.0)
        for no in ('', '|', '0', 'x|||', None):
            self.assertIsNone(rq.decoder_share(no), no)                     # one decoder / not understood
        self.assertEqual(rq.dec_pct([0.5, 1.0]), 75)
        self.assertIsNone(rq.dec_pct([]))


class DayValues(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.agg = rq.RxAggregate(clock=self.clock)

    def test_day_value_is_the_median_of_every_frame(self):
        for level in (40, 50, 50, 60, 90):
            self.agg.add(1, smp(level=level))
        self.agg.add(1, smp(level=70, fec=rq.FEC_FX25, field='00000____'))
        self.agg.add(1, smp(level=30, fec=rq.FEC_IL2P, field='0'))
        (call, port, part), = self.agg.take_days()
        self.assertEqual((call, port), ('MD1ABC', 1))
        self.assertEqual(part['days'], [[DAY0, 50, 30, 90, 7, 1, 1]])        # sorted 30 40 50 50 60 70 90
        self.assertEqual((part['last'], part['fec'], part['ts']), (30, rq.FEC_IL2P, T0))
        self.assertEqual(part['sid'], self.agg.sid)
        self.assertEqual(part['dec'], int(round(100 * (5 * 5 / 9 + 5 / 9) / 6)))  # field '0': one decoder, none
        self.assertEqual(self.agg.take_days(), [])                            # nothing new: nothing

    def test_running_day_again_and_the_old_day_once(self):
        self.agg.add(1, smp(level=40))
        self.agg.take_days()
        self.agg.add(1, smp(level=60))
        self.assertEqual(self.agg.take_days()[0][2]['days'], [[DAY0, 40, 40, 60, 2, 0, 0]])   # the day whole
        self.clock.t += 86400
        self.agg.add(1, smp(level=80))
        days = self.agg.take_days()[0][2]['days']
        self.assertEqual([d[0] for d in days], [DAY0, DAY0 + 1])              # yesterday once more ...
        self.agg.add(1, smp(level=80))
        self.assertEqual([d[0] for d in self.agg.take_days()[0][2]['days']], [DAY0 + 1])   # ... then dropped

    def test_cells_carry_the_decoder_share(self):
        self.agg.add(2, smp('MD2ABC', field='|||||||||'))
        _v, cells = self.agg.cells()
        self.assertEqual(cells[0]['dec'], 100)

    def test_even_count_takes_the_lower_middle(self):
        from collections import Counter
        self.assertEqual(rq.day_value(DAY0, Counter({40: 1, 60: 1}), 0, 0)[1], 40)
        self.assertEqual(rq.day_value(DAY0, Counter(), 0, 0), [DAY0, 0, 0, 0, 0, 0, 0])


class ApplyToMh(unittest.TestCase):
    """ rx_quality.apply_rxq: what MHList.put_rxq (DEV-Core, S2) does with a part under the MH lock """

    def part(self, days, sid='a', ts=T0, last=50, fec=0, dec=80):
        return {'ts': ts, 'last': last, 'fec': fec, 'dec': dec, 'sid': sid, 'days': days}

    def test_same_run_replaces_new_run_merges(self):
        rxq = rq.apply_rxq(None, self.part([[DAY0, 50, 40, 60, 10, 2, 0]]), now=T0)
        rxq = rq.apply_rxq(rxq, self.part([[DAY0, 52, 40, 70, 20, 4, 0]]), now=T0)      # same run: replaced
        self.assertEqual(rxq['days'], [[DAY0, 52, 40, 70, 20, 4, 0]])
        rxq = rq.apply_rxq(rxq, self.part([[DAY0, 70, 65, 80, 20, 0, 1]], sid='b'), now=T0)   # restarted
        self.assertEqual(rxq['days'], [[DAY0, 61, 40, 80, 40, 4, 1]])         # med 52/70 weighted 20:20
        rxq = rq.apply_rxq(rxq, self.part([[DAY0, 70, 65, 90, 30, 0, 1]], sid='b'), now=T0)
        self.assertEqual(rxq['days'], [[DAY0, 63, 40, 90, 50, 4, 1]])         # the base of run b stays

    def test_days_kept_and_last_values(self):
        old = [[DAY0 - 100, 50, 50, 50, 1, 0, 0], [DAY0 - 5, 45, 45, 45, 1, 0, 0]]
        rxq = rq.apply_rxq({'days': old, 'ts': T0 + 99, 'last': 77}, self.part([[DAY0, 50, 50, 50, 1, 0, 0]]),
                           now=T0)
        self.assertEqual([d[0] for d in rxq['days']], [DAY0 - 5, DAY0])       # 90 days back
        self.assertEqual(rxq['last'], 77)                                     # a newer stored value stays
        rxq = rq.apply_rxq(rxq, self.part([], ts=T0 + 100, last=33, fec=1, dec=5), days=7, now=T0)
        self.assertEqual((rxq['last'], rxq['fec'], rxq['dec'], rxq['ts']), (33, 1, 5, T0 + 100))
        self.assertEqual([d[0] for d in rxq['days']], [DAY0 - 5, DAY0])
        rxq = rq.apply_rxq(rxq, self.part([]), days=7, now=T0 + 3 * 86400)
        self.assertEqual([d[0] for d in rxq['days']], [DAY0])                 # 7 days from 3 days later

    def test_bad_input_never_raises(self):
        good = rq.apply_rxq(None, self.part([[DAY0, 50, 50, 50, 1, 0, 0]]), now=T0)
        self.assertEqual(rq.apply_rxq(good, 'x', now=T0), good)
        self.assertIsNone(rq.apply_rxq(None, {'days': 'x'}, now=T0))
        for stored in ('junk', {'days': 'x', 'base': 3}, {'days': [[1, 2]], 'base': {'a': 1}}, 7):
            with self.subTest(stored=stored):
                rxq = rq.apply_rxq(stored, self.part([[DAY0, 50, 50, 50, 1, 0, 0], ['x'], [DAY0, -1, 0, 0, 0, 0, 0]],
                                                     last=5000, fec=9, dec=101), now=T0)
                self.assertEqual(rxq['days'], [[DAY0, 50, 50, 50, 1, 0, 0]])
                self.assertEqual((rxq['last'], rxq['fec'], rxq['dec']), (None, None, None))
        self.assertEqual(rq.keep_days(3), rq.RXQ_DAYS)
        self.assertEqual(rq.keep_days(True), rq.RXQ_DAYS)
        self.assertEqual(rq.keep_days(365), 365)


class View(unittest.TestCase):
    def test_stage_and_cell(self):
        self.assertEqual([rqv.stage(v) for v in (0, 33, 34, 66, 67, 100, None, 101, True)],
                         ['▂', '▂', '▄', '▄', '▆', '▆', '', '', ''])
        self.assertEqual(rqv.mh_cell({'last_level': 52, 'last_fec': 1, 'dec': 80}),
                         {'text': '▆ 52 FX', 'sort': (3, 52), 'old': False})
        self.assertEqual(rqv.mh_cell({'last_level': 18, 'last_fec': 0, 'dec': None})['text'], '18')
        self.assertEqual(rqv.mh_cell(None, None), {'text': '', 'sort': None, 'old': False})   # no dash
        stored = {'ts': T0, 'last': 47, 'fec': 2, 'dec': 50}
        self.assertEqual(rqv.mh_cell(None, stored, now=T0 + 60),
                         {'text': '▄ 47 IL2P', 'sort': (2, 47), 'old': False})
        self.assertTrue(rqv.mh_cell(None, stored, now=T0 + 2 * 86400)['old'])
        self.assertEqual(rqv.mh_cell({'last_level': 60}, stored)['text'], '60')                # live wins

    def test_empty_always_last(self):
        rows = [('a', None), ('b', (1, 10)), ('c', (3, 5)), ('d', None), ('e', (3, 40))]
        for reverse, want in ((False, ['b', 'c', 'e', 'a', 'd']), (True, ['e', 'c', 'b', 'a', 'd'])):
            self.assertEqual([r[0] for r in rqv.sort_rows(rows, lambda r: r[1], reverse)], want)

    def test_column_shown(self):
        ports = {1: {'parm_ext_instance': 'dw1'}, 2: {'parm_ext_instance': ''}}
        self.assertTrue(rqv.column_shown(ports, False))
        self.assertTrue(rqv.column_shown({2: ports[2]}, True))                # a stored value
        self.assertFalse(rqv.column_shown({2: ports[2]}, False))
        self.assertFalse(rqv.column_shown(ports, True, port_filter=2))        # filtered to a non-DW port
        self.assertTrue(rqv.column_shown(ports, False, port_filter='1'))
        self.assertFalse(rqv.column_shown(None, False))

    def test_tooltip_and_series(self):
        stored = {'ts': T0, 'dec': 60,
                  'days': [[DAY0 - 10, 30, 30, 30, 5, 0, 0], [DAY0 - 2, 40, 35, 45, 4, 0, 0],
                           [DAY0 - 1, 50, 50, 50, 1, 0, 0], [DAY0, 60, 60, 60, 2, 0, 0], [DAY0 - 3, 9, 9, 9, 0, 0, 0]]}
        self.assertEqual(rqv.day_series(stored, now=T0, days=5),
                         [(DAY0 - 2, 40, 35, 45, 4), (DAY0 - 1, 50, 50, 50, 1), (DAY0, 60, 60, 60, 2)])
        self.assertEqual(rqv.days_median(stored, now=T0), (50, 3, 7))
        rows = dict(rqv.mh_tip_rows({'rx_level': {'med': 48, 'lo': 40, 'hi': 55, 'n': 9}}, stored, now=T0))
        self.assertEqual(rows['dw_rxq_dec'], '60 %')
        self.assertEqual(rows['dw_rxq_7d'], '50, n=7')
        self.assertEqual(rows['dw_rxq_last'], '2026-12-20 10:00')
        self.assertIn('dw_rxq_level', rows)
        self.assertEqual(rqv.mh_tip_rows(None, None), [])
        self.assertEqual(rqv.days_median({'days': 'x'}), None)

    def test_texts_in_eleven_languages(self):
        from cfg.string_tab import STR_TABLE
        for key in ('dw_rxq_dec', 'dw_rxq_7d', 'dw_rxq_last'):
            self.assertEqual(len(STR_TABLE[key]), 11, key)
            self.assertTrue(all(STR_TABLE[key]), key)
            self.assertNotIn(STR_TABLE[key][1], STR_TABLE[key][2:], key)


if __name__ == '__main__':
    unittest.main()
