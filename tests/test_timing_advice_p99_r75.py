"""
R75 P99 (2): AX.25 timing proposal from the Dire Wolf lines of the port's own sessions (core/ext_process/
timing_advice.py, the measurements in TxConfirm, the query ext.timing_advice, the frame's pure helpers).
Fake lines and pseudo data only (PRIO 147: inflated tables), no Dire Wolf, nothing on the air.
"""
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from core.ext_process import timing_advice as ta
from core.ext_process.tx_confirm import TxConfirm
from tests.test_tx_confirm import I0, I1, LINES

BAUD = 1200
CFG = {'parm_baud': BAUD, 'parm_TXD': 400, 'parm_kiss_TXD': 30, 'parm_kiss_Tail': 15, 'parm_kiss_Pers': 80,
       'parm_kiss_Slot': 40, 'parm_T1_min': 3000, 'parm_T1_max': 30000, 'parm_T2': 2888, 'parm_T2_auto': True,
       'parm_MaxFrame': 3, 'parm_MaxFrameAuto': False, 'parm_PacLen': 160}


def rows_by_key(rows):
    return {r['key']: r for r in rows}


def log_with_bursts(n, overhead_s, nbytes=100, t0=1000.0):
    log = ta.TimingLog(0)
    for i in range(n):
        t_on = t0 + i * 10.0
        log.note_burst(t_on - 0.2, t_on, t_on + overhead_s + ta.airtime_s(nbytes, BAUD), nbytes, 1)
    return log, t0 + n * 10.0


class Airtime(unittest.TestCase):
    def test_airtime(self):
        # 100 bytes + FCS/flag 3 = 103 bytes = 824 bits x 1.03 at 1200 Bd
        self.assertAlmostEqual(ta.airtime_s(100, 1200), 103 * 8 * 1.03 / 1200)
        self.assertAlmostEqual(ta.airtime_s(0, 0), ta.airtime_s(0, 1))      # never a division by 0


class Overhead(unittest.TestCase):
    def test_few_transmissions_no_proposal(self):
        log, now = log_with_bursts(ta.MIN_BURSTS - 1, 0.6)
        rows = rows_by_key(ta.advise(CFG, log.snapshot(now)))
        self.assertEqual(rows['txd']['state'], ta.STATE_NO_DATA)
        self.assertEqual(rows['txd']['basis']['n'], ta.MIN_BURSTS - 1)

    def test_txd_proposed_from_the_median(self):
        log, now = log_with_bursts(40, 0.6)
        row = rows_by_key(ta.advise(CFG, log.snapshot(now)))['txd']
        self.assertEqual(row['state'], ta.STATE_PROPOSE)
        self.assertEqual(row['proposed'], 600)
        self.assertEqual(row['field'], 'txd')
        self.assertEqual(row['basis']['n'], 40)

    def test_txd_close_enough_is_ok(self):
        log, now = log_with_bursts(40, 0.42)
        self.assertEqual(rows_by_key(ta.advise(CFG, log.snapshot(now)))['txd']['state'], ta.STATE_OK)

    def test_kiss_txdelay_never_shorter(self):
        """ coordination 28.12. (2): a consistency check only - Dire Wolf keys shorter: no proposal """
        log, now = log_with_bursts(40, 0.15)
        row = rows_by_key(ta.advise(CFG, log.snapshot(now)))['kiss_txd']
        self.assertEqual(row['state'], ta.STATE_OK)
        self.assertIsNone(row['proposed'])
        log, now = log_with_bursts(40, 1.2)            # keys 1.2 s, KISS says 0.45 s: raise to match
        row = rows_by_key(ta.advise(CFG, log.snapshot(now)))['kiss_txd']
        self.assertEqual(row['state'], ta.STATE_HINT)
        self.assertGreater(row['proposed'], CFG['parm_kiss_TXD'])
        self.assertEqual(row['proposed'], 120 - 15)
        self.assertIsNone(row['field'])                # other window: no button

    def test_odd_samples_dropped(self):
        log = ta.TimingLog(0)
        log.note_burst(None, 10.0, 9.0, 10, 1)          # ends before it began
        log.note_burst(None, 10.0, 200.0, 10, 1)        # stuck PTT
        log.note_burst(None, 10.0, 11.0, 10, 0)         # no frame
        self.assertEqual(log.snapshot(300.0)['bursts'], [])


