"""
Radio model of the RNR channel courtesy (doc/protokolle/AX25_RNR_HOEFLICHKEIT.md section 10, R43, user request
22.12.): the channel funk_cb_2212 (tests/funk_sim.py), A sends 10 KB to B, B holds A with RNR while it hears foreign
traffic (B plays the port: every frame it hears goes through rnr_courtesy.frame_is_ours / counts_for to
conn.courtesy_heard, as ax25Port._courtesy_notice). Method of TX_BESTAETIGUNG section 6.2: the same seeds with and
without courtesy, paired (POPT_FUNK_LANG=1: 36 seeds).

Variants: hearing alle / versteckt, foreign traffic from the capture's time table, 'belegt' (long carriers) and
'aprs' (steady short UI frames, spec 5.3).

Key figures per run:
- link: throughput, air time of A + B for the 10 KB, frames, L2 link resets
- third stations: share of their frames that overlap a transmission of A or B (a listener hearing both loses it),
  waiting time of their frames at the TNC (handed over -> keyed)
- cost (spec 5.6): air time of B's S frames (RR/RNR/REJ), air time of A's I frames sent while a foreign station B
  hears was on the air (frames into busy times)
- courtesy: time in RNR, starts, upper-limit ends

Checks:
- every run delivers everything; with courtesy no L2 link reset; the courtesy starts on every run with traffic
- third stations are not worse off: over all variants a smaller share of their frames is overlapped, the waiting
  time is not longer (paired per variant in the long run)
- steady UI traffic (spec 5.3): the link is not dropped and is in RNR at most max / (max + rr_min) of the time
- peer with long RNR (spec 5.2): a PoPT peer never drops; a model peer that counts every poll against N2 drops
  with a practically unlimited courtesy (600 s) and does not with the factory limit (120 s)
- cost of the S frames (spec 5.6): the S frames added cost no more air time than the I frames kept out of busy
  times save
POPT_FUNK_ZEIGEN=1: the table on stderr. Calls MD<n>xxx, invented.
"""
import json
import os
import sys
import unittest

import cli  # noqa: F401  (import order in PoPT)
from ax25.ax25_l2.ax25dec_enc import AX25Frame
from tests.funk_sim import FunkSim
from tests.test_proto_funk_txc import T_CRIT, _text, paired_t

try:
    from ax25.ax25_l3 import rnr_courtesy
except ImportError:         # before R43 (feature/ax25-r43-rnr-courtesy)
    rnr_courtesy = None

LANG = os.environ.get('POPT_FUNK_LANG', '') not in ('', '0')
SEEDS = list(range(1, 37)) if LANG else [1, 2, 3]
VARIANTS = [('alle', 'zeitplan'), ('versteckt', 'zeitplan'), ('alle', 'belegt'), ('alle', 'aprs')]
if LANG:
    VARIANTS += [('versteckt', 'belegt'), ('versteckt', 'aprs')]
N_BYTES = 10 * 1024
WORK_MAX_S = 4 * 3600.0
MODES = (('ohne', None, None), ('mit', {}, None),        # spec 5.7; factory ui no since e830da41 (RNR-K1)
         ('ui_ja', dict(rnr_courtesy_ui=True), None),                          # the setting before e830da41
         ('n3', dict(rnr_courtesy_ui=False), 'n3'),                            # 5217ff62 3a, start after 3 frames
         ('versteckt', dict(rnr_courtesy_ui=False), 'versteckt'))              # 3b, hint of a hidden station
LINK = ('A', 'B', 'D')
_RUNS = {}


def _flag(raw):
    f = AX25Frame()
    f.decode_ax25frame(raw)
    return f.ctl_byte.flag


def _overlaps(tx, others):
    return any(o.key_on < tx.end and tx.start < o.key_off for o in others)


def measure(s, t0):
    """ the figures of the module text from the medium's log since t0 """
    log = [tx for tx in s.medium.log if tx.key_on >= t0]
    link = [tx for tx in log if tx.sender in LINK]
    foreign = [tx for tx in log if tx.sender not in LINK]
    heard_by_b = [tx for tx in foreign if (tx.sender, 'B') in s.medium.hears]
    s_air_b = i_busy_air_a = 0.0
    for tx in link:
        flag = _flag(tx.raw)
        if tx.sender == 'B' and flag in ('RR', 'RNR', 'REJ'):
            s_air_b += tx.end - tx.start
        elif tx.sender == 'A' and flag == 'I' and _overlaps(tx, heard_by_b):
            i_busy_air_a += tx.end - tx.start
    waits = [w for name, r in s.medium.radios.items() if name not in LINK for w in r.wait]
    return dict(fremd_n=len(foreign), fremd_ueberlappt=sum(_overlaps(tx, link) for tx in foreign),
                fremd_wartezeit_s=round(sum(waits), 2), fremd_wartend=len(waits),
                s_sendezeit_b=round(s_air_b, 2), i_belegt_sendezeit_a=round(i_busy_air_a, 2))


