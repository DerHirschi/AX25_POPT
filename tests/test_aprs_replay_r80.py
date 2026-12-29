"""
APRS replay (PRIO 178, R80): the shapes of a live station's traffic through the APRS core.

Source: an anonymised capture of a live station (KISS-TCP radio port, AXUDP links, APRS-IS; 28./29.12.). The
capture stays outside the repository. Here:
- tests/data/aprs_replay_r80_excerpt.jsonl.gz: a small synthetic excerpt (400 UI frames PID F0: positions '!'/'=',
  messages ':', non-APRS beacons). Only the frame shapes (types, symbols, path forms, text classes and lengths,
  timing) follow the capture; no record of it is copied: own calls MD7xxx, positions invented, no payload, the
  other addresses checked against a whitelist (WIDEn, APZnnn, ID, APRS, BEACON ...). Always runs.
- the full corpus, if the test copy has it (aprs_replay.corpus_dir: POPT_FUNK_REPLAY_CI=1 -> ~/popt-ci/replay on ws/ws2):
  see aprs_replay.corpus_dir; cb_net_tcp24h (kiss_tcp + axudp + aprs_is sizes) and cb_net_72h (axudp, 60 h). Skipped without it.

The APRS modules run on a clock taken from t of the lines (fast mode), one case in real time. Checked: no
exception and no ERROR log; digi: never two copies of one packet on a port within the dupe window, our call in
the path of every copy; IGate RF->IS: never more lines than the rate limit allows a minute, never a line twice
in the dupe window; tables bounded (receive buffer, dupe caches, monitor buffers, statistics minutes), also
with the traffic blown up x20; run time. Nothing is sent: ports and APRS-IS are fakes (aprs_fakes).
"""
import copy
import gzip
import json
import os
import re
import time
import unittest

try:
    import aprs_replay as rp
except ImportError:
    from tests import aprs_replay as rp
from ax25aprs.aprs_constant import APRS_IGATE_RATE_LIMIT
from cfg.constant import APRS_MAX_BUFFER

HERE = os.path.dirname(os.path.abspath(__file__))
EXCERPT = os.path.join(HERE, 'data', 'aprs_replay_r80_excerpt.jsonl.gz')
CORPUS = rp.corpus_dir()
TCP24 = os.path.join(CORPUS, 'cb_net_tcp24h')
NET72 = os.path.join(CORPUS, 'cb_net_72h')
DIGI_DUP = 30


def excerpt():
    return list(rp.read_frames(EXCERPT))


def blown_up(lines, times):
    """ the excerpt ``times`` times over: other stations (suffix of the calls) and later in time """
    span = max(e['t'] for e in lines) + 1.0
    out = []
    for k in range(times):
        for e in lines:
            e2 = copy.deepcopy(e)
            ax = e2['frame']['ax25']
            if k:
                for key in ('src',):
                    ax[key] = [ax[key][0][:6], (k % 15) + 1]
                ax['digi'] = [d if not d[0].startswith('MD7') else [d[0], (k % 15) + 1] + d[2:]
                              for d in ax.get('digi') or []]
            e2['t'] = e['t'] + k * span / 4
            out.append(e2)
    out.sort(key=lambda e: e['t'])
    return out


def heard_twice(lines, delay=2.0):
    """ every APRS frame with a WIDEn-N hop left heard again ``delay`` s later after one more digi (MD7ZZZ*) """
    out = []
    for e in lines:
        out.append(e)
        ax = e['frame']['ax25']
        digi = ax.get('digi') or []
        if ax.get('aprs') and e.get('dir') == 'in' and any(d[0].startswith('WIDE') and d[1] > 0 for d in digi):
            e2 = copy.deepcopy(e)
            e2['frame']['ax25']['digi'] = [['MD7ZZZ', 0, 1]] + [list(d) for d in digi]
            e2['t'] = e['t'] + delay
            out.append(e2)
    out.sort(key=lambda e: e['t'])
    return out