class Channel(unittest.TestCase):
    def test_persistence_from_active_stations(self):
        log = ta.TimingLog(0)
        log.note_burst(None, 0.0, 1.0, 10, 1)           # the observation began at 0
        for i, call in enumerate(('MD1AAA', 'MD1BBB', 'MD1CCC-7', 'MD2DDD')):
            log.note_line(f'[0.{i}] {call}>MD9XXX:hello', 700.0 + i)
        log.note_line('[1.0] MD3EEE>MD9XXX:other channel', 700.0)
        log.note_line('MD3FFF>MD9XXX:no receive line', 700.0)
        snap = log.snapshot(710.0)
        self.assertEqual(snap['active'], 4)
        row = rows_by_key(ta.advise(CFG, snap))['persist']
        self.assertEqual(row['state'], ta.STATE_PROPOSE)
        self.assertEqual(row['proposed'], 51)           # 255 / 5
        self.assertEqual(rows_by_key(ta.advise(CFG, log.snapshot(5000.0)))['persist']['proposed'], 255)

    def test_persistence_needs_ten_minutes(self):
        log = ta.TimingLog(0)
        log.note_line('[0.0] MD1AAA>MD9XXX:x', 100.0)
        self.assertEqual(rows_by_key(ta.advise(CFG, log.snapshot(200.0)))['persist']['state'], ta.STATE_NO_DATA)

    def test_hidden_station_hint(self):
        log = ta.TimingLog(0)
        t = 0.0
        for i in range(60):
            log.note_dcd(True, t)
            log.note_dcd(False, t + 1.0)
            if i % 2:
                log.note_line('[0.0] MD1AAA>MD9XXX:x', t + 1.5)     # decoded right after the carrier
            t += 10.0
        snap = log.snapshot(t + 10.0)
        row = rows_by_key(ta.advise(CFG, snap))['slottime']
        self.assertEqual(row['state'], ta.STATE_HINT)
        self.assertEqual(row['basis']['share'], 0.5)
        self.assertIsNone(row['proposed'])              # a hint, never a value


class Links(unittest.TestCase):
    def link(self, **kw):
        base = {'call': 'MD1AAA', 'answers_s': [2.0] * 25, 'i_sent': 40, 'repeats': 2, 'polls_t1': 1,
                'rr_sent': 30, 'rr_in_busy': 1, 'maxframe': 3, 'paclen': 160}
        base.update(kw)
        return base

    def test_without_links_no_data(self):
        rows = rows_by_key(ta.advise(CFG, None, None))
        for key in ('t1_min', 't2', 'maxframe'):
            self.assertEqual(rows[key]['state'], ta.STATE_NO_DATA)
            self.assertEqual(rows[key]['why'], 'adv_why_no_links')

    def test_t1_from_p95(self):
        answers = [1.0] * 20 + [4.0] * 5
        row = rows_by_key(ta.advise(CFG, None, [self.link(answers_s=answers)]))['t1_min']
        self.assertEqual(row['state'], ta.STATE_PROPOSE)
        self.assertEqual(row['proposed'], 6000)          # p95 4.0 s x 1.5
        cfg = dict(CFG, parm_T1_max=5000)
        self.assertEqual(rows_by_key(ta.advise(cfg, None, [self.link(answers_s=answers)]))['t1_min']['proposed'],
                         5000)                           # the sysop's upper limit

    def test_t2_hint(self):
        row = rows_by_key(ta.advise(CFG, None, [self.link(rr_in_busy=10)]))['t2']
        self.assertEqual(row['state'], ta.STATE_HINT)
        self.assertTrue(row['auto'])

    def test_maxframe(self):
        row = rows_by_key(ta.advise(CFG, None, [self.link(repeats=15)]))['maxframe']
        self.assertEqual((row['state'], row['proposed'], row['why']), (ta.STATE_PROPOSE, 2, 'adv_why_mf_repeats'))
        cfg = dict(CFG, parm_MaxFrame=7, parm_PacLen=256)
        row = rows_by_key(ta.advise(cfg, None, [self.link(paclen=256)]))['maxframe']
        self.assertEqual(row['why'], 'adv_why_mf_burst')    # 7 x 276 bytes at 1200 Bd > 1.5 s
        cfg = dict(CFG, parm_MaxFrameAuto=True)
        row = rows_by_key(ta.advise(cfg, None, [self.link(repeats=15)]))['maxframe']
        self.assertEqual(row['state'], ta.STATE_HINT)       # its automatic on: shown only
        row = rows_by_key(ta.advise(dict(CFG, parm_MaxFrame=1), None, [self.link(repeats=15)]))['maxframe']
        self.assertEqual(row['state'], ta.STATE_OK)

    def test_odd_link_values(self):
        links = [None, 'x', {'answers_s': ['1', True, -1, 1e9, None], 'i_sent': 'many', 'repeats': None}]
        rows = rows_by_key(ta.advise(CFG, None, links))
        self.assertEqual(rows['t1_min']['basis']['n'], 0)
        self.assertEqual(rows['maxframe']['state'], ta.STATE_NO_DATA)