def run(hoeren, fremd, seed, courtesy, start=None):
    key = (hoeren, fremd, seed, json.dumps(courtesy, sort_keys=True), start)
    if key in _RUNS:
        return _RUNS[key]
    data = _text(N_BYTES, seed)
    with FunkSim(seed=seed, hoeren=hoeren, fremd=fremd, peer='popt', courtesy=courtesy, fremd_typen=True,
                 courtesy_start=start) as s:
        ok = s.connect()
        a, b = s.a.conn, s.b.conn
        t0 = s.clock.now
        if ok:
            a.send_data(data)
            ok = s.run_until(lambda: len(b.rx_data) >= len(data), WORK_MAX_S)
        fig = s.figures(len(data), t0)
        fig.update(measure(s, t0))
        stats = b.courtesy_stats() if courtesy is not None else dict(time_s=0.0, starts=0, max_ends=0)
        fig.update(rnr_s=stats['time_s'], starts=stats['starts'], max_ends=stats['max_ends'],
                   gehoert=s.b.courtesy_heard)
        out = dict(daten=ok and bytes(b.rx_data[:len(data)]) == data, figures=fig)
    _RUNS[key] = out
    return out


KEYS = ('dauer_s', 'durchsatz_Bps', 'sendezeit_s', 'rahmen_ab', 'wiederholungen', 'link_reset_l2', 'fremd_n',
        'fremd_ueberlappt', 'fremd_wartezeit_s', 'fremd_wartend', 's_sendezeit_b', 'i_belegt_sendezeit_a', 'rnr_s',
        'starts', 'max_ends')


def table():
    res = {}
    for hoeren, fremd in VARIANTS:
        row = {}
        for label, courtesy, start in MODES:
            runs = [run(hoeren, fremd, seed, courtesy, start) for seed in SEEDS]
            sums = {k: round(sum(r['figures'].get(k, 0) for r in runs), 1) for k in KEYS}
            sums['daten_ok'] = sum(r['daten'] for r in runs)
            sums['_runs'] = [r['figures'] for r in runs]
            row[label] = sums
        res[f'{hoeren} {fremd}'] = row
    if os.environ.get('POPT_FUNK_ZEIGEN'):
        show = {v: {m: {k: x for k, x in r.items() if not k.startswith('_')} for m, r in row.items()}
                for v, row in res.items()}
        print(json.dumps(show, indent=1), file=sys.stderr)
    return res


def _share(r):
    return r['fremd_ueberlappt'] / r['fremd_n'] if r['fremd_n'] else 0.0


def _wait(r):
    return r['fremd_wartezeit_s'] / r['fremd_wartend'] if r['fremd_wartend'] else 0.0


@unittest.skipIf(rnr_courtesy is None, 'RNR courtesy not built (R43)')
class TestTransferWithThirdStations(unittest.TestCase):
    """ spec 10, first point: link with a transfer and third stations, with and without courtesy """

    @classmethod
    def setUpClass(cls):
        cls.res = table()

    def test_delivers_no_drop_courtesy_acts(self):
        for variant, row in self.res.items():
            with self.subTest(variant=variant):
                self.assertEqual(row['ohne']['daten_ok'], len(SEEDS))
                self.assertEqual(row['mit']['daten_ok'], len(SEEDS))
                self.assertEqual(row['mit']['link_reset_l2'], 0, row['mit'])
                if variant.endswith('aprs'):
                    # only UI frames on the channel: with the factory setting (ui no, e830da41) nothing starts
                    self.assertEqual(sum(r['starts'] for r in row['mit']['_runs']), 0, 'started on UI frames')
                    self.assertTrue(all(r['starts'] > 0 for r in row['ui_ja']['_runs']), 'ui yes: never started')
                else:
                    self.assertTrue(all(r['starts'] > 0 for r in row['mit']['_runs']), 'courtesy never started')

    def test_third_stations_not_worse_off(self):
        tot = {m: dict(fremd_n=0, fremd_ueberlappt=0, fremd_wartezeit_s=0.0, fremd_wartend=0) for m in ('ohne', 'mit')}
        for variant, row in self.res.items():
            for m in tot:
                for k in tot[m]:
                    tot[m][k] += row[m][k]
            if LANG:
                with self.subTest(variant=variant):
                    before = [_share(r) for r in row['ohne']['_runs']]
                    after = [_share(r) for r in row['mit']['_runs']]
                    self.assertLessEqual(paired_t(before, after), T_CRIT, 'overlapped share significantly higher')
        self.assertLessEqual(_share(tot['mit']), _share(tot['ohne']), tot)
        self.assertLessEqual(_wait(tot['mit']), _wait(tot['ohne']) * 1.05, tot)

    @unittest.expectedFailure   # TESTWACHE 22.12. (RNR-K1): with the factory values the S frames of B cost more air
    # time than the I frames of A kept out of busy times save (3 seeds: 46.9 s against 27.8 s; it pays off only with
    # hidden stations, 'versteckt': 10.7 s against 16.4 s; where all hear all CSMA keeps A out of foreign carriers
    # anyway). Spec 5.6: then the defaults change
    def test_s_frames_cost_less_than_they_save(self):
        """ spec 5.6: S frames added (air time of B's RR/RNR/REJ) against I frames of A kept out of busy times """
        added = sum(row['mit']['s_sendezeit_b'] - row['ohne']['s_sendezeit_b'] for row in self.res.values())
        saved = sum(row['ohne']['i_belegt_sendezeit_a'] - row['mit']['i_belegt_sendezeit_a']
                    for row in self.res.values())
        self.assertLessEqual(added, saved, dict(s_frames_added_s=round(added, 1), i_busy_saved_s=round(saved, 1)))