class _Checks(unittest.TestCase):
    def check_after(self, r, rf_lines=0):
        errs = r.log.errors()
        self.assertEqual(errs, [], [f'{e.name}: {e.getMessage()}' for e in errs[:5]])
        frames = r.port_frames()
        # digi: our call in the path, no copy of the same packet twice on one port within the window
        for port, sent in frames.items():
            last = {}
            for t, e in sent:
                if not e.get('digi'):
                    continue
                self.assertIn(rp.OWN, str(e['add_str']), e)
                # hop limit (digi_max_hops, default 2): the element after our call asks for no more hops
                hops = str(e['add_str']).split(' ')
                after = hops[hops.index(rp.OWN + '*') + 1:][:1]
                m = re.fullmatch(r'(?:WIDE|TRACE)(\d)-(\d)', after[0]) if after else None
                if m:
                    self.assertLessEqual(int(m.group(1)), r.hop_limit, e)
                dest = str(e['add_str']).split(' ')[0].split(',')[0]
                key = (e['own_call'], dest, e['text'])
                if key in last:
                    self.assertGreaterEqual(t - last[key], DIGI_DUP, f'digi copy twice on port {port}: {e}')
                last[key] = t
        # IGate RF -> IS: the rate limit and the dupe window
        times = r.ais_times
        for i, t in enumerate(times):
            in_window = [x for x in times[max(0, i - APRS_IGATE_RATE_LIMIT - 2):i + 1] if t - x < 60]
            self.assertLessEqual(len(in_window), APRS_IGATE_RATE_LIMIT, f'IS rate at {t}')
        lines = r.ais.lines
        seen = {}
        for t, line in zip(times, lines):
            body = line.split(':', 1)[1] if ':' in line else line
            key = (line.split('>', 1)[0], body)
            if key in seen:
                self.assertGreaterEqual(t - seen[key], 30, f'gated twice within the dupe window: {line!r}')
            seen[key] = t
        # every received frame at most once (beacons to ID/BEACON parse as 'beacon' and are gated as well)
        self.assertLessEqual(len(lines), r.counts['rf'])
        # an APRS-IS line never carries a CR/LF (messages of the capture end with CR: not gated)
        self.assertEqual([x for x in lines if '\r' in x or '\n' in x], [])
        tab = r.tables()
        self.assertLessEqual(tab['rx_buff'], APRS_MAX_BUFFER)
        self.assertLessEqual(tab['igate_mon'], 10000)
        self.assertLessEqual(tab['igate_tx_window'], APRS_IGATE_RATE_LIMIT)
        self.assertLessEqual(tab['mon_minutes'], 24 * 60 + 2)
        self.assertLessEqual(tab['parse_errors'], 1000)
        return tab, frames