class Inflated(unittest.TestCase):
    """ PRIO 147: inflated pseudo data - the rings stay bounded and advise() stays fast """
    def test_inflated(self):
        log = ta.TimingLog(0)
        t = 0.0
        for i in range(100000):
            log.note_burst(t, t + 0.1, t + 0.1 + 0.5 + ta.airtime_s(120, BAUD), 120, 1)
            if i % 20 == 0:
                log.note_dcd(True, t + 2.0)
                log.note_dcd(False, t + 3.0)
            if i % 10 == 0:
                log.note_line(f'[0.0] MD{i % 9}A{i % 26:02d}-{i % 16}>MD9XXX:x', t + 3.5)
            t += 0.5
        links = [{'call': f'MD1A{i:02d}', 'answers_s': [1.0 + (i % 7) * 0.1] * 50, 'i_sent': 1000, 'repeats': 10,
                  'rr_sent': 500, 'rr_in_busy': 5} for i in range(256)]
        start = time.perf_counter()
        snap = log.snapshot(t)
        rows = ta.advise(CFG, snap, links)
        took = time.perf_counter() - start
        self.assertLessEqual(len(snap['bursts']), ta.BURSTS_MAX)
        self.assertLessEqual(len(snap['carriers']), ta.CARRIERS_MAX)
        self.assertLessEqual(len(log._calls), ta.CALLS_MAX)
        self.assertEqual([r['key'] for r in rows], [k for k, _f, _c in ta.ROWS])
        self.assertEqual(rows_by_key(rows)['txd']['proposed'], 500)
        self.assertLess(took, 2.0)


class InTxConfirm(unittest.TestCase):
    """ the measurements come from the TX confirmation's own order of lines """
    def test_burst_and_carrier(self):
        now = [1000.0]
        tc = TxConfirm(channel=0, clock=lambda: now[0])
        tc.expect(1, I0)
        tc.expect(2, I1)
        now[0] = 1001.0
        tc.feed('PTT 0 = 1', 1001.0)
        tc.feed(LINES[I0], 1001.0)
        tc.feed(LINES[I1], 1001.0)
        tc.feed('PTT 0 = 0', 1002.5)
        tc.feed('DCD 0 = 1', 1003.0)
        tc.feed('DCD 0 = 0', 1004.0)
        tc.feed('[0.0] MD1AAA>MD1TST:(RR res, n(r)=2, f=0)', 1004.2)
        snap = tc.timing.snapshot(1010.0)
        (t_on, wait, dur, nbytes, nframes), = snap['bursts']
        self.assertEqual((t_on, wait, dur, nbytes, nframes), (1001.0, 1.0, 1.5, len(I0) + len(I1), 2))
        self.assertEqual(snap['carriers'], [(1003.0, 1004.0, True)])
        self.assertEqual(snap['active'], 1)

    def test_switched_off_tracker_notes_no_station(self):
        tc = TxConfirm(channel=0, clock=lambda: 10.0)
        tc.enabled = False
        tc.feed('[0.0] MD1AAA>MD1TST:x', 10.0)
        self.assertEqual(tc.timing.snapshot(11.0)['active'], 0)