# -- steady UI traffic and the peer's patience (spec 5.2, 5.3): a hold of 30 s keeps the courtesy up between the
#    APRS frames (one every 5 s on the channel), so it runs into the upper limit
PATIENCE_BYTES = 4 * 1024
PATIENCE_MAX_S = 1800.0
HOLD = dict(rnr_courtesy_hold_s=30, rnr_courtesy_ui=True)     # APRS is UI only: counts with ui yes (e830da41)


def run_patience(seed, max_s, counting):
    """ dict(resets: L2 link resets (SABM after the link was up), rc_max, rnr share, starts, max_ends, done) """
    with FunkSim(seed=seed, hoeren='alle', fremd='aprs', peer='popt', courtesy=dict(HOLD, rnr_courtesy_max_s=max_s),
                 n2_every_poll=counting) as s:
        out = dict(resets=None)
        if not s.connect():
            return out
        a, b = s.a.conn, s.b.conn
        data = _text(PATIENCE_BYTES, seed)
        a.send_data(data)
        t0 = s.clock.now
        n0 = len(s.a.slog)

        def stop():
            return len(b.rx_data) >= len(data) or any(c['ctl_flag'] == 'SABM' for _t, c in s.a.slog[n0:])
        s.run_until(stop, PATIENCE_MAX_S)
        st = b.courtesy_stats()
        dur = s.clock.now - t0
        out.update(resets=s.link_resets(), rc_max=s.a.n2_max,
                   rnr_anteil=st['time_s'] / dur if dur else 0.0, starts=st['starts'], max_ends=st['max_ends'],
                   done=len(b.rx_data) >= len(data))
        return out


@unittest.skipIf(rnr_courtesy is None, 'RNR courtesy not built (R43)')
class TestLongRnr(unittest.TestCase):
    """ spec 10: steady UI traffic (duty cycle 5.3, no drop), peer with long RNR (5.2) """

    SEEDS = SEEDS if LANG else [1, 2]

    def test_popt_peer_never_drops(self):
        for seed in self.SEEDS:
            with self.subTest(seed=seed):
                r = run_patience(seed, 600, False)
                self.assertEqual(r['resets'], 0, r)
                self.assertGreater(r['starts'], 0, r)

    def test_counting_peer_drops_without_limit(self):
        for seed in self.SEEDS:
            with self.subTest(seed=seed):
                r = run_patience(seed, 600, True)
                self.assertGreater(r['resets'], 0, r)       # the model works: 20 polls with RNR F -> link reset

    def test_counting_peer_kept_with_factory_limit(self):
        for seed in self.SEEDS:
            with self.subTest(seed=seed):
                r = run_patience(seed, 120, True)
                self.assertEqual(r['resets'], 0, r)
                self.assertGreater(r['max_ends'], 0, r)    # the upper limit was reached and kept the link
                # duty cycle of spec 5.3: in RNR at most max / (max + rr_min) of the time (120 / 130), plus the
                # hold of the last period
                self.assertLessEqual(r['rnr_anteil'], 120 / 130 + 0.03, r)


if __name__ == '__main__':
    unittest.main()
