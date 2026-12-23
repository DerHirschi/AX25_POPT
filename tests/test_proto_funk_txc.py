"""
Comparison run of the TX confirmation (doc/protokolle/TX_BESTAETIGUNG.md, condition 2 of section 6 for 'ptt'
from the factory): the radio channel funk_cb_2212 (tests/funk_sim.py) with and without the port's report
conn.on_frame_transmitted(frame_id, t_end, 'ptt') at PTT off of every burst, and with the hold of section 7a
(rule 6: the link holds T1 while its anchor still waits at the TNC, port.is_frame_pending; R42 5754b11e).
Three modes per run: 'ohne' (no report), 'ptt' (rules 1-5, no is_frame_pending), 'mit' ('ptt' and section 7a).

The simulator plays the port: a new frame_id per write, 'ptt' at the end of the burst plus the latency DEV-Direwolf
measured with a real Dire Wolf (0-20 ms port round + 0-10 ms reading, now and then up to 40 ms), 'none' when the
tracker's time limit (5 s + 2 x air time, standing still while a foreign carrier is heard, at most 120 s: DCD hold)
runs out first.

Variants: hearing alle / versteckt / digi, foreign traffic from the capture's time table, and 'belegt' (foreign
carriers of 3-12 s every 35 s per station, two stations: the channel about 40 % busy, wish of DEV-Plan-Protokoll).
Work: 10 KB text A -> B. Key figures per run: repetitions of I frames, REJ, polls, T1 expiries, throughput, duration.

Checks: every run delivers everything (with and without), and over all runs of a variant the confirmation does not
occupy the channel more than without (all frames A and B sent, I/RR/REJ/polls, and their air time) at the same
throughput (section 6, condition 2; criterion of DEV-Koordination 22.12.: total occupancy, not I repetitions alone,
because the confirmation trades polls and T1 expiries for some early I repetitions).
POPT_FUNK_LANG=1: more seeds. POPT_FUNK_ZAHLEN=<file>: the table as JSON; POPT_FUNK_ZEIGEN=1: on stderr. Calls MD<n>xxx, invented.
"""
import json
import math
import os
import unittest

import cli  # noqa: F401  (import order in PoPT)
from tests.funk_sim import FunkSim

LANG = os.environ.get('POPT_FUNK_LANG', '') not in ('', '0')
SEEDS = list(range(1, 37)) if LANG else [1, 2, 3]       # 36: a variant on its own needs them (paired, 22.12.)
VARIANTS = [('alle', 'zeitplan'), ('versteckt', 'zeitplan'), ('digi', 'zeitplan'), ('alle', 'belegt')]
if LANG:
    VARIANTS += [('versteckt', 'belegt'), ('digi', 'belegt')]
N_BYTES = 10 * 1024
WORK_MAX_S = 4 * 3600.0
MODES = (('ohne', False, False), ('ptt', True, False), ('mit', True, True))   # label, confirmation, section 7a
KEYS = ('dauer_s', 'durchsatz_Bps', 'rahmen_ab', 'sendezeit_s', 'wiederholungen', 'rej', 'abfragen', 't1_ablaeufe', 't1_halt', 'txc_ptt', 'txc_none',
        'kollision', 'halbduplex', 'link_reset_l2')

THROUGHPUT_SAME = 0.97     # short run: 'the same throughput' over all variants, at most 3 % less
T_CRIT = 2.03              # long run, per variant: throughput not significantly lower (paired t, 35 df, 5 % two-sided)

_RUNS = {}


def _text(n, seed):
    words = [b'Hallo', b'hier', b'ist', b'MD1AAA', b'Test', b'Packet', b'Radio', b'73', b'Wetter', b'QSO']
    out = bytearray()
    i = seed
    while len(out) < n:
        out += words[i % len(words)] + (b'\r' if i % 9 == 0 else b' ')
        i = (i * 7 + 3) % 1009
    return bytes(out[:n])


def run(hoeren, fremd, seed, confirm, pending=True):
    key = (hoeren, fremd, seed, confirm, pending)
    if key in _RUNS:
        return _RUNS[key]
    data = _text(N_BYTES, seed)
    with FunkSim(seed=seed, hoeren=hoeren, fremd=fremd, peer='popt', tx_confirm=confirm,
                 tx_confirm_pending=pending) as s:
        ok = s.connect()
        a, b = s.a.conn, s.b.conn
        t0 = s.clock.now
        if ok:
            a.send_data(data)
            ok = s.run_until(lambda: len(b.rx_data) >= len(data), WORK_MAX_S)
        out = dict(daten=ok and bytes(b.rx_data[:len(data)]) == data, figures=s.figures(len(data), t0))
    _RUNS[key] = out
    return out