class Query(unittest.TestCase):
    def call(self, port_obj, cfgs):
        from core.ext_process import ext_ui_port
        core = SimpleNamespace(get_all_ports=lambda: {1: port_obj})
        fake_cfg = SimpleNamespace(get_port_CFGs=lambda: cfgs)
        with mock.patch.object(ext_ui_port, '_cfg', lambda: fake_cfg):
            return ext_ui_port._timing_advice(core, 1)

    def test_without_tx_confirmation(self):
        ans = self.call(SimpleNamespace(), {1: dict(CFG)})
        self.assertEqual((ans['txc'], ans['links']), (False, False))
        self.assertEqual(rows_by_key(ans['rows'])['txd']['why'], 'adv_why_no_txc')

    def test_with_tracker_and_links(self):
        tc = TxConfirm(channel=0)
        port = SimpleNamespace(_txc=tc, link_timing_stats=lambda: [{'answers_s': [1.0] * 30}])
        ans = self.call(port, {1: dict(CFG)})
        self.assertEqual((ans['txc'], ans['links']), (True, True))
        self.assertEqual(rows_by_key(ans['rows'])['t1_min']['basis']['n'], 30)

    def test_failing_link_stats_cost_only_the_link_rows(self):
        def boom():
            raise RuntimeError('core part')
        ans = self.call(SimpleNamespace(_txc=TxConfirm(channel=0), link_timing_stats=boom), {1: dict(CFG)})
        self.assertFalse(ans['links'])
        self.assertEqual(len(ans['rows']), len(ta.ROWS))

    def test_unknown_port(self):
        ans = self.call(None, {})
        self.assertEqual(len(ans['rows']), len(ta.ROWS))


class ViewHelpers(unittest.TestCase):
    def test_texts_and_button(self):
        from gui.settings.port_settings import timing_advice_view as v
        from cfg.string_tab_direwolf import STR_TABLE_DIREWOLF as T

        def get(key):
            return T[key][0]
        log, now = log_with_bursts(40, 0.6)
        rows = rows_by_key(ta.advise(CFG, log.snapshot(now)))
        self.assertEqual(v.row_values(rows['txd']), '400 → 600')
        self.assertEqual(v.row_values(rows['slottime']), '40')
        self.assertIn('n = 40', v.row_tip(get, rows['txd']))
        self.assertTrue(v.can_apply(rows['txd'], {'txd': object()}))
        self.assertFalse(v.can_apply(rows['txd'], {}))              # field not in this form
        self.assertFalse(v.can_apply(rows['kiss_txd'], {'txd': 1}))
        for row in rows.values():                                   # every key and reason has a text
            self.assertIn(f"dw_adv_k_{row['key']}", T)

    def test_every_shown_reason_has_a_text(self):
        """ the frame shows proposals and hints only: their reasons need a text in every language table """
        from cfg.string_tab_direwolf import STR_TABLE_DIREWOLF as T
        for why in ('adv_why_txd', 'adv_why_kiss_txd_long', 'adv_why_persist', 'adv_why_hidden', 'adv_why_t1',
                    'adv_why_t2_busy', 'adv_why_mf_repeats', 'adv_why_mf_burst'):
            self.assertEqual(len(T[f'dw_{why}']), 11, why)


if __name__ == '__main__':
    unittest.main()