class Excerpt(_Checks):
    def test_fast_mode(self):
        lines = excerpt()
        self.assertEqual(len(lines), 400)
        t0 = time.monotonic()
        with rp.Replay() as r:
            for e in lines:
                r.rf(e)
            tab, frames = self.check_after(r)
        self.assertLess(time.monotonic() - t0, 30)
        self.assertGreater(r.counts['rf_aprs'], 50)
        # the buffer took every frame the decoder knew
        self.assertGreater(tab['rx_buff'], 0)
        self.assertLessEqual(tab['rx_buff'], r.counts['rf'])
        self.assertLess(tab['digi_dupes'], 200)

    def test_digi_on_both_ports(self):
        with rp.Replay(digi_ports=(0, 1), igate_ports=(0, 1)) as r:
            for e in excerpt():
                r.rf(e)
            _tab, frames = self.check_after(r)
        sent = sum(len(v) for v in frames.values())
        self.assertLessEqual(sent, r.counts['rf_aprs'])

    def test_heard_twice_via_another_digi(self):
        """ the same packet again 2 s later after one more digi: the digi repeats it once only """
        lines = heard_twice(excerpt())
        with rp.Replay() as r:
            for e in lines:
                r.rf(e)
            _tab, frames = self.check_after(r)
        self.assertGreater(len(lines), 420)
        self.assertGreater(len(frames[0]), 10)

    def test_burst_x50_is_rate(self):
        """ the excerpt 50 times as fast, 5 times over (other calls): APRS-IS gets at most the rate limit """
        lines = [dict(e, t=e['t'] / 50) for e in blown_up(excerpt(), 5)]
        with rp.Replay() as r:
            for e in lines:
                r.rf(e)
            self.check_after(r)
        self.assertGreater(r.counts['rf'], 1000)
        self.assertGreater(len(r.ais.lines), APRS_IGATE_RATE_LIMIT)

    def test_blown_up_x20_tables_bounded(self):
        lines = blown_up(excerpt(), 20)
        t0 = time.monotonic()
        with rp.Replay() as r:
            for e in lines:
                r.rf(e)
            tab, _frames = self.check_after(r)
        self.assertLess(time.monotonic() - t0, 120)
        # dupe caches follow the window, not the traffic
        self.assertLess(tab['digi_dupes'], len(lines) // 4)
        self.assertLess(tab['igate_dupes'], len(lines) // 4)

    def test_real_time_excerpt(self):
        """ a few seconds of the excerpt at their own pace (the clock is the wall clock) """
        lines = excerpt()
        t_first = lines[0]['t']
        cut = [e for e in lines if e['t'] - t_first <= 3.0][:40]
        with rp.Replay() as r:
            start = time.monotonic()
            for e in cut:
                wait = (e['t'] - t_first) - (time.monotonic() - start)
                if wait > 0:
                    time.sleep(wait)
                r.clock.now = rp.Clock.BASE + (time.monotonic() - start)
                e = dict(e, t=time.monotonic() - start)
                r.rf(e)
            self.check_after(r)
        self.assertLess(time.monotonic() - start, 10)

    def test_aprs_is_load(self):
        """ APRS-IS at the live pace: 3 lines a second for an hour of test time, sizes 60..250 """
        with rp.Replay() as r:
            for n in range(3 * 3600):
                r.is_rx(n / 3, 'in', 60 + (n * 37) % 190, n)
            for e in excerpt():
                r.rf(dict(e, t=e['t'] + 3600))
            tab, frames = self.check_after(r)
        self.assertEqual(r.counts['is_in'], 3 * 3600)
        self.assertEqual(tab['rx_buff'], APRS_MAX_BUFFER)


@unittest.skipUnless(os.path.isdir(TCP24), 'replay corpus not in the test copy (outside the repository)')
class Corpus24h(_Checks):
    def test_kiss_and_axudp_fast(self):
        lines = list(rp.read_frames(os.path.join(TCP24, 'kiss_tcp.jsonl')))
        lines += list(rp.read_frames(os.path.join(TCP24, 'axudp.jsonl')))
        lines.sort(key=lambda e: e['t'])
        t0 = time.monotonic()
        with rp.Replay() as r:
            for e in lines:
                r.rf(e)
            self.check_after(r)
        self.assertLess(time.monotonic() - t0, 240)
        self.assertGreater(r.counts['rf_aprs'], 500)

    def test_aprs_is_sizes_with_rf(self):
        """ the APRS-IS lines (size/time) of the capture beside its RF frames """
        rf = list(rp.read_frames(os.path.join(TCP24, 'kiss_tcp.jsonl')))
        t0 = time.monotonic()
        with rp.Replay() as r:
            it = iter(rf)
            nxt = next(it, None)
            for n, (t, d, size) in enumerate(rp.read_is(os.path.join(TCP24, 'aprs_is.jsonl'))):
                while nxt is not None and nxt['t'] <= t:
                    r.rf(nxt)
                    nxt = next(it, None)
                r.is_rx(t, d, size, n)
            tab, _frames = self.check_after(r)
        self.assertLess(time.monotonic() - t0, 280)
        self.assertGreater(r.counts['is_in'], 1000)


@unittest.skipUnless(os.path.isdir(NET72), 'replay corpus not in the test copy (outside the repository)')
class Corpus72h(_Checks):
    def test_axudp_60h_fast(self):
        t0 = time.monotonic()
        with rp.Replay(digi_ports=(1,), igate_ports=(1,)) as r:
            for e in rp.read_frames(os.path.join(NET72, 'axudp.jsonl')):
                r.rf(e)
            self.check_after(r)
        self.assertLess(time.monotonic() - t0, 280)
        self.assertGreater(r.max_t, 48 * 3600)


class Shapes(unittest.TestCase):
    """ the frame built from a shape keeps the type character, symbol and length exact """

    def test_position(self):
        ax = dict(src=['MD7AAB', 0], dst=['APZ001', 0], digi=[['WIDE1', 1, 0]], aprs=dict(
            type='=', pos=[10.5, 20.25], sym=['/', 'y'], comp=0,
            text=dict(len=18, cls=dict(digit=2, lower=8, punct=3, upper=5))))
        info = rp.info_of(ax)
        self.assertEqual(info[0], '=')
        self.assertEqual(info[9], '/')
        self.assertEqual(info[19], 'y')
        self.assertEqual(len(info), 20 + 18)
        conf = rp.conf_of(dict(frame=dict(ax25=ax)))
        self.assertEqual(conf['via_calls_str_c_bit'], [('WIDE1-1', False)])

    def test_message_with_crs(self):
        ax = dict(src=['MD7AAB', 0], dst=['APZ001', 0], aprs=dict(type=':', text=dict(
            len=85, lines=[49, 34, 0], cls=dict(cr=2, digit=19, punct=8, space=24, upper=32))))
        info = rp.info_of(ax, 'MD7AAC')
        self.assertTrue(info.startswith(':MD7AAC   :'))
        self.assertEqual(info.count('\r'), 2)
        self.assertTrue(info.endswith('\r'))

    def test_excerpt_has_only_own_calls(self):
        with gzip.open(EXCERPT, 'rt', encoding='utf-8') as f:
            for line in f:
                ax = json.loads(line)['frame']['ax25']
                for addr in [ax['src'], ax['dst']] + list(ax.get('digi') or []):
                    call = addr[0]
                    self.assertTrue(call.startswith('MD7') or not any(c.isdigit() for c in call[2:3])
                                    or call.startswith(('WIDE', 'APZ')), call)


if __name__ == '__main__':
    unittest.main()