def paired_t(before, after):
    """ t of the paired differences after - before (0.0 when they do not scatter) """
    d = [b - a for a, b in zip(before, after)]
    n = len(d)
    mean = sum(d) / n
    var = sum((x - mean) ** 2 for x in d) / (n - 1) if n > 1 else 0.0
    return mean / math.sqrt(var / n) if var else 0.0


def table():
    """ {variant: {'ohne'|'ptt'|'mit': sums over the seeds}} """
    res = {}
    for hoeren, fremd in VARIANTS:
        row = {}
        for label, confirm, pending in MODES:
            runs = [run(hoeren, fremd, seed, confirm, pending) for seed in SEEDS]
            sums = {k: round(sum(r['figures'].get(k, 0) for r in runs), 1) for k in KEYS}
            sums['dauer_s'] = round(sums['dauer_s'] / len(runs), 1)          # mean duration of 10 KB
            sums['durchsatz_Bps'] = round(sums['durchsatz_Bps'] / len(runs), 1)
            sums['daten_ok'] = sum(r['daten'] for r in runs)
            sums['_bps'] = [r['figures']['durchsatz_Bps'] for r in runs]      # per seed, for the paired check
            row[label] = sums
        res[f'{hoeren} {fremd}'] = row
    return res


# -- silent peer on a busy channel (DEV-Koordination 22.12., condition for 'ptt' from the factory): the T1 hold of
#    section 7a must not put off giving up for ever (TX_HOLD_MAX_S 150 s per T1 start)
SILENT_AFTER_S = 60.0
SILENT_CASES = (            # name, foreign traffic, A hears a carrier for good, the tracker never says 'none'
    ('belegt', 'belegt', False, False),
    ('dauertraeger', 'zeitplan', True, False),
    ('dauertraeger_tracker_haengt', 'zeitplan', True, True),
)
HOLD_CAP_S = 150.0 + 1.0    # TX_HOLD_MAX_S plus one hold step
HOLD_TOTAL_S = 300.0        # parm_T1_hold_total from the factory: held at most this long per link without progress
GIVE_UP_MAX_S = 1000.0      # permanent carrier, silent peer, N2 20: A gives up within this (PLAN-PROTOKOLL>TESTWACHE-4)
_SILENT = {}


def run_silent(case, seed, confirm, pending):
    """ A sends 10 KB, after 60 s B falls silent (hears and sends nothing). Optionally A hears a carrier for good
        from then on (its frames stay at the TNC) and the tracker hangs (no 'none'). Returns when A gave up:
        dict(aufgabe_s from the silence, hold_max_s, t1_halt) """
    key = (case, seed, confirm, pending)
    if key in _SILENT:
        return _SILENT[key]
    _name, fremd, carrier, stuck = next(c for c in SILENT_CASES if c[0] == case)
    with FunkSim(seed=seed, hoeren='alle', fremd=fremd, peer='popt', tx_confirm=confirm,
                 tx_confirm_pending=pending) as s:
        out = dict(aufgabe_s=None, hold_max_s=0.0, t1_halt=0)
        if s.connect():
            a = s.a.conn
            a.send_data(_text(N_BYTES, seed))
            s.run_for(SILENT_AFTER_S)
            t0 = s.clock.now
            s.medium.sinks['B'] = lambda raw: None      # B hears nothing ...
            s.b.tick = lambda: None                     # ... and sends nothing
            if carrier:
                orig = s.medium.carrier
                s.medium.carrier = lambda name, now: name == 'A' or orig(name, now)
            if stuck:
                orig_tick = s.a._txc_tick

                def tick(now):
                    for entry in s.a.txc_pending.values():
                        entry[0] = float('inf')
                    orig_tick(now)
                s.a._txc_tick = tick
            gone = s.run_until(lambda: a.closed or a.l3_state_id < 5, WORK_MAX_S)
            out = dict(aufgabe_s=round(s.clock.now - t0, 1) if gone else None,
                       hold_max_s=round(getattr(s.a.diag, 'hold_max', 0.0), 1),
                       t1_halt=s.a.diag.counts.get('t1_hold', 0), n2=a.n2)
    _SILENT[key] = out
    return out


class TestSilentPeerOnBusyChannel(unittest.TestCase):
    """ the peer falls silent; A gives up after N2 in every mode, the T1 hold stays below its cap per T1 start and
        below the total cap per link (before 2df0efb5: Dauertraeger with section 7a gave up after ~3620 s) """

    def test_gives_up_and_the_hold_is_capped(self):
        for case, *_x in SILENT_CASES:
            for seed in SEEDS[:3]:
                for label, confirm, pending in MODES:
                    with self.subTest(case=case, seed=seed, mode=label):
                        res = run_silent(case, seed, confirm, pending)
                        if os.environ.get('POPT_FUNK_ZEIGEN'):
                            import sys
                            print('STUMM', case, seed, label, json.dumps(res, sort_keys=True), file=sys.stderr)
                        self.assertIsNotNone(res['aufgabe_s'], res)
                        self.assertLessEqual(res['hold_max_s'], HOLD_CAP_S, res)
                        # total cap per link (R42 2df0efb5): the peer is silent, so no progress resets the budget;
                        # A gives up at most HOLD_TOTAL_S (plus one step per T1 start) later than without
                        ohne = run_silent(case, seed, False, False)['aufgabe_s']
                        self.assertLessEqual(res['t1_halt'], HOLD_TOTAL_S + res['n2'] + 2, res)
                        self.assertLessEqual(res['aufgabe_s'], ohne + HOLD_TOTAL_S + HOLD_CAP_S, (res, ohne))
                        self.assertLess(res['aufgabe_s'], GIVE_UP_MAX_S, res)


class TestTxConfirmOnAir(unittest.TestCase):
    def test_everything_arrives_with_and_without(self):
        for hoeren, fremd in VARIANTS:
            for seed in SEEDS:
                for label, confirm, pending in MODES:
                    with self.subTest(hoeren=hoeren, fremd=fremd, seed=seed, mode=label):
                        res = run(hoeren, fremd, seed, confirm, pending)
                        self.assertTrue(res['daten'], res['figures'])

    def test_confirmations_come(self):
        """ with the confirmation every burst of A and B is reported ('ptt'); without none at all """
        for hoeren, fremd in VARIANTS:
            with self.subTest(hoeren=hoeren, fremd=fremd):
                f_mit = run(hoeren, fremd, SEEDS[0], True)['figures']
                f_ohne = run(hoeren, fremd, SEEDS[0], False)['figures']
                self.assertGreater(f_mit['txc_ptt'], 0, f_mit)
                self.assertEqual((f_ohne['txc_ptt'], f_ohne['txc_none']), (0, 0), f_ohne)

    def test_not_more_channel_occupancy_at_the_same_throughput(self):
        """ section 6, condition 2 for 'ptt' from the factory, version of DEV-Koordination 22.12.: not more frames
            and not more air time over all variants together; throughput: long run (36 seeds) per variant not
            significantly lower than 'ohne' (paired t >= -T_CRIT), short run (3 seeds) over all variants at least
            THROUGHPUT_SAME. Repetitions and T1 expiries are key figures only (alle zeitplan, 36 seeds on r42: 213
            against 178 I repetitions, but 4567 against 4950 frames and 4435 against 4540 s air time; versteckt
            belegt: -3.2 % throughput with 12 seeds, -0.5 % and t = -0.19 with 36 paired) """
        tab = table()
        path = os.environ.get('POPT_FUNK_ZAHLEN')
        if path:
            with open(path, 'w') as f:
                json.dump(tab, f, indent=1, sort_keys=True)
        if os.environ.get('POPT_FUNK_ZEIGEN'):
            import sys
            for name, row in tab.items():
                for label, _c, _p in MODES:
                    shown = {k: v for k, v in row[label].items() if not k.startswith('_')}
                    print('TXC', name, label, json.dumps(shown, sort_keys=True), file=sys.stderr)
        # channel occupancy over all variants together (version of DEV-Koordination 22.12.); a variant on its own
        # scatters too much even with 12 seeds (alle zeitplan, 22.12.: +24 % I repetitions, paired t = 1.6)
        total = {label: {k: round(sum(row[label][k] for row in tab.values()), 1)
                         for k in ('rahmen_ab', 'sendezeit_s', 'durchsatz_Bps')} for label, _c, _p in MODES}
        for label in ('ptt', 'mit'):
            with self.subTest(label, belegung='alle Varianten'):
                self.assertLessEqual(total[label]['rahmen_ab'], total['ohne']['rahmen_ab'], (label, total))
                self.assertLessEqual(total[label]['sendezeit_s'], total['ohne']['sendezeit_s'], (label, total))
            if not LANG:
                with self.subTest(label, durchsatz='alle Varianten'):
                    self.assertGreaterEqual(total[label]['durchsatz_Bps'],
                                            THROUGHPUT_SAME * total['ohne']['durchsatz_Bps'], (label, total))
                continue
            for name, row in tab.items():
                with self.subTest(label, durchsatz=name):
                    t = paired_t(row['ohne']['_bps'], row[label]['_bps'])
                    self.assertGreaterEqual(t, -T_CRIT, (label, name, row['ohne']['durchsatz_Bps'],
                                                         row[label]['durchsatz_Bps'], t))

if __name__ == '__main__':
    unittest.main()
